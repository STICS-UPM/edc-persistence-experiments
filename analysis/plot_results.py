#!/usr/bin/env python3
"""Draw the figures of a published results folder from its comparison.csv files.

  python3 analysis/plot_results.py results/2026-10-28_edc-0.15.1 [--max-rep 5]

Reads <operation>_memory/comparison.csv (or comparison_rep5.csv with --max-rep 5) for
every operation and writes PNG figures into <results>/figures/:

  ratio_by_operation.png   median PostgreSQL / baseline ratio of p50 and p95 latency,
                           per operation and thread count (all sizes and asset counts)
  absolute_n100.png        p50 and p95 latency and throughput vs threads, baseline and
                           PostgreSQL, for 100 medium (P90) assets
  size_effect.png          median p50 ratio per size class and operation

Needs matplotlib (analysis/requirements-plot.txt); the rest of the analysis does not.
"""

from __future__ import annotations

import argparse
import csv
import statistics
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

OPERATIONS = ("create", "read", "update", "delete", "list")
SIZES = ("small", "medium", "large", "xlarge")
SIZE_LABELS = {"small": "1.5 KB\n(P10)", "medium": "1.9 KB\n(P90)", "large": "4.0 KB\n(max)",
               "xlarge": "16 KB\n(sensitivity)"}
THREADS = ("1", "5", "10")

# Colours: categorical slots for identity (system, operation), one sequential hue for
# the ordered thread counts.
SYSTEM_COLOURS = {"memory": "#2a78d6", "postgres": "#eb6834"}
SYSTEM_LABELS = {"memory": "In-memory (baseline)", "postgres": "PostgreSQL"}
OPERATION_COLOURS = dict(zip(OPERATIONS, ("#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4")))
THREAD_COLOURS = dict(zip(THREADS, ("#86b6ef", "#2a78d6", "#104281")))
INK, MUTED, GRID = "#0b0b0b", "#52514e", "#e4e3df"


def load(results: Path, max_rep: int | None) -> dict[str, list[dict]]:
    name = f"comparison_rep{max_rep}.csv" if max_rep else "comparison.csv"
    data = {}
    for op in OPERATIONS:
        path = results / f"{op}_memory" / name
        if not path.exists():
            sys.exit(f"missing {path}; run analysis/compare.py first")
        with path.open(newline="", encoding="utf-8") as handle:
            data[op] = list(csv.DictReader(handle))
    return data


def style(ax, ylabel: str) -> None:
    ax.set_ylabel(ylabel, color=MUTED)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(MUTED)
    ax.tick_params(colors=MUTED)


def ratio(rows: list[dict], metric: str, **match) -> float:
    return statistics.median(float(r[f"{metric}_vs_memory"]) for r in rows
                             if r["system"] == "postgres"
                             and all(r[k] == v for k, v in match.items()))


def ratio_by_operation(data: dict, out: Path, note: str) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2), sharey=True)
    width = 0.26
    for ax, metric, title in zip(axes, ("p50_ms", "p95_ms"), ("Median latency (p50)",
                                                               "Tail latency (p95)")):
        for i, t in enumerate(THREADS):
            values = [ratio(data[op], metric, threads=t) for op in OPERATIONS]
            xs = [k + (i - 1) * (width + 0.02) for k in range(len(OPERATIONS))]
            bars = ax.bar(xs, values, width, color=THREAD_COLOURS[t],
                          label=f"{t} thread{'s' if t != '1' else ''}")
            ax.bar_label(bars, fmt="%.1f", fontsize=7.5, color=MUTED, padding=2)
        ax.axhline(1, color=INK, linewidth=1, linestyle=(0, (4, 3)), label="baseline (= 1)")
        ax.set_xticks(range(len(OPERATIONS)), OPERATIONS)
        ax.set_title(title, color=INK, loc="left")
        style(ax, "PostgreSQL / baseline (× slower)" if metric == "p50_ms" else "")
    axes[1].legend(frameon=False, loc="upper left")
    fig.suptitle("How much slower PostgreSQL is than the in-memory baseline", x=0.01,
                 ha="left", color=INK, fontsize=12)
    fig.text(0.01, 0.005, f"Median ratio over the 4 size classes and 3 asset counts. {note}",
             color=MUTED, fontsize=8)
    fig.tight_layout(rect=(0, 0.03, 1, 0.97))
    fig.savefig(out, dpi=150)
    plt.close(fig)


