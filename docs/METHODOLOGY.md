# Methodology details

Details of the benchmark that the paper states only briefly (Sect. 5 of the paper). The
paper's tables are built from the raw measurements by `analysis/paper_tables.py`.

## Static analysis of the persistence paths

For every operation, the code path of EDC 0.15.1 was followed from the service to the store of
each back-end, and anything that can change the operation time was recorded as a candidate
parameter, with file:line pointers to EDC and TriplEDC and the effect expected before
measuring: 54 parameters, 21 of them varied in the campaign. The full table is
[`supplemental/static-analysis/parameters.md`](../supplemental/static-analysis/parameters.md)
(CSV: `parameters.csv`).

The parameters that shape the results:

- Whole-graph reads (TriplEDC, JSON layout): every query that is not a lookup by identifier
  reads every JSON literal of the type's graph and evaluates it in Java.
- Lease updates (TriplEDC, both layouts; rows NG-4 and TR-4): each polling iteration of a state
  machine sends one SPARQL update per polled state, even when no entity is eligible, so an idle
  connector keeps writing on TDB2's single writer.
- Cross-entity checks: deleting a policy definition checks the contract definitions that
  reference it; deleting an asset checks the negotiations whose agreement covers it. The
  PostgreSQL columns used by these checks have no index.
- The Baseline is not a lower bound: the in-memory stores answer any filtered query with a full
  reflective scan.
- Final states of the background population: the state machines poll only non-final states, so
  background negotiations are loaded FINALIZED and transfers TERMINATED, where they are not
  processed again.

## Population loading

`scripts/load_background.py` loads each population through the Management API of the consumer
connector with 8 parallel workers (`--workers`). Negotiations and transfers are created by real
exchanges of the Dataspace Protocol (DSP) with a provider that always runs PostgreSQL, and end
FINALIZED and TERMINATED. The Triplestore populations are loaded in chunks.

Each back-end and population level is loaded once, compacted with the consumer stopped (TDB2
compaction or `VACUUM FULL ANALYZE`) and copied; every replicate stack starts as fresh
containers from that copy.

## Energy and emissions

The machine exposes no energy counters, so energy is estimated with the model of Green
Algorithms (Lannelongue, Grealey and Inouye, Advanced Science 8(12), 2021,
doi:10.1002/advs.202100707, Eq. 1): E = t × (n_c × P_c × u_c + n_m × P_m) × PUE, where the
measured CPU time of the connector and database containers replaces t × n_c × u_c.

| Constant | Value | Source |
|---|---|---|
| P_c, power per core | 135 W / 16 cores = 8.44 W | Thermal design power (TDP) of the Intel Xeon Silver 4314 (Intel ARK 215269). An upper bound, since the virtual CPUs may be hardware threads |
| P_m, power of memory | 0.3725 W/GB | Green Algorithms, "Power draw from memory"; applied to the mean working set over the window |
| PUE | 1.0 | Computing equipment only (Green Algorithms gives 1.67 as a global average) |
| Carbon intensity | 108 g CO2e/kWh | Red Eléctrica, Informe del Sistema Eléctrico 2025 (March 2026), p. 8: 29.5 Mt CO2e from national generation; generation = 150,988 GWh renewable / 0.555 renewable share ≈ 272 TWh |

The constants are in `analysis/paper_tables.py` (`P_CORE_W`, `P_MEM_W_PER_GB`, `PUE`,
`CI_G_PER_KWH`).

## Changes made during the campaign

The paper states each change where it applies; failed runs are kept.

- Fuseki memory limit: raised from 5 GiB to 7 GiB after Fuseki was killed at the 5 GiB limit in
  a Triplestore run at L3; that stack was repeated.
- Request counts of whole-graph operations: on the Triplestore at L2 and L3, the operations
  that read every entity of their type send 5 warm-up and 30 measured requests, with a 600 s
  timeout instead of 60 s.
- Triplestore at S3: not measured at L2, since Fuseki ran out of memory while preparing those
  blocks.
- RDF layout: measured at L1 and L2 with S2 only, on a separate machine together with a new
  run of the JSON layout (`docs/RUN_TRIPLESTORE_RDF.md`).
- Energy and emissions: estimated after the campaign from the resource samples, as above.

## Baseline lock behavior

EDC's in-memory stores guard each store with one lock. Every polling iteration of a state
machine takes it to scan and sort the entities and lease the next batch
(`InMemoryStatefulEntityStore.java:76-88` in EDC 0.15.1), so a lease-taking command (terminate,
suspend) either finds the lock free and returns within a few milliseconds, or waits while an
iteration holds it. At L3, 24 % and 64 % of the negotiation terminate requests are slow
(≥ 50 ms) in the two stacks, with medians of 4 and 200 ms (Table S9 of the supplemental
material, from `analysis/exploration/memory_slow_share.csv`), and 13 requests failed with
HTTP 500 after the lock's 1 s timeout.
