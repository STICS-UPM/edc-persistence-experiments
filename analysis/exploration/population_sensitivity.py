"""Sensitivity of negotiation/transfer latency to the runtime population (D81).

The runtime population grows during a stack and the block order is random per back-end x
level x stack, so the same configuration sees a different population on each back-end and
stack. For each back-end x level this fits, by ordinary least squares,

    log(median latency of block) = config effect + stack effect + beta * population / 1000

over the negotiation and transfer blocks of all given stacks, where population is the
own-kind count recorded before the block (meta.json population_before). Config and stack
fixed effects absorb operation, size, concurrency and stack-wide shifts, so beta comes from
the population differences of the same configuration between stacks. exp(beta) - 1 is the
relative change of the median per 1000 extra entities. Reported with its OLS standard error
and the number of configurations seen in at least two stacks (the ones that identify beta).

Usage: python3 population_sensitivity.py RUN_DIR [RUN_DIR ...] [--csv OUT]
  RUN_DIRs named <backend>_L<level>_stack<k>.
"""
import argparse
import csv
import json
import math
import re
import statistics
from collections import defaultdict
from pathlib import Path

import numpy as np

ENTITIES = {"negotiation", "transfer"}


def block_median(block: Path, meta: dict) -> float | None:
    lat = []
    with open(block / "requests.jtl") as f:
        for row in csv.DictReader(f):
            if int(row["timeStamp"]) / 1000 >= meta["measured_from"] and row["success"] == "true":
                lat.append(int(row["elapsed"]))
    return statistics.median(lat) if lat else None


def rows_of(run: Path):
    m = re.match(r"(\w+)_L(\d)_stack(\d)$", run.name)
    if not m:
        raise SystemExit(f"unexpected run name {run.name}")
    backend, level, stack = m.group(1), int(m.group(2)), int(m.group(3))
    for meta_path in sorted(run.glob("*/meta.json")):
        meta = json.loads(meta_path.read_text())
        pop = meta.get("population_before")
        if meta.get("entity") not in ENTITIES or not pop:
            continue
        med = block_median(meta_path.parent, meta)
        if med and med > 0:
            yield {"backend": backend, "level": level, "stack": stack,
                   "config": meta_path.parent.name, "population": pop[meta["entity"]],
                   "median_ms": med}


def fit(rows):
    configs = sorted({r["config"] for r in rows})
    stacks = sorted({r["stack"] for r in rows})
    seen = defaultdict(set)
    for r in rows:
        seen[r["config"]].add(r["stack"])
    identifying = sum(len(s) >= 2 for s in seen.values())
    cols = configs + [f"stack{s}" for s in stacks[1:]] + ["pop_k"]
    X = np.zeros((len(rows), len(cols)))
    y = np.array([math.log(r["median_ms"]) for r in rows])
    for i, r in enumerate(rows):
        X[i, configs.index(r["config"])] = 1
        if r["stack"] != stacks[0]:
            X[i, cols.index(f"stack{r['stack']}")] = 1
        X[i, -1] = r["population"] / 1000
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    dof = len(rows) - np.linalg.matrix_rank(X)
    if dof <= 0:
        return None
    resid = y - X @ beta
    s2 = resid @ resid / dof
    cov = s2 * np.linalg.pinv(X.T @ X)
    b, se = beta[-1], math.sqrt(cov[-1, -1])
    pops = [r["population"] for r in rows]
    return {"n_blocks": len(rows), "n_configs": len(configs), "identifying_configs": identifying,
            "pop_min": min(pops), "pop_max": max(pops), "beta_per_1000": round(b, 4),
            "se": round(se, 4), "pct_per_1000": round(100 * (math.exp(b) - 1), 1),
            "pct_low": round(100 * (math.exp(b - 1.96 * se) - 1), 1),
            "pct_high": round(100 * (math.exp(b + 1.96 * se) - 1), 1),
            "resid_sd": round(math.sqrt(s2), 3)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="+", type=Path)
    ap.add_argument("--csv", type=Path)
    a = ap.parse_args()
    groups = defaultdict(list)
    for run in a.runs:
        for r in rows_of(run):
            groups[(r["backend"], r["level"])].append(r)
    out = []
    for (backend, level), rows in sorted(groups.items()):
        res = fit(rows)
        if res:
            out.append({"backend": backend, "level": level, **res})
    if not out:
        raise SystemExit("nothing to fit")
    cols = list(out[0].keys())
    print("\t".join(cols))
    for r in out:
        print("\t".join(str(r[c]) for c in cols))
    if a.csv:
        with open(a.csv, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            w.writerows(out)


if __name__ == "__main__":
    main()
