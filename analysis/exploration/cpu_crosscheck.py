"""CPU cross-check for list operations across concurrency levels.

For each list block of a run directory, reports the measured median latency,
throughput, and the mean CPU used (in cores) by the consumer and by every
other sampled container during the measured window. If the consumer (or the
host as a whole) is CPU-saturated at c32, the latency growth from c1 to c32 is
queueing on CPU rather than a store effect.

Usage: python cpu_crosscheck.py RUN_DIR [RUN_DIR ...] [--csv OUT]
"""
import argparse
import csv
import json
import statistics
from collections import defaultdict
from pathlib import Path


def load_resources(path):
    """Return {label: [(ts, cpu_ns), ...]} sorted by time."""
    series = defaultdict(list)
    with open(path) as f:
        for row in csv.DictReader(f):
            series[row["label"]].append((float(row["ts"]), int(row["cpu_ns"])))
    for v in series.values():
        v.sort()
    return series


def cores_between(samples, t0, t1):
    """Mean cores used between t0 and t1 from cumulative cpu_ns samples."""
    inside = [s for s in samples if t0 <= s[0] <= t1]
    if len(inside) < 2:
        return None
    (ta, ca), (tb, cb) = inside[0], inside[-1]
    return (cb - ca) / 1e9 / (tb - ta) if tb > ta else None


def block_stats(block_dir):
    meta = json.loads((block_dir / "meta.json").read_text())
    lat = []
    first = last = None
    with open(block_dir / "requests.jtl") as f:
        for row in csv.DictReader(f):
            ts = int(row["timeStamp"]) / 1000
            if ts < meta["measured_from"] or row["success"] != "true":
                continue
            end = ts + int(row["elapsed"]) / 1000
            lat.append(int(row["elapsed"]))
            first = ts if first is None else min(first, ts)
            last = end if last is None else max(last, end)
    if not lat:
        return meta, None
    return meta, {
        "n": len(lat),
        "median_ms": statistics.median(lat),
        "throughput_rps": len(lat) / (last - first) if last > first else None,
        "t0": meta["measured_from"],
        "t1": meta["measured_to"],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="+", type=Path)
    ap.add_argument("--csv", type=Path)
    a = ap.parse_args()
    rows = []
    for run in a.runs:
        res = load_resources(run / "resources.csv")
        for block in sorted(run.glob("*_list_*")):
            meta, s = block_stats(block)
            if s is None:
                continue
            cons = cores_between(res.get("consumer", []), s["t0"], s["t1"])
            total = sum(c for lbl, smp in res.items()
                        if (c := cores_between(smp, s["t0"], s["t1"])) is not None)
            rows.append({
                "run": run.name, "entity": meta["entity"],
                "concurrency": meta["concurrency"], "n": s["n"],
                "median_ms": round(s["median_ms"], 1),
                "throughput_rps": round(s["throughput_rps"], 1) if s["throughput_rps"] else None,
                "consumer_cores": round(cons, 2) if cons is not None else None,
                "all_containers_cores": round(total, 2),
            })
    rows.sort(key=lambda r: (r["run"], r["entity"], r["concurrency"]))
    cols = list(rows[0].keys())
    print("\t".join(cols))
    for r in rows:
        print("\t".join(str(r[c]) for c in cols))
    if a.csv:
        with open(a.csv, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            w.writerows(rows)


if __name__ == "__main__":
    main()
