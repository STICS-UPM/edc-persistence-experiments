#!/usr/bin/env python3
"""Generate the LaTeX tables of the paper from the campaign results.

Writes one .tex file per table into OUT_DIR (the paper repository's tables/ folder), to be
included with \\input. Cells without data are printed as "--" (not measured yet) or with the
reason (OOM, n/m = not measured, see D88). Every table states its data status in a comment.

Tables
  latency.tex    Table 3, RQ1: median latency (ms), base configuration S2/c1, L1 and L3.
  factors.tex    effect of size and concurrency (median ratio over pairs); Table 6 of the paper.
  factors_population.tex  effect of population (median ratio over pairs); Table S16 of the supplement.
  resources.tex  RQ2: CPU per request, memory, database size, load time, energy (TBD).
  failures.tex   Negative results: blocks with failed or abandoned requests.
  rdf.tex        RDF approach of TriplEDC vs JSON approach and PostgreSQL, L2 S2, 1 and 32 clients.
  transfer.tex   Part C: transfer duration per back-end and payload (postponed, D88).

Conventions (same as plan/abstract_numbers.py)
  block latency  median of the successful measured requests (after the warm-up rows)
  cell latency   mean over stacks of the block medians
  ratios         per pair, then the median over pairs

Usage: python3 analysis/paper_tables.py RESULTS_DIR OUT_DIR
  RESULTS_DIR = experiments/ (contains main/, loads/, snapshots/)
"""
from __future__ import annotations

import argparse
import bisect
import csv
import json
import re
import statistics as st
from collections import defaultdict
from datetime import date
from pathlib import Path

BACKENDS = ("memory", "postgres", "triplestore")
# One name per back-end, used in every table and in the text (Sect. 5.2 defines them).
SHORT = {"memory": "Baseline", "postgres": "PostgreSQL", "triplestore": "Triplestore",
         "triplestore-rdf": "Triplestore (RDF)"}
# Shared caption sentence so every table defines the back-ends with the same words.
BACKEND_NOTE = (r"Baseline: EDC's in-memory stores; PostgreSQL: EDC's SQL stores on PostgreSQL; "
                r"Triplestore: TriplEDC with the JSON approach on Fuseki. ")
# Size levels as the paper names them (D94): the ~200 KB level is S4 in the code and data
# (bench/payloads.py SIZE_LEVELS) and S3 in the paper, where no intermediate level was measured.
PAPER_SIZE = {"S1": "S1", "S2": "S2", "S4": "S3"}
RUN = re.compile(r"^(memory|postgres|triplestore)_L([123])_stack([123])$")
# TriplEDC with the RDF layout (D92), measured after the campaign into experiments/local/main.
RUN_RDF = re.compile(r"^(triplestore-rdf)_L([12])_stack([123])$")
RDF = "triplestore-rdf"
# Pairs whose store query the RDF layout translates to SPARQL (RdfStores.java:15-20 and
# AbstractSparqlStore.pushedQuery, extension f492f32): lists by paging alone, the other three
# by an internal EDC criterion (agreement id, agreement asset id, access/contract policy id).
PAGED = {f"{e}_list" for e, _ in [("asset", 0), ("policy", 0), ("contract-definition", 0),
                                   ("negotiation", 0), ("agreement", 0), ("transfer", 0)]}
FILTERED = {"agreement_read-negotiation", "asset_delete", "policy_delete"}
ENTITIES = [("asset", "Asset"), ("policy", "Policy def."), ("contract-definition", "Contract def."),
            ("negotiation", "Negotiation"), ("agreement", "Agreement"), ("transfer", "Transfer")]
# RQ3 design (analysis/exploration/factor_effects.py): (size, level, concurrency), base first.
FACTORS = {
    "Entity size": [("S2", 2, 1), ("S1", 2, 1), ("S4", 2, 1)],
    "Concurrency": [("S2", 2, 1), ("S2", 2, 8), ("S2", 2, 32)],
    "Population": [("S2", 1, 1), ("S2", 2, 1), ("S2", 3, 1)],
}
LEVEL_LABEL = {1: "L1 (100)", 2: "L2 (10,000)", 3: "L3 (100,000)"}


def runs(main: Path, pattern=RUN):
    for d in sorted(main.iterdir()):
        m = pattern.match(d.name)
        if m and d.is_dir():
            yield d, m.group(1), int(m.group(2)), int(m.group(3))


def load_blocks(main: Path, pattern=RUN) -> list[dict]:
    """One dict per block: meta.json plus median and failure counts from requests.jtl."""
    out = []
    if not main.is_dir():
        return out
    for d, b, level, k in runs(main, pattern):
        for meta_path in sorted(d.glob("*/meta.json")):
            m = json.loads(meta_path.read_text())
            m.update(run=d.name, backend=b, level=level, stack=k)
            if "skipped" in m:
                m["median"] = None
                out.append(m)
                continue
            jtl = meta_path.parent / "requests.jtl"
            if not jtl.exists():
                continue
            rows = list(csv.DictReader(jtl.open()))[m["warmup"]:]
            ok = [int(r["elapsed"]) for r in rows if r["success"] == "true"]
            m["median"] = st.median(ok) if ok else None
            if len(ok) >= 2:
                q = st.quantiles(ok, n=100, method="inclusive")
                m["pct"] = {"p5": q[4], "p25": q[24], "p75": q[74], "p95": q[94], "p99": q[98],
                            "min": min(ok), "max": max(ok)}
            m["n_measured"] = len(rows)
            m["n_failed"] = len(rows) - len(ok)
            out.append(m)
    return out


def cell_medians(blocks):
    """(backend, pair, size, level, conc) -> {stack: median} for blocks with a median."""
    cells = defaultdict(dict)
    for m in blocks:
        if m.get("median") is not None:
            key = (m["backend"], f"{m['entity']}_{m['operation']}", m["size"], m["level"],
                   m["concurrency"])
            cells[key][m["stack"]] = m["median"]
    return cells


def mean_cell(cells, *key):
    v = cells.get(key)
    return st.mean(v.values()) if v else None


def fmt(v, digits=0):
    return "--" if v is None else f"{v:,.{digits}f}".replace(",", "{,}")


