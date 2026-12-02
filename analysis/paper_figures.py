#!/usr/bin/env python3
"""Draw Figures 1-3 of the paper (Section 7), with or without data.

  python3 analysis/paper_figures.py --out paper/figures
  python3 analysis/paper_figures.py --out paper/figures --fig1 lat.csv --fig2 ratio.csv --fig3 tr.csv

Without CSV files each figure is drawn as an empty frame (axes, panels, reference lines,
legend), so the layout can be reviewed before any measurement. Each figure is written as
SVG (text kept as text, for Markdown editors such as Obsidian) and as PDF (fonts embedded,
for the LNCS LaTeX source).

The comparison is descriptive (plan D57): distributions and medians, no confidence
intervals or hypothesis tests. Latency is end-to-end, as seen by the client (plan D55).

Figure 1 (RQ1): end-to-end latency of every request, as box plots, at the base
configuration; one panel per entity, operations on the x axis, the three back-ends side
by side. CSV columns, one row per request (the JTL samples):

  entity,operation,backend,latency_ms          backend = memory | postgres | triplestore

Figure 2 (RQ3): triplestore / PostgreSQL ratio of median latencies per level of each
factor, one panel per factor, one series per entity (median over its operations). CSV:

  factor,level,entity,ratio                    factor = size | population | concurrency
                                               level  = 1 | 2 | 3 (index of the level)

Figure 3 (data-transfer control, plan D56): duration of the same transfer with each
back-end, as box plots, one group per file size. CSV, one row per transfer:

  size,backend,duration_ms                     size = 1 | 2 | 3 (index of FILE_SIZES)

Entity and operation names must match ENTITIES below (Section 5.2 of the paper).

Needs matplotlib (analysis/requirements-plot.txt).
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402
from matplotlib.ticker import FixedLocator, NullLocator  # noqa: E402

# Experiments of the paper, Section 5.2 (30 direct pairs).
ENTITIES = {
    "Asset": ("create", "read", "update", "delete", "list"),
    "Policy definition": ("create", "read", "update", "delete", "list"),
    "Contract definition": ("create", "read", "update", "delete", "list"),
    "Contract negotiation": ("initiate", "read", "list", "terminate", "delete"),
    "Contract agreement": ("read", "list", "read negotiation"),
    "Transfer process": ("initiate", "read", "list", "terminate", "suspend", "resume",
                         "deprovision"),
}
# Factor levels, Section 5.3. Population: catalogue entities / negotiations and transfers.
FACTORS = {
    "size": ("Entity size", ("S1\n≈200 B", "S2\n≈2 KB", "S4\n≈200 KB")),
    "population": ("Store population", ("100\n100", "10k\n1k", "100k\n10k")),
    "concurrency": ("Concurrency", ("C1", "C2", "C3")),
}
FILE_SIZES = ("small", "medium", "large")   # values not fixed yet (plan D56)

# Reference categorical palette of the dataviz skill (validated: lightness, chroma, CVD
# separation). Three slots are below 3:1 against white, so identity is never colour alone:
# every series also has its own marker or hatch and a legend.
SERIES = ("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17")
MARKERS = ("o", "s", "^", "D", "v", "P")
BACKENDS = {"memory": ("In-memory (reference)", SERIES[2], ""),
            "postgres": ("PostgreSQL", SERIES[1], "////"),
            "triplestore": ("Triplestore (Fuseki, TDB2)", SERIES[0], "....")}
INK, MUTED, GRID = "#191919", "#666666", "#e4e3df"
POW2_TICKS = (0.25, 0.5, 1, 2, 4, 8, 16, 32)
DECADE_TICKS = (0.1, 1, 10, 100, 1000, 10000, 100000)

plt.rcParams.update({
    "font.size": 7.5, "axes.titlesize": 8, "axes.labelsize": 7.5, "legend.fontsize": 7,
    "xtick.labelsize": 6.5, "ytick.labelsize": 6.5, "hatch.linewidth": 0.5,
    "svg.fonttype": "none",            # SVG keeps text as text
    "pdf.fonttype": 42, "ps.fonttype": 42,   # embed TrueType fonts in the PDF
})
TEXT_WIDTH_IN = 4.8                    # LNCS text block is 12.2 cm wide


def read_csv(path: Path | None, required: set[str], numeric: tuple[str, ...]) -> list[dict]:
    if path is None:
        return []
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    missing = required - set(rows[0] if rows else required)
    if missing:
        sys.exit(f"{path}: missing columns {sorted(missing)}")
    for r in rows:
        for k in numeric:
            r[k] = float(r[k])
    return rows


def log_limits(values: list[float], default: tuple[float, float]) -> tuple[float, float]:
    lo, hi = default
    if values:
        lo, hi = min(lo, min(values)), max(hi, max(values))
    return lo / 1.25, hi * 1.25


def style(ax, ylim: tuple[float, float], empty: bool) -> None:
    ax.set_yscale("log")
    ax.set_ylim(*ylim)
    # Powers of two for ratios (narrow range), decades for times (wide range).
    pool = DECADE_TICKS if ylim[1] / ylim[0] > 100 else POW2_TICKS
    ticks = [t for t in pool if ylim[0] <= t <= ylim[1]]
    ax.yaxis.set_major_locator(FixedLocator(ticks))
    ax.yaxis.set_minor_locator(NullLocator())
    ax.set_yticklabels([f"{t:g}" for t in ticks])
    ax.grid(axis="y", color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(MUTED)
        ax.spines[side].set_linewidth(0.6)
    ax.tick_params(colors=MUTED, width=0.6, length=2.5)
    if empty:
        ax.text(0.5, 0.78, "no data yet", transform=ax.transAxes, ha="center",
                color=MUTED, alpha=0.7, fontsize=7)


def boxes(ax, groups: list[list[float]], positions: list[float], backend: str,
          width: float) -> None:
    """One box per group; whiskers at 1.5 IQR, outliers as small dots."""
    _, colour, hatch = BACKENDS[backend]
    keep = [(g, p) for g, p in zip(groups, positions) if g]
    if not keep:
        return
    bp = ax.boxplot([g for g, _ in keep], positions=[p for _, p in keep], widths=width,
                    patch_artist=True, manage_ticks=False, zorder=3,
                    medianprops={"color": INK, "linewidth": 0.9},
                    whiskerprops={"color": colour, "linewidth": 0.7},
                    capprops={"color": colour, "linewidth": 0.7},
                    flierprops={"marker": ".", "markersize": 1.5, "markeredgecolor": colour,
                                "alpha": 0.5})
    for patch in bp["boxes"]:
        patch.set(facecolor=colour + "59", edgecolor=colour, linewidth=0.7, hatch=hatch)


def backend_legend() -> list:
    return [Patch(facecolor=c + "59", edgecolor=c, hatch=h, linewidth=0.7, label=n)
            for n, c, h in BACKENDS.values()]


def figure1(rows: list[dict], out: Path, formats: list[str]) -> None:
    fig, axes = plt.subplots(2, 3, figsize=(TEXT_WIDTH_IN, 3.9), sharey=True)
    ylim = log_limits([r["latency_ms"] for r in rows], (1, 1000))
    width = 0.24
    for ax, (entity, ops) in zip(axes.flat, ENTITIES.items()):
        mine = [r for r in rows if r["entity"] == entity]
        style(ax, ylim, not mine)
        for i, backend in enumerate(BACKENDS):
            groups = [[r["latency_ms"] for r in mine
                       if r["operation"] == op and r["backend"] == backend] for op in ops]
            boxes(ax, groups, [k + (i - 1) * (width + 0.03) for k in range(len(ops))],
                  backend, width)
        ax.set_xticks(range(len(ops)), ops, rotation=40, ha="right", rotation_mode="anchor")
        ax.set_xlim(-0.6, len(ops) - 0.4)
        ax.set_title(entity, color=INK, loc="left")
    for ax in axes[:, 0]:
        ax.set_ylabel("end-to-end latency (ms)", color=MUTED)
    fig.legend(handles=backend_legend(), loc="upper center", ncol=3, frameon=False,
               bbox_to_anchor=(0.5, 1.0))
    fig.tight_layout(rect=(0, 0, 1, 0.94), h_pad=1.0, w_pad=0.6)
    save(fig, out / "fig1_latency", formats)


def figure2(rows: list[dict], out: Path, formats: list[str]) -> None:
    fig, axes = plt.subplots(1, 3, figsize=(TEXT_WIDTH_IN, 2.5), sharey=True)
    ylim = log_limits([r["ratio"] for r in rows], (0.5, 4))
    names = list(ENTITIES)
    for ax, (factor, (title, levels)) in zip(axes, FACTORS.items()):
        mine = [r for r in rows if r["factor"] == factor]
        style(ax, ylim, not mine)
        ax.axhline(1, color=INK, linewidth=0.8, linestyle=(0, (4, 3)), zorder=2)
        for e, entity in enumerate(names):
            pts = sorted((int(r["level"]), r["ratio"]) for r in mine if r["entity"] == entity)
            dx = (e - (len(names) - 1) / 2) * 0.07
            if pts:
                ax.plot([lv - 1 + dx for lv, _ in pts], [v for _, v in pts], color=SERIES[e],
                        marker=MARKERS[e], markersize=3.6, markeredgecolor="white",
                        markeredgewidth=0.5, linewidth=1, zorder=3)
        ax.set_xticks(range(3), levels)
        ax.set_xlim(-0.5, 2.5)
        ax.set_title(title, color=INK, loc="left")
    axes[0].set_ylabel("triplestore / PostgreSQL\n(ratio of medians)", color=MUTED)
    handles = [Line2D([], [], color=SERIES[e], marker=MARKERS[e], markersize=4, linewidth=1,
                      label=n) for e, n in enumerate(names)]
    handles.append(Line2D([], [], color=INK, linewidth=0.8, linestyle=(0, (4, 3)),
                          label="equal latency (= 1)"))
    fig.legend(handles=handles, loc="upper center", ncol=4, frameon=False,
               bbox_to_anchor=(0.5, 1.02))
    fig.text(0.01, 0.01, "Population: catalogue entities (top) / negotiations and transfers "
             "(bottom). Other factors at their base level.", color=MUTED, fontsize=6)
    fig.tight_layout(rect=(0, 0.04, 1, 0.80), w_pad=0.6)
    save(fig, out / "fig2_factor_effects", formats)


def figure3(rows: list[dict], out: Path, formats: list[str]) -> None:
    fig, ax = plt.subplots(figsize=(TEXT_WIDTH_IN * 0.6, 2.2))
    ylim = log_limits([r["duration_ms"] for r in rows], (10, 10000))
    style(ax, ylim, not rows)
    width = 0.24
    for i, backend in enumerate(BACKENDS):
        groups = [[r["duration_ms"] for r in rows
                   if int(r["size"]) == s + 1 and r["backend"] == backend]
                  for s in range(len(FILE_SIZES))]
        boxes(ax, groups, [s + (i - 1) * (width + 0.03) for s in range(len(FILE_SIZES))],
              backend, width)
    ax.set_xticks(range(len(FILE_SIZES)), FILE_SIZES)
    ax.set_xlim(-0.6, len(FILE_SIZES) - 0.4)
    ax.set_xlabel("file size", color=MUTED)
    ax.set_ylabel("transfer duration (ms)", color=MUTED)
    fig.legend(handles=backend_legend(), loc="upper center", ncol=2, frameon=False,
               bbox_to_anchor=(0.5, 1.04))
    fig.tight_layout(rect=(0, 0, 1, 0.82))
    save(fig, out / "fig3_transfer_control", formats)


def save(fig, stem: Path, formats: list[str]) -> None:
    for fmt in formats:
        fig.savefig(stem.with_suffix(f".{fmt}"), bbox_inches="tight", pad_inches=0.02)
        print(stem.with_suffix(f".{fmt}"))
    plt.close(fig)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--out", type=Path, required=True, help="output directory")
    p.add_argument("--fig1", type=Path, help="CSV for Figure 1 (omit for an empty frame)")
    p.add_argument("--fig2", type=Path, help="CSV for Figure 2 (omit for an empty frame)")
    p.add_argument("--fig3", type=Path, help="CSV for Figure 3 (omit for an empty frame)")
    p.add_argument("--formats", nargs="+", default=["svg", "pdf"], choices=["svg", "pdf", "png"])
    a = p.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    figure1(read_csv(a.fig1, {"entity", "operation", "backend", "latency_ms"},
                     ("latency_ms",)), a.out, a.formats)
    figure2(read_csv(a.fig2, {"factor", "level", "entity", "ratio"}, ("ratio",)),
            a.out, a.formats)
    figure3(read_csv(a.fig3, {"size", "backend", "duration_ms"}, ("duration_ms",)),
            a.out, a.formats)
    return 0


if __name__ == "__main__":
    sys.exit(main())
