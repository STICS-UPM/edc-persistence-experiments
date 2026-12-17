#!/usr/bin/env python3
"""Draw the candidate figures of the paper's temporary appendix from the raw measurements.

  python3 analysis/appendix_figures.py experiments <out-dir>

Reads the same blocks as analysis/paper_tables.py (experiments/main for the three back-ends,
experiments/local/main for TriplEDC with the RDF layout) and writes one PDF per figure.
The figures are candidates for review: none is cited in the body of the paper yet.

  box_L{1,2,3}.pdf      latency of every measured request per pair, base size and one client
  latency_L1_L3.pdf     median latency per pair, three back-ends, L1 and L3 (replaces Table 4, D111)
  ratio_pairs.pdf       Triplestore/PostgreSQL and Triplestore (RDF)/PostgreSQL median ratio per pair
  population.pdf        median latency vs population level for the nine whole-graph pairs
  concurrency.pdf       median latency factor vs clients, per back-end (median and IQR over pairs)
  size.pdf              median latency factor vs entity size, per back-end
  rdf_speedup.pdf       JSON layout / RDF layout latency per pair at L1 and L2 (L3 not drawn)
  cpu.pdf               CPU time per request of connector and database, per back-end and level
  contention.pdf        Fuseki time of reads and updates by overlapping lease updates
  disk_load.pdf         database size and population loading time

Colors (validated with the dataviz palette checker, all pairs, light mode): Baseline #E69F00,
PostgreSQL #0072B2, Triplestore #D55E00, Triplestore (RDF) #009E73; every figure also has a
legend or direct labels, so identity never depends on color alone.
"""

from __future__ import annotations

import csv
import re
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402

sys.path.insert(0, str(Path(__file__).parent))
import paper_tables as pt  # noqa: E402

ORDER = ("memory", "postgres", "triplestore", pt.RDF)
COLOR = {"memory": "#E69F00", "postgres": "#0072B2", "triplestore": "#D55E00", pt.RDF: "#009E73"}
HATCH = {"memory": "", "postgres": "//", "triplestore": "..", pt.RDF: "xx"}
NAME = pt.SHORT
ENT = dict(pt.ENTITIES)
# Pair order of Table 4 (paper_figures.ENTITIES), as the data names them.
PAIRS = [
    ("asset", ("create", "read", "update", "delete", "list")),
    ("policy", ("create", "read", "update", "delete", "list")),
    ("contract-definition", ("create", "read", "update", "delete", "list")),
    ("negotiation", ("initiate", "read", "list", "terminate", "delete")),
    ("agreement", ("read", "list", "read-negotiation")),
    ("transfer", ("initiate", "read", "list", "terminate", "suspend", "resume", "deprovision")),
]
WHOLE_GRAPH = ["asset_list", "policy_list", "contract-definition_list", "negotiation_list",
               "agreement_list", "transfer_list", "asset_delete", "policy_delete",
               "agreement_read-negotiation"]

plt.rcParams.update({"font.size": 8, "axes.titlesize": 8, "axes.labelsize": 8, "legend.fontsize": 7,
                     "xtick.labelsize": 7, "ytick.labelsize": 7, "axes.spines.top": False,
                     "axes.spines.right": False, "axes.grid": True, "grid.color": "#dddddd",
                     "grid.linewidth": 0.4, "axes.axisbelow": True, "pdf.fonttype": 42})


def legend_handles(backends):
    return [Patch(facecolor=COLOR[b], edgecolor="black", linewidth=0.3, hatch=HATCH[b], label=NAME[b])
            for b in backends]