# ----------------------------------------------------------------------------- Table 3
def latency_table(blocks, cells) -> str:
    failed = {(m["backend"], f"{m['entity']}_{m['operation']}", m["level"])
              for m in blocks if m["size"] == "S2" and m["concurrency"] == 1
              and m.get("n_failed") and m.get("median") is not None}
    all_failed = {(m["backend"], f"{m['entity']}_{m['operation']}", m["level"])
                  for m in blocks if m["size"] == "S2" and m["concurrency"] == 1
                  and m.get("n_measured") and m.get("median") is None}
    stacks = {(m["backend"], m["level"]) for m in blocks}

    def c(b, pair, level):
        v = mean_cell(cells, b, pair, "S2", level, 1)
        if v is None:
            return "OOM" if (b, pair, level) in all_failed else "--"
        return fmt(v) + ("$^*$" if (b, pair, level) in failed else "")

    pairs = sorted({k[1] for k in cells})
    lines = []
    for ent, name in ENTITIES:
        ops = [p for p in pairs if p.split("_", 1)[0] == ent]
        for j, pair in enumerate(ops):
            ratios = []
            for level in (1, 3):
                pg = mean_cell(cells, "postgres", pair, "S2", level, 1)
                tri = mean_cell(cells, "triplestore", pair, "S2", level, 1)
                ratios.append(fmt(tri / pg, 1) if pg and tri else "--")
            lines.append(f"{name if j == 0 else ''} & {pair.split('_', 1)[1]} & "
                         + " & ".join(f"{c(b, pair, 1)} & {c(b, pair, 3)}" for b in BACKENDS)
                         + f" & {ratios[0]} & {ratios[1]}" + r" \\")
        lines.append(r"\midrule")
    n_stacks = {lvl: sorted({len({m['stack'] for m in blocks if m['backend'] == b and m['level'] == lvl})
                             for b in BACKENDS}) for lvl in (1, 3)}
    return "\n".join([
        f"% GENERATED by analysis/paper_tables.py on {date.today()} -- do not edit by hand.",
        f"% Stacks per back-end: L1 {n_stacks[1]}, L3 {n_stacks[3]}.",
        r"\begin{table}",
        r"\caption{End-to-end latency per entity--operation pair at the base configuration "
        r"(entity size S2, one client), at population levels L1 (100 catalog entities) and "
        r"L3 (100,000). Each value is the median latency of the measured requests of one stack, "
        r"averaged over stacks, in milliseconds. " + BACKEND_NOTE +
        r"Ratio: Triplestore latency divided by PostgreSQL latency at the same level. "
        r"$^*$: some requests failed; OOM: every request failed (connector heap exhausted); --: no Ratio, "
        r"since no Triplestore request succeeded}"
        r"\label{tab:latency}",
        r"\centering\scriptsize", r"\setlength{\tabcolsep}{4pt}",
        r"\begin{tabular}{@{}llrrrrrrrr@{}}", r"\toprule",
        r" & & \multicolumn{2}{c}{Baseline (ms)} & \multicolumn{2}{c}{PostgreSQL (ms)} & "
        r"\multicolumn{2}{c}{Triplestore (ms)} & \multicolumn{2}{c}{Ratio ($\times$)}\\",
        r"\cmidrule(lr){3-4}\cmidrule(lr){5-6}\cmidrule(lr){7-8}\cmidrule(l){9-10}",
        r"Entity & Operation & L1 & L3 & L1 & L3 & L1 & L3 & L1 & L3\\", r"\midrule",
        *lines[:-1], r"\bottomrule", r"\end{tabular}", r"\end{table}", ""])


# ----------------------------------------------------------------------------- RDF layout
def rdf_table(blocks, cells) -> str:
    """L2, S2: PostgreSQL, Triplestore (JSON approach) and Triplestore (RDF) at 1 and 32 clients."""
    failed = {(m["backend"], f"{m['entity']}_{m['operation']}", m["concurrency"])
              for m in blocks if m["size"] == "S2" and m["level"] == 2
              and m.get("n_failed") and m.get("median") is not None}
    backends = ("postgres", "triplestore", RDF)

    def c(b, pair, conc):
        v = mean_cell(cells, b, pair, "S2", 2, conc)
        return "--" if v is None else fmt(v) + ("$^*$" if (b, pair, conc) in failed else "")

    pairs = sorted({k[1] for k in cells if k[0] == RDF})
    lines = []
    for ent, name in ENTITIES:
        ops = [p for p in pairs if p.split("_", 1)[0] == ent]
        for j, pair in enumerate(ops):
            mark = r"$^\dagger$" if pair in PAGED else (r"$^\ddagger$" if pair in FILTERED else "")
            lines.append(f"{name if j == 0 else ''} & {pair.split('_', 1)[1]}{mark} & "
                         + " & ".join(c(b, pair, conc) for conc in (1, 32) for b in backends) + r" \\")
        lines.append(r"\midrule")
    n_stacks = {b: len({m["stack"] for m in blocks if m["backend"] == b and m["level"] == 2}) for b in backends}
    return "\n".join([
        f"% GENERATED by analysis/paper_tables.py on {date.today()} -- do not edit by hand.",
        f"% Stacks at L2: {n_stacks}. Triplestore (RDF): extension f492f32, experiments/local/main (D92, D93).",
        r"\begin{table}",
        r"\caption{End-to-end latency of the two approaches of TriplEDC at population level L2 (10,000 "
        r"catalog entities, 1,000 negotiations and transfers), entity size S2, with one and 32 "
        r"clients. Each value is the median latency of the measured requests of one stack, averaged "
        r"over stacks, in milliseconds. PostgreSQL: EDC's SQL stores; Triplestore: TriplEDC with the "
        r"JSON approach; Triplestore (RDF): TriplEDC with the RDF approach. "
        r"$^\dagger$: the RDF approach pages the query in SPARQL (no entity triples needed); "
        r"$^\ddagger$: the RDF approach evaluates the query's criterion on the entity triples. "
        r"$^*$: some requests failed}\label{tab:rdf}",
        r"\centering\scriptsize", r"\setlength{\tabcolsep}{4pt}",
        r"\begin{tabular}{@{}llrrrrrr@{}}", r"\toprule",
        r" & & \multicolumn{3}{c}{One client (ms)} & \multicolumn{3}{c}{32 clients (ms)}\\",
        r"\cmidrule(lr){3-5}\cmidrule(l){6-8}",
        # nested tabular: two-line header without extra packages, to fit the LNCS text width
        r"Entity & Operation" + r" & PostgreSQL & Triplestore & \begin{tabular}[b]{@{}r@{}}Triplestore\\(RDF)\end{tabular}" * 2 + r"\\",
        r"\midrule",
        *lines[:-1], r"\bottomrule", r"\end{tabular}", r"\end{table}", ""])


# ----------------------------------------------------------------------------- RQ3
def factors_table(cells, which=("Entity size", "Concurrency")) -> str:
    """Median effect of each factor level. The paper body shows size and concurrency (Table 6);
    the population rows go to the supplement (Table S16), since Fig. 5 shows the population (D111)."""
    pairs = sorted({k[1] for k in cells})
    rows = []
    population = which == ("Population",)
    for factor, levels in FACTORS.items():
        if factor not in which:
            continue
        base = levels[0]
        order = sorted(levels, key=lambda x: (x[0] if factor == "Entity size" else "", x[1], x[2]))
        for j, lv in enumerate(order):
            size, level, conc = lv
            label = {"Entity size": PAPER_SIZE[size], "Concurrency": f"{conc} client{'s' if conc > 1 else ''}",
                     "Population": LEVEL_LABEL[level]}[factor] + (" (base)" if lv == base else "")
            out = []
            for b in BACKENDS + (RDF,):
                r = [mean_cell(cells, b, p, *lv[:1], lv[1], lv[2]) / mean_cell(cells, b, p, base[0], base[1], base[2])
                     for p in pairs
                     if mean_cell(cells, b, p, size, level, conc) and mean_cell(cells, b, p, *base)]
                if b in ("triplestore", RDF) and (size == "S4" or (b == RDF and (size == "S1" or level == 3))):
                    out.append("n/m")
                else:
                    out.append(fmt(st.median(r), 2) + f" ({len(r)})" if r else "--")
            tp = [mean_cell(cells, "triplestore", p, size, level, conc) / mean_cell(cells, "postgres", p, size, level, conc)
                  for p in pairs if mean_cell(cells, "triplestore", p, size, level, conc)
                  and mean_cell(cells, "postgres", p, size, level, conc)]
            tp_s = "n/m" if size == "S4" else (f"{fmt(st.median(tp), 1)} ({fmt(min(tp), 1)}--{fmt(max(tp), 1)})" if tp else "--")
            rp = [mean_cell(cells, RDF, p, size, level, conc) / mean_cell(cells, "postgres", p, size, level, conc)
                  for p in pairs if mean_cell(cells, RDF, p, size, level, conc)
                  and mean_cell(cells, "postgres", p, size, level, conc)]
            rp_s = f"{fmt(st.median(rp), 1)} ({fmt(min(rp), 1)}--{fmt(max(rp), 1)})" if rp else "n/m"
            rows.append(f"{factor if j == 0 else ''} & {label} & " + " & ".join(out) + f" & {tp_s} & {rp_s}" + r" \\")
        rows.append(r"\midrule")
    return "\n".join([
        f"% GENERATED by analysis/paper_tables.py on {date.today()} -- do not edit by hand.",
        "% Ratio = latency at the level / latency at the base level, per pair; median over pairs",
        "% (number of pairs in brackets). Ratio = Triplestore/PostgreSQL per pair, median (range).",
        "% n/m: Triplestore S3 (S4 in the data) at L2 not measured (Fuseki OOM-killed in preparation, D88).",
        r"\begin{table}",
        (r"\caption{Effect of population on latency, from the base level L1 (S2, one client). Baseline, PostgreSQL "
         if population else
         r"\caption{Effect of entity size and concurrency on latency. One factor is "
         r"varied at a time from the base configuration (S2, one client, L2). Baseline, PostgreSQL ") +
        r"and Triplestore columns: for each pair, latency at the level divided by latency at the "
        r"base level of the same back-end; the table gives the median over pairs and, in brackets, "
        r"the number of pairs (1.00 = no change). Ratio columns: Triplestore and Triplestore (RDF) "
        r"latency divided by PostgreSQL latency at that level, median (min--max) over pairs. " + BACKEND_NOTE +
        r"Triplestore (RDF): TriplEDC with the RDF approach, measured at L1 and L2 with S2. " +
        r"n/m: not measured." + ("}\\label{tab:factors-population}" if population else
        r" Entity size is not varied for the six lists, which send no entity body}\label{tab:factors-effect}"),
        r"\centering\scriptsize", r"\setlength{\tabcolsep}{2.5pt}",
        r"\begin{tabular}{@{}llrrrrrr@{}}", r"\toprule",
        r" & & & & & Triplestore & \multicolumn{2}{c}{Ratio ($\times$)}\\",
        r"\cmidrule(l){7-8}",
        r"Factor & Level & Baseline & PostgreSQL & Triplestore & (RDF) & Triplestore & (RDF)\\", r"\midrule",
        *rows[:-1], r"\bottomrule", r"\end{tabular}", r"\end{table}", ""])


