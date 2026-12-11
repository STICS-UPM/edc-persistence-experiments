#!/usr/bin/env python3
"""Generate the LaTeX tables of the paper from the campaign results.

Writes one .tex file per table into OUT_DIR (the paper repository's tables/ folder), to be
included with \\input. Cells without data are printed as "--" (not measured yet) or with the
reason (OOM, n/m = not measured, see D88). Every table states its data status in a comment.

Tables
  latency.tex    Table 3, RQ1: median latency (ms), base configuration S2/c1, L1 and L3.
  factors.tex    RQ3: effect of size, concurrency and population (median ratio over pairs).
  resources.tex  RQ2: CPU per request, memory, database size, load time, energy (TBD).
  failures.tex   Negative results: blocks with failed or abandoned requests.
  rdf.tex        RDF layout of TriplEDC vs JSON layout and PostgreSQL, L2 S2, 1 and 32 clients.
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
                r"Triplestore: TriplEDC with the JSON layout on Fuseki/TDB2. ")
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
        r"(entity size S2, one client), at population levels L1 (100 catalogue entities) and "
        r"L3 (100,000). Each value is the median latency of the measured requests of one stack, "
        r"averaged over stacks, in milliseconds. " + BACKEND_NOTE +
        r"Ratio: Triplestore latency divided by PostgreSQL latency at the same level. "
        r"$^*$: some requests failed; OOM: every request failed (connector heap exhausted)}"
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
    """L2, S2: PostgreSQL, Triplestore (JSON layout) and Triplestore (RDF) at 1 and 32 clients."""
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
        r"\caption{End-to-end latency of the two layouts of TriplEDC at population level L2 (10,000 "
        r"catalogue entities, 1,000 negotiations and transfers), entity size S2, with one and 32 "
        r"clients. Each value is the median latency of the measured requests of one stack, averaged "
        r"over stacks, in milliseconds. PostgreSQL: EDC's SQL stores; Triplestore: TriplEDC with the "
        r"JSON layout; Triplestore (RDF): TriplEDC with the RDF layout. "
        r"$^\dagger$: the RDF layout pages the query in SPARQL (no entity triples needed); "
        r"$^\ddagger$: the RDF layout evaluates the query's criterion on the entity triples. "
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
def factors_table(cells) -> str:
    pairs = sorted({k[1] for k in cells})
    rows = []
    for factor, levels in FACTORS.items():
        base = levels[0]
        order = sorted(levels, key=lambda x: (x[0] if factor == "Entity size" else "", x[1], x[2]))
        for j, lv in enumerate(order):
            size, level, conc = lv
            label = {"Entity size": PAPER_SIZE[size], "Concurrency": f"{conc} client{'s' if conc > 1 else ''}",
                     "Population": LEVEL_LABEL[level]}[factor] + (" (base)" if lv == base else "")
            out = []
            for b in BACKENDS:
                r = [mean_cell(cells, b, p, *lv[:1], lv[1], lv[2]) / mean_cell(cells, b, p, base[0], base[1], base[2])
                     for p in pairs
                     if mean_cell(cells, b, p, size, level, conc) and mean_cell(cells, b, p, *base)]
                if b == "triplestore" and size == "S4":
                    out.append("n/m")
                else:
                    out.append(fmt(st.median(r), 2) + f" ({len(r)})" if r else "--")
            tp = [mean_cell(cells, "triplestore", p, size, level, conc) / mean_cell(cells, "postgres", p, size, level, conc)
                  for p in pairs if mean_cell(cells, "triplestore", p, size, level, conc)
                  and mean_cell(cells, "postgres", p, size, level, conc)]
            tp_s = "n/m" if size == "S4" else (f"{fmt(st.median(tp), 1)} ({fmt(min(tp), 1)}--{fmt(max(tp), 1)})" if tp else "--")
            rows.append(f"{factor if j == 0 else ''} & {label} & " + " & ".join(out) + f" & {tp_s}" + r" \\")
        rows.append(r"\midrule")
    return "\n".join([
        f"% GENERATED by analysis/paper_tables.py on {date.today()} -- do not edit by hand.",
        "% Ratio = latency at the level / latency at the base level, per pair; median over pairs",
        "% (number of pairs in brackets). Ratio = Triplestore/PostgreSQL per pair, median (range).",
        "% n/m: Triplestore S3 (S4 in the data) at L2 not measured (Fuseki OOM-killed in preparation, D88).",
        r"\begin{table}",
        r"\caption{Effect of entity size, concurrency and population on latency. One factor is "
        r"varied at a time from the base configuration (S2, one client, L2; for population the "
        r"base level is L1). Baseline, PostgreSQL "
        r"and Triplestore columns: for each pair, latency at the level divided by latency at the "
        r"base level of the same back-end; the table gives the median over pairs and, in brackets, "
        r"the number of pairs (1.00 = no change). Ratio column: Triplestore latency divided by "
        r"PostgreSQL latency at that level, median (min--max) over pairs. " + BACKEND_NOTE +
        r"n/m: not measured}\label{tab:factors-effect}",
        r"\centering\scriptsize", r"\setlength{\tabcolsep}{4pt}",
        r"\begin{tabular}{@{}llrrrr@{}}", r"\toprule",
        r" & & Baseline & PostgreSQL & Triplestore & Ratio\\",
        r"Factor & Level & ($\times$) & ($\times$) & ($\times$) & ($\times$)\\", r"\midrule",
        *rows[:-1], r"\bottomrule", r"\end{tabular}", r"\end{table}", ""])


# ----------------------------------------------------------------------------- RQ2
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

    def mem(self, label):
        v = [x[2] for x in self.rows.get(label, []) if x[2] > 0]
        return (st.mean(v) / 2**30, max(v) / 2**30) if v else (None, None)


def resources_table(results: Path, blocks, rdf_blocks=()) -> str:
    main = results / "main"
    local = results / "local"
    cpu = defaultdict(lambda: defaultdict(list))     # (b, level) -> label -> [ms per request]
    mem = defaultdict(lambda: defaultdict(list))     # (b, level) -> label -> [(mean, peak)]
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
            rows.append(f"{LEVEL_LABEL[level] if j == 0 else ''} & {SHORT[b]} & {fmt(cc, 1)} & "
                        f"{'n/a' if b == 'memory' else fmt(cd, 1)} & {mem_c} & {mem_d} & {disk} & "
                        f"{fmt(ld, 2)} & -- " + r"\\")
        rows.append(r"\midrule")
    return "\n".join([
        f"% GENERATED by analysis/paper_tables.py on {date.today()} -- do not edit by hand.",
        "% CPU: CPU time of the container in the JMeter window of each base block (S2, c1) divided",
        "% by its requests (warm-up + measured), median over the 30 pairs, mean over stacks; it",
        "% includes background work in that window (state machines, lease updates). Sampler: Docker",
        "% stats API, 1 s (scripts/sample_resources.py). Memory: working set over the whole stack",
        "% run (mean over stacks of the run mean / max over stacks of the run peak). DB size: data",
        "% directory in the snapshot after loading (TDB2 compacted). Load: sum of the loader runs",
        "% (analysis/exploration/load_throughput.csv). Energy/CO2: TODO, coefficients not fixed.",
        "% Triplestore (RDF): experiments/local (D92, D93), stacks 1-2, L1 and L2 only; its L2 run has",
        "% 90 blocks (S2, c1/c8/c32) against 114-138 for the others, which affects the run-wide memory.",
        "% Triplestore CPU at L2-L3 includes the queued negotiation lookups of EDC's EDR store receiver",
        "% (whole-graph reads with the JSON layout): analysis/exploration/edr_lookup_load.py (D95).",
        r"\begin{table}",
        r"\caption{Resource use per back-end and population level (L1: 100, L2: 10,000, L3: "
        r"100,000 catalogue entities). CPU: CPU time of the container per request at the base "
        r"configuration, median over pairs, in milliseconds per request, including background work "
        r"done in the measurement window (Sect.~\ref{sec:discussion}). Memory: mean / peak "
        r"working set of the container over the whole run, in GiB. Database size: data directory "
        r"after loading the population, in MiB. Load time: time to load the population, in hours. "
        r"CO$_2$e: estimated emissions, in grams. Connector: the measured EDC connector; Database: "
        r"PostgreSQL or Fuseki. " + BACKEND_NOTE + r"Triplestore (RDF): TriplEDC with the RDF layout, "
        r"measured at L1 and L2 only. n/a: the Baseline has no database container}"
        r"\label{tab:resources}",
        r"\centering\scriptsize", r"\setlength{\tabcolsep}{3pt}",
        r"\begin{tabular}{@{}llrrrrrrr@{}}", r"\toprule",
        r" & & \multicolumn{2}{c}{CPU (ms/request)} & \multicolumn{2}{c}{Memory (GiB)} & Database & Load time & CO$_2$e \\",
        r"\cmidrule(lr){3-4}\cmidrule(lr){5-6}",
        r"Level & Back-end & Connector & Database & Connector & Database & size (MiB) & (h) & (g)\\",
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
        for b in BACKENDS:
            a = agg.get((b, level))
            if not a:
                rows.append(f"{SHORT[b]} & L{level} & -- & -- & -- & --" + r" \\")
                continue
            top = sorted(a["where"].items(), key=lambda x: -x[1])[:3]
            where = "; ".join(f"{w} ({n})" for w, n in top) or "--"
            rows.append(f"{SHORT[b]} & L{level} & {a['with_fail']}/{a['blocks']} & "
                        f"{a['failed']}/{a['measured']} & {a['skipped']} & {where}" + r" \\")
    return "\n".join([
        f"% GENERATED by analysis/paper_tables.py on {date.today()} -- do not edit by hand.",
        "% All stacks pooled. Candidate for the supplemental material if pages run out.",
        r"\begin{table}",
        r"\caption{Failed requests per back-end and population level, all stacks pooled. A block is "
        r"the run of one configuration (pair, size, concurrency). Blocks: blocks with at least one "
        r"failed measured request / blocks run. Requests: failed / measured requests. Abandoned: "
        r"blocks whose preparation did not finish. Main sources: pair and configuration "
        r"(size/clients) with the number of failed requests. " + BACKEND_NOTE.strip() + "}"
        r"\label{tab:failures}",
        r"\centering\scriptsize", r"\setlength{\tabcolsep}{3pt}",
        r"\begin{tabular}{@{}llrrrp{5.2cm}@{}}", r"\toprule",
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
    for name, text in (("latency", latency_table(blocks, cells)), ("factors", factors_table(cells)),
                       ("resources", resources_table(a.results, blocks, rdf_blocks)),
                       ("failures", failures_table(blocks)), ("transfer", transfer_table()),
                       ("rdf", rdf_table(rdf_blocks, rdf_cells))):
        (a.out / f"{name}.tex").write_text(text)
        print(f"wrote {a.out / name}.tex")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