def samples(blocks, level, size="S2", conc=1):
    """(backend, pair) -> latencies of every successful measured request, both stacks pooled."""
    out = defaultdict(list)
    for m in blocks:
        if m.get("median") is None or m["level"] != level or m["size"] != size or m["concurrency"] != conc:
            continue
        jtl = None
        for root in (RESULTS / "main", RESULTS / "local" / "main"):
            p = root / m["run"] / f"{m['entity']}_{m['operation']}_{m['size']}_c{m['concurrency']}" / "requests.jtl"
            if p.exists():
                jtl = p
                break
        if jtl is None:
            continue
        rows = list(csv.DictReader(jtl.open()))[m["warmup"]:]
        out[(m["backend"], f"{m['entity']}_{m['operation']}")] += [int(r["elapsed"]) for r in rows
                                                                    if r["success"] == "true"]
    return out


def box_figure(blocks, level, path):
    data = samples(blocks, level)
    backends = [b for b in ORDER if any(k[0] == b for k in data)]
    fig, axes = plt.subplots(2, 3, figsize=(7.2, 5.0), sharey=True)
    for ax, (ent, ops) in zip(axes.flat, PAIRS):
        w = 0.8 / len(backends)
        for j, b in enumerate(backends):
            vals = [data.get((b, f"{ent}_{op}"), []) for op in ops]
            pos = [i + (j - (len(backends) - 1) / 2) * w for i in range(len(ops))]
            keep = [(p, v) for p, v in zip(pos, vals) if v]
            if not keep:
                continue
            bp = ax.boxplot([v for _, v in keep], positions=[p for p, _ in keep], widths=w * 0.85,
                            whis=(5, 95), showfliers=False, patch_artist=True,
                            medianprops={"color": "black", "linewidth": 0.8},
                            boxprops={"linewidth": 0.4}, whiskerprops={"linewidth": 0.4},
                            capprops={"linewidth": 0.4})
            for patch in bp["boxes"]:
                patch.set_facecolor(COLOR[b])
                patch.set_hatch(HATCH[b])
        ax.set_yscale("log")
        ax.set_xticks(range(len(ops)))
        ax.set_xticklabels([o.replace("read-negotiation", "read neg.") for o in ops], rotation=35, ha="right")
        ax.set_title(ENT[ent])
        ax.grid(axis="x", visible=False)
    for ax in axes[:, 0]:
        ax.set_ylabel("Latency (ms, log)")
    fig.legend(handles=legend_handles(backends), loc="upper center", ncol=len(backends), frameon=False)
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    fig.savefig(path)
    plt.close(fig)


def ratio_figure(cells, path):
    labels = [f"{ENT[e]} {o}".replace("read-negotiation", "read neg.") for e, ops in PAIRS for o in ops]
    keys = [f"{e}_{o}" for e, ops in PAIRS for o in ops]
    series = [("triplestore", 1, "o"), ("triplestore", 2, "s"), ("triplestore", 3, "^"),
              (pt.RDF, 1, "o"), (pt.RDF, 2, "s")]
    fig, ax = plt.subplots(figsize=(7.2, 5.2))
    for b, lvl, mk in series:
        xs, ys = [], []
        for i, k in enumerate(keys):
            t = pt.mean_cell(cells, b, k, "S2", lvl, 1)
            p = pt.mean_cell(cells, "postgres", k, "S2", lvl, 1)
            if t and p:
                xs.append(t / p)
                ys.append(i + (0.18 if b == pt.RDF else -0.18))
        ax.scatter(xs, ys, marker=mk, s=16, color=COLOR[b], edgecolor="black", linewidth=0.3,
                   label=f"{NAME[b]}, L{lvl}", zorder=3)
    ax.axvline(1, color="black", linewidth=0.6)
    ax.set_xscale("log")
    ax.set_yticks(range(len(keys)))
    ax.set_yticklabels(labels)
    ax.invert_yaxis()
    ax.set_xlabel("Median latency / PostgreSQL median latency (log); S2, one client")
    ax.legend(loc="lower right", frameon=False)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def population_figure(cells, path):
    fig, axes = plt.subplots(3, 3, figsize=(7.2, 4.6), sharex=True)
    for ax, k in zip(axes.flat, WHOLE_GRAPH):
        for b in ORDER:
            pts = [(lvl, pt.mean_cell(cells, b, k, "S2", lvl, 1)) for lvl in (1, 2, 3)]
            pts = [(x, y) for x, y in pts if y]
            if pts:
                ax.plot(*zip(*pts), marker="o", markersize=3.5, linewidth=1.2, color=COLOR[b], label=NAME[b])
        e, o = k.split("_", 1)
        ax.set_title(f"{ENT[e]} {o}".replace("read-negotiation", "read negotiation"))
        ax.set_yscale("log")
        ax.set_xticks([1, 2, 3])
        ax.set_xticklabels(["L1", "L2", "L3"])
    axes[1, 0].set_ylabel("Median latency (ms, log scale)")  # one label: three overlap at this height
    h, l = axes.flat[0].get_legend_handles_labels()
    fig.legend(h, l, loc="upper center", ncol=4, frameon=False)
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    fig.savefig(path)
    plt.close(fig)