# ----------------------------------------------------------------------------- appendix
# Configurations of the full tables, in the order of the design (size, level, concurrency).
FULL_CONFIGS = [("S2", 1, 1), ("S1", 2, 1), ("S2", 2, 1), ("S4", 2, 1), ("S2", 2, 8), ("S2", 2, 32),
                ("S2", 3, 1)]


def full_table(blocks, backend) -> str:
    """Every measured cell of one back-end: distribution of the measured requests per stack,
    averaged over stacks (so the median column equals the value used in the other tables)."""
    by = defaultdict(list)
    for m in blocks:
        if m["backend"] == backend and m.get("n_measured"):
            by[(m["size"], m["level"], m["concurrency"], m["entity"], m["operation"])].append(m)
    order = {e: i for i, (e, _) in enumerate(ENTITIES)}
    names = dict(ENTITIES)
    lines, n_cells, n_req = [], 0, 0
    for size, level, conc in FULL_CONFIGS:
        keys = sorted((k for k in by if k[:3] == (size, level, conc)), key=lambda k: (order[k[3]], k[4]))
        if not keys:
            continue
        lines.append(r"\midrule" + "\n" + rf"\multicolumn{{15}}{{@{{}}l}}{{L{level}, "
                     rf"{PAPER_SIZE[size]}, {conc} client{'s' if conc > 1 else ''}}}\\")
        for k in keys:
            ms = sorted(by[k], key=lambda m: m["stack"])
            ok = [m for m in ms if m.get("median") is not None]
            n = sum(m["n_measured"] for m in ms)
            f = sum(m["n_failed"] for m in ms)
            n_cells += 1
            n_req += n
            def avg(key):
                v = [m["pct"][key] for m in ok if "pct" in m]
                return fmt(st.mean(v)) if v else "--"
            med = fmt(st.mean(m["median"] for m in ok)) if ok else "OOM"
            per = {m["stack"]: m["median"] for m in ok}
            measured = {m["stack"] for m in ms}
            sv = [fmt(per[i]) if i in per else ("--" if i in measured else "n/m") for i in (1, 2)]
            spread = fmt(max(per.values()) / min(per.values()), 2) if len(per) > 1 and min(per.values()) else "--"
            mx = max((m["pct"]["max"] for m in ok if "pct" in m), default=None)
            lines.append(f"{names[k[3]]} & {k[4]} & {len(ms)} & {n:,} & {f} & {avg('p5')} & {avg('p25')} & "
                         f"{med} & {avg('p75')} & {avg('p95')} & {avg('p99')} & {fmt(mx)} & "
                         f"{sv[0]} & {sv[1]} & {spread}".replace(",", "{,}").replace("{{,}}", "{,}") + r" \\")
    label = SHORT[backend]
    return "\n".join([
        f"% GENERATED by analysis/paper_tables.py on {date.today()} -- do not edit by hand.",
        f"% {n_cells} cells, {n_req} measured requests (warm-up excluded).",
        r"\begin{landscape}\begingroup\footnotesize\setlength{\tabcolsep}{3.5pt}",
        r"\setlength{\LTleft}{0pt}\setlength{\LTright}{0pt}",
        r"\begin{longtable}{@{\extracolsep{\fill}}llrrrrrrrrrrrrr@{}}",
        rf"\caption{{Full latency results of the {label} back-end, one row per entity--operation "
        r"pair and configuration (population level, entity size, clients). Stk: stacks measured; "
        r"Req.: measured requests over all stacks (warm-up excluded); Fail: failed requests. "
        r"p5--p99: percentiles of the latency of the successful measured requests of each stack, "
        r"averaged over stacks; Med.: the median, averaged over stacks, which is the value used in "
        r"the other tables; Max: highest latency of any stack. Stk1, Stk2: median of stack 1 and "
        r"stack 2; Max/min: highest divided by lowest stack median. All latencies in milliseconds. "
        r"OOM: every request failed (connector heap exhausted); --: no value, since no request "
        r"succeeded or, for Max/min, only one stack has a median; n/m: stack not measured}"
        rf"\label{{tab:full-{backend}}}\\",
        r"\toprule",
        r"Entity & Operation & Stk & Req. & Fail & p5 & p25 & Med. & p75 & p95 & p99 & Max & Stk1 & Stk2 & Max/min\\",
        r"\midrule\endfirsthead",
        rf"\multicolumn{{15}}{{@{{}}l}}{{Table~\ref{{tab:full-{backend}}} (continued)}}\\",
        r"\toprule",
        r"Entity & Operation & Stk & Req. & Fail & p5 & p25 & Med. & p75 & p95 & p99 & Max & Stk1 & Stk2 & Max/min\\",
        r"\midrule\endhead",
        r"\bottomrule\endfoot",
        *lines, r"\end{longtable}", r"\endgroup\end{landscape}", ""])


