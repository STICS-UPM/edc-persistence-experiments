"""Deterministic Management API v3 payloads of an exact size, for the six EDC entity types.

Size criterion (plan decisions D24, D26, D40, D41):

- Size is measured in BYTES of the compact UTF-8 JSON of the request body, the same for every
  entity type. Levels: S1 ~200 B, S2 ~2 KB (the realistic level), S4 ~200 KB. Two extra levels
  around PostgreSQL's TOAST threshold (~1 KB, ~4 KB) are available for the exploratory phase.
- Each entity grows by repeating its own JSON structure (its "growth unit"); the remaining bytes
  are filled with free text in a field the entity already has.
- Free text contains quotes, line breaks and non-ASCII characters (D24), so that escaping in every
  back-end is exercised. ``special=False`` produces plain ASCII text, for diagnosis only.

Growth unit per entity (D40):

  asset                data dictionary column {name, type, description} in the asset properties;
                       added only from 20 KB on (D26); below that only the description grows
  policy definition    one ODRL permission {"action": "use"}; text in privateProperties
  contract definition  one assets-selector criterion; text in privateProperties
  contract negotiation size of the contract policy offered (= a policy definition of that size)
  contract agreement   same as the negotiation it comes from
  transfer process     one privateProperties entry; text in privateProperties

The JSON shapes follow EDC v0.15.1's own end-to-end fixtures
(extensions/control-plane/api/management-api/management-api-test-fixtures: Participant.java,
PolicyFixtures.java). Text is drawn from a SHA-256 counter stream, so output is byte-identical
for the same arguments on any Python version.
"""

from __future__ import annotations

import hashlib
import json

PAYLOAD_VERSION = "1.0.0"
EDC_NS = "https://w3id.org/edc/v0.0.1/ns/"
ODRL_JSONLD = "http://www.w3.org/ns/odrl.jsonld"
SEED = "edc-persistence-experiments"

# Target sizes in bytes of the compact JSON request body. S1/S2/S4 follow D41 (provisional,
# D44); 1K and 4K bracket the TOAST threshold for the exploratory phase.
SIZE_LEVELS = {"S1": 200, "1K": 1024, "S2": 2048, "4K": 4096, "S4": 204_800}

# D26: the asset's data dictionary starts at S3 (~20 KB); below that only the text grows.
ASSET_DICTIONARY_FROM = 20_000

WORDS = (
    "access address agency annual area budget building census city climate code count county "
    "data dataset district education energy environment estimate facility field forest health "
    "household income index land level list map market measure monthly municipality network "
    "number office open period permit population price public quality rate record region "
    "register report road school sector service site source station survey tax total traffic "
    "transport unit use value water weekly year zone"
).split()
# D24: quotes, line breaks and accented characters, inserted at fixed positions.
SPECIAL_FRAGMENTS = ('"quoted value"', "line one\nline two", "café, año, Žilina, über",
                     "tab\tseparated", "path C:\\data\\file.csv")
SPECIAL_EVERY = 7


def _stream(*labels: str):
    """Endless deterministic byte stream for the given labels."""
    counter = 0
    base = "|".join((SEED,) + labels).encode("utf-8")
    while True:
        yield from hashlib.sha256(base + counter.to_bytes(8, "big")).digest()
        counter += 1


def _json_len(value: str) -> int:
    """Bytes that ``value`` takes inside a compact JSON string literal, without the quotes."""
    return len(json.dumps(value, ensure_ascii=False)[1:-1].encode("utf-8"))


