"""Agreement between replicate stacks, and whether it is small next to the back-end effect.

For every back-end x level x configuration measured in at least two stacks, this takes the
block median of each stack and reports, per back-end x level:
  - the between-stack ratio max/min of the medians (median and p90 over configurations),
  - the share of configurations whose stacks differ by more than 25 % and by more than 2x,
  - the configurations with the largest ratio.
Then, per level, it compares the triplestore/PostgreSQL ratio of each configuration with the
two back-ends' between-stack ratios: the ordering is "robust" when the smallest triplestore
median is above the largest PostgreSQL median (or the reverse), i.e. no replicate overlap.

Usage: python3 replicate_agreement.py RUN_DIR [RUN_DIR ...] [--csv OUT]
  RUN_DIRs named <backend>_L<level>_stack<k> (failed tries are skipped by name).
"""
import argparse
import csv
import json
import re
import statistics
from collections import defaultdict
from pathlib import Path


def block_median(block: Path, meta: dict):
    lat = []
    with open(block / "requests.jtl") as f:
        for r in csv.DictReader(f):
            if int(r["timeStamp"]) / 1000 >= meta["measured_from"] and r["success"] == "true":
                lat.append(int(r["elapsed"]))
    return statistics.median(lat) if lat else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="+", type=Path)
    ap.add_argument("--csv", type=Path)
    a = ap.parse_args()
    med = defaultdict(dict)  # (backend, level, config) -> {stack: median}
    for run in a.runs:
        m = re.match(r"(\w+)_L(\d)_stack(\d)$", run.name)
        if not m:
            continue
        b, l, k = m.group(1), int(m.group(2)), int(m.group(3))
        for mp in run.glob("*/meta.json"):
            v = block_median(mp.parent, json.loads(mp.read_text()))
            if v and v > 0:
                med[(b, l, mp.parent.name)][k] = v
    rows = []
    for (b, l, cfg), s in med.items():
        if len(s) >= 2:
            rows.append({"backend": b, "level": l, "config": cfg, "stacks": len(s),
                         "min_ms": min(s.values()), "max_ms": max(s.values()),
                         "ratio": round(max(s.values()) / min(s.values()), 3)})
    groups = defaultdict(list)
    for r in rows:
        groups[(r["backend"], r["level"])].append(r)
    print("backend\tlevel\tconfigs\tmedian_ratio\tp90_ratio\t>1.25\t>2x\tworst")
    for (b, l), rs in sorted(groups.items()):
        q = sorted(r["ratio"] for r in rs)
        worst = sorted(rs, key=lambda r: -r["ratio"])[:3]
        print(f"{b}\t{l}\t{len(rs)}\t{statistics.median(q):.2f}\t{q[int(0.9 * (len(q) - 1))]:.2f}\t"
              f"{100 * sum(x > 1.25 for x in q) / len(q):.0f}%\t{100 * sum(x > 2 for x in q) / len(q):.0f}%\t"
              + ", ".join(f"{w['config']} {w['ratio']:.1f}x" for w in worst))
    # robustness of the triplestore vs postgres ordering
    print("\nlevel\tconfigs_both\tseparated\ttri_above\ttri_below\toverlap")
    for l in (1, 2, 3):
        cfgs = {c for (b, lv, c) in med if lv == l}
        both = sep = above = below = 0
        for c in cfgs:
            t, p = med.get(("triplestore", l, c), {}), med.get(("postgres", l, c), {})
            if len(t) >= 2 and len(p) >= 2:
                both += 1
                if min(t.values()) > max(p.values()):
                    above += 1
                elif max(t.values()) < min(p.values()):
                    below += 1
        if both:
            print(f"{l}\t{both}\t{above + below}\t{above}\t{below}\t{both - above - below}")
    if a.csv:
        with open(a.csv, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(sorted(rows, key=lambda r: (r["backend"], r["level"], -r["ratio"])))


if __name__ == "__main__":
    main()