def volume_table(blocks, results: Path) -> str:
    """Size of the campaign per back-end and level: what was run and measured."""
    rows = []
    tot = defaultdict(float)
    for b in BACKENDS + (RDF,):
        for level in (1, 2, 3):
            ms = [m for m in blocks if m["backend"] == b and m["level"] == level and m.get("n_measured")]
            if not ms:
                continue
            stacks = sorted({m["stack"] for m in ms})
            meas = sum(m["n_measured"] for m in ms)
            warm = sum(m["warmup"] for m in ms)
            fail = sum(m["n_failed"] for m in ms)
            win = sum(m["jmeter_end"] - m["jmeter_start"] for m in ms) / 3600
            run_h = 0.0
            for k in stacks:
                mk = [m for m in ms if m["stack"] == k]
                run_h += (max(m["jmeter_end"] for m in mk) - min(m["jmeter_start"] for m in mk)) / 3600
            cfg = len({(m["size"], m["concurrency"]) for m in ms})
            pairs = len({(m["entity"], m["operation"]) for m in ms})
            for key, v in (("stacks", len(stacks)), ("blocks", len(ms)), ("warm", warm), ("meas", meas),
                           ("fail", fail), ("win", win), ("run", run_h)):
                tot[key] += v
            rows.append(f"{SHORT[b]} & L{level} & {len(stacks)} & {pairs} & {cfg} & {len(ms)} & {warm:,} & "
                        f"{meas:,} & {fail} & {win:.1f} & {run_h:.1f}".replace(",", "{,}") + r" \\")
    total = (f"Total & & {int(tot['stacks'])} & & & {int(tot['blocks']):,} & {int(tot['warm']):,} & "
             f"{int(tot['meas']):,} & {int(tot['fail'])} & {tot['win']:.1f} & {tot['run']:.1f}").replace(",", "{,}") + r" \\"
    return "\n".join([
        f"% GENERATED by analysis/paper_tables.py on {date.today()} -- do not edit by hand.",
        "% Blocks with measured requests in experiments/main (Baseline, PostgreSQL, Triplestore) and",
        "% experiments/local/main (Triplestore (RDF)). Window: sum of the JMeter windows of the blocks;",
        "% run: first block start to last block end per stack, summed over stacks (loading excluded).",
        r"\begin{table}",
        r"\caption{Size of the measurement campaign per back-end and population level. Stacks: "
        r"independent repetitions, each on a freshly restored database; Pairs: entity--operation "
        r"pairs; Configs: combinations of entity size and clients; Blocks: measured (pair, "
        r"configuration, stack) combinations; Warm-up and Measured: requests sent, warm-up "
        r"requests discarded; Failed: measured requests that failed; Window: time inside the "
        r"blocks' measurement windows, in hours; Run: elapsed time of the measurement runs, in "
        r"hours (population loading not included, see Table~\ref{tab:load} and Table~\ref{tab:resources} of the paper)}\label{tab:volume}",
        r"\centering\scriptsize", r"\setlength{\tabcolsep}{3pt}",
        r"\begin{tabular}{@{}llrrrrrrrrr@{}}", r"\toprule",
        r"Back-end & Level & Stacks & Pairs & Configs & Blocks & Warm-up & Measured & Failed & Window (h) & Run (h)\\",
        r"\midrule", *rows, r"\midrule", total, r"\bottomrule", r"\end{tabular}", r"\end{table}", ""])


# ----------------------------------------------------------------------------- analysis tables
EXPL = Path(__file__).parent / "exploration"
LOAD_ENT = [("asset", "Assets"), ("policy", "Policy def."), ("contract-definition", "Contract def."),
            ("negotiation", "Negotiations"), ("transfer", "Transfers")]


def load_table() -> str:
    """Loading rate of the background population (analysis/exploration/load_throughput.csv)."""
    rows = list(csv.DictReader((EXPL / "load_throughput.csv").open()))
    out = []
    for b in BACKENDS:
        for level in (1, 2, 3):
            rs = [r for r in rows if r["backend"] == b and r["level"] == str(level)]
            if not rs:
                continue
            cells = []
            for e, _ in LOAD_ENT:
                v = [float(r["per_s"]) for r in rs if r["entity"] == e]
                cells.append(fmt(st.mean(v), 2 if st.mean(v) < 10 else 1) if v else "--")
            n = {e: max(int(r["total"]) for r in rs if r["entity"] == e) for e, _ in LOAD_ENT
                 if any(r["entity"] == e for r in rs)}
            stacks = sorted({r["stack"] for r in rs})
            h = st.mean(sum(float(r["elapsed_s"]) for r in rs if r["stack"] == k) for k in stacks) / 3600
            tr = [float(re.match(r"([+-][\d.]+)%", r["chunk_trend"]).group(1)) for r in rs
                  if r["chunk_trend"] and re.match(r"[+-][\d.]+%", r["chunk_trend"])]
            trend = (f"${min(tr):+.1f}$ to ${max(tr):+.1f}$" if tr else "--")
            out.append(f"{SHORT[b]} & L{level} & {fmt(n.get('asset'))} & {fmt(n.get('negotiation'))} & "
                       + " & ".join(cells) + f" & {fmt(h, 2)} & {trend}" + r" \\")
    return "\n".join([
        f"% GENERATED by analysis/paper_tables.py on {date.today()} -- do not edit by hand.",
        "% Source: analysis/exploration/load_throughput.csv (load_throughput.py over experiments/loads).",
        r"\begin{table}",
        r"\caption{Loading of the background population through the Management API (8 parallel "
        r"workers; negotiations and transfers by real exchanges of the Dataspace Protocol, DSP). Catalog and Contracts: "
        r"entities of each catalog type, and negotiations and transfers, loaded at the level. "
        r"Rates in entities per second, mean over loader runs; Load: total loading time in hours; "
        r"Trend: change of the duration of a chunk from one chunk to the next, in \%, for the "
        r"chunked Triplestore loads (negative: chunks get faster; --: not applicable, load not chunked). " + BACKEND_NOTE +
        r"}\label{tab:load}",
        r"\centering\scriptsize", r"\setlength{\tabcolsep}{1.8pt}",
        r"\begin{tabular}{@{}llrrrrrrrrl@{}}", r"\toprule",
        r" & & & & \multicolumn{5}{c}{Rate (entities/s)} & & \\",
        r"\cmidrule(lr){5-9}",
        r"Back-end & Level & Catalog & Contracts & " + " & ".join(n for _, n in LOAD_ENT)
        + r" & Load (h) & Trend (\%)\\", r"\midrule", *out, r"\bottomrule", r"\end{tabular}",
        r"\end{table}", ""])


def replication_table(cells) -> str:
    """Agreement between the two stacks: highest / lowest stack median per configuration."""
    out = []
    for b in BACKENDS + (RDF,):
        for level in (1, 2, 3):
            q = []
            for k, v in cells.items():
                if k[0] == b and k[3] == level and len(v) >= 2 and min(v.values()) > 0:
                    q.append((max(v.values()) / min(v.values()), k))
            if not q:
                continue
            r = sorted(x for x, _ in q)
            worst = max(q)
            p90 = r[min(len(r) - 1, int(0.9 * len(r)))]
            out.append(f"{SHORT[b]} & L{level} & {len(r)} & {fmt(st.median(r), 2)} & {fmt(p90, 2)} & "
                       f"{100 * sum(x > 1.25 for x in r) / len(r):.0f} & {100 * sum(x > 2 for x in r) / len(r):.0f} & "
                       f"{fmt(worst[0], 1)} ({worst[1][1].replace('_', ' ')}, {PAPER_SIZE[worst[1][2]]}, "
                       f"c{worst[1][4]})" + r" \\")
    return "\n".join([
        f"% GENERATED by analysis/paper_tables.py on {date.today()} -- do not edit by hand.",
        r"\begin{table}",
        r"\caption{Agreement between the two stacks. For each configuration measured in both "
        r"stacks, the higher stack median divided by the lower one (1.00: identical). Configs: "
        r"configurations with two stacks; Median and P90 (90th percentile) of that quotient; $>$1.25 and $>$2: share "
        r"of configurations above it, in \%; Highest: the largest quotient and its configuration (pair, size, c$n$: $n$ clients). "
        + BACKEND_NOTE + r"}\label{tab:replication}",
        r"\centering\scriptsize", r"\setlength{\tabcolsep}{3pt}",
        r"\begin{tabular}{@{}llrrrrrl@{}}", r"\toprule",
        r"Back-end & Level & Configs & Median & P90 & $>$1.25 & $>$2 & Highest\\", r"\midrule",
        *out, r"\bottomrule", r"\end{tabular}", r"\end{table}", ""])


