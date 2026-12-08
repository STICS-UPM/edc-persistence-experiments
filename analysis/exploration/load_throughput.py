"""Insert throughput of the background loads, per back-end, level and entity.

Every load_background.py run writes a JSON with its args (entity, count, start offset,
workers) and elapsed_s. Memory and PostgreSQL loads are one run per entity; the triplestore
snapshots were loaded in chunks (args.start = 0, count, 2*count, ...), which gives the insert
cost as the store fills. For each chunked series this fits elapsed_s ~ a + b * chunk_index by
least squares and reports b relative to the mean chunk time (change per chunk).

Usage: python3 load_throughput.py LOADS_DIR [--csv OUT]
"""
import argparse
import csv
import json
import re
import statistics
from collections import defaultdict
from pathlib import Path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("loads", type=Path)
    ap.add_argument("--csv", type=Path)
    a = ap.parse_args()
    series = defaultdict(list)
    for f in sorted(a.loads.glob("*/*.json")):
        m = re.match(r"(memory|postgres|triplestore)_L(\d)(?:_stack(\d))?$", f.parent.name)
        if not m:
            continue
        try:
            j = json.loads(f.read_text())
        except ValueError:
            continue
        if "elapsed_s" not in j:
            continue
        ar = j["args"]
        series[(m.group(1), int(m.group(2)), m.group(3) or "-", ar["entity"])].append(
            (ar.get("start", 0), ar["count"], j["elapsed_s"], len(j["failures"])))
    out = []
    print("backend\tlevel\tstack\tentity\tchunks\ttotal\telapsed_h\tper_s\tchunk_trend")
    for (b, l, k, ent), ch in sorted(series.items()):
        ch.sort()
        total = sum(c[1] for c in ch)
        el = sum(c[2] for c in ch)
        trend = ""
        if len(ch) >= 3:
            xs = list(range(len(ch)))
            ys = [c[2] for c in ch]
            mx, my = statistics.fmean(xs), statistics.fmean(ys)
            slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sum((x - mx) ** 2 for x in xs)
            trend = f"{100 * slope / my:+.1f}%/chunk (first {ys[0]:.0f}s, last {ys[-1]:.0f}s)"
        row = {"backend": b, "level": l, "stack": k, "entity": ent, "chunks": len(ch), "total": total,
               "elapsed_s": round(el, 1), "per_s": round(total / el, 2),
               "failures": sum(c[3] for c in ch), "chunk_trend": trend}
        out.append(row)
        print(f"{b}\t{l}\t{k}\t{ent}\t{len(ch)}\t{total}\t{el / 3600:.2f}\t{total / el:.2f}\t{trend}")
    if a.csv:
        with open(a.csv, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(out[0].keys()))
            w.writeheader()
            w.writerows(out)


if __name__ == "__main__":
    main()