def absolute_n100(data: dict, out: Path, note: str) -> None:
    metrics = (("p50_ms", "p50 latency (ms)"), ("p95_ms", "p95 latency (ms)"),
               ("throughput_ops_s", "throughput (ops/s)"))
    fig, axes = plt.subplots(len(metrics), len(OPERATIONS), figsize=(13, 7.5))
    for col, op in enumerate(OPERATIONS):
        rows = [r for r in data[op] if r["size_class"] == "medium" and r["asset_count"] == "100"]
        for row_i, (metric, label) in enumerate(metrics):
            ax = axes[row_i][col]
            for system, colour in SYSTEM_COLOURS.items():
                by_t = {r["threads"]: float(r[metric]) for r in rows if r["system"] == system}
                ys = [by_t[t] for t in THREADS]
                ax.plot(range(len(THREADS)), ys, color=colour, linewidth=2, marker="o",
                        markersize=5, label=SYSTEM_LABELS[system])
            ax.set_xticks(range(len(THREADS)), THREADS)
            ax.set_ylim(bottom=0)
            style(ax, label if col == 0 else "")
            if row_i == 0:
                ax.set_title(op, color=INK)
            if row_i == len(metrics) - 1:
                ax.set_xlabel("threads", color=MUTED)
    handles, labels = axes[0][0].get_legend_handles_labels()
    fig.legend(handles, labels, frameon=False, loc="upper right", ncol=2)
    fig.suptitle("Latency and throughput vs concurrency: 100 assets of 1.9 KB (P90)",
                 x=0.01, ha="left", color=INK, fontsize=12)
    fig.text(0.01, 0.005, "Each panel has its own scale; list returns all 100 assets per "
             f"request. {note}", color=MUTED, fontsize=8)
    fig.tight_layout(rect=(0, 0.02, 1, 0.95))
    fig.savefig(out, dpi=150)
    plt.close(fig)


def size_effect(data: dict, out: Path, note: str) -> None:
    fig, ax = plt.subplots(figsize=(8, 4.5))
    for op in OPERATIONS:
        ys = [ratio(data[op], "p50_ms", size_class=s) for s in SIZES]
        ax.plot(range(len(SIZES)), ys, color=OPERATION_COLOURS[op], linewidth=2, marker="o",
                markersize=6, label=op)
        ax.annotate(op, (len(SIZES) - 1, ys[-1]), xytext=(8, 0), textcoords="offset points",
                    va="center", color=INK, fontsize=9)
    ax.axhline(1, color=INK, linewidth=1, linestyle=(0, (4, 3)))
    ax.axvspan(-0.3, 2.3, color="#f0efec", zorder=0)
    ax.text(1, ax.get_ylim()[1] * 0.97, "range of the real catalogue", color=MUTED,
            fontsize=8, ha="center", va="top")
    ax.set_xticks(range(len(SIZES)), [SIZE_LABELS[s] for s in SIZES])
    ax.set_xlim(-0.3, len(SIZES) - 0.4)
    ax.set_ylim(bottom=0)
    style(ax, "PostgreSQL / baseline p50 (× slower)")
    ax.set_xlabel("asset size", color=MUTED)
    ax.legend(frameon=False, loc="upper left", ncol=5, fontsize=8, bbox_to_anchor=(0, -0.22))
    fig.suptitle("Effect of asset size on the PostgreSQL overhead", x=0.01, ha="left",
                 color=INK, fontsize=12)
    fig.text(0.01, 0.005, f"Median ratio over the 3 asset counts and 3 thread counts. {note}",
             color=MUTED, fontsize=8)
    fig.tight_layout(rect=(0, 0.03, 1, 0.97))
    fig.savefig(out, dpi=150)
    plt.close(fig)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("results", type=Path)
    parser.add_argument("--max-rep", type=int, help="use comparison_rep<K>.csv")
    args = parser.parse_args(argv)

    data = load(args.results, args.max_rep)
    out = args.results / "figures"
    out.mkdir(exist_ok=True)
    reps = f"first {args.max_rep}" if args.max_rep else "all 10"
    note = f"Latencies pooled over {reps} repetitions."
    suffix = f"_rep{args.max_rep}" if args.max_rep else ""
    ratio_by_operation(data, out / f"ratio_by_operation{suffix}.png", note)
    absolute_n100(data, out / f"absolute_n100{suffix}.png", note)
    size_effect(data, out / f"size_effect{suffix}.png", note)
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
