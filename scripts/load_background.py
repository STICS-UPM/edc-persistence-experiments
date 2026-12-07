#!/usr/bin/env python3
"""Load a background population of one entity type into a running EDC connector.

The background population is the set of entities a store already holds before a measured
operation runs (plan decisions D27, D42, D43). Everything goes through the Management API v3,
so the same script loads all three back-ends (in-memory, PostgreSQL, triplestore): the
in-memory store cannot be filled any other way, and going through the API keeps the stored
form identical to what EDC itself writes.

Entity types and how they are loaded:

  asset, policy, contract-definition
      POST to the target connector, in parallel (--workers). Background contract definitions
      reference one shared policy and select no asset, so they add no offers to the catalogue.
  negotiation
      The consumer (--mgmt) negotiates with a provider (--provider-*) for one offer that the
      script creates on the provider if missing. Each negotiation ends FINALIZED (with an
      agreement) or TERMINATED (--outcome). Final states keep the state machine idle during
      the measurements (proposal Q28). Agreements are created with the FINALIZED ones (D43).
  transfer
      The consumer starts transfers under one agreement (--agreement-id, or one negotiated
      first) and waits until each reaches a final state (COMPLETED, TERMINATED, DEPROVISIONED).

Identifiers are deterministic (<prefix>-<entity>-<n>), so a run can be resumed: an entity that
already exists (409) is counted as present. Every run writes a manifest with the arguments, the
payload sizes, the final states and the failures.

Examples:
  python3 scripts/load_background.py --entity asset --count 10000 --size S2 \\
      --mgmt http://127.0.0.1:29193/management --api-key bench-api-key
  python3 scripts/load_background.py --entity negotiation --count 1000 --size S2 \\
      --mgmt http://127.0.0.1:29193/management --api-key bench-api-key \\
      --provider-mgmt http://127.0.0.1:39193/management --provider-api-key bench-api-key \\
      --provider-id bench-provider --provider-dsp http://edc-provider:19194/protocol/2025-1
  python3 scripts/load_background.py --entity asset --count 3 --size S4 --dry-run
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bench import payloads  # noqa: E402
from bench.edc import (DEFAULT_PROTOCOL, FINAL_NEGOTIATION_STATES,  # noqa: E402
                       FINAL_TRANSFER_STATES, Edc, field_of, first_offer, wait_for)

KINDS = {"asset": "assets", "policy": "policydefinitions",
         "contract-definition": "contractdefinitions",
         "negotiation": "contractnegotiations", "transfer": "transferprocesses"}
MAX_FAILURES_KEPT = 50


def entity_id(prefix: str, entity: str, n: int) -> str:
    return f"{prefix}-{entity}-{n:06d}"


def catalogue_payload(args, n: int) -> dict:
    eid = entity_id(args.prefix, args.entity, n)
    special = not args.plain_text
    if args.entity == "asset":
        return payloads.asset(eid, args.target_bytes, special=special)
    if args.entity == "policy":
        return payloads.policy_definition(eid, args.target_bytes, special=special)
    shared = shared_policy_id(args)
    return payloads.contract_definition(eid, args.target_bytes, shared, shared, None,
                                        special=special)


def shared_policy_id(args) -> str:
    return f"{args.prefix}-shared-policy"


def record(result: dict, status_key: str, resp=None, eid: str | None = None) -> None:
    result["outcomes"][status_key] += 1
    if resp is not None and status_key == "failed" and len(result["failures"]) < MAX_FAILURES_KEPT:
        result["failures"].append({"id": eid, "status": resp.status, "body": resp.text[:500]})


# --------------------------------------------------------------------------- catalogue

def load_catalogue(args, edc: Edc, result: dict) -> None:
    kind = KINDS[args.entity]
    if args.entity == "contract-definition":
        body = payloads.policy_definition(shared_policy_id(args), payloads.SIZE_LEVELS["S2"],
                                          special=not args.plain_text)
        resp = edc.create("policydefinitions", body)
        if resp.status not in (200, 409):
            raise SystemExit(f"cannot create the shared policy: {resp.status} {resp.text[:300]}")

    def one(n: int):
        body = catalogue_payload(args, n)
        return n, payloads.size(body), edc.create(kind, body)

    sizes = Counter()
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for n, nbytes, resp in pool.map(one, range(args.start, args.start + args.count)):
            sizes[nbytes] += 1
            if resp.ok:
                record(result, "created")
            elif resp.status == 409:
                record(result, "already_present")
            else:
                record(result, "failed", resp, entity_id(args.prefix, args.entity, n))
            done = sum(result["outcomes"].values())
            if done % 1000 == 0:
                print(f"  {done}/{args.count}", flush=True)
    result["payload_bytes"] = dict(sizes)


# --------------------------------------------------------------------------- negotiation

def ensure_offer(args, provider: Edc) -> str:
    """Create (if missing) one asset, its policies and a contract definition on the provider."""
    asset_id = f"{args.prefix}-offer-asset"
    contract_policy = f"{args.prefix}-offer-contract-policy"
    access_policy = f"{args.prefix}-offer-access-policy"
    special = not args.plain_text
    bodies = [
        ("assets", payloads.asset(asset_id, payloads.SIZE_LEVELS["S2"], special=special)),
        # The negotiation's size is the size of the contract policy it carries (D40).
        ("policydefinitions", payloads.policy_definition(contract_policy, args.target_bytes,
                                                         special=special)),
        ("policydefinitions", payloads.policy_definition(access_policy, 0, special=special)),
        ("contractdefinitions", payloads.contract_definition(
            f"{args.prefix}-offer-cd", 0, access_policy, contract_policy, asset_id,
            special=special)),
    ]
    for kind, body in bodies:
        resp = provider.create(kind, body)
        if resp.status not in (200, 409):
            raise SystemExit(f"cannot create the offer ({kind}): {resp.status} {resp.text[:300]}")
    return asset_id


def get_offer(args, consumer: Edc, asset_id: str) -> dict:
    resp = consumer.dataset(asset_id, args.provider_id, args.provider_dsp, args.protocol)
    offer = first_offer(resp.body, args.provider_id) if resp.ok else None
    if offer is None:
        raise SystemExit(f"no offer for {asset_id} in the provider's catalogue: "
                         f"{resp.status} {resp.text[:300]}")
    return offer


def run_window(args, start_one, get_state, finish_one, terminate_one, final_states: set,
               result: dict) -> list:
    """Keep up to --window processes in flight until --count have reached a final state.

    A process still not final after --timeout-s is terminated (terminate_one) and waited for
    another --timeout-s, so the load leaves nothing running behind it: in the level-3 load on
    the in-memory store (2026-12-03), 78 of 10,000 transfers were dropped while STARTED. These are counted under "late:<state>" (they ended in that state only after a
    terminate); a process still not final then is counted under "timeout:<state>" and makes
    the load fail.
    """
    pending: dict[str, float] = {}
    late: set[str] = set()
    started, finished_ids, last_report = 0, [], 0
    states = Counter()
    while started < args.count or pending:
        while started < args.count and len(pending) < args.window:
            pid, resp = start_one(started)
            started += 1
            if pid is None:
                record(result, "failed", resp, f"#{started}")
                continue
            pending[pid] = time.monotonic()
            if finish_one:
                finish_one(pid, "started")
        for pid in list(pending):
            state = get_state(pid)
            waited = time.monotonic() - pending[pid]
            if state in final_states:
                states[f"late:{state}" if pid in late else state] += 1
                finished_ids.append(pid)
                del pending[pid]
            elif pid in late and waited > 2 * args.timeout_s:
                states[f"timeout:{state}"] += 1
                del pending[pid]
            elif waited > args.timeout_s and pid not in late:
                late.add(pid)
                resp = terminate_one(pid)
                if not resp.ok:
                    result["terminate_errors"][str(resp.status)] += 1
            elif finish_one:
                finish_one(pid, state)
        done = sum(states.values())
        if done // 100 > last_report // 100:
            print(f"  {done}/{args.count} final", flush=True)
            last_report = done
        time.sleep(args.poll_s)
    result["final_states"] = dict(states)
    return finished_ids


def load_negotiations(args, consumer: Edc, provider: Edc, result: dict) -> None:
    offer = get_offer(args, consumer, ensure_offer(args, provider))
    result["offer_bytes"] = payloads.size(offer)
    terminated = set()

    def start_one(_n):
        resp = consumer.initiate_negotiation(offer, args.provider_dsp, args.protocol)
        return (field_of(resp.body, "@id") if resp.ok else None), resp

    def finish_one(pid, state):
        # For --outcome terminated, terminate once, as soon as the negotiation exists.
        if args.outcome == "terminated" and pid not in terminated and state not in (None,):
            consumer.terminate_negotiation(pid)
            terminated.add(pid)

    run_window(args, start_one, consumer.negotiation_state,
               finish_one if args.outcome == "terminated" else None,
               consumer.terminate_negotiation, FINAL_NEGOTIATION_STATES, result)


# --------------------------------------------------------------------------- transfer

def obtain_agreement(args, consumer: Edc, provider: Edc) -> str:
    if args.agreement_id:
        return args.agreement_id
    offer = get_offer(args, consumer, ensure_offer(args, provider))
    resp = consumer.initiate_negotiation(offer, args.provider_dsp, args.protocol)
    nid = field_of(resp.body, "@id") if resp.ok else None
    if nid is None:
        raise SystemExit(f"cannot start the negotiation: {resp.status} {resp.text[:300]}")
    state = wait_for(lambda: consumer.negotiation_state(nid), FINAL_NEGOTIATION_STATES,
                     args.timeout_s)
    if state != "FINALIZED":
        raise SystemExit(f"negotiation {nid} ended in {state}, no agreement")
    agreement = field_of(consumer.request("GET", f"/v3/contractnegotiations/{nid}").body,
                         "contractAgreementId")
    if not agreement:
        raise SystemExit(f"negotiation {nid} is FINALIZED but has no contractAgreementId")
    return agreement


def load_transfers(args, consumer: Edc, provider: Edc, result: dict) -> None:
    agreement = obtain_agreement(args, consumer, provider)
    result["agreement_id"] = agreement
    body = payloads.transfer_request(args.target_bytes, agreement, args.provider_id,
                                     args.provider_dsp, args.protocol, args.transfer_type,
                                     special=not args.plain_text)
    result["payload_bytes"] = {payloads.size(body): args.count}
    stopped: dict[str, float] = {}

    def start_one(_n):
        resp = consumer.initiate_transfer(body)
        return (field_of(resp.body, "@id") if resp.ok else None), resp

    def terminate(pid):
        return consumer.transfer_command(pid, "terminate")

    def finish_one(pid, state):
        # A transfer that started (needs a data plane) is terminated to reach a final state.
        # The command is sent again every --retry-s while the transfer stays STARTED: it used
        # to be sent once and its answer ignored.
        if state == "STARTED" and time.monotonic() - stopped.get(pid, -1e9) > args.retry_s:
            resp = terminate(pid)
            stopped[pid] = time.monotonic()
            if not resp.ok:
                result["terminate_errors"][str(resp.status)] += 1

    run_window(args, start_one, consumer.transfer_state, finish_one, terminate,
               FINAL_TRANSFER_STATES, result)


# --------------------------------------------------------------------------- main

def git_commit() -> str | None:
    try:
        return subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True,
                              text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def dry_run(args) -> int:
    n = args.start
    if args.entity in ("asset", "policy", "contract-definition"):
        body = catalogue_payload(args, n)
    elif args.entity == "transfer":
        body = payloads.transfer_request(args.target_bytes, "<agreement-id>", args.provider_id,
                                         args.provider_dsp or "<provider-dsp>", args.protocol,
                                         args.transfer_type, special=not args.plain_text)
    else:
        body = payloads.policy_definition(f"{args.prefix}-offer-contract-policy",
                                          args.target_bytes, special=not args.plain_text)
        print("(negotiation: the size is that of the contract policy offered, shown below)")
    text = payloads.compact(body).decode("utf-8")
    print(f"entity={args.entity} target={args.target_bytes} B actual={len(text.encode())} B")
    print(text if len(text) <= 3000 else text[:3000] + f"... [{len(text)} characters]")
    return 0


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog=__doc__.split("\n\n", 1)[1])
    p.add_argument("--entity", required=True, choices=sorted(KINDS))
    p.add_argument("--count", type=int, required=True, help="entities to load")
    p.add_argument("--size", default="S2",
                   help=f"size level {sorted(payloads.SIZE_LEVELS)} or bytes (default S2)")
    p.add_argument("--mgmt", help="Management API of the target (consumer) connector")
    p.add_argument("--api-key", default="bench-api-key")
    p.add_argument("--prefix", default="bg", help="identifier prefix (default bg)")
    p.add_argument("--start", type=int, default=0, help="first sequence number (resume)")
    p.add_argument("--workers", type=int, default=8, help="parallel requests, catalogue entities")
    p.add_argument("--plain-text", action="store_true",
                   help="ASCII text without quotes or line breaks (diagnosis only; D24 wants them)")
    p.add_argument("--provider-mgmt", help="provider Management API (negotiation, transfer)")
    p.add_argument("--provider-api-key", default="bench-api-key")
    p.add_argument("--provider-id", default="bench-provider", help="provider participant id")
    p.add_argument("--provider-dsp", help="provider DSP address incl. version path, e.g. "
                   "http://edc-provider:19194/protocol/2025-1")
    p.add_argument("--protocol", default=DEFAULT_PROTOCOL)
    p.add_argument("--outcome", choices=("finalized", "terminated"), default="finalized",
                   help="final state of background negotiations")
    p.add_argument("--agreement-id", help="agreement for transfers (default: negotiate one)")
    p.add_argument("--transfer-type", default="HttpData-PULL")
    p.add_argument("--window", type=int, default=20, help="negotiations/transfers in flight")
    p.add_argument("--timeout-s", type=float, default=120.0,
                   help="seconds to wait for each negotiation/transfer before terminating it "
                        "(and as long again after that)")
    p.add_argument("--poll-s", type=float, default=0.5)
    p.add_argument("--retry-s", type=float, default=10.0,
                   help="seconds between terminate commands to a transfer still STARTED")
    p.add_argument("--verify", action="store_true", help="count the entities after loading")
    p.add_argument("--out", type=Path, default=ROOT / "results" / "background",
                   help="folder for the manifest")
    p.add_argument("--dry-run", action="store_true", help="print the first payload, no requests")
    args = p.parse_args(argv)
    args.target_bytes = payloads.resolve_size(args.size)
    if not args.dry_run:
        if not args.mgmt:
            p.error("--mgmt is required")
        if args.entity in ("negotiation", "transfer") and not (args.provider_mgmt and args.provider_dsp):
            p.error("--provider-mgmt and --provider-dsp are required for negotiations and transfers")
    return args


def main(argv=None) -> int:
    args = parse_args(argv)
    if args.dry_run:
        return dry_run(args)
    consumer = Edc(args.mgmt, args.api_key)
    provider = Edc(args.provider_mgmt, args.provider_api_key) if args.provider_mgmt else None
    result = {"outcomes": Counter(), "failures": [], "terminate_errors": Counter()}
    started = datetime.now(timezone.utc)
    t0 = time.perf_counter()
    print(f"loading {args.count} {args.entity} of {args.target_bytes} B into {args.mgmt}")
    if args.entity in ("asset", "policy", "contract-definition"):
        load_catalogue(args, consumer, result)
    elif args.entity == "negotiation":
        load_negotiations(args, consumer, provider, result)
    else:
        load_transfers(args, consumer, provider, result)
    elapsed = time.perf_counter() - t0
    manifest = {
        "tool": "scripts/load_background.py",
        "payload_version": payloads.PAYLOAD_VERSION,
        "commit": git_commit(),
        "started_utc": started.isoformat(timespec="seconds"),
        "elapsed_s": round(elapsed, 1),
        "args": {k: (str(v) if isinstance(v, Path) else v) for k, v in vars(args).items()},
        "outcomes": dict(result["outcomes"]),
        **{k: (dict(v) if isinstance(v, Counter) else v) for k, v in result.items()
           if k not in ("outcomes",)},
    }
    if args.verify:
        manifest["count_after"] = consumer.count(KINDS[args.entity])
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / f"{started:%Y-%m-%dT%H-%M-%S}_{args.entity}_{args.count}_{args.size}.json"
    path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({k: manifest[k] for k in ("elapsed_s", "outcomes")}, ensure_ascii=False))
    if "final_states" in manifest:
        print("final states:", manifest["final_states"])
    print(f"manifest: {path}")
    failed = manifest["outcomes"].get("failed", 0)
    bad_final = sum(v for k, v in manifest.get("final_states", {}).items() if k.startswith("timeout"))
    return 1 if failed or bad_final else 0


if __name__ == "__main__":
    sys.exit(main())
