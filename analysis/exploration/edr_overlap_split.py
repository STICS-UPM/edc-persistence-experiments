"""Do EDC's background negotiation lookups change how long Fuseki takes for a request's own calls?

For the S2 one-client blocks of a run, this takes every read by identifier (SELECT of one
meta-subject's literal) and every request UPDATE that is not lease work (fuseki_breakdown.py
rules), and groups their Fuseki durations by the number of background lease UPDATEs and by
whether a whole-graph negotiation lookup of the EDR store receiver (edr_lookup_load.py) overlapped
them. Prints the median Fuseki duration per group.

Usage: python3 edr_overlap_split.py RUN_DIR
"""
import sys, re, json, statistics as st, collections
sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent))
import fuseki_breakdown as fb
from pathlib import Path
run = Path(sys.argv[1])
reqs = fb.parse(run / "logs" / "fuseki.log.gz")
scan = [r for r in reqs if not r["upd"] and "contractnegotiations" in r["text"] and re.search(r"\{\s*\?s\s+edc:json11Serialization", r["text"])]
bgu = [r for r in reqs if r["upd"] and r["bg"]]
win = [(m["jmeter_start"], m["jmeter_end"]) for m in (json.loads(p.read_text()) for p in run.glob("*_S2_c1/meta.json"))]
import bisect
win.sort(); ws=[a for a,_ in win]
def inwin(t):
    i=bisect.bisect_right(ws,t)-1
    return i>=0 and t<=win[i][1]
def mk(lst):
    lst=sorted(lst,key=lambda x:x["t0"]); return lst,[x["t0"] for x in lst],max((x["t1"]-x["t0"] for x in lst),default=0)
SC=mk(scan); BG=mk(bgu)
def ov(idx, r):
    lst,st0,mx=idx
    i=bisect.bisect_left(st0,r["t0"]-mx); j=bisect.bisect_left(st0,r["t1"])
    return sum(1 for x in lst[i:j] if x["t1"]>r["t0"])
byid = [r for r in reqs if not r["upd"] and not r["bg"] and "json11Serialization" in r["text"] and re.search(r"\{\s*<[^>]+>\s+edc:json11Serialization", r["text"]) and inwin(r["t0"])]
wr = [r for r in reqs if r["upd"] and not r["bg"] and inwin(r["t0"])]
for name, L in (("read by id", byid), ("request UPDATE", wr)):
    g = collections.defaultdict(list)
    for r in L:
        n = ov(BG, r); g[(min(n, 3), ov(SC, r) > 0)].append(r["ms"])
    print(name)
    for k in sorted(g):
        print(f"  lease updates overlapping {k[0]}{'+' if k[0]==3 else ''}  EDR scan {'yes' if k[1] else 'no '}  n={len(g[k]):5d}  median {st.median(g[k]):6.1f} ms")
