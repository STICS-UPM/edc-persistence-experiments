"""Client latency vs SPARQL updates in progress on Fuseki (D82 follow-up).

Fuseki logs every request with its start ("[n] POST/GET ...") and end ("[n] 200 OK (x ms)").
For every measured request of a block, this counts the SPARQL updates in progress on Fuseki
when the client sent it, and the share of the request's duration during which at least one
update was in progress, and reports the median client latency per group.

Clock note: JMeter timestamps (client host) and Fuseki's log (container) share the host
clock, so they are compared directly; Docker log timestamps are used for Fuseki.

Usage: python3 fuseki_contention.py FUSEKI_LOG(.gz) BLOCK_DIR [BLOCK_DIR ...]
"""
import bisect
import csv
import datetime as dt
import gzip
import json
import re
import statistics
import sys
from pathlib import Path

LINE = re.compile(r"^(\S+?)Z \S+ INFO\s+Fuseki\s+:: \[(\d+)\] (.*)")


def parse(path: Path):
    opener = gzip.open if path.suffix == ".gz" else open
    start, end, kind = {}, {}, {}
    with opener(path, "rt", errors="replace") as f:
        for line in f:
            m = LINE.match(line)
            if not m:
                continue
            ts, n, rest = m.groups()
            t = dt.datetime.fromisoformat(ts[:26]).replace(tzinfo=dt.timezone.utc).timestamp()
            if rest.startswith(("GET ", "POST ")):
                start[n] = t
            elif rest.startswith("Update"):
                kind[n] = "U"
            elif re.search(r"\(\d+ ms\)", rest):
                end[n] = t
    ups = sorted((start[n], end[n]) for n in end if kind.get(n) == "U" and n in start)
    return ups


def busy_share(ups, starts_sorted, t0, t1):
    """Share of [t0, t1] with at least one update in progress."""
    i = bisect.bisect_left(starts_sorted, t1)
    spans = [(max(a, t0), min(b, t1)) for a, b in ups[:i] if b > t0]
    spans = sorted(s for s in spans if s[1] > s[0])
    covered, cur_a, cur_b = 0.0, None, None
    for a, b in spans:
        if cur_b is None or a > cur_b:
            if cur_b is not None:
                covered += cur_b - cur_a
            cur_a, cur_b = a, b
        else:
            cur_b = max(cur_b, b)
    if cur_b is not None:
        covered += cur_b - cur_a
    return covered / (t1 - t0) if t1 > t0 else 0.0


def main():
    log, blocks = Path(sys.argv[1]), [Path(b) for b in sys.argv[2:]]
    ups = parse(log)
    us = [a for a, _ in ups]
    ue = sorted(b for _, b in ups)
    lo, hi = (ups[0][0], ups[-1][1]) if ups else (0, 0)
    for block in blocks:
        meta = json.loads((block / "meta.json").read_text())
        rows = []
        with open(block / "requests.jtl") as f:
            for r in csv.DictReader(f):
                t0 = int(r["timeStamp"]) / 1000
                lat = int(r["elapsed"])
                if t0 < meta["measured_from"] or r["success"] != "true" or not lo <= t0 <= hi:
                    continue
                inflight = bisect.bisect_right(us, t0) - bisect.bisect_right(ue, t0)
                rows.append((lat, inflight, busy_share(ups, us, t0, t0 + lat / 1000)))
        if not rows:
            print(f"{block.name}: no measured request inside the log window")
            continue
        print(f"{block.name}: {len(rows)} requests inside the log window")
        for label, sel in (("0 updates at send", lambda r: r[1] == 0),
                           (">=1 update at send", lambda r: r[1] >= 1),
                           ("busy share < 0.5", lambda r: r[2] < 0.5),
                           ("busy share >= 0.5", lambda r: r[2] >= 0.5)):
            v = [r[0] for r in rows if sel(r)]
            if v:
                print(f"  {label:20s} n={len(v):4d} median={statistics.median(v):8.1f} ms")


if __name__ == "__main__":
    main()
