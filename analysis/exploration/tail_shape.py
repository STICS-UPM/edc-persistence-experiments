"""Shape of the per-block latency distribution: does the mean follow the median? (D34 check)

The confirmatory rule (D34) uses the ratio of MEANS. A mean dominated by a few slow requests
makes that ratio unstable. For every measured block this computes mean, median, p95, p99,
the coefficient of variation and the share of the total time spent in the slowest 5 % of
requests, then summarises per back-end x level:
  - median mean/median ratio and share of blocks with mean/median > 1.5 and > 2,
  - median p99/median,
  - the blocks with the largest mean/median.

Usage: python3 tail_shape.py RUN_DIR [RUN_DIR ...] [--csv OUT]
"""
import argparse
import csv
import json
import re
import statistics
from collections import defaultdict
from pathlib import Path


def q(v, p):
    return v[min(len(v) - 1, int(round(p * (len(v) - 1))))]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="+", type=Path)
    ap.add_argument("--csv", type=Path)
    a = ap.parse_args()
    rows = []
    for run in a.runs:
        m = re.match(r"(\w+)_L(\d)_stack(\d)$", run.name)
        if not m:
            continue
        for mp in run.glob("*/meta.json"):
            meta = json.loads(mp.read_text())
            lat = []
            with open(mp.parent / "requests.jtl") as f:
                for r in csv.DictReader(f):
                    if int(r["timeStamp"]) / 1000 >= meta["measured_from"] and r["success"] == "true":
                        lat.append(int(r["elapsed"]))
            if len(lat) < 20:
                continue
            lat.sort()
            mean, med = statistics.fmean(lat), statistics.median(lat)
            if med <= 0:
                continue
            top = lat[int(0.95 * len(lat)):]
            rows.append({"backend": m.group(1), "level": int(m.group(2)), "stack": int(m.group(3)),
                         "config": mp.parent.name, "n": len(lat), "mean": round(mean, 2), "median": med,
                         "p95": q(lat, .95), "p99": q(lat, .99), "max": lat[-1],
                         "cv": round(statistics.pstdev(lat) / mean, 3),
                         "mean_over_median": round(mean / med, 3),
                         "top5_time_share": round(sum(top) / sum(lat), 3)})
    g = defaultdict(list)
    for r in rows:
        g[(r["backend"], r["level"])].append(r)
    print("backend\tlevel\tblocks\tmean/med\t>1.5\t>2\tp99/med\ttop5%share\tworst")
    for (b, l), rs in sorted(g.items()):
        mm = sorted(r["mean_over_median"] for r in rs)
        pm = sorted(r["p99"] / r["median"] for r in rs)
        ts = sorted(r["top5_time_share"] for r in rs)
        worst = sorted(rs, key=lambda r: -r["mean_over_median"])[:3]
        print(f"{b}\t{l}\t{len(rs)}\t{statistics.median(mm):.2f}\t{100 * sum(x > 1.5 for x in mm) / len(mm):.0f}%\t"
              f"{100 * sum(x > 2 for x in mm) / len(mm):.0f}%\t{statistics.median(pm):.1f}\t{statistics.median(ts):.2f}\t"
              + ", ".join(f"s{w['stack']} {w['config']} {w['mean_over_median']:.1f}x" for w in worst))
    if a.csv:
        with open(a.csv, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(sorted(rows, key=lambda r: -r["mean_over_median"]))


if __name__ == "__main__":
    main()
