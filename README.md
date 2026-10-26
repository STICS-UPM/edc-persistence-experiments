# EDC Persistence Experiments

A reproducible test bench to characterize how the persistence layer of an EDC
connector behaves when assets are registered, and to compare stores: a
baseline, the PostgreSQL store used by our INESData connectors, and the SPARQL
triplestore extension
([STICS-UPM/triplestore-extension-connector](https://github.com/STICS-UPM/triplestore-extension-connector)).

The goal is not to register N assets once, but to measure how latency,
throughput, errors, and consistency respond to controlled factors, and to
compare those responses across stores against the baseline.

> **Status: work in progress.** The design below is being refined with the
> paper's authors. First target: baseline (in-memory persistence) vs
> PostgreSQL. Open decisions: whether assets are synthetic (with sizes
> calibrated on the real catalogue) or real metadata, and which EDC runtime is
> measured.

This repository started as a folder of the
[STICS dataspace framework](https://github.com/STICS-UPM/stics-dataspace-framework)
(`validation/performance/triplestore_concurrency/`) and was moved here to keep
the experiments separate from the framework.

## Experimental Design

| | |
|---|---|
| Systems | baseline (to be confirmed), PostgreSQL store, SPARQL triplestore store |
| Factor: asset size | `small`, `medium`, `large` (bytes of the serialized asset, from real metadata) |
| Factor: number of assets | 10, 50, 100 |
| Factor: concurrency | 1, 5, 10 threads (combinations with more threads than assets are skipped) |
| Factor: operation | create (S1/S2); read, update, delete, and mixed loads follow |
| Responses | latency p50/p95/p99, throughput, error rate, consistency (successful operations == assets) |
| Protocol | warm-up, 5 repetitions per configuration, clean store before each run, shuffled run order with a fixed seed |

**Why size is measured in bytes.** Both stores persist each asset as one
serialized JSON document: a JSON column in PostgreSQL, and a single JSON
literal (`edc:json11Serialization`) in the SPARQL store, which writes three
triples per asset regardless of how many properties it has. The payload size
is therefore what the stores actually handle; the asset's topic is irrelevant.

**Why transfers don't copy data.** The transferred bytes never go through the
store. What is persisted is state: negotiations, agreements, transfer
processes, and EDR entries. Scenarios involving transfers measure that state
machine (including the triplestore's lease algorithm), so they only need a
trivial local data endpoint.

## Structure

```
dataset/fetch_sk_catalog.py    freezes a snapshot of the Slovak national catalogue (SPARQL, needs network)
dataset/sources/sk-catalog/    the committed snapshot the benchmark runs on
dataset/generate_assets.py     builds EDC asset payloads of a size class from the snapshot (offline)
jmeter/S1_S2_create_assets.jmx S1 (sequential) / S2 (parallel): asset creation
scripts/install_jmeter.sh      downloads the pinned JMeter 5.6.3 and verifies its SHA-512 (into .tools/)
scripts/run_create.sh          runs the factor matrix and stores the results
analysis/summarize.py          summarizes the JTL files into summary.csv
env/stics.properties.example   template for the target environment (no password)
```

## Dataset

Assets are built from **real** metadata of the *Národný katalóg otvorených dát*
(`data.slovensko.sk`, DCAT-AP), queried through its public SPARQL endpoint
`https://data.slovensko.sk/api/sparql`.

### Snapshot (run once, committed)

```bash
python3 dataset/fetch_sk_catalog.py
```

It downloads the whole eligible population: datasets with a Slovak title, a
description, and at least one downloadable distribution licensed **CC BY 4.0
or CC0** according to the catalogue's *terms of use*. Records are ordered by
IRI, and the snapshot stores the exact SPARQL queries, their hash, the
download date, and the hash of the records. The file is gzipped
deterministically.

Current snapshot: `snapshot-2026-10-22.json.gz`, 17,131 datasets (2.9 MB),
`records_sha256 = 8d566614d560da697d8284bf292078e3b0322ac0650bb3a6e4024b881413dc12`.

### Assets (offline, deterministic)

```bash
python3 dataset/generate_assets.py --size-class large --count 50
```

Each record is mapped to an EDC Management API v3 asset that keeps its
original metadata (title, description, keywords, publisher, dates,
periodicity, NUTS coverage, licence, format, landing page) and its provenance
(`dct:source` = the dataset's IRI in the catalogue). The connector's
validator rejects assets without keywords, so the 93 records without any are
left out instead of being given invented ones: the population is **17,038
assets**.

Size of the population (bytes of the compact JSON create payload):

| min | P10 | median | P90 | max |
|---|---|---|---|---|
| 1,127 | 1,522 | 1,554 | 1,936 | 4,042 |

Real DCAT metadata is small and homogeneous: most of each asset is fixed
structure (context, licence and theme IRIs), and the median description is
only 47 bytes. Within the real range, size varies by at most ×3.6.

Each size class is a fixed pool of 100 assets (`--pool-size`): the 100
smallest, the 100 closest to the median, and the 100 largest. N assets are
drawn from the pool by systematic sampling over its size ranks, so **the size
distribution of a class doesn't change with N** (otherwise "the N largest"
would get smaller on average as N grows and size would be confounded with the
number of assets). Selections are nested (N=10 ⊂ N=50 ⊂ N=100).

| Class | Median bytes (N = 10 / 50 / 100) | Range (N = 100) |
|---|---|---|
| small | 1,287 / 1,287 / 1,287 | 1,127–1,304 |
| medium | 1,554 / 1,554 / 1,554 | 1,554 |
| large | 2,577 / 2,594 / 2,595 | 2,418–4,042 |

The output folder contains one create and one update payload per asset
(compact JSON), `assets.csv` for JMeter (with each asset's size and source
IRI), and `manifest.json` with the SHA-256 of every file, the selection's and
the population's size statistics, and the snapshot's hashes.

The `dataAddress` points to the original distribution, which the asset stores
never dereference. For transfer scenarios, `--data-base-url` points the assets
to a local endpoint instead (`<url>/<asset_id>`).

## S1 / S2: Asset Creation

The JMeter plan has three phases:

| Phase | What it does | Label in the JTL |
|---|---|---|
| setUp | Keycloak login (password grant) and prior deletion of the run's assets (204/404) | `AUTH token`, `PRE delete asset` |
| main | `POST /v3/assets`; threads share a single CSV reader, so each asset is created exactly once per run | `CREATE asset` (**the measurement**) |
| tearDown | deletes the created assets (204) | `TEARDOWN delete asset` |

With `threads=1` it is S1 (sequential); with `threads>1`, S2 (parallel, ramp-up 0).

### Running

```bash
cp env/stics.properties.example env/stics.properties   # point it at a test connector
export BENCH_PASSWORD='...'                            # from the connector's credentials.json
scripts/run_create.sh -e env/stics.properties
```

Options (defaults in brackets): `-z` size classes [`small medium large`], `-n`
asset counts [`10 50 100`], `-t` thread counts [`1 5 10`], `-r` repetitions
[5], `-w` warm-up runs per configuration [1], `-o` run-order seed, `-p` pause
between runs in seconds [5]. The default matrix has 27 configurations
(3 × 3 × 3), that is 162 runs with the default warm-up and repetitions.

Use a test connector: every run creates and deletes `stics-bench-*` assets.
The password is only written to a temporary properties file with 600
permissions and never appears on JMeter's command line.

### Results

They are stored in `experiments/perf_store_concurrency_<timestamp>/` (a
git-ignored folder):

- `metadata.json`: factors, shuffled run order and its seed, size statistics
  of every dataset and of the population, snapshot hashes, commit,
  `target_label`, target URL, JMeter and Java versions, and client hardware.
- `datasets/<class>_n<count>.json`: the manifest of each dataset used.
- `jtl/<S1|S2>_<class>_n<count>_t<threads>_r<rep>.jtl` (warm-up runs start
  with `warmup_`) and `logs/`.
- `summary.csv`: one row per run with its factors, the median asset size,
  samples, errors, mean/p50/p95/p99/max in ms, wall time, ops/s, response
  codes, and `consistent` (successful creations == number of assets).

To compare stores, run the same matrix against each connector, changing only
the `env/` file (and `target_label`).

## Upcoming Scenarios

S3 read/query, S4 update (the `update/` payloads are already generated), S5
delete, S6 mixed load, S7 concurrent updates of the same asset, and S8
negotiation/transfer with several control plane replicas (exercises the
triplestore's lease algorithm).

## License

The code in this repository is licensed under the [Apache License 2.0](./LICENSE).

The catalogue snapshot (`dataset/sources/sk-catalog/`) contains metadata
published by the Slovak National Open Data Catalogue. The distributions it
selects are licensed CC BY 4.0 or CC0, but the catalogue doesn't declare a
licence for the metadata records themselves. Resolve this before making the
repository or the snapshot public.
