#!/usr/bin/env python3
"""Assemble the supplemental material of the paper in an output directory, for anonymous review.

Layout of the output (data keeps the layout of experiments/, so the analysis scripts run on it
unchanged once it is placed next to the code):
  experiments/main/<run>/                 Baseline, PostgreSQL and Triplestore runs
  experiments/local/main/<run>/           Triplestore (RDF) runs
      index.json, disk_end.json, resources.csv; <run>.log next to the run directory
      <block>/meta.json, <block>/requests.jtl
  experiments/loads/<run>/*.json, experiments/local/loads/<backend_level>/*.json   loader manifests
  experiments/snapshots/<backend_level>/snapshot.json (and local/)   data directory sizes
  static-analysis/                           candidate parameters (supplemental/static-analysis)
  code/benchmark.tar                         `git archive` of this repository at HEAD
  (next to OUT_DIR) OUT_DIR_ANONYMITY_REPORT.txt: terms found in the output; must be empty
  before sharing. It is written outside OUT_DIR because it quotes the terms.

Host containers that are not part of the benchmark runtime are kept in resources.csv with neutral
names (host-other-1, ...), so their load during the campaign stays visible. Only runs of stacks 1
and 2 are copied. Nothing is uploaded: the output is a local directory.

Usage: python3 scripts/build_supplement.py OUT_DIR --terms-file FILE
FILE lists one identifying term per line (names, institutions, hosts); keep it outside the
repository, since the repository itself is part of the output.
"""
import argparse
import csv
import io
import json
import re
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN = re.compile(r"^(memory|postgres|triplestore|triplestore-rdf)_L\d_stack[12]$")


def anonymise_resources(src: Path, dst: Path):
    names = {}
    with src.open(newline="") as fi, dst.open("w", newline="") as fo:
        r, w = csv.DictReader(fi), None
        for row in r:
            if w is None:
                w = csv.DictWriter(fo, fieldnames=r.fieldnames)
                w.writeheader()
            if row["label"].startswith("other:") and not row["container"].startswith("runtime-"):
                alias = names.setdefault(row["container"], f"host-other-{len(names) + 1}")
                row["label"], row["container"] = f"other:{alias}", alias
            w.writerow(row)


def copy_run(run: Path, out: Path):
    out.mkdir(parents=True, exist_ok=True)
    for name in ("index.json", "disk_end.json"):
        if (run / name).exists():
            shutil.copy2(run / name, out / name)
    if (run / "resources.csv").exists():
        anonymise_resources(run / "resources.csv", out / "resources.csv")
    log = run.parent / f"{run.name}.log"
    if log.exists():
        shutil.copy2(log, out.parent / log.name)
    n = 0
    for block in sorted(p for p in run.iterdir() if p.is_dir()):
        if not (block / "meta.json").exists():
            continue
        (out / block.name).mkdir(exist_ok=True)
        for name in ("meta.json", "requests.jtl"):
            if (block / name).exists():
                shutil.copy2(block / name, out / block.name / name)
        n += 1
    return n


def loader_manifest(src: Path, dst: Path):
    m = json.loads(src.read_text())
    m.get("args", {}).pop("api_key", None)
    m.get("args", {}).pop("provider_api_key", None)
    dst.write_text(json.dumps(m, indent=2))


def scan(out: Path, terms):
    hits = []
    pat = re.compile("|".join(re.escape(t) for t in terms), re.I)
    for f in sorted(out.rglob("*")):
        if f.is_file() and f.suffix != ".tar":
            text = f.read_text(errors="ignore")
            for m in pat.finditer(text):
                line = text.count("\n", 0, m.start()) + 1
                hits.append(f"{f.relative_to(out)}:{line}: {m.group(0)}")
    tar = out / "code" / "benchmark.tar"
    if tar.exists():
        listing = subprocess.run(["tar", "-xOf", str(tar)], capture_output=True).stdout.decode(errors="ignore")
        for m in pat.finditer(listing):
            hits.append(f"code/benchmark.tar (content): {m.group(0)}")
    return hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--terms-file", type=Path, required=True)
    a = ap.parse_args()
    out = a.out
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"{out} is not empty; choose a new directory")
    out.mkdir(parents=True, exist_ok=True)

    counts = {}
    exp, oexp = ROOT / "experiments", out / "experiments"
    for rel in ("main", "local/main"):
        for run in sorted(p for p in (exp / rel).iterdir() if p.is_dir() and RUN.match(p.name)):
            counts[run.name] = copy_run(run, oexp / rel / run.name)

    for rel in ("loads", "local/loads"):
        for d in sorted(p for p in (exp / rel).iterdir()
                        if p.is_dir() and (RUN.match(p.name) or re.match(r"^triplestore-rdf_L\d$", p.name))):
            (oexp / rel / d.name).mkdir(parents=True, exist_ok=True)
            for f in sorted(d.glob("*.json")):
                loader_manifest(f, oexp / rel / d.name / f.name)

    for rel in ("snapshots", "local/snapshots"):
        for f in sorted((exp / rel).glob("*/snapshot.json")):
            (oexp / rel / f.parent.name).mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, oexp / rel / f.parent.name / "snapshot.json")
    shutil.copy2(ROOT / "supplemental" / "README.md", out / "README.md")

    shutil.copytree(ROOT / "supplemental" / "static-analysis", out / "static-analysis",
                    ignore=shutil.ignore_patterns("__pycache__"))
    (out / "code").mkdir(exist_ok=True)
    subprocess.run(["git", "-C", str(ROOT), "archive", "--format=tar", "-o", str(out / "code" / "benchmark.tar"),
                    "HEAD"], check=True)

    terms = [t.strip() for t in a.terms_file.read_text().splitlines() if t.strip()]
    hits = scan(out, terms)
    (out.parent / f"{out.name}_ANONYMITY_REPORT.txt").write_text(
        f"{len(hits)} occurrences of {len(terms)} identifying terms\n" + "\n".join(hits) + "\n")
    blocks = sum(counts.values())
    print(f"{len(counts)} runs, {blocks} blocks -> {out}")
    print(f"anonymity: {len(hits)} occurrences (see {out.name}_ANONYMITY_REPORT.txt)")


if __name__ == "__main__":
    main()