def factor_figure(cells, levels, xlabels, xlabel, path, base_idx=0):
    """levels: list of (size, level, conc); factor of each pair = cell / base cell."""
    fig, ax = plt.subplots(figsize=(4.6, 3.0))
    keys = [f"{e}_{o}" for e, ops in PAIRS for o in ops]
    for b in ORDER:
        meds, lo, hi, xs = [], [], [], []
        for i, lv in enumerate(levels):
            f = []
            for k in keys:
                base = pt.mean_cell(cells, b, k, *levels[base_idx])
                v = pt.mean_cell(cells, b, k, *lv)
                if base and v:
                    f.append(v / base)
            if len(f) >= 2:
                q = st.quantiles(f, n=4)
                xs.append(i)
                meds.append(st.median(f))
                lo.append(q[0])
                hi.append(q[2])
        if xs:
            ax.plot(xs, meds, marker="o", markersize=3.5, color=COLOR[b], label=NAME[b])
            ax.fill_between(xs, lo, hi, color=COLOR[b], alpha=0.15, linewidth=0)
            ax.annotate(f"{meds[-1]:.2f}", (xs[-1], meds[-1]), xytext=(4, 0), textcoords="offset points",
                        fontsize=6, va="center")
    ax.set_yscale("log")
    ax.set_xticks(range(len(levels)))
    ax.set_xticklabels(xlabels)
    ax.set_xlabel(xlabel)
    ax.set_ylabel("Latency factor vs. base (log)\nmedian and IQR over pairs")
    ax.legend(frameon=False)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def rdf_speedup_figure(cells, path):
    keys = [f"{e}_{o}" for e, ops in PAIRS for o in ops]
    labels = [f"{ENT[e]} {o}".replace("read-negotiation", "read neg.") for e, ops in PAIRS for o in ops]
    fig, ax = plt.subplots(figsize=(7.2, 5.0))
    for lvl, mk, dy in ((1, "o", -0.18), (2, "s", 0.18)):
        xs, ys = [], []
        for i, k in enumerate(keys):
            j = pt.mean_cell(cells, "triplestore", k, "S2", lvl, 1)
            r = pt.mean_cell(cells, pt.RDF, k, "S2", lvl, 1)
            if j and r:
                xs.append(j / r)
                ys.append(i + dy)
        ax.scatter(xs, ys, marker=mk, s=16, color=COLOR[pt.RDF] if lvl == 2 else "white",
                   edgecolor=COLOR[pt.RDF], linewidth=0.8, label=f"L{lvl}", zorder=3)
    for i, k in enumerate(keys):
        if k in pt.PAGED or k in pt.FILTERED:
            ax.axhspan(i - 0.5, i + 0.5, color="#eeeeee", zorder=0)
    ax.axvline(1, color="black", linewidth=0.6)
    ax.set_xscale("log")
    ax.set_yticks(range(len(keys)))
    ax.set_yticklabels(labels)
    ax.invert_yaxis()
    ax.set_xlabel("Speed-up of the RDF layout: JSON-layout median / RDF-layout median (log); S2, one client")
    ax.legend(title="Level", loc="lower right", frameon=False)
    ax.text(0.99, 0.01, "shaded: queries translated to SPARQL", transform=ax.transAxes, ha="right",
            va="bottom", fontsize=6)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def cpu_figure(blocks, rdf_blocks, path):
    """CPU ms per request per pair (connector, database), S2, one client, both stacks pooled."""
    vals = defaultdict(list)   # (b, level, label) -> [ms per request per pair]
    by_run = defaultdict(list)
    for m in list(blocks) + [x for x in rdf_blocks if x["backend"] == pt.RDF]:
        if m.get("median") is not None and m["size"] == "S2" and m["concurrency"] == 1:
            by_run[m["run"]].append(m)
    all_runs = list(pt.runs(RESULTS / "main")) + list(pt.runs(RESULTS / "local" / "main", pt.RUN_RDF))
    for d, b, level, _ in all_runs:
        res = d / "resources.csv"
        if not res.exists():
            continue
        s = pt.Samples(res)
        for label in ("consumer", "db"):
            for m in by_run[d.name]:
                c = s.cpu_s(label, m["jmeter_start"], m["jmeter_end"])
                n = m.get("requests") or (m["warmup"] + m["measured"])
                if c is not None and n:
                    vals[(b, level, label)].append(1000 * c / n)
    fig, axes = plt.subplots(1, 2, figsize=(7.2, 3.0), sharey=True)
    for ax, label, title in zip(axes, ("consumer", "db"), ("Connector", "Database")):
        groups, pos, cols, hat, ticks = [], [], [], [], []
        x = 0
        for level in (1, 2, 3):
            start = x
            for b in ORDER:
                if b == "memory" and label == "db":
                    continue
                v = vals.get((b, level, label))
                if v:
                    groups.append(v)
                    pos.append(x)
                    cols.append(COLOR[b])
                    hat.append(HATCH[b])
                    x += 1
            ticks.append(((start + x - 1) / 2, f"L{level}"))
            x += 0.8
        bp = ax.boxplot(groups, positions=pos, widths=0.75, whis=(5, 95), showfliers=False, patch_artist=True,
                        medianprops={"color": "black", "linewidth": 0.8}, boxprops={"linewidth": 0.4},
                        whiskerprops={"linewidth": 0.4}, capprops={"linewidth": 0.4})
        for p, c, h in zip(bp["boxes"], cols, hat):
            p.set_facecolor(c)
            p.set_hatch(h)
        ax.set_yscale("log")
        ax.set_xticks([t for t, _ in ticks])
        ax.set_xticklabels([l for _, l in ticks])
        ax.set_title(title)
        ax.grid(axis="x", visible=False)
    axes[0].set_ylabel("CPU time per request (ms, log)\ndistribution over pairs")
    fig.legend(handles=legend_handles(ORDER), loc="upper center", ncol=4, frameon=False)
    fig.tight_layout(rect=(0, 0, 1, 0.9))
    fig.savefig(path)
    plt.close(fig)


