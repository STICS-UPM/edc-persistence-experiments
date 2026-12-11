"""How much of a triplestore run is spent on the negotiation lookups of EDC's EDR store receiver?

EndpointDataReferenceStoreReceiver (edr-store-receiver 0.15.1) handles every TransferProcessStarted
event by calling ContractAgreementService.findNegotiation(agreementId), which queries the
negotiation store with the criterion contractAgreement.id (ContractAgreementServiceImpl, bytecode
of control-plane-aggregate-services 0.15.1). With TriplEDC's JSON layout that query reads every
literal of the negotiations graph (whole-graph SELECT, filtered in Java); with the RDF layout it is
one SELECT with the criterion as a graph pattern.

For each run directory this prints the number of such lookups in Fuseki's request log, their
median duration, their summed duration against the run's length, and the share of the base
blocks' (S2, one client) JMeter windows during which at least one lookup was running on Fuseki
(union of the lookup intervals), and the most lookups running at the same time.

Usage: python3 edr_lookup_load.py RUN_DIR [RUN_DIR ...]
"""
import sys, re, json, statistics as st
sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent))
import fuseki_breakdown as fb
from pathlib import Path
for run in map(Path, sys.argv[1:]):
    reqs = fb.parse(run / "logs" / "fuseki.log.gz")
    rdf = "rdf" in run.name
    if rdf:
        sel = [r for r in reqs if "contractAgreementId" in r["text"]]
    else:
        sel = [r for r in reqs if not r["upd"] and "contractnegotiations" in r["text"] and re.search(r"\{\s*\?s\s+edc:json11Serialization", r["text"])]
    ms = [json.loads(p.read_text()) for p in run.glob("*/meta.json")]
    ms = [m for m in ms if "jmeter_start" in m]
    t0, t1 = min(m["jmeter_start"] for m in ms), max(m["jmeter_end"] for m in ms)
    win = [(m["jmeter_start"], m["jmeter_end"]) for m in ms if m["size"] == "S2" and m["concurrency"] == 1]
    # union of the lookup intervals, so that overlapping lookups are counted once
    spans = sorted((r["t0"], r["t1"]) for r in sel)
    union = []
    for a0, a1 in spans:
        if union and a0 <= union[-1][1]:
            union[-1][1] = max(union[-1][1], a1)
        else:
            union.append([a0, a1])
    def covered(a, b): return sum(max(0, min(u1, b) - max(u0, a)) for u0, u1 in union)
    wb = sum(covered(a, b) for a, b in win) / sum(b - a for a, b in win)
    # most lookups running at the same time
    ev = sorted([(r["t0"], 1) for r in sel] + [(r["t1"], -1) for r in sel], key=lambda x: (x[0], x[1]))
    cur = peak = 0
    for _, d in ev:
        cur += d
        peak = max(peak, cur)
    print(f"{run.name:28s} lookups {len(sel):5d}  median {st.median(r['ms'] for r in sel) if sel else 0:7.0f} ms  "
          f"busy {sum(r['ms'] for r in sel)/3600e3:5.2f} h of {(t1-t0)/3600:5.2f} h run  share of base-block windows {100*wb:4.0f} %  "
          f"max concurrent {peak}")
