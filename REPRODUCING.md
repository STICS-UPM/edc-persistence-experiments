# Reproducing the Experiments

Step-by-step guide to run the baseline (in-memory) vs PostgreSQL experiments
on your own machine, from a fresh clone to the comparison tables. The design
and the reasons behind it are in the [README](./README.md).

Absolute latencies depend on the hardware; what should hold on any machine are
the PostgreSQL / baseline ratios.

## 1. Requirements

| Tool | Used for |
|---|---|
| `git` | the scripts must run inside a clone (the commit is recorded with the results) |
| Docker with `docker compose` v2 | building and running the connectors and PostgreSQL |
| Java 17 (JRE) | running JMeter (downloaded by the scripts) |
| Python 3.9+ | generating the assets and analysing the results (standard library only) |
| `bash` 4+, `curl`, `sha512sum` | the scripts |

At least **8 GB of RAM and 4 cores**: the connector and PostgreSQL are capped
at 2 CPUs and 2 GiB each. Linux and Windows with WSL2 work as they are. On
macOS the system bash (3.2) is too old: `brew install bash coreutils`.

## 2. Clone

```bash
git clone git@github.com:STICS-UPM/edc-persistence-experiments.git
cd edc-persistence-experiments
git checkout feature/edc-0.15.1-runtime-variants   # until it is merged into main
```

## 3. The Systems Under Test

`runtime/` builds a vanilla EDC 0.15.1 control plane twice, with no code of
our own:

| File | What it defines |
|---|---|
| `launchers/memory/build.gradle.kts` | baseline: `controlplane-base-bom` + `iam-mock`, in-memory stores |
| `launchers/postgres/build.gradle.kts` | the same + `controlplane-feature-sql-bom`: every store on PostgreSQL |
| `Dockerfile` | builds the jar in a pinned JDK 17 image, runs it on a pinned JRE 17 image, 1 GiB heap |
| `config/connector.properties` | ports; management API 19193, published on the host as `127.0.0.1:29193`; static `X-Api-Key: bench-api-key` |
| `docker-compose.yml` | profiles `memory` and `postgres`; PostgreSQL 16.10 in its own container, no volume |

To try one by hand (the first `up` builds the image, a few minutes):

```bash
docker compose -f runtime/docker-compose.yml --profile postgres up -d --build
python3 dataset/generate_assets.py --size-class small --count 10

# create, read and list an asset
curl -s -X POST http://127.0.0.1:29193/management/v3/assets \
  -H "X-Api-Key: bench-api-key" -H "Content-Type: application/json" \
  --data @dataset/generated/stics-bench-small-n10-1522B/create/stics-bench-s0000.json
curl -s http://127.0.0.1:29193/management/v3/assets/stics-bench-s0000 -H "X-Api-Key: bench-api-key"
curl -s -X POST http://127.0.0.1:29193/management/v3/assets/request \
  -H "X-Api-Key: bench-api-key" -H "Content-Type: application/json" \
  --data '{"@context":{"@vocab":"https://w3id.org/edc/v0.0.1/ns/"},"@type":"QuerySpec","limit":10}'

# the asset as PostgreSQL stores it (one JSON document per asset)
docker exec -it runtime-postgres-1 psql -U edc -d edc \
  -c "select asset_id, length(properties::text) from edc_asset;"

docker compose -f runtime/docker-compose.yml --profile postgres down -v
```

`--profile memory` works the same way, without the `psql` step. Only one
profile may run at a time: both use port 29193.

## 4. Quick Check (about 5 minutes)

```bash
scripts/run_comparison.sh -S "create read update delete list" -z small -n 10 -t "1 5" -r 1
```

It starts each variant on a fresh stack, runs a reduced matrix of every
operation, and ends with one line per operation and variant
(`read memory=experiments/...`). The first run downloads JMeter into `.tools/`.

## 5. Full Matrix (about 12–13 hours)

4 size classes × 3 asset counts × 3 thread counts × 10 repetitions, for 5
operations on 2 variants (about 75 minutes per operation and variant):

```bash
scripts/run_comparison.sh > run_create.log 2>&1
scripts/run_comparison.sh -S "read update delete list" > run_crud.log 2>&1
```

Keep the machine otherwise idle while they run. Each (operation, variant)
writes `experiments/perf_store_<operation>_<timestamp>/` with
`metadata.json`, the manifests of the datasets, the raw JTL files and
`summary.csv`.

## 6. Analysis

The result folders are listed at the end of each log:

```bash
grep "=" run_create.log run_crud.log
```

For each operation:

```bash
python3 analysis/compare.py memory=experiments/<memory dir> postgres=experiments/<postgres dir>
python3 analysis/compare.py memory=experiments/<memory dir> postgres=experiments/<postgres dir> --max-rep 5
```

They write `comparison.csv` and `comparison_rep5.csv` into the memory folder:
pooled p50/p95/p99, median throughput, and the ratios to the baseline.

A valid experiment has, in every row of `summary.csv`, `errors=0`,
`verify_errors=0` and `consistent=True`.

## Reference Results (2026-10-28)

Benchmark VM, 10 repetitions, all 3,600 runs without errors or failed checks.
Median PostgreSQL / baseline ratio over all configurations:

| Operation | p50, 1 thread | p95, 10 threads | throughput |
|---|---|---|---|
| create | ×1.9 | ×2.0 | 0.51–0.57 |
| read | ×1.8 | ×3.3 | 0.54–0.65 |
| update | ×2.1 | ×3.3 | 0.42–0.50 |
| delete | ×3.5 | ×5.5 | 0.31–0.36 |
| list | ×1.16 | ×1.1 | ~0.93 |

5 and 10 repetitions lead to the same conclusions. The data, including the raw
JMeter results, is in [`results/2026-10-28_edc-0.15.1/`](./results/2026-10-28_edc-0.15.1/).
