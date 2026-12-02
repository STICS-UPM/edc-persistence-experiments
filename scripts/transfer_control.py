#!/usr/bin/env python3
"""Transfer control (plan D56): the same file moved through each back-end's consumer.

Background. A connector operation's latency mixes the store with the rest of EDC. The control
fixes everything but the consumer's back-end: one provider (PostgreSQL, with the data plane of
D54), one data source, one destination, the same files. Each run is a full HttpData-PUSH
transfer started on the consumer under test:

    consumer: initiate ──DSP──> provider control plane ──> provider data plane
                                         data plane: GET data-server/files/<bytes>
                                                     POST data-server/sink/<id>

The duration of a transfer runs from just before the initiate request leaves the client to
the moment the sink has received the last byte (the sink's clock; on Linux the containers
share the host clock). The consumer is not polled during a transfer, so the measurement adds
no reads to its store; once the file has arrived the script waits for the consumer to reach
COMPLETED before the next transfer, so transfers never overlap. PULL is not used: the
provider's data plane writes a public endpoint into the EDR but nothing serves it (D54).

Per back-end: start a clean stack (scripts/stack.py up), then

    python3 scripts/transfer_control.py --backend postgres --out results/control/postgres

Steps: create one asset per size on the provider (data address = data-server/files/<bytes>),
an open policy and a contract definition; negotiate one agreement per size from the consumer;
run --warmup transfers of the smallest size (discarded), then --reps transfers per size in a
random order (seeded). Output in --out: transfers.csv (one row per transfer), control.csv in
the format of analysis/paper_figures.py figure 3 (size,backend,duration_ms), resources.csv
from the sampler and meta.json.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import signal
import subprocess
import sys
import time
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import stack  # noqa: E402
from bench import payloads  # noqa: E402
from bench.edc import (DEFAULT_PROTOCOL, FINAL_NEGOTIATION_STATES,  # noqa: E402
                       FINAL_TRANSFER_STATES, Edc, field_of, first_offer, wait_for)

PROVIDER_ID = "bench-provider"
DATA_SERVER = "http://data-server:8080"          # as the provider's data plane sees it
DATA_SERVER_HOST = "http://127.0.0.1:28080"      # as this script sees it
SIZES = (1024, 1024 ** 2, 100 * 1024 ** 2)       # D66: 1 KB, 1 MB, 100 MB
LABELS = {1024: "1 KB", 1024 ** 2: "1 MB", 100 * 1024 ** 2: "100 MB"}


def sink(sink_id: str) -> dict | None:
    try:
        with urllib.request.urlopen(f"{DATA_SERVER_HOST}/sink/{sink_id}", timeout=5) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError:
        return None


def create_offer(provider: Edc, size: int) -> str:
    asset_id = f"tc-asset-{size}"
    body = payloads.asset(asset_id, 0)
    body["dataAddress"] = {"type": "HttpData", "baseUrl": f"{DATA_SERVER}/files/{size}"}
    for kind, b in (("assets", body),
                    ("policydefinitions", payloads.policy_definition("tc-open-policy", 0)),
                    ("contractdefinitions", payloads.contract_definition(
                        f"tc-cd-{size}", 0, "tc-open-policy", "tc-open-policy", asset_id))):
        resp = provider.create(kind, b)
        if resp.status not in (200, 409):
            sys.exit(f"provider {kind} for {size}: {resp.status} {resp.text[:300]}")
    return asset_id


def agreement_for(consumer: Edc, asset_id: str) -> str:
    resp = consumer.dataset(asset_id, PROVIDER_ID, stack.PROVIDER_DSP)
    offer = first_offer(resp.body, PROVIDER_ID) if resp.ok else None
    if offer is None:
        sys.exit(f"no offer for {asset_id}: {resp.status} {resp.text[:300]}")
    resp = consumer.initiate_negotiation(offer, stack.PROVIDER_DSP)
    nid = field_of(resp.body, "@id") if resp.ok else None
    if nid is None:
        sys.exit(f"negotiation for {asset_id}: {resp.status} {resp.text[:300]}")
    if wait_for(lambda: consumer.negotiation_state(nid), FINAL_NEGOTIATION_STATES, 60) != "FINALIZED":
        sys.exit(f"negotiation {nid} for {asset_id} did not finalize")
    return field_of(consumer.request("GET", f"/v3/contractnegotiations/{nid}").body,
                    "contractAgreementId")


def transfer(consumer: Edc, agreement: str, size: int, timeout_s: float) -> dict:
    sink_id = uuid.uuid4().hex
    body = {"@context": {"@vocab": payloads.EDC_NS}, "@type": "TransferRequest",
            "protocol": DEFAULT_PROTOCOL, "contractId": agreement, "connectorId": PROVIDER_ID,
            "counterPartyAddress": stack.PROVIDER_DSP, "transferType": "HttpData-PUSH",
            "dataDestination": {"type": "HttpData", "baseUrl": f"{DATA_SERVER}/sink/{sink_id}"}}
    t0 = time.time()
    resp = consumer.initiate_transfer(body)
    t_ack = time.time()
    tid = field_of(resp.body, "@id") if resp.ok else None
    row = {"size_bytes": size, "transfer_id": tid, "sink_id": sink_id, "start_ts": round(t0, 6),
           "initiate_ms": round((t_ack - t0) * 1000, 3), "initiate_status": resp.status}
    if tid is None:
        return {**row, "error": f"initiate {resp.status} {resp.text[:200]}"}
    deadline = time.monotonic() + timeout_s
    rec = None
    while time.monotonic() < deadline:
        rec = sink(sink_id)
        if rec and rec["bytes"] >= size:
            break
        time.sleep(0.01)
    state = wait_for(lambda: consumer.transfer_state(tid), FINAL_TRANSFER_STATES, timeout_s, 0.1)
    row["consumer_state"] = state
    if not rec or rec["bytes"] < size:
        return {**row, "received_bytes": rec["bytes"] if rec else 0, "error": "file not received"}
    return {**row, "received_bytes": rec["bytes"], "sink_requests": rec["requests"],
            "duration_ms": round((rec["done_ts"] - t0) * 1000, 3),
            "first_byte_ms": round((rec["first_ts"] - t0) * 1000, 3),
            "error": "" if state == "COMPLETED" else f"consumer ended {state}"}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog=__doc__.split("\n\n", 1)[1])
    p.add_argument("--backend", required=True, choices=sorted(stack.BACKENDS))
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--reps", type=int, default=30, help="transfers per size (D56: 30)")
    p.add_argument("--sizes", default=",".join(map(str, SIZES)), help="bytes, comma-separated")
    p.add_argument("--warmup", type=int, default=5, help="discarded transfers of the smallest size")
    p.add_argument("--seed", type=int, default=20261202)
    p.add_argument("--timeout", type=float, default=600, help="seconds per transfer")
    p.add_argument("--no-sampler", action="store_true")
    a = p.parse_args(argv)
    sizes = [int(s) for s in a.sizes.split(",")]
    a.out.mkdir(parents=True, exist_ok=True)
    consumer = Edc(stack.CONSUMER_MGMT, stack.API_KEY)
    provider = Edc(stack.PROVIDER_MGMT, stack.API_KEY)

    names = stack.container_names(a.backend)
    sampler = None
    if not a.no_sampler:
        cmd = [sys.executable, str(ROOT / "scripts" / "sample_resources.py"), "sample",
               "--out", str(a.out / "resources.csv"), "--others",
               *[x for lbl, n in names.items() for x in ("--container", f"{lbl}={n}")]]
        sampler = subprocess.Popen(cmd)

    meta = {"backend": a.backend, "started": datetime.now(timezone.utc).isoformat(),
            "reps": a.reps, "sizes": sizes, "warmup": a.warmup, "seed": a.seed,
            "transfer_type": "HttpData-PUSH", "containers": names}
    agreements = {s: agreement_for(consumer, create_offer(provider, s)) for s in sizes}
    meta["agreements"] = agreements
    schedule = [s for s in sizes for _ in range(a.reps)]
    random.Random(a.seed).shuffle(schedule)
    schedule = [("warmup", min(sizes))] * a.warmup + [("measured", s) for s in schedule]

    rows = []
    with (a.out / "transfers.csv").open("w", newline="") as handle:
        fields = ["n", "label", "size_bytes", "transfer_id", "sink_id", "start_ts", "initiate_ms",
                  "initiate_status", "consumer_state", "received_bytes", "sink_requests",
                  "first_byte_ms", "duration_ms", "error"]
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for n, (label, size) in enumerate(schedule, 1):
            row = {"n": n, "label": label, **transfer(consumer, agreements[size], size, a.timeout)}
            writer.writerow(row)
            handle.flush()
            rows.append(row)
            print(f"{n}/{len(schedule)} {label} {LABELS.get(size, size)}: "
                  f"{row.get('duration_ms', '-')} ms {row['error']}", file=sys.stderr)

    meta["finished"] = datetime.now(timezone.utc).isoformat()
    measured = [r for r in rows if r["label"] == "measured"]
    meta["failures"] = sum(1 for r in measured if r["error"])
    with (a.out / "control.csv").open("w", newline="") as handle:
        w = csv.writer(handle)
        w.writerow(["size", "backend", "duration_ms"])
        for r in measured:
            if not r["error"]:
                w.writerow([LABELS.get(r["size_bytes"], r["size_bytes"]), a.backend, r["duration_ms"]])
    if sampler:
        sampler.send_signal(signal.SIGINT)
        sampler.wait(timeout=10)
    (a.out / "meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    print(json.dumps({"measured": len(measured), "failures": meta["failures"]}))
    return 0 if meta["failures"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