def slow_share_table() -> str:
    """Baseline commands with a fast and a slow mode (analysis/exploration/memory_slow_share.csv)."""
    rows = list(csv.DictReader((EXPL / "memory_slow_share.csv").open()))
    out = []
    for pair in dict.fromkeys(r["pair"] for r in rows):
        cells = []
        for level in ("1", "2", "3"):
            rs = sorted((r for r in rows if r["pair"] == pair and r["level"] == level), key=lambda r: r["stack"])
            cells.append(" / ".join(f"{float(r['median_ms']):g}" for r in rs))
            cells.append(" / ".join(f"{100 * float(r['slow_share']):.0f}" for r in rs))
            cells.append(" / ".join(f"{float(r['slow_median_ms']):.0f}" if r["slow_median_ms"] else "--" for r in rs))
        e, o = pair.split("_", 1)
        out.append(f"{dict(ENTITIES)[e]} & {o} & " + " & ".join(cells) + r" \\")
    return "\n".join([
        f"% GENERATED by analysis/paper_tables.py on {date.today()} -- do not edit by hand.",
        "% Source: analysis/exploration/memory_slow_share.csv (memory_slow_share.py).",
        r"\begin{table}",
        r"\caption{Baseline, state-changing commands at the base configuration (S2, one client): "
        r"median latency (Med., ms), share of measured requests of 50\,ms or more (Slow, \%) and "
        r"median of those slow requests (ms), for stack 1 / stack 2 at each level; --: no slow requests}\label{tab:slow}",
        r"\centering\scriptsize", r"\setlength{\tabcolsep}{2pt}",
        r"\begin{tabular}{@{}llrrrrrrrrr@{}}", r"\toprule",
        r" & & \multicolumn{3}{c}{L1} & \multicolumn{3}{c}{L2} & \multicolumn{3}{c}{L3}\\",
        r"\cmidrule(lr){3-5}\cmidrule(lr){6-8}\cmidrule(l){9-11}",
        r"Entity & Operation & Med. & Slow & Slow med. & Med. & Slow & Slow med. & Med. & Slow & Slow med.\\",
        r"\midrule", *out, r"\bottomrule", r"\end{tabular}", r"\end{table}", ""])


EDR_LINE = re.compile(r"^(\S+)\s+lookups\s+(\d+)\s+median\s+(\d+) ms\s+busy\s+([\d.]+) h of\s+([\d.]+) h run"
                      r"\s+share of base-block windows\s+(\d+) %\s+max concurrent (\d+)")


def edr_table() -> str:
    """Background negotiation lookups of EDC's EDR receiver (analysis/exploration/edr_lookup_load.txt)."""
    out = []
    for line in (EXPL / "edr_lookup_load.txt").read_text().splitlines():
        m = EDR_LINE.match(line)
        if not m:
            continue
        run, n, med, busy, length, share, peak = m.groups()
        b, level, stack = RUN_RDF.match(run).groups() if run.startswith(RDF) else RUN.match(run).groups()
        out.append(f"{SHORT[b]} & L{level} & {stack} & {fmt(int(n))} & {fmt(int(med))} & {busy} & {length} & {share} & {peak}"
                   + r" \\")
    return "\n".join([
        f"% GENERATED by analysis/paper_tables.py on {date.today()} -- do not edit by hand.",
        "% Source: analysis/exploration/edr_lookup_load.txt (edr_lookup_load.py over the Fuseki request",
        "% logs of every run that kept one; no Fuseki log was kept for the Triplestore at L1).",
        r"\begin{table}",
        r"\caption{Negotiation lookups of EDC's endpoint data reference receiver, one per started "
        r"transfer, as seen in Fuseki's request log. Lookups: number in the run; Median: median "
        r"duration on Fuseki, in ms; Busy: summed duration of the lookups and elapsed time of the "
        r"run, in hours; Windows: share of the measurement windows of the base configuration's "
        r"blocks during which at least one lookup was running, in \%; Peak: most lookups running at "
        r"the same time. Busy exceeds Run when lookups overlap or ran before the first block. "
        r"Triplestore: JSON approach, where each "
        r"lookup reads the whole negotiation graph; Triplestore (RDF): the lookup is one SPARQL "
        r"query}\label{tab:edr}",
        r"\centering\scriptsize", r"\setlength{\tabcolsep}{4pt}",
        r"\begin{tabular}{@{}llrrrrrrr@{}}", r"\toprule",
        r"Back-end & Level & Stack & Lookups & Median (ms) & Busy (h) & Run (h) & Windows (\%) & Peak\\",
        r"\midrule", *out, r"\bottomrule", r"\end{tabular}", r"\end{table}", ""])


SPLIT = re.compile(r"\s+lease updates overlapping (\d)\+?\s+EDR scan (yes|no)\s+n=\s*(\d+)\s+median\s+([\d.]+) ms")


def contention_table() -> str:
    """Fuseki time of a request's own calls by concurrent lease updates and EDR lookups."""
    g, cur = {}, None
    for line in (EXPL / "edr_overlap_split_L2_stack1.txt").read_text().splitlines():
        m = SPLIT.match(line)
        if m:
            g[(cur, m.group(1), m.group(2))] = (int(m.group(3)), float(m.group(4)))
        elif line.strip():
            cur = line.strip()
    out = []
    for k in ("0", "1", "2", "3"):
        row = [k + ("+" if k == "3" else "")]
        for kind in ("read by id", "request UPDATE"):
            for e in ("no", "yes"):
                n, v = g[(kind, k, e)]
                row.append(f"{v:g} ({fmt(n)})")
        out.append(" & ".join(row) + r" \\")
    return "\n".join([
        f"% GENERATED by analysis/paper_tables.py on {date.today()} -- do not edit by hand.",
        "% Source: analysis/exploration/edr_overlap_split_L2_stack1.txt (edr_overlap_split.py).",
        r"\begin{table}",
        r"\caption{Triplestore at L2, stack 1, base configuration: median time on Fuseki of a "
        r"request's own calls, in ms (number of calls in brackets), by the number of background "
        r"lease updates running on Fuseki at the same time and by whether a negotiation lookup of "
        r"EDC's endpoint data reference receiver was running. Reads: reads by identifier; "
        r"Updates: the request's own SPARQL updates}\label{tab:contention}",
        r"\centering\scriptsize", r"\setlength{\tabcolsep}{4pt}",
        r"\begin{tabular}{@{}lrrrr@{}}", r"\toprule",
        r"Lease updates & \multicolumn{2}{c}{Reads} & \multicolumn{2}{c}{Updates}\\",
        r"\cmidrule(lr){2-3}\cmidrule(l){4-5}",
        r"running & no lookup & lookup & no lookup & lookup\\", r"\midrule",
        *out, r"\bottomrule", r"\end{tabular}", r"\end{table}", ""])