def contention_figure(path):
    f = Path(__file__).parent / "exploration" / "edr_overlap_split_L2_stack1.txt"
    data = defaultdict(dict)
    kind = None
    for line in f.read_text().splitlines():
        if not line.startswith(" "):
            kind = line.strip()
            continue
        m = re.search(r"overlapping (\S+)\s+EDR scan (\w+)\s+n=\s*(\d+)\s+median\s+([\d.]+)", line)
        if m:
            data[kind][(m.group(1), m.group(2))] = (int(m.group(3)), float(m.group(4)))
    fig, axes = plt.subplots(1, 2, figsize=(7.2, 2.6))
    cats = ["0", "1", "2", "3+"]
    for ax, kind, title in zip(axes, ("read by id", "request UPDATE"),
                               ("Read by identifier (SPARQL query)", "Request's own update")):
        for j, (scan, shade, h) in enumerate((("no", COLOR["triplestore"], ""), ("yes", "#F2B38C", "//"))):
            xs = [i + (j - 0.5) * 0.38 for i in range(len(cats))]
            ys = [data[kind].get((c, scan), (0, 0))[1] for c in cats]
            bars = ax.bar(xs, ys, width=0.36, color=shade, hatch=h, edgecolor="white", linewidth=0.6,
                          label="no EDR lookup running" if scan == "no" else "EDR lookup running")
            for x, y in zip(xs, ys):
                ax.text(x, y, f"{y:g}", ha="center", va="bottom", fontsize=6)
        ax.set_xticks(range(len(cats)))
        ax.set_xticklabels(cats)
        ax.set_xlabel("Lease updates overlapping the call")
        ax.set_title(title)
        ax.grid(axis="x", visible=False)
    axes[0].set_ylabel("Median time on Fuseki (ms)")
    axes[1].legend(frameon=False, loc="upper left")
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def disk_load_figure(path):
    """Database size after compaction and population loading time (same sources as Table 5)."""
    import json
    disk, load = {}, defaultdict(list)
    for b in ("postgres", "triplestore", pt.RDF):
        for level in (1, 2, 3):
            f = (RESULTS / "local" if b == pt.RDF else RESULTS) / "snapshots" / f"{b}_L{level}" / "snapshot.json"
            if f.exists():
                disk[(b, level)] = json.loads(f.read_text())["files"]["db"]["bytes"] / 2**20
    tot = defaultdict(float)
    for r in csv.DictReader((Path(__file__).parent / "exploration" / "load_throughput.csv").open()):
        tot[(r["backend"], int(r["level"]), r["stack"])] += float(r["elapsed_s"])
    for (b, level, _), v in tot.items():
        load[(b, level)].append(v / 3600)
    for level in (1, 2):
        man = sorted((RESULTS / "local" / "loads" / f"{pt.RDF}_L{level}").glob("20*_*.json"))
        if man:
            load[(pt.RDF, level)].append(sum(json.loads(f.read_text()).get("elapsed_s") or 0 for f in man) / 3600)
    fig, axes = plt.subplots(1, 2, figsize=(7.2, 2.8))
    bars(axes[0], [(l, [(b, disk.get((b, l))) for b in ("postgres", "triplestore", pt.RDF)]) for l in (1, 2, 3)],
         "MiB (log)", "Database size after compaction", lambda v: f"{v:,.0f}")
    bars(axes[1], [(l, [(b, st.mean(load[(b, l)]) if load.get((b, l)) else None) for b in ORDER])
                   for l in (1, 2, 3)], "Hours (log)", "Loading the population", lambda v: f"{v:.2f}")
    fig.legend(handles=legend_handles(ORDER), loc="upper center", ncol=4, frameon=False)
    fig.tight_layout(rect=(0, 0, 1, 0.88))
    fig.savefig(path)
    plt.close(fig)


