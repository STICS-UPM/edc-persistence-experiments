"""Minimal client of the EDC 0.15.1 Management API v3 (standard library only).

Request shapes follow EDC's own end-to-end fixture
(extensions/control-plane/api/management-api/management-api-test-fixtures/.../Participant.java,
tag v0.15.1). The DSP protocol defaults to "dataspace-protocol-http:2025-1", served under the
"/2025-1" path of the protocol endpoint (Dsp2025Constants.java).
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from . import payloads

DEFAULT_PROTOCOL = "dataspace-protocol-http:2025-1"
DEFAULT_DSP_PATH = "/2025-1"
ODRL_NS = "http://www.w3.org/ns/odrl/2/"
# The DSP 2025-1 catalogue responses compact ODRL terms ("Offer", "permission", "action": "use")
# with https://w3id.org/dspace/2025/1/odrl-profile.jsonld, a remote context the Management API
# does not resolve in a request. A verbatim copy (downloaded 2026-11-30, sha256 65b96c89...) is
# sent inline with the offer instead, so EDC expands the offer to the same policy as the
# provider's, as EDC's fixture does by expanding the dataset and compacting the policy again.
DSPACE_2025_1_CONTEXT = "https://w3id.org/dspace/2025/1/context.jsonld"
_ODRL_PROFILE = Path(__file__).with_name("contexts") / "dspace-2025-1-odrl-profile.jsonld"
FINAL_NEGOTIATION_STATES = {"FINALIZED", "TERMINATED"}
FINAL_TRANSFER_STATES = {"COMPLETED", "TERMINATED", "DEPROVISIONED"}


@dataclass
class Response:
    status: int
    body: object
    elapsed_ms: float
    text: str = ""

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300


@dataclass
class Edc:
    """One connector's Management API, e.g. http://127.0.0.1:29193/management."""

    base_url: str
    api_key: str
    timeout: float = 30.0
    log: list = field(default_factory=list)

    def request(self, method: str, path: str, body: dict | None = None) -> Response:
        data = payloads.compact(body) if body is not None else None
        req = urllib.request.Request(self.base_url.rstrip("/") + path, data=data, method=method)
        req.add_header("X-Api-Key", self.api_key)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        start = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                status, raw = resp.status, resp.read()
        except urllib.error.HTTPError as err:
            status, raw = err.code, err.read()
        elapsed = (time.perf_counter() - start) * 1000
        text = raw.decode("utf-8", "replace")
        try:
            parsed = json.loads(text) if text else None
        except ValueError:
            parsed = None
        self.log.append({"method": method, "path": path, "status": status,
                         "ms": round(elapsed, 1)})
        return Response(status, parsed, elapsed, text[:2000])

    # ---- catalogue entities -------------------------------------------------------------
    def create(self, kind: str, body: dict) -> Response:
        return self.request("POST", f"/v3/{kind}", body)

    def get(self, kind: str, entity_id: str) -> Response:
        return self.request("GET", f"/v3/{kind}/{entity_id}")

    def delete(self, kind: str, entity_id: str) -> Response:
        return self.request("DELETE", f"/v3/{kind}/{entity_id}")

    def update(self, kind: str, body: dict) -> Response:
        # Policy definitions take the id in the path; assets and contract definitions in the body.
        if kind == "policydefinitions":
            return self.request("PUT", f"/v3/{kind}/{body['@id']}", body)
        return self.request("PUT", f"/v3/{kind}", body)

    def query(self, kind: str, spec: dict) -> Response:
        return self.request("POST", f"/v3/{kind}/request", spec)

    def count(self, kind: str, page: int = 1000) -> int:
        """Number of entities, by paging through an unfiltered list."""
        total, offset = 0, 0
        while True:
            resp = self.query(kind, payloads.query_spec(limit=page, offset=offset))
            if not resp.ok or not isinstance(resp.body, list):
                raise RuntimeError(f"listing {kind} failed: {resp.status} {resp.text[:200]}")
            total += len(resp.body)
            if len(resp.body) < page:
                return total
            offset += page

    # ---- catalogue and negotiation -------------------------------------------------------
    def dataset(self, asset_id: str, provider_id: str, provider_dsp: str,
                protocol: str = DEFAULT_PROTOCOL) -> Response:
        body = {"@context": {"@vocab": payloads.EDC_NS}, "@type": "DatasetRequest",
                "@id": asset_id, "counterPartyId": provider_id,
                "counterPartyAddress": provider_dsp, "protocol": protocol}
        return self.request("POST", "/v3/catalog/dataset/request", body)

    def initiate_negotiation(self, offer: dict, provider_dsp: str,
                             protocol: str = DEFAULT_PROTOCOL) -> Response:
        body = {"@context": {"@vocab": payloads.EDC_NS}, "@type": "ContractRequest",
                "counterPartyAddress": provider_dsp, "protocol": protocol, "policy": offer}
        return self.request("POST", "/v3/contractnegotiations", body)

    def negotiation_state(self, negotiation_id: str) -> str | None:
        resp = self.request("GET", f"/v3/contractnegotiations/{negotiation_id}/state")
        return state_of(resp)

    def terminate_negotiation(self, negotiation_id: str, reason: str = "benchmark") -> Response:
        body = {"@context": {"@vocab": payloads.EDC_NS}, "@type": "TerminateNegotiation",
                "@id": negotiation_id, "reason": reason}
        return self.request("POST", f"/v3/contractnegotiations/{negotiation_id}/terminate", body)

    # ---- transfer ------------------------------------------------------------------------
    def initiate_transfer(self, body: dict) -> Response:
        return self.request("POST", "/v3/transferprocesses", body)

    def transfer_state(self, transfer_id: str) -> str | None:
        return state_of(self.request("GET", f"/v3/transferprocesses/{transfer_id}/state"))

    def transfer_command(self, transfer_id: str, command: str, reason: str = "benchmark") -> Response:
        types = {"terminate": "TerminateTransfer", "suspend": "SuspendTransfer"}
        body = None
        if command in types:
            body = {"@context": {"@vocab": payloads.EDC_NS}, "@type": types[command],
                    "reason": reason}
        return self.request("POST", f"/v3/transferprocesses/{transfer_id}/{command}", body)


