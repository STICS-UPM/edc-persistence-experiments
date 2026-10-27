#!/usr/bin/env python3
"""Compare systems against the baseline from the summary.csv of their experiments.

  python3 analysis/compare.py memory=experiments/<a> postgres=experiments/<b> [--baseline memory]

For every configuration (scenario, size class, asset count, threads) present in all
systems, it takes the median across repetitions of p50, p95, p99 and throughput, and
reports each system's ratio to the baseline (latency ratio > 1 means slower than the
baseline, throughput ratio < 1 means fewer operations per second). Repetitions with
errors or inconsistent results are counted, not hidden. Writes comparison.csv next to
the first experiment unless --out is given.
"""

from __future__ import annotations

import argparse
import csv
import statistics
import sys
from pathlib import Path

KEY = ("scenario", "size_class", "asset_bytes_median", "asset_count", "threads")
METRICS = ("p50_ms", "p95_ms", "p99_ms", "throughput_ops_s")
ORDER = {"small": 0, "medium": 1, "large": 2}


def load(experiment: Path) -> dict:
    groups: dict[tuple, list[dict]] = {}
    with (experiment / "summary.csv").open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            groups.setdefault(tuple(row[k] for k in KEY), []).append(row)
    out = {}
    for key, rows in groups.items():
        out[key] = {
            "reps": len(rows),
            "errors": sum(int(r["errors"]) for r in rows),
            "inconsistent": sum(r["consistent"] != "True" for r in rows),
            **{m: statistics.median(float(r[m]) for r in rows) for m in METRICS},
        }
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("systems", nargs="+", metavar="label=experiment_dir")
    parser.add_argument("--baseline", help="label of the baseline (default: the first one)")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)

    systems = dict(item.split("=", 1) for item in args.systems)
    baseline = args.baseline or next(iter(systems))
    if baseline not in systems:
        parser.error(f"baseline {baseline!r} is not among {', '.join(systems)}")
    data = {label: load(Path(path)) for label, path in systems.items()}
    common = set.intersection(*(set(d) for d in data.values()))
    missing = set.union(*(set(d) for d in data.values())) - common
    if missing:
        print(f"{len(missing)} configurations are not in every system and are skipped",
              file=sys.stderr)

    rows = []
    for key in sorted(common, key=lambda k: (k[0], ORDER.get(k[1], 9), int(k[3]), int(k[4]))):
        base = data[baseline][key]
        for label, d in data.items():
            v = d[key]
            row = dict(zip(KEY, key), system=label, reps=v["reps"], errors=v["errors"],
                       inconsistent_reps=v["inconsistent"])
            for m in METRICS:
                row[m] = v[m]
                row[f"{m}_vs_{baseline}"] = v[m] / base[m] if base[m] else float("nan")
            rows.append(row)
    if not rows:
        print("No configuration in common", file=sys.stderr)
        return 1

    out = args.out or Path(next(iter(systems.values()))) / "comparison.csv"
    with out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: (f"{v:.3f}" if isinstance(v, float) else v) for k, v in row.items()})

    print(f"{'configuration':<24}{'system':<12}{'p50':>8}{'p95':>8}{'ops/s':>9}"
          f"{'p95 x':>8}{'ops/s x':>9}  (x = ratio to {baseline}, median of reps)")
    for r in rows:
        conf = f"{r['scenario']} {r['size_class']} n{r['asset_count']} t{r['threads']}"
        flag = "" if not (r["errors"] or r["inconsistent_reps"]) else (
            f"  errors={r['errors']} inconsistent={r['inconsistent_reps']}")
        print(f"{conf:<24}{r['system']:<12}{r['p50_ms']:>8.0f}{r['p95_ms']:>8.0f}"
              f"{r['throughput_ops_s']:>9.1f}{r[f'p95_ms_vs_{baseline}']:>8.2f}"
              f"{r[f'throughput_ops_s_vs_{baseline}']:>9.2f}{flag}")
    print(f"\n{out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
