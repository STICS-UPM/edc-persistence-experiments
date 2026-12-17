# Supplemental material: TriplEDC evaluation

This package holds the raw measurements, the static analysis and the code needed to rebuild every
table of the paper.

## Contents

| Path | What it holds |
|---|---|
| `code/benchmark.tar` | The benchmark: runtime (Docker Compose), data generator, workloads, resource sampler, functional check, analysis scripts |
| `experiments/main/<run>/` | Baseline, PostgreSQL and Literal-based runs: 2 stacks x 3 population levels |
| `experiments/local/main/<run>/` | RDF-native runs: 2 stacks x levels L1 to L3 (the L3 population converted offline from the Literal-based one) |
| `experiments/<...>/<run>/<block>/requests.jtl` | Every request of a block (JMeter CSV): timestamp, latency (ms), response code, warm-up or measured label |
| `experiments/<...>/<run>/<block>/meta.json` | Configuration of the block (entity, operation, size, clients), population before it, measurement window |
| `experiments/<...>/<run>/resources.csv` | CPU time and memory of each container, sampled about once per second (Docker Engine API). Containers outside the benchmark runtime are renamed `host-other-N` |
| `experiments/loads/`, `experiments/local/loads/` | Manifests of the population loader (counts, sizes, elapsed time) |
| `experiments/snapshots/`, `experiments/local/snapshots/` | Size of each database data directory after loading |
| `static-analysis/parameters.md` (`.csv`) | The 54 candidate parameters of persistence time, with file:line pointers to EDC v0.15.1 and TriplEDC |

A run is named `<backend>_L<level>_stack<n>`; a block is `<entity>_<operation>_<size>_c<clients>`.
Backends: `memory` (Baseline), `postgres` (PostgreSQL), `triplestore` (TriplEDC, JSON layout),
`triplestore-rdf` (TriplEDC, RDF layout). Size S4 in the data is S3 in the paper.

## Rebuilding the tables

```bash
mkdir benchmark && tar -xf code/benchmark.tar -C benchmark
cp -r experiments benchmark/
cd benchmark
python3 -m venv .venv && .venv/bin/pip install -r analysis/requirements-plot.txt
.venv/bin/python analysis/paper_tables.py experiments tables/
```

`tables/` then holds the LaTeX tables of the paper. `REPRODUCING.md` in the benchmark explains how
to run the measurement campaign itself.
