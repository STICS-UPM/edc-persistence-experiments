#!/usr/bin/env python3
"""Compare systems against the baseline from their experiment folders.

  python3 analysis/compare.py memory=experiments/<a> postgres=experiments/<b> \
      [--baseline memory] [--max-rep 5]

For every configuration (scenario, size class, asset count, threads) present in all
systems it reports:

  pooled p50/p95/p99  percentiles over the latencies of all repetitions together. With
                      N=10 a single repetition has only 10 samples, so its p95 is in
                      practice its slowest request; pooling 5 repetitions gives 50
                      samples, 10 repetitions give 100.
  throughput          median across repetitions of each repetition's ops/s.

and each system's ratio to the baseline (latency ratio > 1 means slower than the
baseline, throughput ratio < 1 means fewer operations per second). --max-rep keeps only
repetitions 1..K, so the same experiment can be analysed with 5 or 10 repetitions.
Repetitions with errors or inconsistent counts are reported, not dropped; only
successful samples enter the latency percentiles.

Writes comparison.csv next to the first experiment unless --out is given.
"""

from __future__ import annotations

import argparse
import csv
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from summarize import LABELS, RUN_NAME, percentile  # noqa: E402

KEY = ("scenario", "size_class", "asset_bytes_median", "asset_count", "threads")
ORDER = {"small": 0, "medium": 1, "large": 2, "xlarge": 3}


def pooled_latencies(experiment: Path, label: str | None, max_rep: int | None) -> dict:
    """(scenario, size, count, threads) -> successful latencies of every kept repetition."""
    pooled: dict[tuple, list[int]] = {}
    for jtl in sorted((experiment / "jtl").glob("*.jtl")):
        m = RUN_NAME.match(jtl.stem)
        if not m or (max_rep and int(m["rep"]) > max_rep):
            continue
        key = (m["scenario"], m["size"], m["count"], m["threads"])
        with jtl.open(newline="", encoding="utf-8") as handle:
            pooled.setdefault(key, []).extend(
                int(r["elapsed"]) for r in csv.DictReader(handle)
                if r["label"] == (label or LABELS[m["scenario"]]) and r["success"] == "true")
    return pooled


def load(experiment: Path, label: str | None, max_rep: int | None) -> dict:
    runs: dict[tuple, list[dict]] = {}
    with (experiment / "summary.csv").open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if max_rep and int(row["rep"]) > max_rep:
                continue
            runs.setdefault(tuple(row[k] for k in KEY), []).append(row)
    latencies = pooled_latencies(experiment, label, max_rep)
    out = {}
    for key, rows in runs.items():
        samples = sorted(latencies.get((key[0], key[1], key[3], key[4]), []))
        out[key] = {
            "reps": len(rows),
            "samples": len(samples),
            "errors": sum(int(r["errors"]) for r in rows),
            "inconsistent_reps": sum(r["consistent"] != "True" for r in rows),
            "p50_ms": percentile(samples, 0.50),
            "p95_ms": percentile(samples, 0.95),
            "p99_ms": percentile(samples, 0.99),
            "throughput_ops_s": statistics.median(float(r["throughput_ops_s"]) for r in rows),
        }
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("systems", nargs="+", metavar="label=experiment_dir")
    parser.add_argument("--baseline", help="label of the baseline (default: the first one)")
    parser.add_argument("--max-rep", type=int, help="keep only repetitions 1..K")
    parser.add_argument("--label", help="measured JTL label (default: the scenario's)")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)

    systems = dict(item.split("=", 1) for item in args.systems)
    baseline = args.baseline or next(iter(systems))
    if baseline not in systems:
        parser.error(f"baseline {baseline!r} is not among {', '.join(systems)}")
    data = {label: load(Path(path), args.label, args.max_rep) for label, path in systems.items()}
    common = set.intersection(*(set(d) for d in data.values()))
    missing = set.union(*(set(d) for d in data.values())) - common
    if missing:
        print(f"{len(missing)} configurations are not in every system and are skipped",
              file=sys.stderr)

    metrics = ("p50_ms", "p95_ms", "p99_ms", "throughput_ops_s")
    rows = []
    for key in sorted(common, key=lambda k: (k[0], ORDER.get(k[1], 9), int(k[3]), int(k[4]))):
        base = data[baseline][key]
        for label, d in data.items():
            v = d[key]
            row = dict(zip(KEY, key), system=label,
                       **{k: v[k] for k in ("reps", "samples", "errors", "inconsistent_reps")})
            for m in metrics:
                row[m] = v[m]
                row[f"{m}_vs_{baseline}"] = v[m] / base[m] if base[m] else float("nan")
            rows.append(row)
    if not rows:
        print("No configuration in common", file=sys.stderr)
        return 1

    out = args.out or Path(next(iter(systems.values()))) / (
        f"comparison_rep{args.max_rep}.csv" if args.max_rep else "comparison.csv")
    with out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: (f"{v:.3f}" if isinstance(v, float) else v) for k, v in row.items()})

    print(f"{'configuration':<25}{'system':<10}{'n':>5}{'p50':>7}{'p95':>7}{'ops/s':>8}"
          f"{'p95 x':>7}{'ops/s x':>9}  (pooled percentiles; x = ratio to {baseline})")
    for r in rows:
        conf = f"{r['scenario']} {r['size_class']} n{r['asset_count']} t{r['threads']}"
        flag = "" if not (r["errors"] or r["inconsistent_reps"]) else (
            f"  errors={r['errors']} inconsistent={r['inconsistent_reps']}")
        print(f"{conf:<25}{r['system']:<10}{r['samples']:>5}{r['p50_ms']:>7.0f}{r['p95_ms']:>7.0f}"
              f"{r['throughput_ops_s']:>8.1f}{r[f'p95_ms_vs_{baseline}']:>7.2f}"
              f"{r[f'throughput_ops_s_vs_{baseline}']:>9.2f}{flag}")
    print(f"\n{out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