def bars(ax, groups, ylabel, title, fmt):
    x = 0
    ticks = []
    for level, items in groups:
        start = x
        for b, v in items:
            if v is None:
                continue
            ax.bar(x, v, width=0.8, color=COLOR[b], hatch=HATCH[b], edgecolor="white", linewidth=0.6)
            ax.text(x, v, fmt(v), ha="center", va="bottom", fontsize=6)
            x += 1
        ticks.append(((start + x - 1) / 2, f"L{level}"))
        x += 0.8
    ax.set_yscale("log")
    ax.set_xticks([t for t, _ in ticks])
    ax.set_xticklabels([l for _, l in ticks])
    ax.set_ylabel(ylabel)
    ax.set_title(title)
    ax.grid(axis="x", visible=False)


def latency_figure(cells, path):
    """Median latency per pair for Baseline, PostgreSQL and Triplestore at L1 (filled) and L3 (hollow).

    Replaces Table 4 of the paper (plan D111): one row per pair, the three back-ends side by side
    with their own marker shape, log x axis. A missing point means no successful request."""
    from matplotlib.lines import Line2D
    labels = [f"{ENT[e]} {o}".replace("read-negotiation", "read neg.") for e, ops in PAIRS for o in ops]
    keys = [f"{e}_{o}" for e, ops in PAIRS for o in ops]
    backends = ("memory", "postgres", "triplestore")
    marker = {"memory": "o", "postgres": "s", "triplestore": "^"}
    offset = {"memory": -0.22, "postgres": 0.0, "triplestore": 0.22}
    fig, ax = plt.subplots(figsize=(4.8, 3.7))
    for b in backends:
        for lvl in (1, 3):
            xs, ys = [], []
            for i, k in enumerate(keys):
                v = pt.mean_cell(cells, b, k, "S2", lvl, 1)
                if v:
                    xs.append(v)
                    ys.append(i + offset[b])
            ax.scatter(xs, ys, marker=marker[b], s=15, linewidth=0.8, zorder=3,
                       facecolor=COLOR[b] if lvl == 1 else "white", edgecolor=COLOR[b])
    for i in range(len(keys)):
        if i % 2 == 0:
            ax.axhspan(i - 0.5, i + 0.5, color="#f3f3f3", zorder=0, linewidth=0)
    ax.set_xscale("log")
    ax.set_yticks(range(len(keys)))
    ax.set_yticklabels(labels)
    ax.set_ylim(len(keys) - 0.5, -0.5)
    ax.grid(axis="y", visible=False)
    ax.set_xlabel("Median end-to-end latency (ms, log scale); S2, one client")
    handles = [Line2D([], [], linestyle="none", marker=marker[b], markersize=5, markerfacecolor=COLOR[b],
                      markeredgecolor=COLOR[b], label=NAME[b]) for b in backends]
    handles += [Line2D([], [], linestyle="none", marker="o", markersize=5, markerfacecolor="#555555",
                       markeredgecolor="#555555", label="L1 (100)"),
                Line2D([], [], linestyle="none", marker="o", markersize=5, markerfacecolor="white",
                       markeredgecolor="#555555", label="L3 (100,000)")]
    ax.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.38, 1.08), ncol=5, frameon=False,
              handletextpad=0.2, columnspacing=0.8)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def main() -> int:
    global RESULTS, OUT
    RESULTS, OUT = Path(sys.argv[1]), Path(sys.argv[2])
    OUT.mkdir(parents=True, exist_ok=True)
    blocks = pt.load_blocks(RESULTS / "main")
    rdf_blocks = blocks + pt.load_blocks(RESULTS / "local" / "main", pt.RUN_RDF)
    cells = pt.cell_medians(rdf_blocks)
    for lvl in (1, 2, 3):
        box_figure(rdf_blocks, lvl, OUT / f"box_L{lvl}.pdf")
    ratio_figure(cells, OUT / "ratio_pairs.pdf")
    latency_figure(cells, OUT / "latency_L1_L3.pdf")
    population_figure(cells, OUT / "population.pdf")
    factor_figure(cells, [("S2", 2, 1), ("S2", 2, 8), ("S2", 2, 32)], ["1", "8", "32"],
                  "Concurrent clients (S2, L2)", OUT / "concurrency.pdf")
    factor_figure(cells, [("S1", 2, 1), ("S2", 2, 1), ("S4", 2, 1)], ["S1", "S2", "S3"],
                  "Entity size (L2, one client)", OUT / "size.pdf", base_idx=1)
    rdf_speedup_figure(cells, OUT / "rdf_speedup.pdf")
    cpu_figure(blocks, rdf_blocks, OUT / "cpu.pdf")
    contention_figure(OUT / "contention.pdf")
    disk_load_figure(OUT / "disk_load.pdf")
    print("wrote", sorted(p.name for p in OUT.glob("*.pdf")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
