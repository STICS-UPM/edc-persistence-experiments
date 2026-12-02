#!/usr/bin/env python3
"""Functional entry check of one persistence back-end (plan decision D37).

A back-end is measured only after it passes this check: every entity must be stored and
returned correctly through the Management API v3. Each check names the extension defect it
would expose (FN-n, sheet E1_Findings of the plan), so a failure points to its cause.

Two parts:

  catalogue  assets, policy definitions and contract definitions on one connector (--mgmt):
             create, duplicate create (409), read back with special characters, update,
             list with a filter, list with a sort order, delete, and the delete rules
             between policies and contract definitions.
  exchange   needs a consumer (--mgmt) and a provider (--provider-*): catalogue offer,
             negotiation to FINALIZED, agreement read and its negotiation, the provider using
             the right agreement for a transfer, transfer commands, and negotiation terminate
             and delete. Skipped when no provider is given.

The script only creates entities with a fresh run prefix and never deletes anything it did not
create. Run it on a freshly started stack. Exit code 0 only if no check fails.

Example:
  python3 scripts/functional_check.py --label postgres \\
      --mgmt http://127.0.0.1:29193/management --api-key bench-api-key \\
      --provider-mgmt http://127.0.0.1:39193/management --provider-id bench-provider \\
      --provider-dsp http://edc-provider:19194/protocol/2025-1
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bench import payloads  # noqa: E402
from bench.edc import (DEFAULT_PROTOCOL, FINAL_NEGOTIATION_STATES,  # noqa: E402
                       FINAL_TRANSFER_STATES, Edc, contains_text, field_of, first_offer,
                       wait_for)

S2 = payloads.SIZE_LEVELS["S2"]


class Report:
    def __init__(self):
        self.rows: list[dict] = []

    def add(self, check_id: str, part: str, name: str, finding: str, status: str, detail: str = ""):
        self.rows.append({"id": check_id, "part": part, "check": name, "finding": finding,
                          "status": status, "detail": detail})
        mark = {"pass": "PASS", "fail": "FAIL", "skip": "SKIP"}[status]
        print(f"[{mark}] {check_id} {name}" + (f" — {detail}" if detail else ""), flush=True)
        return status == "pass"

    def check(self, check_id, part, name, finding, ok: bool, detail_if_fail: str = ""):
        return self.add(check_id, part, name, finding, "pass" if ok else "fail",
                        "" if ok else detail_if_fail)

    @property
    def failed(self) -> int:
        return sum(r["status"] == "fail" for r in self.rows)


def describe(resp) -> str:
    return f"HTTP {resp.status}: {resp.text[:200]}"


def ids_of(body) -> list:
    return [field_of(item, "@id") for item in body] if isinstance(body, list) else []


# --------------------------------------------------------------------------- catalogue part

def text_field(kind: str, body: dict) -> str:
    """The free text of a payload: where special characters live."""
    if kind == "assets":
        return body["properties"]["description"]
    return body["privateProperties"]["description"]


def with_new_text(kind: str, body: dict, label: str, special: bool) -> dict:
    """Same entity, same size class, different text (for the update check), with or without
    special characters like the original payload."""
    new = json.loads(json.dumps(body))
    old = text_field(kind, new)
    fresh = payloads.text_of_bytes(payloads._json_len(old), "update", label, special=special)
    if kind == "assets":
        new["properties"]["description"] = fresh
    else:
        new["privateProperties"]["description"] = fresh
    return new


def check_entity(rep: Report, edc: Edc, kind: str, make, prefix: str, special: bool) -> None:
    """The CRUD and query checks for one catalogue entity type. ``make(id)`` builds a payload."""
    tag = {"assets": "AS", "policydefinitions": "PD", "contractdefinitions": "CD"}[kind]
    e1, e2 = f"{prefix}-{tag.lower()}-1", f"{prefix}-{tag.lower()}-2"
    b1, b2 = make(e1), make(e2)

    r = edc.create(kind, b1)
    if not rep.check(f"{tag}-1", "catalogue", f"{kind}: create", "-", r.ok, describe(r)):
        return
    r = edc.create(kind, b1)
    rep.check(f"{tag}-2", "catalogue", f"{kind}: duplicate create answers 409", "FN-1",
              r.status == 409, describe(r))
    r = edc.get(kind, e1)
    rep.check(f"{tag}-3", "catalogue", f"{kind}: read by id", "FN-1", r.ok, describe(r))
    rep.check(f"{tag}-4", "catalogue",
              f"{kind}: text with quotes, line breaks and accents read back unchanged",
              "FN-11", r.ok and contains_text(r.body, text_field(kind, b1)),
              describe(r) if not r.ok else "text differs from what was sent")
    upd = with_new_text(kind, b1, e1, special)
    r = edc.update(kind, upd)
    ok = r.ok
    r2 = edc.get(kind, e1)
    rep.check(f"{tag}-5", "catalogue", f"{kind}: update, then read shows the new text", "FN-1",
              ok and r2.ok and contains_text(r2.body, text_field(kind, upd)),
              describe(r) if not ok else describe(r2))
    edc.create(kind, b2)
    r = edc.query(kind, payloads.query_spec(filters=[payloads.criterion("id", "=", e1)]))
    got = ids_of(r.body)
    rep.check(f"{tag}-6", "catalogue", f"{kind}: list with filter id = X returns only X", "FN-2",
              r.ok and got == [e1], describe(r) if not r.ok else f"returned {len(got)}: {got[:5]}")
    r = edc.query(kind, payloads.query_spec(filters=[payloads.criterion("id", "in", [e1, e2])],
                                            sort_field="id", sort_order="DESC"))
    got = ids_of(r.body)
    rep.check(f"{tag}-7", "catalogue", f"{kind}: list sorted by id descending", "FN-2",
              r.ok and got == [e2, e1], describe(r) if not r.ok else f"returned {got[:5]}")
    for eid in (e1, e2):
        r = edc.delete(kind, eid)
        gone = edc.get(kind, eid)
        rep.check(f"{tag}-8" if eid == e1 else f"{tag}-9", "catalogue",
                  f"{kind}: delete {eid}, then read answers 404", "FN-1, FN-12",
                  r.ok and gone.status == 404,
                  f"delete {describe(r)}; read after delete HTTP {gone.status}")


def catalogue_part(rep: Report, edc: Edc, prefix: str, special: bool) -> None:
    check_entity(rep, edc, "assets",
                 lambda i: payloads.asset(i, S2, special=special), prefix, special)
    shared = f"{prefix}-pd-shared"
    edc.create("policydefinitions", payloads.policy_definition(shared, S2, special=special))
    check_entity(rep, edc, "contractdefinitions",
                 lambda i: payloads.contract_definition(i, S2, shared, shared, None,
                                                        special=special), prefix, special)
    check_entity(rep, edc, "policydefinitions",
                 lambda i: payloads.policy_definition(i, S2, special=special), prefix, special)
    # Delete rules between policies and contract definitions (FN-12d).
    cd = f"{prefix}-cd-keep"
    r = edc.create("contractdefinitions",
                   payloads.contract_definition(cd, S2, shared, shared, None, special=special))
    if r.ok:
        r = edc.delete("policydefinitions", shared)
        rep.check("PD-10", "catalogue", "policy used by a contract definition: delete answers 409",
                  "EDC rule", r.status == 409, describe(r))
        free = f"{prefix}-pd-free"
        edc.create("policydefinitions", payloads.policy_definition(free, S2, special=special))
        r = edc.delete("policydefinitions", free)
        rep.check("PD-11", "catalogue",
                  "unused policy, while other contract definitions exist: delete succeeds",
                  "FN-12", r.ok, describe(r))
    else:
        rep.add("PD-10", "catalogue", "policy used by a contract definition", "EDC rule", "skip",
                f"could not create the contract definition: {describe(r)}")


# --------------------------------------------------------------------------- exchange part

def make_offer(provider: Edc, prefix: str, n: int, special: bool) -> str:
    asset_id, contract, access = f"{prefix}-x-asset-{n}", f"{prefix}-x-cpol-{n}", f"{prefix}-x-apol-{n}"
    for kind, body in (
            ("assets", payloads.asset(asset_id, S2, special=special)),
            ("policydefinitions", payloads.policy_definition(contract, S2, special=special)),
            ("policydefinitions", payloads.policy_definition(access, 0, special=special)),
            ("contractdefinitions", payloads.contract_definition(
                f"{prefix}-x-cd-{n}", 0, access, contract, asset_id, special=special))):
        r = provider.create(kind, body)
        if not r.ok:
            raise RuntimeError(f"provider {kind}: {describe(r)}")
    return asset_id


def negotiate(args, consumer: Edc, offer: dict):
    r = consumer.initiate_negotiation(offer, args.provider_dsp, args.protocol)
    nid = field_of(r.body, "@id") if r.ok else None
    if nid is None:
        return None, None, describe(r)
    state = wait_for(lambda: consumer.negotiation_state(nid), FINAL_NEGOTIATION_STATES,
                     args.timeout_s)
    agreement = None
    if state == "FINALIZED":
        agreement = field_of(consumer.request("GET", f"/v3/contractnegotiations/{nid}").body,
                             "contractAgreementId")
    return nid, agreement, state


def find_by_field(edc: Edc, kind: str, name: str, value: str):
    """The first entity of ``kind`` whose field ``name`` equals ``value``, found by paging
    through an unfiltered list (a filter would hide FN-2)."""
    offset = 0
    while True:
        r = edc.query(kind, payloads.query_spec(limit=500, offset=offset))
        if not r.ok or not isinstance(r.body, list):
            return None
        for entity in r.body:
            if field_of(entity, name) == value:
                return entity
        if len(r.body) < 500:
            return None
        offset += 500


def find_provider_transfer(provider: Edc, consumer_transfer_id: str):
    """The provider's transfer whose correlationId is the consumer's transfer id."""
    offset = 0
    while True:
        r = provider.query("transferprocesses", payloads.query_spec(limit=500, offset=offset))
        if not r.ok or not isinstance(r.body, list):
            return None
        for tp in r.body:
            if field_of(tp, "correlationId") == consumer_transfer_id:
                return tp
        if len(r.body) < 500:
            return None
        offset += 500


def exchange_part(rep: Report, args, consumer: Edc, provider: Edc, prefix: str, special: bool):
    try:
        a1 = make_offer(provider, prefix, 1, special)
        a2 = make_offer(provider, prefix, 2, special)
    except RuntimeError as err:
        rep.add("X-0", "exchange", "create the provider offers", "FN-1", "fail", str(err))
        return
    r = consumer.dataset(a1, args.provider_id, args.provider_dsp, args.protocol)
    offer1 = first_offer(r.body, args.provider_id) if r.ok else None
    if not rep.check("X-1", "exchange", "catalogue: the provider offers the asset", "FN-6",
                     offer1 is not None, describe(r)):
        return
    n1, ag1, state = negotiate(args, consumer, offer1)
    if not rep.check("X-2", "exchange", "negotiation reaches FINALIZED with an agreement",
                     "FN-8, FN-9, FN-10", bool(ag1), f"final state {state}"):
        return
    r = consumer.request("GET", f"/v3/contractagreements/{ag1}")
    rep.check("X-3", "exchange", "consumer reads the agreement; it is for the right asset",
              "FN-9", r.ok and field_of(r.body, "assetId") == a1,
              describe(r) if not r.ok else f"assetId {field_of(r.body, 'assetId')}")
    r = consumer.request("GET", f"/v3/contractagreements/{ag1}/negotiation")
    rep.check("X-4", "exchange", "the agreement's negotiation is the right one", "FN-12",
              r.ok and field_of(r.body, "@id") == n1,
              describe(r) if not r.ok else f"returned {field_of(r.body, '@id')}")
    # The provider stores the agreement under its own id (EDC 0.15.1: the consumer's and the
    # provider's ids differ, seen 2026-11-30 on the in-memory stores), so it is found by asset.
    pa = find_by_field(provider, "contractagreements", "assetId", a1)
    pag1 = field_of(pa, "@id") if pa else None
    r = provider.request("GET", f"/v3/contractagreements/{pag1}") if pag1 else None
    rep.check("X-5", "exchange", "provider has an agreement for the asset and reads it by id",
              "FN-9", r is not None and r.ok and field_of(r.body, "assetId") == a1,
              "no provider agreement for the asset" if r is None else
              describe(r) if not r.ok else f"assetId {field_of(r.body, 'assetId')}")

    r = consumer.dataset(a2, args.provider_id, args.provider_dsp, args.protocol)
    offer2 = first_offer(r.body, args.provider_id) if r.ok else None
    _, ag2, state2 = negotiate(args, consumer, offer2) if offer2 else (None, None, describe(r))
    if not ag2:
        rep.add("X-6", "exchange", "second agreement (needed by X-7)", "FN-8", "fail",
                f"final state {state2}")
    body = payloads.transfer_request(S2, ag1, args.provider_id, args.provider_dsp,
                                     args.protocol, args.transfer_type, special=special)
    r = consumer.initiate_transfer(body)
    tid = field_of(r.body, "@id") if r.ok else None
    if not rep.check("X-7a", "exchange", "consumer starts a transfer", "FN-9", bool(tid),
                     describe(r)):
        return
    state = wait_for(lambda: consumer.transfer_state(tid),
                     FINAL_TRANSFER_STATES | {"STARTED", "SUSPENDED"}, args.timeout_s)
    tp = find_provider_transfer(provider, tid)
    if ag2:
        rep.check("X-7", "exchange",
                  "with two agreements, the provider's transfer uses the requested one",
                  "FN-12, FN-13", tp is not None and pag1 is not None
                  and field_of(tp, "contractId") == pag1 and field_of(tp, "assetId") == a1,
                  "no provider transfer with this correlationId" if tp is None else
                  f"contractId {field_of(tp, 'contractId')}, assetId {field_of(tp, 'assetId')}")
    if state == "STARTED":
        r = consumer.transfer_command(tid, "suspend")
        st = wait_for(lambda: consumer.transfer_state(tid), {"SUSPENDED"}, args.timeout_s)
        # The consumer is SUSPENDED as soon as it has sent the suspension; the provider gets
        # there only after its data plane has suspended the flow. A resume that arrives before
        # that is refused with 409 ("transfer cannot be started"), in any back-end: wait for both.
        pst = wait_for(lambda: field_of(find_provider_transfer(provider, tid) or {}, "state"),
                       {"SUSPENDED"} | FINAL_TRANSFER_STATES, args.timeout_s)
        rep.check("X-8", "exchange", "suspend a started transfer", "FN-10",
                  st == "SUSPENDED" and pst == "SUSPENDED",
                  f"{describe(r)}; state {st}, provider {pst}")
        r = consumer.transfer_command(tid, "resume")
        st = wait_for(lambda: consumer.transfer_state(tid), {"STARTED"}, args.timeout_s)
        rep.check("X-9", "exchange", "resume it", "FN-10", st == "STARTED",
                  f"{describe(r)}; state {st}")
        r = consumer.transfer_command(tid, "terminate")
        st = wait_for(lambda: consumer.transfer_state(tid), {"TERMINATED"}, args.timeout_s)
        rep.check("X-10", "exchange", "terminate it", "FN-10", st == "TERMINATED",
                  f"{describe(r)}; state {st}")
    else:
        rep.add("X-8", "exchange", "suspend, resume and terminate a transfer", "FN-10", "skip",
                f"the transfer did not reach STARTED (state {state}); a data plane is needed")

    # Terminate a negotiation, then delete it (N4, N5).
    r = consumer.initiate_negotiation(offer1, args.provider_dsp, args.protocol)
    nid = field_of(r.body, "@id") if r.ok else None
    if nid:
        consumer.terminate_negotiation(nid)
        st = wait_for(lambda: consumer.negotiation_state(nid), FINAL_NEGOTIATION_STATES,
                      args.timeout_s)
        if st == "TERMINATED":
            d = consumer.delete("contractnegotiations", nid)
            g = consumer.get("contractnegotiations", nid)
            rep.check("X-11", "exchange", "terminate a negotiation, delete it, read answers 404",
                      "FN-10", d.ok and g.status == 404,
                      f"delete {describe(d)}; read HTTP {g.status}")
        else:
            rep.add("X-11", "exchange", "terminate and delete a negotiation", "FN-10", "skip",
                    f"it ended {st} before the termination took effect")
    r = provider.delete("assets", a1)
    rep.check("X-12", "exchange", "an asset with an agreement cannot be deleted (409)", "EDC rule",
              r.status == 409, describe(r))


# --------------------------------------------------------------------------- main

def write_report(rep: Report, args, started) -> Path:
    args.out.mkdir(parents=True, exist_ok=True)
    stem = f"{started:%Y-%m-%dT%H-%M-%S}_{args.label}"
    data = {"label": args.label, "started_utc": started.isoformat(timespec="seconds"),
            "mgmt": args.mgmt, "provider_mgmt": args.provider_mgmt,
            "special_text": not args.plain_text, "payload_version": payloads.PAYLOAD_VERSION,
            "passed": sum(r["status"] == "pass" for r in rep.rows), "failed": rep.failed,
            "skipped": sum(r["status"] == "skip" for r in rep.rows), "checks": rep.rows}
    (args.out / f"{stem}.json").write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                                           encoding="utf-8")
    lines = [f"# Functional check: {args.label}", "",
             f"{data['passed']} passed, {data['failed']} failed, {data['skipped']} skipped "
             f"({data['started_utc']}).", "",
             "| Check | Part | What | Exposes | Result | Detail |", "|---|---|---|---|---|---|"]
    for r in rep.rows:
        detail = r["detail"].replace("|", "\\|").replace("\n", " ")
        lines.append(f"| {r['id']} | {r['part']} | {r['check']} | {r['finding']} | "
                     f"{r['status'].upper()} | {detail} |")
    path = args.out / f"{stem}.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog=__doc__.split("\n\n", 1)[1])
    p.add_argument("--label", required=True, help="back-end under test, e.g. memory, postgres, "
                   "triplestore (used in the report name)")
    p.add_argument("--mgmt", required=True, help="Management API of the (consumer) connector")
    p.add_argument("--api-key", default="bench-api-key")
    p.add_argument("--provider-mgmt", help="provider Management API; without it the exchange "
                   "part is skipped")
    p.add_argument("--provider-api-key", default="bench-api-key")
    p.add_argument("--provider-id", default="bench-provider")
    p.add_argument("--provider-dsp", help="provider DSP address incl. version path")
    p.add_argument("--protocol", default=DEFAULT_PROTOCOL)
    p.add_argument("--transfer-type", default="HttpData-PULL")
    p.add_argument("--timeout-s", type=float, default=60.0)
    p.add_argument("--plain-text", action="store_true",
                   help="ASCII text only (diagnosis: tells FN-11 apart from other failures)")
    p.add_argument("--catalogue-on-provider", action="store_true",
                   help="run the catalogue part on the provider instead of the consumer")
    p.add_argument("--out", type=Path, default=ROOT / "results" / "functional-check")
    return p.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    started = datetime.now(timezone.utc)
    prefix = f"fc{started:%m%d%H%M%S}"
    special = not args.plain_text
    consumer = Edc(args.mgmt, args.api_key)
    provider = Edc(args.provider_mgmt, args.provider_api_key) if args.provider_mgmt else None
    rep = Report()
    print(f"functional check '{args.label}', prefix {prefix}")
    catalogue_part(rep, provider if (args.catalogue_on_provider and provider) else consumer,
                   prefix, special)
    if provider and args.provider_dsp:
        exchange_part(rep, args, consumer, provider, prefix, special)
    else:
        rep.add("X", "exchange", "negotiation, agreement and transfer checks", "FN-6..FN-13",
                "skip", "no provider given (--provider-mgmt, --provider-dsp)")
    path = write_report(rep, args, started)
    print(f"report: {path}")
    return 1 if rep.failed else 0


if __name__ == "__main__":
    sys.exit(main())
