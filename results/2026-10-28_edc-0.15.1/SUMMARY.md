# Summary: Asset Persistence in EDC, In-Memory vs PostgreSQL

## What Was Tested

**Question.** How much does persisting assets in PostgreSQL cost compared with
the in-memory baseline, and how does that cost change with the asset size, the
number of assets and the concurrency?

**Systems.** The same vanilla Eclipse EDC 0.15.1 control plane (no code of our
own), built twice; only the stores differ:

- **Baseline:** EDC's in-memory stores.
- **PostgreSQL:** EDC's SQL stores on PostgreSQL 16.10, in a separate container.

Same JVM image, 1 GiB heap, 2 CPUs and 2 GiB for the connector in both; the
database has its own 2 CPUs and 2 GiB. Static API key, no Keycloak.

**Operations** on the Management API v3: create, read, update, delete and list
assets.

**Factors:**

| Factor | Levels |
|---|---|
| Asset size | 1,522 B (P10), 1,936 B (P90), 4,042 B (max) of the Slovak national catalogue (17,038 records); 16,384 B as a sensitivity level |
| Number of assets | 10, 50, 100 |
| Concurrency | 1, 5, 10 threads |

Assets are synthetic and deterministic, with the size and shape of the real
ones. Each configuration ran 10 times after one warm-up run, in a shuffled
order, on a clean store, each operation and system on a freshly started
stack. After every run the persisted state was checked (assets unchanged,
updated or deleted, as expected).

**Volume:** 5 operations × 2 systems × 360 runs = 3,600 runs, with 0 errors,
0 inconsistent counts and 0 failed state checks.

## Results

Median PostgreSQL / baseline ratio over all configurations (latency: × slower;
throughput: share of the baseline's operations per second):

| Operation | p50, 1 thread | p95, 10 threads | Throughput |
|---|---|---|---|
| Create | ×1.9 | ×2.0 | 51–57 % |
| Read | ×1.8 | ×3.3 | 54–65 % |
| Update | ×2.1 | ×3.3 | 42–50 % |
| Delete | ×3.5 | ×5.5 | 31–36 % |
| List | ×1.16 | ×1.1 | ~93 % |

![PostgreSQL / baseline latency ratio per operation and thread count](./figures/ratio_by_operation.png)

Example, 1,936 B assets, 100 assets (baseline → PostgreSQL):

| Operation | p50, 1 thread | p95, 10 threads | ops/s, 10 threads |
|---|---|---|---|
| Create | 5 → 9 ms | 15 → 38 ms | 1,236 → 550 |
| Read | 3 → 5 ms | 7 → 25 ms | 1,654 → 855 |
| Update | 3 → 8 ms | 8 → 34 ms | 1,639 → 585 |
| Delete | 1 → 7 ms | 6 → 33 ms | 2,356 → 614 |
| List (100 assets) | 36 → 40 ms | 381 → 379 ms | 33 → 33 |

![Latency and throughput vs threads, 100 assets of 1.9 KB](./figures/absolute_n100.png)

![Effect of asset size on the PostgreSQL overhead](./figures/size_effect.png)

## Conclusions

1. **PostgreSQL adds a fixed cost of about 4–6 ms per operation**, which
   roughly halves the throughput of create, read and update and cuts that of
   delete to a third (the cheapest operation in memory).
2. **Concurrency widens the gap in the tail**: p95 is about ×2 with 1 thread
   and ×3–5.5 with 10, as requests queue for the database.
3. **List does not depend on the store**: its cost grows with the number of
   assets returned and is the same on both systems; serializing the assets
   dominates.
4. **Asset size barely matters** within the real range (1.5–4 KB); only the
   16 KB level makes PostgreSQL slightly worse.
5. **5 and 10 repetitions give the same conclusions.** Runs with 10 assets are
   noisy on both systems; the medians over all configurations are the figures
   to quote.

The figures are drawn by `analysis/plot_results.py` from the `comparison.csv`
files. The data behind every figure is in this folder (see [README.md](./README.md)).