def factor_pairs_table(cells, blocks=()) -> str:
    """Effect of each factor level on every pair and back-end (the per-pair data of Table factors)."""
    cols = [("S1", ("S1", 2, 1), ("S2", 2, 1)), ("S3", ("S4", 2, 1), ("S2", 2, 1)),
            ("8 cl.", ("S2", 2, 8), ("S2", 2, 1)), ("32 cl.", ("S2", 2, 32), ("S2", 2, 1)),
            ("L2/L1", ("S2", 2, 1), ("S2", 1, 1)), ("L3/L1", ("S2", 3, 1), ("S2", 1, 1))]
    pairs = sorted({k[1] for k in cells})
    order = {e: i for i, (e, _) in enumerate(ENTITIES)}
    all_failed = {(m["backend"], f"{m['entity']}_{m['operation']}", m["size"], m["level"], m["concurrency"])
                  for m in blocks if m.get("n_measured") and m.get("median") is None}
    out = []
    for pair in sorted(pairs, key=lambda q: (order[q.split("_", 1)[0]], q)):
        e, o = pair.split("_", 1)
        for j, b in enumerate(BACKENDS + (RDF,)):
            vals = []
            for _, lv, base in cols:
                a, c = mean_cell(cells, b, pair, *lv), mean_cell(cells, b, pair, *base)
                if a and c:
                    vals.append(fmt(a / c, 2))
                elif pair in PAGED and lv[0] != "S2":
                    vals.append("--")      # lists send no entity body: size does not apply
                elif any((b, pair, *x) in all_failed for x in (lv, base)):
                    vals.append("OOM")
                else:
                    vals.append("n/m")
            out.append(f"{dict(ENTITIES)[e] if j == 0 else ''} & {o if j == 0 else ''} & {SHORT[b]} & "
                       + " & ".join(vals) + r" \\")
        out.append(r"\midrule")
    return "\n".join([
        f"% GENERATED by analysis/paper_tables.py on {date.today()} -- do not edit by hand.",
        r"\begingroup\scriptsize\setlength{\tabcolsep}{3pt}",
        r"\begin{longtable}{@{}lllrrrrrr@{}}",
        r"\caption{Effect of each factor level on every pair: latency at the level divided by latency "
        r"at the base level of the same back-end and pair (the per-pair values behind "
        r"Table~\ref{tab:factors-effect}). S1, S3: entity size at L2 with one client, against S2; "
        r"8 and 32 cl.: clients at L2 and S2, against one; L2/L1 and L3/L1: population at S2 with "
        r"one client, against L1. --: not applicable (a list sends no entity body, so its size is not "
        r"varied); n/m: not measured; OOM: every request failed at that level}\label{tab:factor-pairs}\\",
        r"\toprule", r"Entity & Operation & Back-end & S1 & S3 & 8 cl. & 32 cl. & L2/L1 & L3/L1\\",
        r"\midrule\endfirsthead",
        r"\multicolumn{9}{@{}l}{Table~\ref{tab:factor-pairs} (continued)}\\",
        r"\toprule", r"Entity & Operation & Back-end & S1 & S3 & 8 cl. & 32 cl. & L2/L1 & L3/L1\\",
        r"\midrule\endhead", r"\bottomrule\endfoot",
        *out[:-1], r"\end{longtable}", r"\endgroup", ""])


def order_table(cells) -> str:
    """How often one back-end is faster than another in both stacks."""
    out = []
    for a, b in (("postgres", "memory"), ("triplestore", "postgres"), (RDF, "postgres"), (RDF, "triplestore")):
        for level in (1, 2, 3):
            both = [(cells[k], cells[(b,) + k[1:]]) for k in cells
                    if k[0] == a and k[3] == level and len(cells[k]) >= 2 and len(cells.get((b,) + k[1:], {})) >= 2]
            if not both:
                continue
            lo = sum(max(u.values()) < min(v.values()) for u, v in both)
            hi = sum(min(u.values()) > max(v.values()) for u, v in both)
            out.append(f"{SHORT[a]} vs {SHORT[b]} & L{level} & {len(both)} & {lo} & {hi} & {len(both) - lo - hi}" + r" \\")
    return "\n".join([
        f"% GENERATED by analysis/paper_tables.py on {date.today()} -- do not edit by hand.",
        r"\begin{table}",
        r"\caption{Order of two back-ends per configuration, counting only differences seen in both "
        r"stacks. Configs: configurations measured in both stacks of both back-ends; Faster: the first "
        r"back-end's two stack medians are both below the second's; Slower: both above; Overlap: the "
        r"stack medians overlap}\label{tab:order}",
        r"\centering\scriptsize", r"\setlength{\tabcolsep}{4pt}",
        r"\begin{tabular}{@{}llrrrr@{}}", r"\toprule",
        r"Back-ends & Level & Configs & Faster & Slower & Overlap\\", r"\midrule",
        *out, r"\bottomrule", r"\end{tabular}", r"\end{table}", ""])


def rdf_classes_table(cells) -> str:
    """JSON/RDF speed-up and RDF/PostgreSQL ratio per class of pair (paged, filtered, other)."""
    pairs = sorted({k[1] for k in cells if k[0] == RDF})
    classes = [("Paged lists$^\\dagger$", PAGED), ("Filtered$^\\ddagger$", FILTERED),
               ("Other", set(pairs) - PAGED - FILTERED)]
    out = []
    for level, conc in ((1, 1), (2, 1), (2, 8), (2, 32)):
        for j, (name, cls) in enumerate(classes):
            sp, rp = [], []
            for q in sorted(cls):
                t, r, g = (mean_cell(cells, b, q, "S2", level, conc) for b in ("triplestore", RDF, "postgres"))
                if t and r:
                    sp.append(t / r)
                if r and g:
                    rp.append(r / g)
            lab = f"L{level}, {conc} client{'s' if conc > 1 else ''}" if j == 0 else ""
            out.append(f"{lab} & {name} & {len(sp)} & {fmt(st.median(sp), 1)} ({fmt(min(sp), 1)}--{fmt(max(sp), 1)}) & "
                       f"{fmt(st.median(rp), 1)} ({fmt(min(rp), 1)}--{fmt(max(rp), 1)})" + r" \\")
        out.append(r"\midrule")
    return "\n".join([
        f"% GENERATED by analysis/paper_tables.py on {date.today()} -- do not edit by hand.",
        r"\begin{table}",
        r"\caption{The two approaches of TriplEDC by class of pair, entity size S2. Speed-up: "
        r"Triplestore (JSON approach) latency divided by Triplestore (RDF) latency; Ratio: Triplestore "
        r"(RDF) latency divided by PostgreSQL latency; median (min--max) over the pairs of the class. "
        r"$^\dagger$: the six lists, which the RDF approach pages in SPARQL; $^\ddagger$: asset delete, "
        r"policy delete and agreement read-negotiation, whose internal criterion the RDF approach "
        r"evaluates on the entity triples}\label{tab:rdf-classes}",
        r"\centering\scriptsize", r"\setlength{\tabcolsep}{4pt}",
        r"\begin{tabular}{@{}llrrr@{}}", r"\toprule",
        r"Configuration & Class & Pairs & Speed-up ($\times$) & Ratio ($\times$)\\", r"\midrule",
        *out[:-1], r"\bottomrule", r"\end{tabular}", r"\end{table}", ""])

# ----------------------------------------------------------------------------- RQ2
# Energy model of Green Algorithms (Lannelongue, Grealey, Inouye, Adv. Sci. 8(12), 2021,
# doi:10.1002/advs.202100707, Eq. 1): E = t * (n_c * P_c * u_c + n_m * P_m) * PUE. Here the measured
# CPU time replaces t * n_c * u_c (D97).
P_CORE_W = 135 / 16        # Intel Xeon Silver 4314: TDP 135 W, 16 cores (Intel ARK 215269), per core
P_MEM_W_PER_GB = 0.3725    # Green Algorithms, "Power draw from memory"
PUE = 1.0                  # compute only; the paper gives 1.67 (their global average) as sensitivity
# Spanish grid 2025, derived from REE, Informe del Sistema Electrico 2025 (March 2026), p. 8:
# 29.5 Mt CO2e from national generation; generation = 150,988 GWh renewable / 0.555 share.
CI_G_PER_KWH = 29.5e12 / (150_988e6 / 0.555)   # 108.4 g CO2e/kWh