# ---- helpers on JSON-LD responses (compacted with @vocab = EDC namespace) -----------------

def field_of(body, *names):
    """First value found for any of ``names`` (plain or edc:/full-IRI prefixed), or None."""
    if not isinstance(body, dict):
        return None
    for name in names:
        for key in (name, "edc:" + name, payloads.EDC_NS + name):
            if key in body:
                value = body[key]
                if isinstance(value, dict) and "@value" in value:
                    return value["@value"]
                if isinstance(value, dict) and "@id" in value and len(value) == 1:
                    return value["@id"]
                return value
    return None


def state_of(resp: Response) -> str | None:
    return field_of(resp.body, "state") if resp.ok else None


def contains_text(body, text: str) -> bool:
    """True if ``text`` appears verbatim as a string value anywhere in ``body``."""
    if isinstance(body, str):
        return body == text
    if isinstance(body, dict):
        return any(contains_text(v, text) for v in body.values())
    if isinstance(body, list):
        return any(contains_text(v, text) for v in body)
    return False


def first_offer(dataset_body: dict, provider_id: str) -> dict | None:
    """The first offer of a dataset, completed with assigner and target, ready to negotiate.

    Negotiation requests must carry the complete offer (policy, assigner and target), as
    EDC's fixture does (Participant.getOfferForAsset).
    """
    if not isinstance(dataset_body, dict):
        return None
    policies = None
    for key in ("hasPolicy", "odrl:hasPolicy", "http://www.w3.org/ns/odrl/2/hasPolicy"):
        if key in dataset_body:
            policies = dataset_body[key]
            break
    if policies is None:
        return None
    offer = dict(policies[0] if isinstance(policies, list) else policies)
    context = dataset_body.get("@context")
    contexts = context if isinstance(context, list) else [context]
    if DSPACE_2025_1_CONTEXT in contexts:
        # Terms compacted with the DSP 2025-1 ODRL profile: send that context inline.
        offer["@context"] = json.loads(_ODRL_PROFILE.read_text(encoding="utf-8"))["@context"]
    else:
        # Keep the prefixes the response used (e.g. "odrl:permission").
        offer["@context"] = context or {"@vocab": payloads.EDC_NS, "odrl": ODRL_NS}
    # Assigner and target with full IRIs, so they resolve whatever the context is.
    offer[ODRL_NS + "assigner"] = {"@id": provider_id}
    offer[ODRL_NS + "target"] = {"@id": dataset_body.get("@id")}
    return offer


def wait_for(get_state, final_states: set, timeout_s: float, poll_s: float = 0.5) -> str | None:
    """Poll ``get_state`` until it returns a state in ``final_states`` or the timeout passes."""
    deadline = time.monotonic() + timeout_s
    state = None
    while time.monotonic() < deadline:
        state = get_state()
        if state in final_states:
            return state
        time.sleep(poll_s)
    return state