def text_of_bytes(nbytes: int, *labels: str, special: bool = True) -> str:
    """Text whose JSON-escaped UTF-8 encoding takes exactly ``nbytes`` bytes."""
    if nbytes <= 0:
        return ""
    stream = _stream("text", *labels)
    tokens: list[str] = []
    used = 0
    i = 0
    while True:
        # The second token is already special, so even short texts exercise escaping.
        if special and i % SPECIAL_EVERY == 1:
            token = SPECIAL_FRAGMENTS[(i // SPECIAL_EVERY) % len(SPECIAL_FRAGMENTS)]
        else:
            token = WORDS[next(stream) % len(WORDS)]
        piece = (" " if tokens else "") + token
        cost = _json_len(piece)
        if used + cost > nbytes:
            break
        tokens.append(piece)
        used += cost
        i += 1
    # Pad with ASCII letters, one byte each, to hit the target exactly.
    return "".join(tokens) + "x" * (nbytes - used)


def compact(payload: dict) -> bytes:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def size(payload: dict) -> int:
    return len(compact(payload))


# --------------------------------------------------------------------------- builders
# Each builder takes (entity_id, units, text) and returns the request body. ``units`` is the
# number of growth units, ``text`` the free text that fills the remaining bytes.

def _asset(asset_id: str, units: int, text: str, data_base_url: str, special: bool = True) -> dict:
    properties = {
        "name": f"Benchmark asset {asset_id}",
        "version": "1.0.0",
        "contenttype": "application/json",
        "description": text,
    }
    if units:
        properties["dataDictionary"] = [
            {"name": f"column_{k:05d}", "type": "string",
             "description": text_of_bytes(40, asset_id, "col", str(k), special=special)}
            for k in range(units)
        ]
    return {
        "@context": {"@vocab": EDC_NS},
        "@id": asset_id,
        "properties": properties,
        "dataAddress": {"type": "HttpData", "baseUrl": f"{data_base_url}/{asset_id}"},
    }


def _policy(policy_id: str, units: int, text: str) -> dict:
    policy: dict = {"@context": ODRL_JSONLD, "@type": "Set"}
    if units:
        policy["permission"] = [{"action": "use"} for _ in range(units)]
    return {
        "@context": {"@vocab": EDC_NS},
        "@type": "PolicyDefinition",
        "@id": policy_id,
        "policy": policy,
        "privateProperties": {"description": text},
    }


def _contract_definition(cd_id: str, units: int, text: str, access_policy_id: str,
                         contract_policy_id: str, selected_asset_id: str | None) -> dict:
    # A real definition selects one asset by id (the criterion repeated is always true for it).
    # A background definition selects nothing, so it adds no offers to the catalogue.
    right = selected_asset_id if selected_asset_id is not None else f"{cd_id}-selects-nothing"
    left = EDC_NS + "id" if selected_asset_id is not None else EDC_NS + "benchmarkGroup"
    # One criterion is always present; each growth unit adds one more.
    criteria = [{"@type": "Criterion", "operandLeft": left, "operator": "=", "operandRight": right}
                for _ in range(units + 1)]
    return {
        "@context": {"@vocab": EDC_NS},
        "@type": "ContractDefinition",
        "@id": cd_id,
        "accessPolicyId": access_policy_id,
        "contractPolicyId": contract_policy_id,
        "assetsSelector": criteria,
        "privateProperties": {"description": text},
    }


def _transfer_request(units: int, text: str, contract_id: str, provider_id: str,
                      counter_party_address: str, protocol: str, transfer_type: str) -> dict:
    private = {"description": text}
    for k in range(units):
        private[f"entry{k:05d}"] = f"value {k:05d}"
    return {
        "@context": {"@vocab": EDC_NS},
        "@type": "TransferRequest",
        "protocol": protocol,
        "contractId": contract_id,
        "connectorId": provider_id,
        "counterPartyAddress": counter_party_address,
        "transferType": transfer_type,
        "privateProperties": private,
    }


def _fit(build, target: int, unit_from: int = 0) -> tuple[dict, int]:
    """Choose growth units and text so that the compact body has exactly ``target`` bytes.

    Returns (payload, actual_size). If even the bare structure exceeds the target, the bare
    structure is returned and its size reported: the caller records the actual size.
    """
    bare = size(build(0, ""))
    units = 0
    if target >= unit_from:
        unit = size(build(1, "")) - bare
        if unit > 0:
            # Leave at least a quarter of the free bytes to text, so every level carries text.
            units = max(0, int((target - bare) * 0.75) // unit)
    base = size(build(units, ""))
    while units > 0 and base > target:
        units -= 1
        base = size(build(units, ""))
    payload = build(units, text_of_bytes(target - base, "fill", str(target), str(units)))
    return payload, size(payload)


def resolve_size(level: str) -> int:
    if level in SIZE_LEVELS:
        return SIZE_LEVELS[level]
    if level.isdigit():
        return int(level)
    raise ValueError(f"unknown size level {level!r}; use one of {sorted(SIZE_LEVELS)} or bytes")


def asset(asset_id: str, target: int, *, special: bool = True,
          data_base_url: str = "http://bench-data:8080/assets") -> dict:
    def build(units, text):
        return _asset(asset_id, units, text if special else _plain(text), data_base_url, special)
    return _fit(build, target, ASSET_DICTIONARY_FROM)[0]


def policy_definition(policy_id: str, target: int, *, special: bool = True) -> dict:
    def build(units, text):
        return _policy(policy_id, units, text if special else _plain(text))
    return _fit(build, target)[0]


def contract_definition(cd_id: str, target: int, access_policy_id: str, contract_policy_id: str,
                        selected_asset_id: str | None, *, special: bool = True) -> dict:
    def build(units, text):
        return _contract_definition(cd_id, units, text if special else _plain(text),
                                    access_policy_id, contract_policy_id, selected_asset_id)
    return _fit(build, target)[0]


def transfer_request(target: int, contract_id: str, provider_id: str, counter_party_address: str,
                     protocol: str, transfer_type: str, *, special: bool = True) -> dict:
    def build(units, text):
        return _transfer_request(units, text if special else _plain(text), contract_id,
                                 provider_id, counter_party_address, protocol, transfer_type)
    return _fit(build, target)[0]


def _plain(text: str) -> str:
    """ASCII-only text of the same JSON-escaped byte length (diagnosis mode, special=False)."""
    return "x" * _json_len(text)


# --------------------------------------------------------------------------- small helpers

def query_spec(limit: int = 50, offset: int = 0, filters: list[dict] | None = None,
               sort_field: str | None = None, sort_order: str = "ASC") -> dict:
    body: dict = {"@context": {"@vocab": EDC_NS}, "@type": "QuerySpec",
                  "limit": limit, "offset": offset}
    if filters:
        body["filterExpression"] = filters
    if sort_field:
        body["sortField"] = sort_field
        body["sortOrder"] = sort_order
    return body


def criterion(left: str, op: str, right) -> dict:
    return {"operandLeft": left, "operator": op, "operandRight": right}