class Samples:
    """consumer and db rows of one resources.csv, sorted by time, for window queries."""

    def __init__(self, path: Path):
        self.rows = defaultdict(list)
        with path.open(newline="") as fh:
            for r in csv.DictReader(fh):
                if r["label"] in ("consumer", "db"):
                    self.rows[r["label"]].append((float(r["ts"]), int(r["cpu_ns"]), int(r["mem_bytes"])))
        for v in self.rows.values():
            v.sort()

    def cpu_s(self, label, t0, t1):
        v = self.rows.get(label)
        if not v:
            return None
        ts = [x[0] for x in v]
        i, j = bisect.bisect_left(ts, t0), bisect.bisect_right(ts, t1) - 1
        if j <= i:
            return None
        return (v[j][1] - v[i][1]) / 1e9

    def mem_gib(self, label, t0, t1):
        v = [x[2] for x in self.rows.get(label, []) if t0 <= x[0] <= t1 and x[2] > 0]
        return st.mean(v) / 2**30 if v else None

    def mem(self, label):
        v = [x[2] for x in self.rows.get(label, []) if x[2] > 0]
        return (st.mean(v) / 2**30, max(v) / 2**30) if v else (None, None)


def resources_table(results: Path, blocks, rdf_blocks=()) -> str:
    main = results / "main"
    local = results / "local"
    cpu = defaultdict(lambda: defaultdict(list))     # (b, level) -> label -> [ms per request]
    mem = defaultdict(lambda: defaultdict(list))     # (b, level) -> label -> [(mean, peak)]
    energy = defaultdict(list)                       # (b, level) -> [median J per request, per stack]
    by_run = defaultdict(list)
    for m in list(blocks) + [x for x in rdf_blocks if x["backend"] == RDF]:
        if m.get("median") is not None and m["size"] == "S2" and m["concurrency"] == 1:
            by_run[m["run"]].append(m)
    all_runs = list(runs(main)) + (list(runs(local / "main", RUN_RDF)) if (local / "main").is_dir() else [])
    for d, b, level, k in all_runs:
        res = d / "resources.csv"
        if not res.exists():
            continue
        s = Samples(res)
        for label in ("consumer", "db"):
            mem[(b, level)][label].append(s.mem(label))
            per_pair = []
            for m in by_run[d.name]:
                c = s.cpu_s(label, m["jmeter_start"], m["jmeter_end"])
                n = m.get("requests") or (m["warmup"] + m["measured"])
                if c is not None and n:
                    per_pair.append(1000 * c / n)
            if per_pair:
                cpu[(b, level)][label].append(st.median(per_pair))
        per_pair = []
        for m in by_run[d.name]:
            t0, t1 = m["jmeter_start"], m["jmeter_end"]
            n = m.get("requests") or (m["warmup"] + m["measured"])
            labels = ("consumer",) if b == "memory" else ("consumer", "db")
            c = [s.cpu_s(x, t0, t1) for x in labels]
            g = [s.mem_gib(x, t0, t1) for x in labels]
            if n and None not in c and None not in g:
                joules = (sum(c) * P_CORE_W + sum(g) * 2**30 / 1e9 * P_MEM_W_PER_GB * (t1 - t0)) * PUE
                per_pair.append(joules / n)
        if per_pair:
            energy[(b, level)].append(st.median(per_pair))
    snap = {}
    for b in ("postgres", "triplestore", RDF):
        for level in (1, 2, 3):
            f = (local if b == RDF else results) / "snapshots" / f"{b}_L{level}" / "snapshot.json"
            if f.exists():
                snap[(b, level)] = json.loads(f.read_text())["files"]["db"]["bytes"] / 2**20
    load = defaultdict(list)
    lt = Path(__file__).parent / "exploration" / "load_throughput.csv"
    if lt.exists():
        tot = defaultdict(float)
        for r in csv.DictReader(lt.open()):
            tot[(r["backend"], int(r["level"]), r["stack"])] += float(r["elapsed_s"])
        for (b, level, _), v in tot.items():
            load[(b, level)].append(v / 3600)
    # RDF layout: same quantity (sum of the loader runs' elapsed_s) from its manifests
    for level in (1, 2):
        man = sorted((local / "loads" / f"{RDF}_L{level}").glob("20*_*.json"))
        if man:
            load[(RDF, level)].append(sum(json.loads(f.read_text()).get("elapsed_s") or 0 for f in man) / 3600)

    def mean_of(xs):
        xs = [x for x in xs if x is not None]
        return st.mean(xs) if xs else None

    rows = []
    for level in (1, 2, 3):
        for j, b in enumerate(BACKENDS + ((RDF,) if cpu.get((RDF, level)) else ())):
            cc, cd = mean_of(cpu[(b, level)]["consumer"]), mean_of(cpu[(b, level)]["db"])
            mc = [x for x in mem[(b, level)]["consumer"] if x[0] is not None]
            md = [x for x in mem[(b, level)]["db"] if x[0] is not None]
            mem_c = f"{fmt(st.mean(x[0] for x in mc), 2)} / {fmt(max(x[1] for x in mc), 2)}" if mc else "--"
            mem_d = ("n/a" if b == "memory" else
                     f"{fmt(st.mean(x[0] for x in md), 2)} / {fmt(max(x[1] for x in md), 2)}" if md else "--")
            disk = "n/a" if b == "memory" else fmt(snap.get((b, level)))
            ld = mean_of(load[(b, level)])
            ej = mean_of(energy[(b, level)])            # J per request
            wh = ej * 1000 / 3600 if ej is not None else None       # Wh per 1,000 requests
            co2 = wh / 1000 * CI_G_PER_KWH if wh is not None else None   # g per 1,000 requests
            rows.append(f"{LEVEL_LABEL[level] if j == 0 else ''} & {SHORT[b]} & {fmt(cc, 1)} & "
                        f"{'n/a' if b == 'memory' else fmt(cd, 1)} & {mem_c} & {mem_d} & {disk} & "
                        f"{fmt(ld, 2)} & {fmt(wh, 2)} & {fmt(co2, 3)} " + r"\\")
        rows.append(r"\midrule")
    return "\n".join([
        f"% GENERATED by analysis/paper_tables.py on {date.today()} -- do not edit by hand.",
        "% CPU: CPU time of the container in the JMeter window of each base block (S2, c1) divided",
        "% by its requests (warm-up + measured), median over the 30 pairs, mean over stacks; it",
        "% includes background work in that window (state machines, lease updates). Sampler: Docker",
        "% stats API, 1 s (scripts/sample_resources.py). Memory: working set over the whole stack",
        "% run (mean over stacks of the run mean / max over stacks of the run peak). DB size: data",
        "% directory in the snapshot after loading (TDB2 compacted). Load: sum of the loader runs",
        "% (analysis/exploration/load_throughput.csv). Energy: per base block, (CPU s of connector + DB)",
        f"% x {P_CORE_W:.4f} W + (mean working set in the window, GB) x {P_MEM_W_PER_GB} W/GB x window s, PUE {PUE},",
        "% divided by requests; median over pairs, mean over stacks (Green Algorithms model, D97).",
        f"% CO2e: energy x {CI_G_PER_KWH:.1f} g/kWh (Spain 2025, derived from REE 2026).",
        "% Triplestore (RDF): experiments/local (D92, D93), stacks 1-2, L1 and L2 only; its L2 run has",
        "% 90 blocks (S2, c1/c8/c32) against 114-138 for the others, which affects the run-wide memory.",
        "% Triplestore CPU at L2-L3 includes the queued negotiation lookups of EDC's EDR store receiver",
        "% (whole-graph reads with the JSON approach): analysis/exploration/edr_lookup_load.py (D95).",
        r"\begin{table}",
        r"\caption{Resource use per back-end and population level (L1: 100, L2: 10,000, L3: "
        r"100,000 catalog entities). CPU: CPU time of the container per request at the base "
        r"configuration, median over pairs, in milliseconds per request, including background work "
        r"done in the measurement window (Sect.~\ref{sec:rq2}). Memory: mean / peak "
        r"working set of the container over the whole run, in GiB (1\,GiB = 2$^{30}$ bytes). Database size: disk space of the "
        r"database files after loading the population, in MiB (1\,MiB = 2$^{20}$ bytes). Load time: time to load the population, in hours. "
        r"Energy and CO$_2$e: estimated for the connector and database containers per 1,000 requests at the "
        r"base configuration, from CPU time and working set with the model of Green Algorithms~\cite{lannelongue2021green} "
        r"(Sect.~\ref{sec:setup}). Connector: the measured EDC connector; Database: "
        r"PostgreSQL or Fuseki. " + BACKEND_NOTE + r"Triplestore (RDF): TriplEDC with the RDF approach, "
        r"measured at L1 and L2 only. n/a: the Baseline has no database container}"
        r"\label{tab:resources}",
        r"\centering\scriptsize", r"\setlength{\tabcolsep}{2pt}",
        r"\begin{tabular}{@{}llrrrrrrrr@{}}", r"\toprule",
        r" & & \multicolumn{2}{c}{CPU (ms/request)} & \multicolumn{2}{c}{Memory (GiB)} & Database & Load time & Energy & CO$_2$e \\",
        r"\cmidrule(lr){3-4}\cmidrule(lr){5-6}",
        r"Level & Back-end & Connector & Database & Connector & Database & size (MiB) & (h) & (Wh/1k) & (g/1k)\\",
        r"\midrule", *rows[:-1], r"\bottomrule", r"\end{tabular}", r"\end{table}", ""])


