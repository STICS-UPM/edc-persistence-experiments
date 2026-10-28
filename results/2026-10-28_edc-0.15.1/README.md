# Results 2026-10-28: Baseline (In-Memory) vs PostgreSQL, EDC 0.15.1

Full matrix of every operation on both local variants (`runtime/`): 4 size
classes × 3 asset counts × 3 thread counts × 10 repetitions, plus one warm-up
run per configuration. A short overview of the tests, results and
conclusions is in [SUMMARY.md](./SUMMARY.md). 10 experiments of 360 measured runs, 3,600 in total,
with 0 errors, 0 inconsistent runs and 0 failed post-run checks.

Run on the benchmark VM (`stics2test`: 8 CPUs, 16 GB, Linux 6.8, x86_64), one
variant at a time, each on a freshly started stack.

| Folder | Operation | System | Original folder (`experiments/`) | Commit |
|---|---|---|---|---|
| `create_memory` | create (S1/S2) | baseline | `perf_store_concurrency_2026-10-27_15-53-26` | 52de25d |
| `create_postgres` | create (S1/S2) | PostgreSQL | `perf_store_create_2026-10-27_17-00-39` | 9155140 |
| `read_memory` | read | baseline | `perf_store_read_2026-10-27_18-08-45` | 9155140 |
| `read_postgres` | read | PostgreSQL | `perf_store_read_2026-10-27_19-16-02` | 9155140 |
| `update_memory` | update | baseline | `perf_store_update_2026-10-27_20-29-57` | 9155140 |
| `update_postgres` | update | PostgreSQL | `perf_store_update_2026-10-27_21-37-20` | 9155140 |
| `delete_memory` | delete | baseline | `perf_store_delete_2026-10-27_22-51-58` | 9155140 |
| `delete_postgres` | delete | PostgreSQL | `perf_store_delete_2026-10-27_23-58-47` | 9155140 |
| `list_memory` | list | baseline | `perf_store_list_2026-10-28_01-11-51` | 9155140 |
| `list_postgres` | list | PostgreSQL | `perf_store_list_2026-10-28_02-29-34` | 9155140 |

The two create experiments ran on different commits. Between 52de25d and
9155140 only the CRUD plan, the scripts and the analysis changed; the create
plan, the runtime and the dataset generator are identical.

## Contents of Each Folder

- `metadata.json`: factors, run order and seed, datasets, calibration and
  snapshot hashes, commit, target image and resource limits, JMeter and Java
  versions, client hardware.
- `summary.csv`: one row per run (see the README's *Results* section).
- `datasets/`: the manifest of each dataset used (SHA-256 of every payload).
- `raw.tar.gz`: the raw JMeter results (`jtl/`) and logs (`logs/`).
- `comparison.csv`, `comparison_rep5.csv` (baseline folders only): the
  comparison with PostgreSQL over 10 and over the first 5 repetitions.

`figures/` holds the plots of [SUMMARY.md](./SUMMARY.md); to redraw them
(needs matplotlib, `analysis/requirements-plot.txt`):

```bash
python3 analysis/plot_results.py results/2026-10-28_edc-0.15.1
```

To recompute a comparison from the raw data:

```bash
tar xzf results/2026-10-28_edc-0.15.1/read_memory/raw.tar.gz -C results/2026-10-28_edc-0.15.1/read_memory
tar xzf results/2026-10-28_edc-0.15.1/read_postgres/raw.tar.gz -C results/2026-10-28_edc-0.15.1/read_postgres
python3 analysis/compare.py memory=results/2026-10-28_edc-0.15.1/read_memory postgres=results/2026-10-28_edc-0.15.1/read_postgres --out /tmp/read.csv
```

The extracted `jtl/` and `logs/` folders are git-ignored.

## Summary

Median PostgreSQL / baseline ratio over all configurations (latency ratio > 1
is slower, throughput ratio < 1 is fewer operations per second):

| Operation | p50, 1 thread | p95, 10 threads | throughput |
|---|---|---|---|
| create | ×1.9 | ×2.0 | 0.51–0.57 |
| read | ×1.8 | ×3.3 | 0.54–0.65 |
| update | ×2.1 | ×3.3 | 0.42–0.50 |
| delete | ×3.5 | ×5.5 | 0.31–0.36 |
| list | ×1.16 | ×1.1 | ~0.93 |

- PostgreSQL adds about 4–6 ms per operation (2–5 ms → 7–12 ms); the ratio
  is largest for delete, the cheapest operation in memory.
- The gap in tail latency widens with concurrency: p95 about ×2 with 1
  thread, ×3–5.5 with 10.
- List costs the same on both systems: its time grows with the number of
  assets returned and is dominated by their JSON-LD serialization.
- Asset size has little effect within the real range (1.5–4 KB); only the
  16 KB level makes PostgreSQL slightly worse, mainly for update and list.
- 5 and 10 repetitions lead to the same conclusions.
- Configurations with 10 assets are noisy on both systems (very short runs);
  the medians over all configurations are the figures to quote.
