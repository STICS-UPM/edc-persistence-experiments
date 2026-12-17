# TriplEDC Evaluation

Code of the evaluation of [TriplEDC](https://github.com/STICS-UPM/triplestore-extension-connector)
(DOI [10.5281/zenodo.25341509](https://doi.org/10.5281/zenodo.25341509)), an extension that allows
any triplestore with a SPARQL 1.1 endpoint to persist the entities of an Eclipse Dataspace
Components (EDC) 0.15.1 connector. It compares four persistence back-ends of the connector:

| Back-end | Persistence |
|---|---|
| Baseline | EDC's in-memory stores |
| PostgreSQL | EDC's SQL extension on PostgreSQL 16.10 |
| Literal-based | TriplEDC v0.1.0 on Apache Jena Fuseki 6.2.0 (each entity as one JSON-LD literal) |
| RDF-native | TriplEDC v0.2.0 on Apache Jena Fuseki 6.2.0 (each entity also as RDF triples in its own named graph) |

In the code and the raw data the back-ends are called `memory`, `postgres`, `triplestore` and
`triplestore-rdf`, and the entity size S3 of the paper is called `S4`.

## Supplemental material and data

| What | Where |
|---|---|
| Supplemental material of the paper (design, functional check, setup, every result per pair and configuration, parameters) | [`supplemental/TriplEDC-supplemental-material.pdf`](supplemental/TriplEDC-supplemental-material.pdf) |
| Raw measurements (CC BY 4.0) | DOI [10.5281/zenodo.25344319](https://doi.org/10.5281/zenodo.25344319) |
| This code, archived | DOI [10.5281/zenodo.25341659](https://doi.org/10.5281/zenodo.25341659) |
| Method: factors, metrics, energy model | [`docs/METHODOLOGY.md`](docs/METHODOLOGY.md) |
| Functional check (41 steps) | [`docs/background_and_functional_check.md`](docs/background_and_functional_check.md), reports in [`results/functional-check`](results/functional-check) |
| Parameters that can change the time of an operation | [`supplemental/static-analysis`](supplemental/static-analysis) |
| Running the RDF-native back-end | [`docs/RUN_TRIPLESTORE_RDF.md`](docs/RUN_TRIPLESTORE_RDF.md) |

Every table and figure of the paper and of the supplemental material is rebuilt from the raw
measurements, extracted at the root of this repository, with:

```bash
python3 analysis/paper_tables.py experiments OUT_DIR
python3 analysis/appendix_figures.py experiments OUT_DIR
```

[REPRODUCING.md](./REPRODUCING.md) gives the steps to run the bench on your own machine.

## History

This repository started as a folder of the
[STICS dataspace framework](https://github.com/STICS-UPM/stics-dataspace-framework)
(`validation/performance/triplestore_concurrency/`). The sections below describe the first pilot
of the bench (baseline vs PostgreSQL, October 2026); the campaign of the paper extends it as
described in [`docs/METHODOLOGY.md`](docs/METHODOLOGY.md).

## Experimental Design

| | |
|---|---|
| Systems | vanilla EDC 0.15.1 control plane with: in-memory stores (**baseline**), EDC SQL stores on PostgreSQL, SPARQL triplestore stores (next) |
| Factor: asset size | `small`, `medium`, `large`: exact bytes of the serialized asset, at the P10, P90 and maximum of a real catalogue; `xlarge` (16 KB): sensitivity level outside the real range |
| Factor: number of assets | 10, 50, 100 |
| Factor: concurrency | 1, 5, 10 threads (combinations with more threads than assets are skipped) |
| Factor: operation | create (S1/S2), read, update, delete, list (S3–S5); mixed loads follow |
| Responses | latency p50/p95/p99, throughput, error rate, consistency (successful operations == assets, and the persisted state checked after the run) |
| Protocol | warm-up, 10 repetitions per configuration, clean store before each run, shuffled run order with a fixed seed |
| Analysis | latency percentiles pooled over the repetitions (5 or 10, `--max-rep`); throughput as the median across repetitions |

**Why size is measured in bytes.** Both stores persist each asset as one
serialized JSON document: a JSON column in PostgreSQL, and a single JSON
literal (`edc:json11Serialization`) in the SPARQL store, which writes three
triples per asset regardless of how many properties it has. The payload size
is therefore what the stores actually handle; the asset's topic is irrelevant.

**Why one vanilla runtime.** The systems differ only in the store
implementations: same EDC version (0.15.1, the version the triplestore
extension targets), same extensions, same JVM image, heap and CPU/memory caps.
Measuring our INESData connectors instead would add their own extensions,
Keycloak and the deployment's network to every measurement, and the baseline
would not be the same connector with another store. INESData remains the plan
B if a result must be shown on a production connector.

**Why synthetic assets.** Real metadata ties the benchmark to a third party's
content (non-English, without a declared licence for the metadata records, and
able to change or go offline). Synthetic assets keep what matters to a store,
the size and the shape of the serialized asset, calibrated on the real
catalogue, and make every byte reproducible.

**Why transfers don't copy data.** The transferred bytes never go through the
store. What is persisted is state: negotiations, agreements, transfer
processes, and EDR entries. Scenarios involving transfers measure that state
machine (including the triplestore's lease algorithm), so they only need a
trivial local data endpoint.

## Structure

```
REPRODUCING.md                  step-by-step guide to run every experiment locally
results/                        published results (summaries + compressed raw JMeter data)
runtime/                        vanilla EDC 0.15.1 control plane: Gradle build, Dockerfile, docker-compose (memory / postgres / triplestore, plus a provider connector for negotiations and transfers)
runtime/triplestore/            fetches the triplestore extension at a pinned commit and applies the two compile patches
runtime/fuseki/                 Apache Jena Fuseki 6.2.0 image (release tarball, SHA-512 checked)
dataset/fetch_sk_catalog.py     freezes a snapshot of the Slovak national catalogue (SPARQL, needs network)
dataset/sources/sk-catalog/     the committed snapshot the calibration is derived from
dataset/calibrate.py            derives calibration.json (size distribution and shape of real assets) from the snapshot
dataset/calibration.json        aggregate statistics only, no record content
dataset/generate_assets.py      builds synthetic asset payloads of a size class from the calibration (offline)
jmeter/S1_S2_create_assets.jmx  S1 (sequential) / S2 (parallel): asset creation
jmeter/S3_S5_read_update_delete_list.jmx  read, update, delete and list assets (-Jop)
scripts/install_jmeter.sh       downloads the pinned JMeter 5.6.3 and verifies its SHA-512 (into .tools/)
scripts/run_matrix.sh           runs the factor matrix of one operation against one target and stores the results
scripts/run_comparison.sh       runs the same matrix against each local variant, each on a fresh stack
analysis/summarize.py           summarizes the JTL files into summary.csv
bench/                          shared code: payload generator for the six entity types, Management API client
scripts/functional_check.py     functional entry check of a back-end (docs/background_and_functional_check.md)
scripts/load_background.py      loads a background population of one entity type
tests/                          tests of the payloads and both tools against a fake Management API
analysis/compare.py             compares systems against the baseline (comparison.csv)
analysis/plot_results.py        draws the figures of a results folder (needs matplotlib)
env/*.properties.example        targets: edc-memory, edc-postgres (API key), inesdata (Keycloak, no password)
```

## Runtime

`runtime/` builds the EDC 0.15.1 control plane twice from the same Gradle
project, without any code of our own:

| Variant | Dependencies | Stores |
|---|---|---|
| `memory` (baseline) | `controlplane-base-bom` + `iam-mock` | EDC's default in-memory stores |
| `postgres` | the same + `controlplane-feature-sql-bom` | EDC SQL stores (assets, policies, contract definitions, negotiations, transfers, EDRs, leases...) on PostgreSQL 16.10 |

`iam-mock` replaces the dataspace identity (DCP), which is outside the scope
of a persistence benchmark. The management API is protected with EDC's
token-based auth (static `X-Api-Key`), so no Keycloak is involved.

```bash
cd runtime
docker compose --profile memory up -d --build     # or --profile postgres
```

The images are built from source in a pinned JDK image and run on a pinned
JRE image (both by digest), with the same heap (`-Xms1g -Xmx1g`) and the same
caps (2 CPUs, 2 GiB) for the connector. In the `postgres` variant the database
is an extra container with its own caps (2 CPUs, 2 GiB, default configuration,
no tuning, no volume): its cost is part of the system under test. EDC creates
its tables at start-up (`edc.sql.schema.autocreate`). Both variants expose the
management API on `127.0.0.1:29193/management` (`BENCH_MGMT_PORT`), so only
one runs at a time and the benchmark target doesn't change between systems.
The container healthcheck uses the observability API, which doesn't touch
the stores.

The connector under test is a control plane only: S1–S7 don't need a data
plane. For negotiations and transfers the provider connector embeds one
(plan decision D54; `docs/background_and_functional_check.md`).

## Dataset

Assets are **synthetic**, calibrated on **real** metadata of the *Národný
katalóg otvorených dát* (`data.slovensko.sk`, DCAT-AP).

### Snapshot (run once, committed)

```bash
python3 dataset/fetch_sk_catalog.py
```

It downloads the whole eligible population through the public SPARQL endpoint
`https://data.slovensko.sk/api/sparql`: datasets with a Slovak title, a
description, and at least one downloadable distribution licensed **CC BY 4.0
or CC0** according to the catalogue's *terms of use*. Records are ordered by
IRI, and the snapshot stores the exact SPARQL queries, their hash, the
download date, and the hash of the records. The file is gzipped
deterministically.

Current snapshot: `snapshot-2026-10-22.json.gz`, 17,131 datasets (2.9 MB),
`records_sha256 = 8d566614d560da697d8284bf292078e3b0322ac0650bb3a6e4024b881413dc12`.

### Calibration (offline, committed)

```bash
python3 dataset/calibrate.py
```

Every record is mapped to the EDC Management API v3 asset our connectors
would publish for it. The connector's validator rejects assets without
keywords, so the 93 records without any are left out: the population is
**17,038 assets**. `calibration.json` keeps only aggregate statistics, so it
(and the synthetic datasets) can be published even though the catalogue
declares no licence for its metadata records:

Size of the population (bytes of the compact JSON create payload):

| min | P10 | median | P90 | max |
|---|---|---|---|---|
| 1,127 | 1,522 | 1,554 | 1,936 | 4,042 |

Shape of a typical asset: the optional properties present in at least half of
the records (media type, modification date, periodicity, format, theme,
spatial coverage) and the median number of values of the multi-valued ones
(1 keyword, 1 theme, 2 spatial IRIs). The median description is 47 bytes.

### Assets (offline, deterministic)

```bash
python3 dataset/generate_assets.py --size-class large --count 50
```

Every asset has the typical shape, English text drawn from a fixed word list,
`example.org` identifiers, and an `HttpData` address on a local endpoint we
control (`--data-base-url`, default `http://bench-data:8080/assets`; the
stores never dereference it). Only the description changes length, so that
**every asset of a size class has exactly the target size** and size is the
only difference between classes:

| Class | Target | Quantile of the real distribution |
|---|---|---|
| small | 1,522 B | P10 (lower end of the typical range) |
| medium | 1,936 B | P90 (upper end of the typical range) |
| large | 4,042 B | max (the largest real asset) |
| xlarge | 16,384 B | none: a sensitivity level, ~4× the largest real asset |

`xlarge` is not a realistic size. The real range is narrow (80 % of the assets
are between 1.5 and 1.9 KB), so a result like "size has no effect" is only
credible if the stores were also exposed to a clearly larger payload.

The real minimum (1,127 B) can't be reached with the typical shape (1,453 B
with an empty description; the smallest records lack optional properties),
and P10 and the median differ by only 32 bytes, so the median would not be a
distinct level. `--class-quantiles` changes the mapping.

Asset k of a class is the same whatever N, so selections are nested (N=10 ⊂
N=50 ⊂ N=100). Text comes from a SHA-256 counter stream rather than Python's
`random` module, whose algorithms may change between versions: the output is
byte-identical for the same arguments and calibration. The update payloads
have the same size as the create payloads.

The output folder contains one create and one update payload per asset
(compact JSON), `assets.csv` for JMeter, and `manifest.json` with the SHA-256
of every file, the target size and quantile, and the hashes of the
calibration and the snapshot.

## S1 / S2: Asset Creation

The JMeter plan has three phases:

| Phase | What it does | Label in the JTL |
|---|---|---|
| setUp | authentication (static API key, or Keycloak password grant) and prior deletion of the run's assets (204/404) | `AUTH api key` / `AUTH token`, `PRE delete asset` |
| main | `POST /v3/assets`; threads share a single CSV reader, so each asset is created exactly once per run | `CREATE asset` (**the measurement**) |
| tearDown | deletes the created assets (204) | `TEARDOWN delete asset` |

With `threads=1` it is S1 (sequential); with `threads>1`, S2 (parallel, ramp-up 0).

## S3–S5: Read, Update, Delete, List

`jmeter/S3_S5_read_update_delete_list.jmx` measures one operation per run
(`-Jop`), on a store that holds exactly the run's N assets:

| Phase | What it does | Label in the JTL |
|---|---|---|
| setUp | authentication, prior deletion (204/404) and creation of the run's N assets (200), not measured | `PRE delete asset`, `SEED create asset` |
| main | the measured operation, each asset exactly once per run (shared CSV reader) | see below (**the measurement**) |
| tearDown | checks the state the operation left in the store, then deletes the assets (204/404) | `VERIFY asset ...`, `TEARDOWN delete asset` |

| Operation | Request | Success | Check after the run |
|---|---|---|---|
| `read` | `GET /v3/assets/{id}` | 200, body has the asset's `@id` | asset unchanged (version 1.0.0) |
| `update` | `PUT /v3/assets` with the update payload (version 1.1.0, same size) | 204 | asset updated (version 1.1.0) |
| `delete` | `DELETE /v3/assets/{id}` | 204 | asset gone (404) |
| `list` | `POST /v3/assets/request`, limit N | 200 and exactly N assets | assets unchanged |

For `list`, each CSV row is one request that returns all N assets, so the
cost of a query grows with the size of the store. A failed `VERIFY` (a lost
update or delete) makes the run inconsistent, even if every measured request
succeeded. Runs are named `READ_*`, `UPDATE_*`, `DELETE_*` and `LIST_*`.

### Running

Both local variants, one after the other, each on a freshly started stack:

```bash
scripts/run_comparison.sh                                   # create, full matrix, both variants
scripts/run_comparison.sh -S "read update delete list"      # the other operations
scripts/run_comparison.sh -z small -n 10 -t "1 5" -r 1      # quick check
python3 analysis/compare.py memory=experiments/<dir> postgres=experiments/<dir>
```

One target only (`env/edc-memory.properties`, `env/edc-postgres.properties`
are created from their templates; a Keycloak target needs `BENCH_PASSWORD`):

```bash
scripts/run_matrix.sh -e env/edc-memory.properties -s update
cp env/inesdata.properties.example env/inesdata.properties && export BENCH_PASSWORD='...'
scripts/run_matrix.sh -e env/inesdata.properties
```

Options (defaults in brackets): `-s` operation [`create`], `-z` size classes [`small medium large xlarge`], `-n`
asset counts [`10 50 100`], `-t` thread counts [`1 5 10`], `-r` repetitions
[10], `-w` warm-up runs per configuration [1], `-o` run-order seed, `-p` pause
between runs in seconds [5]. The default matrix has 36 configurations
(4 × 3 × 3), that is 396 runs per system and operation with the default
warm-up and repetitions (about 80 minutes each on the benchmark VM).

Use a test connector: every run creates and deletes `stics-bench-*` assets.
A Keycloak password is only written to a temporary properties file with 600
permissions and never appears on JMeter's command line.

### Results

They are stored in `experiments/perf_store_<operation>_<timestamp>/` (a
git-ignored folder):

- `metadata.json`: factors, shuffled run order and its seed, size of every
  dataset and of the real population, calibration and snapshot hashes, commit,
  `target_label`, target URL, image and resource limits of the target
  containers, JMeter and Java versions, and client hardware.
- `datasets/<class>_n<count>.json`: the manifest of each dataset used.
- `jtl/<S1|S2|READ|UPDATE|DELETE|LIST>_<class>_n<count>_t<threads>_r<rep>.jtl` (warm-up runs start
  with `warmup_`) and `logs/`.
- `summary.csv`: one row per run with its factors, the median asset size,
  samples, errors, mean/p50/p95/p99/max in ms, wall time, ops/s, response
  codes, failed post-run checks (`verify_errors`), and `consistent`
  (successful operations == number of assets and no failed check).

Published results are in [`results/`](./results/); the first full run is
[`results/2026-10-28_edc-0.15.1/`](./results/2026-10-28_edc-0.15.1/).

To compare stores, run the same matrix against each system, changing only
the `env/` file. `analysis/compare.py` matches the configurations of every
system, computes p50/p95/p99 over the latencies of all repetitions together
(with N=10 one repetition has only 10 samples, so its own p95 is in practice
its slowest request), takes the median throughput across repetitions, and
writes each system's ratio to the baseline in `comparison.csv`. `--max-rep 5`
analyses the first 5 repetitions only. Repetitions with errors or inconsistent
counts are reported, not dropped.

## Upcoming Scenarios

S6 mixed load, S7 concurrent updates of the same asset, and S8
negotiation/transfer with several control plane replicas (exercises the
triplestore's lease algorithm).

## License

The code in this repository is licensed under the [Apache License 2.0](./LICENSE).

The catalogue snapshot (`dataset/sources/sk-catalog/`) contains metadata
published by the Slovak National Open Data Catalogue. The distributions it
selects are licensed CC BY 4.0 or CC0, but the catalogue doesn't declare a
licence for the metadata records themselves. Resolve this before making the
snapshot public, or publish only `calibration.json` and the synthetic
datasets, which contain no record content.
