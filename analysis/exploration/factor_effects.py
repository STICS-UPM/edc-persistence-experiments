"""Descriptive effect of size, concurrency and population on latency (P3 preview).

For each back-end and entity-operation, the latency of a configuration is the median over
stacks of its block medians. Effects are ratios against a base level, holding the other
factors at the base:
  size        S1 -> S2 -> S4 at level 2, c1         (base S2)
  concurrency c1 -> c8 -> c32 at level 2, S2        (base c1)
  population  L1 -> L2 -> L3 with S2, c1            (base L1)
For concurrency it also reports the throughput ratio, c * median(c1) / median(c) style
scaling: latency_ratio / c. A value near 1/c means throughput grows linearly with
concurrency; a value near 1 means throughput stays flat (saturated).

Usage: python3 factor_effects.py RUN_DIR [RUN_DIR ...] [--csv OUT]
"""
import argparse
import csv
import json
import re
import statistics
from collections import defaultdict
from pathlib import Path

DESIGN = {
    "size": [("S1", 2, 1), ("S2", 2, 1), ("S4", 2, 1)],
    "concurrency": [("S2", 2, 1), ("S2", 2, 8), ("S2", 2, 32)],
    "population": [("S2", 1, 1), ("S2", 2, 1), ("S2", 3, 1)],
}
BASE = {"size": 1, "concurrency": 0, "population": 0}
LABEL = {"size": ["S1", "S2", "S4"], "concurrency": ["c1", "c8", "c32"], "population": ["L1", "L2", "L3"]}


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
    per = defaultdict(list)  # (backend, entop, size, level, conc) -> [stack medians]
    for run in a.runs:
        m = re.match(r"(\w+)_L(\d)_stack(\d)$", run.name)
        if not m:
            continue
        b, l = m.group(1), int(m.group(2))
        for mp in run.glob("*/meta.json"):
            meta = json.loads(mp.read_text())
            v = block_median(mp.parent, meta)
            if v and v > 0:
                per[(b, f'{meta["entity"]}_{meta["operation"]}', meta["size"], l, meta["concurrency"])].append(v)
    med = {k: statistics.median(v) for k, v in per.items()}
    out = []
    for factor, levels in DESIGN.items():
        for b, eo in sorted({(k[0], k[1]) for k in med}):
            vals = [med.get((b, eo) + lv) for lv in levels]
            base = vals[BASE[factor]]
            if base is None or sum(v is not None for v in vals) < 2:
                continue
            row = {"factor": factor, "backend": b, "entity_op": eo}
            for lab, v in zip(LABEL[factor], vals):
                row[lab + "_ms"] = v
                row[lab + "_ratio"] = round(v / base, 3) if v else None
            out.append(row)
    for factor in DESIGN:
        print(f"\n== {factor} (ratio to base; median and [min, max] over entity-operations)")
        for b in sorted({r["backend"] for r in out if r["factor"] == factor}):
            rs = [r for r in out if r["factor"] == factor and r["backend"] == b]
            parts = []
            for lab in LABEL[factor]:
                q = sorted(r[lab + "_ratio"] for r in rs if r.get(lab + "_ratio"))
                if q:
                    parts.append(f"{lab} {statistics.median(q):.2f} [{q[0]:.2f}, {q[-1]:.2f}] n={len(q)}")
            print(f"  {b:12s} " + " | ".join(parts))
            last = LABEL[factor][-1] + "_ratio"
            top = sorted((r for r in rs if r.get(last)), key=lambda r: -r[last])[:4]
            print("               top " + ", ".join(f"{r['entity_op']} {r[last]:.1f}x" for r in top))
    if a.csv and out:
        cols = ["factor", "backend", "entity_op"] + [f"{lab}_{x}" for f in LABEL for lab in LABEL[f] for x in ("ms", "ratio")]
        with open(a.csv, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            w.writerows(out)


if __name__ == "__main__":
    main()
