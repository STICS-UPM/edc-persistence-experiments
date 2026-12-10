"""Where does the time of a triplestore request go? (paper TODO: mechanism of the x18).

For every measured request of the given blocks (one client only), this takes the SPARQL
requests that Fuseki received while the client request was open and splits them into
  background  lease work of the state machines: queries on edc:leaseToken / edc:state and
              data-plane instances, and every UPDATE followed within 10 ms by a leaseToken
              SELECT (SparqlLeaseManager.acquireByState sends UPDATE then SELECT by token)
  request     everything else, i.e. the SPARQL calls of the API operation itself
and reports per block the median client latency, the median number of request SPARQL calls
(queries, updates), the median Fuseki time of those calls (sum of their logged durations),
the median remainder (client - Fuseki time: HTTP, EDC service and JSON handling), and the
share of requests during which a background UPDATE was in progress on Fuseki.

Deduction rules are heuristics, not ground truth: a background call not matching them is
counted as request work, which overstates Fuseki's share.

Clock: JMeter timeStamp and Docker log timestamps both come from the host clock.

Usage: python3 fuseki_breakdown.py RUN_DIR [--blocks GLOB] [--csv OUT]
"""
import argparse
import bisect
import csv
import datetime as dt
import gzip
import json
import re
import statistics as st
from pathlib import Path
from urllib.parse import unquote

LINE = re.compile(r"^(\S+?)Z \S+ INFO\s+Fuseki\s+:: \[(\d+)\] (.*)")
END = re.compile(r"^(\d{3}) .*\(([\d.]+) (ms|s)\)")
BACKGROUND_Q = ("leaseToken", "edc:state", "dataplane")


def ts(s):
    return dt.datetime.fromisoformat(s[:26] + "+00:00").timestamp()


def parse(path):
    start, text, end = {}, {}, {}
    with gzip.open(path, "rt", errors="replace") as fh:
        for line in fh:
            m = LINE.match(line)
            if not m:
                continue
            t, rid, rest = ts(m.group(1)), m.group(2), m.group(3)
            if rest.startswith(("GET ", "POST ")):
                start[rid] = t
                text[rid] = "UPDATE" if rest.startswith("POST") and rest.endswith("/update") else unquote(rest)
            else:
                e = END.match(rest)
                if e and rid in start:
                    end[rid] = (t, float(e.group(2)) * (1000 if e.group(3) == "s" else 1), e.group(1))
    reqs = []
    for rid, t0 in start.items():
        if rid in end:
            reqs.append({"t0": t0, "t1": end[rid][0], "ms": end[rid][1], "text": text[rid],
                         "upd": text[rid] == "UPDATE"})
    reqs.sort(key=lambda r: r["t0"])
    lease_sel = [r["t0"] for r in reqs if "leaseToken" in r["text"]]
    for r in reqs:
        if r["upd"]:
            i = bisect.bisect_left(lease_sel, r["t1"])
            r["bg"] = i < len(lease_sel) and lease_sel[i] - r["t1"] <= 0.010   # gap histogram: peak 0-8 ms, then flat 20-60 ms
        else:
            r["bg"] = any(k in r["text"] for k in BACKGROUND_Q)
    return reqs


def block_stats(reqs, starts, block):
    meta = json.loads((block / "meta.json").read_text())
    rows = list(csv.DictReader((block / "requests.jtl").open()))[meta["warmup"]:]
    out = []
    for r in rows:
        if r["success"] != "true":
            continue
        t0 = int(r["timeStamp"]) / 1000
        t1 = t0 + int(r["elapsed"]) / 1000
        i, j = bisect.bisect_left(starts, t0), bisect.bisect_right(starts, t1)
        inside = reqs[i:j]
        mine = [x for x in inside if not x["bg"]]
        # background updates overlapping the request (started before it, still running, or inside)
        k = bisect.bisect_left(starts, t0 - 5)
        bg_upd = any(x["upd"] and x["bg"] and x["t0"] < t1 and x["t1"] > t0 for x in reqs[k:j])
        fus = sum(x["ms"] for x in mine)
        out.append({"client": int(r["elapsed"]), "nq": sum(not x["upd"] for x in mine),
                    "nu": sum(x["upd"] for x in mine), "fuseki": fus,
                    "upd_ms": sum(x["ms"] for x in mine if x["upd"]),
                    "rest": int(r["elapsed"]) - fus, "bg_upd": bg_upd})
    if not out:
        return None
    med = lambda k: st.median(x[k] for x in out)
    return {"block": block.name, "n": len(out), "client_ms": med("client"), "sparql_queries": med("nq"),
            "sparql_updates": med("nu"), "fuseki_ms": med("fuseki"), "update_ms": med("upd_ms"),
            "rest_ms": med("rest"),
            "share_with_bg_update": round(sum(x["bg_upd"] for x in out) / len(out), 2)}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("run", type=Path)
    ap.add_argument("--blocks", default="*_S2_c1")
    ap.add_argument("--csv", type=Path)
    a = ap.parse_args()
    reqs = parse(a.run / "logs" / "fuseki.log.gz")
    starts = [r["t0"] for r in reqs]
    res = [s for b in sorted(a.run.glob(a.blocks)) if (b / "requests.jtl").exists()
           and (s := block_stats(reqs, starts, b))]
    keys = list(res[0])
    print("\t".join(keys))
    for s in res:
        print("\t".join(str(s[k]) for k in keys))
    if a.csv:
        with a.csv.open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=keys)
            w.writeheader()
            w.writerows(res)


if __name__ == "__main__":
    main()