# ----------------------------------------------------------------------------- failures
def failures_table(blocks) -> str:
    agg = defaultdict(lambda: {"blocks": 0, "with_fail": 0, "failed": 0, "measured": 0,
                               "skipped": 0, "where": defaultdict(int)})
    for m in blocks:
        a = agg[(m["backend"], m["level"])]
        a["blocks"] += 1
        if "skipped" in m:
            a["skipped"] += 1
            a["where"][f"{m['entity']} {m['operation']} {PAPER_SIZE.get(m['size'], m['size'])}/c{m['concurrency']} (abandoned)"] += 1
            continue
        a["measured"] += m.get("n_measured", 0)
        if m.get("n_failed"):
            a["with_fail"] += 1
            a["failed"] += m["n_failed"]
            a["where"][f"{m['entity']} {m['operation']} {PAPER_SIZE.get(m['size'], m['size'])}/c{m['concurrency']}"] += m["n_failed"]
    rows = []
    for level in (1, 2, 3):
        for b in (*BACKENDS, RDF):
            a = agg.get((b, level))
            if not a and b == RDF:
                continue  # the RDF approach was measured at L1 and L2 only
            if not a:
                rows.append(f"{SHORT[b]} & L{level} & n/m & n/m & n/m & n/m" + r" \\")
                continue
            top = sorted(a["where"].items(), key=lambda x: -x[1])[:3]
            where = "; ".join(f"{w} ({n})" for w, n in top) or "none"
            rows.append(f"{SHORT[b]} & L{level} & {a['with_fail']}/{a['blocks']} & "
                        f"{fmt(a['failed'])}/{fmt(a['measured'])} & {a['skipped']} & {where}" + r" \\")
    return "\n".join([
        f"% GENERATED by analysis/paper_tables.py on {date.today()} -- do not edit by hand.",
        "% All stacks pooled. Candidate for the supplemental material if pages run out.",
        r"\begin{table}",
        r"\caption{Failed requests per back-end and population level, all stacks pooled. A block is "
        r"the run of one configuration (pair, size, concurrency). Blocks: blocks with at least one "
        r"failed measured request / blocks run. Requests: failed / measured requests. Abandoned: "
        r"blocks whose preparation did not finish. Main sources: pair and configuration "
        r"(size/c$n$, where $n$ is the number of clients) with the number of failed requests. " + BACKEND_NOTE +
        r"Triplestore (RDF): TriplEDC with the RDF approach, measured at L1 and L2.}"
        r"\label{tab:failures}",
        r"\centering\scriptsize", r"\setlength{\tabcolsep}{3pt}",
        r"\begin{tabular}{@{}llrrr>{\raggedright\arraybackslash}p{5.2cm}@{}}", r"\toprule",
        r"Back-end & Level & Blocks & Requests & Abandoned & Main sources\\", r"\midrule",
        *rows, r"\bottomrule", r"\end{tabular}", r"\end{table}", ""])


# ----------------------------------------------------------------------------- part C
def transfer_table() -> str:
    rows = [f"{SHORT[b]} & -- & -- & --" + r" \\" for b in BACKENDS]
    return "\n".join([
        f"% GENERATED by analysis/paper_tables.py on {date.today()} -- do not edit by hand.",
        "% EMPTY: part C (scripts/transfer_control.py) postponed (D88).",
        r"\begin{table}",
        r"\caption{Control check: median duration of the same HTTP-pull transfer with each "
        r"back-end, by payload size, in seconds. " + BACKEND_NOTE.strip() + "}\\label{tab:transfer}",
        r"\centering\scriptsize",
        r"\begin{tabular}{@{}lrrr@{}}", r"\toprule",
        r"Back-end & 1\,KiB (s) & 1\,MiB (s) & 100\,MiB (s)\\", r"\midrule",
        *rows, r"\bottomrule", r"\end{tabular}", r"\end{table}", ""])


def end_captions(out: Path) -> None:
    """Every caption ends with a full stop (LNCS style): adds one before the label when missing."""
    for f in out.glob("*.tex"):
        t = f.read_text()
        fixed = re.sub(r"\.\s+\}(\\label\{tab:)", r".}\1", t)
        fixed = re.sub(r"(?<![.])\}(\\label\{tab:)", r".}\1", fixed)
        if fixed != t:
            f.write_text(fixed)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("results", type=Path)
    ap.add_argument("out", type=Path)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    blocks = load_blocks(a.results / "main")
    cells = cell_medians(blocks)
    rdf_blocks = blocks + load_blocks(a.results / "local" / "main", RUN_RDF)
    rdf_cells = cell_medians(rdf_blocks)
    for name, text in (("latency", latency_table(blocks, cells)), ("factors", factors_table(rdf_cells)),
                       ("factors_population", factors_table(rdf_cells, ("Population",))),
                       ("resources", resources_table(a.results, blocks, rdf_blocks)),
                       ("failures", failures_table(rdf_blocks)), ("transfer", transfer_table()),
                       ("rdf", rdf_table(rdf_blocks, rdf_cells))):
        (a.out / f"{name}.tex").write_text(text)
        print(f"wrote {a.out / name}.tex")
    (a.out / "volume.tex").write_text(volume_table(rdf_blocks, a.results))
    for name, fn in (("load", load_table), ("slow", slow_share_table), ("edr", edr_table),
                     ("contention", contention_table)):
        (a.out / f"{name}.tex").write_text(fn())
    (a.out / "replication.tex").write_text(replication_table(rdf_cells))
    (a.out / "factor_pairs.tex").write_text(factor_pairs_table(rdf_cells, rdf_blocks))
    (a.out / "order.tex").write_text(order_table(rdf_cells))
    (a.out / "rdf_classes.tex").write_text(rdf_classes_table(rdf_cells))
    for b in BACKENDS + (RDF,):
        (a.out / f"full_{b}.tex").write_text(full_table(rdf_blocks, b))
        print(f"wrote {a.out}/full_{b}.tex")
    end_captions(a.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
