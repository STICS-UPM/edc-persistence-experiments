# Background Loading and Functional Check

Two tools prepare a back-end before it is measured:

| Tool | What it does | Plan decision |
|---|---|---|
| `scripts/functional_check.py` | Checks that a back-end stores and returns every entity correctly. A back-end is measured only after it passes. | D37 |
| `scripts/load_background.py` | Fills a store with N entities of one type and size before the measured operations run. | D27, D42, D43, proposal F2b |

Both use only the Python standard library and talk to EDC through the Management API v3,
so they work the same on the in-memory, PostgreSQL and triplestore back-ends. Payloads come
from `bench/payloads.py`; the request shapes follow EDC v0.15.1's own end-to-end fixtures.

## Payload sizes

Size is the number of bytes of the compact UTF-8 JSON of the request body (D40):

| Level | Bytes | Use |
|---|---|---|
| `S1` | 200 | small (D41); see the note below |
| `1K` | 1,024 | exploratory phase, below the TOAST threshold |
| `S2` | 2,048 | realistic level, confirmatory subset (D33, D41) |
| `4K` | 4,096 | exploratory phase, above the TOAST threshold |
| `S4` | 204,800 | large (D41) |

Each entity grows by repeating its own structure (D40): asset data dictionary columns (from
20 KB on, D26), policy permissions, contract definition selector criteria, transfer private
properties. A negotiation's size is the size of the contract policy it carries. Free text
contains quotes, line breaks, tabs, a backslash and accented characters (D24); `--plain-text`
removes them, for diagnosis only.

**S1 is below the smallest valid body** of some entities: 219 B for a policy definition,
297 B for an asset and a transfer request, 356 B for a contract definition. The tools then
use the smallest body and record its actual size in the manifest.

To see a payload without sending anything:

```bash
python3 scripts/load_background.py --entity asset --count 1 --size S2 --dry-run
```

## The triplestore variant

`runtime/` builds a third variant with the SPARQL stores of the triplestore extension
(STICS-UPM/triplestore-extension-connector) on Apache Jena Fuseki 6.2.0 (TDB2, plan decision D32):

```bash
runtime/triplestore/fetch_extension.sh      # downloads the extension at the pinned commit, copies the N1 tests
docker compose -f runtime/docker-compose.yml --profile triplestore up -d --build
```

| Part | What | Where |
|---|---|---|
| Extension sources | Commit `70eb693` of branch `fixes-2026-11-26` (meeting fixes `0bc31a9`, the meta-subject layout of D52 `65188d4`, the FN-16 results parser `ed35d4f`, absolute IRIs as ids for FN-10a `5d70751`, the data plane instance clock for FN-17 `ec6dc55`, the SPARQL literal escaping for FN-11 `4f68836`, the lease stores' JSON escaping for FN-9 `b83184d`; and, on 2026-12-01, the lease poll for FN-8 `f3bf329`, query filters and asset count for FN-2/FN-3 `46c91d0`, leases by id for FN-10b `b1ea20c`, the transfer fields and correlation index for FN-20/FN-13 `7260d28`, the data address resolver for FN-21 `6831e35`, policy delete for FN-4 `70eb693`), downloaded by the script, not versioned here | `runtime/launchers/triplestore/src/` (git-ignored) |
| Patches | None applied. Patches 0001 (D48 helpers), 0002 (FN-14), 0003 (D52) and 0004 (FN-16) are now in the branch and kept for the record | `runtime/triplestore/superseded/` |
| N1 tests | The stores on an in-memory TDB2 dataset; see below | `runtime/triplestore/tests/` |
| Stores used | asset, policy definition, contract definition, contract negotiation (and agreements), transfer process, EDR index and cache, data plane instance: the counterparts of EDC's SQL BOM | `runtime/triplestore/fetch_extension.sh` |
| Left out | participant context and identity stores (not in the SQL BOM), ODRE data plane interceptor, sample vault seeder | same |
| Fuseki | Apache release tarball checked against its SHA-512, Java 21, one TDB2 dataset `edc` with `/edc/query` and `/edc/update`, no volume, 1 GiB heap, 2 CPUs, 2 GiB | `runtime/fuseki/Dockerfile` |

With the fixes of 2026-12-01 the functional check gives the same result on the triplestore as in memory:
38 passed, 0 failed, 1 skipped (X-8, which needed a data plane in both variants). With the data plane of
2026-12-02 (D54) all three variants pass every check: 41 passed, 0 failed, 0 skipped. Still open: FN-5 (error codes),
FN-10c, FN-18 and FN-19, none on the measured paths. The contract definition store's graph is set in the compose file,
because its default is the text of the configuration key (`SparqlContractDefinitionStoreExtension.java:24-27`).
The policy monitor and JTI validation stores have no SPARQL counterpart and stay in memory,
while the postgres variant puts them in PostgreSQL; neither belongs to the six entities studied.

## What the exchange part needs

Negotiations, agreements and transfers need two connectors: a consumer (`--mgmt`) and a
provider (`--provider-mgmt`, `--provider-id`, `--provider-dsp`). The connector under test is
the consumer; add a provider profile to the profile under test:

```bash
docker compose -f runtime/docker-compose.yml --profile postgres --profile provider-memory up -d --build
docker compose -f runtime/docker-compose.yml --profile postgres --profile provider-postgres up -d --build
```

| | Consumer (under test) | Provider |
|---|---|---|
| Profiles | `memory`, `postgres`, `triplestore` | `provider-memory`, `provider-postgres`, `provider-triplestore` |
| Management API on the host | `127.0.0.1:29193/management` | `127.0.0.1:39193/management` |
| Name in the compose network | `edc-consumer` | `edc-provider` |
| Participant id | `bench-consumer` | `bench-provider` |
| DSP address (as seen by the other connector) | `http://edc-consumer:19194/protocol/2025-1` | `http://edc-provider:19194/protocol/2025-1` |

The participant id and the DSP callback address are set with environment variables, which EDC
applies after `connector.properties`; they do not touch the stores. The protocol is
`dataspace-protocol-http:2025-1`; EDC appends the `/2025-1` path to the callback itself. Which
store the provider should use is open (plan question Q27).

**Resources.** With `postgres` and `provider-postgres` the four containers are capped at 2 CPUs
each, 8 in total, the size of the benchmark VM, and the load generator runs on top. The
provider then competes for CPU with the system under test; report it, or measure the
catalogue entities without a provider.

**Data plane (D54).** Only the provider has one, embedded in its image: the provider services
build with `DATAPLANE=true` (Dockerfile), which adds `runtime/launchers/dataplane` to the
variant's launcher. It holds EDC 0.15.1's data plane modules, as in the provider of EDC Samples
transfer-00 (`data-plane-core`, `-self-registration`, `-signaling-api`, `-http`, `-iam`,
`control-plane-api-client`), and `BenchDataPlaneExtension`, the only code of ours in the
runtime. That extension registers the public endpoint generator for `HttpData` that HttpData-PULL
transfers need (EDC 0.15.1 ships none: `data-plane-public-api-v2` was last released for 0.14.1),
and stores an EC key pair, generated at start, in the in-memory vault for the EDR tokens. The
endpoint is only written into the EDRs; nothing serves it, because the experiments never
download data. The data plane's own stores (data flows, access tokens) are EDC's in-memory ones
in every variant; the data plane instance store belongs to the control plane, so it follows the
variant (in memory, SQL, `SparqlDataPlaneInstanceStore`). The consumer, the connector under
test, has no data plane: a PULL transfer needs none on its side. Transfers reach `STARTED` and
stay there until they are suspended or terminated.

## Functional check

```bash
python3 scripts/functional_check.py --label postgres \
    --mgmt http://127.0.0.1:29193/management --api-key bench-api-key \
    --provider-mgmt http://127.0.0.1:39193/management --provider-id bench-provider \
    --provider-dsp http://edc-provider:19194/protocol/2025-1
```

Without the provider options only the catalogue part runs. The report goes to
`results/functional-check/<time>_<label>.{json,md}`; the exit code is 0 only if no check
fails. Each check names the defect it would expose (sheet E1_Findings of the plan):

| Checks | What | Exposes |
|---|---|---|
| AS/PD/CD-1..9 | create, duplicate create (409), read, text with special characters, update, list with filter, list sorted, delete then 404 | FN-1, FN-2, FN-11, FN-12 |
| PD-10, PD-11 | a used policy cannot be deleted; an unused one can while other contract definitions exist | EDC rule, FN-12 |
| X-1 | the provider's catalogue offers the asset | FN-6 |
| X-2..X-5 | negotiation reaches FINALIZED; agreement readable on both sides; agreement's negotiation is the right one | FN-8, FN-9, FN-10, FN-12 |
| X-7 | with two agreements, the provider's transfer uses the requested one | FN-12, FN-13 |
| X-8..X-10 | suspend (consumer and provider both SUSPENDED), resume, terminate a started transfer | FN-10 |
| X-11 | terminate a negotiation, delete it, read answers 404 | FN-10 |
| X-12 | an asset with an agreement cannot be deleted (409) | EDC rule |

Run it on a freshly started stack: it only creates entities with a fresh prefix and deletes
only what it created.

## Background loading

```bash
# catalogue entities, in parallel
python3 scripts/load_background.py --entity asset --count 10000 --size S2 \
    --mgmt http://127.0.0.1:29193/management --api-key bench-api-key --verify

# negotiations: FINALIZED (with agreement) or TERMINATED
python3 scripts/load_background.py --entity negotiation --count 1000 --size S2 \
    --mgmt http://127.0.0.1:29193/management \
    --provider-mgmt http://127.0.0.1:39193/management --provider-id bench-provider \
    --provider-dsp http://edc-provider:19194/protocol/2025-1 --outcome finalized

# transfers under one agreement, until each reaches a final state
python3 scripts/load_background.py --entity transfer --count 1000 --size S2 \
    --mgmt http://127.0.0.1:29193/management \
    --provider-mgmt http://127.0.0.1:39193/management --provider-id bench-provider \
    --provider-dsp http://edc-provider:19194/protocol/2025-1
```

- Identifiers are `<prefix>-<entity>-<n>` (prefix `bg` by default), so an interrupted run can
  be repeated or resumed with `--start`: entities that already exist count as present.
- Background contract definitions reference one shared policy and select no asset, so they add
  no offers to the catalogue.
- Negotiations and transfers are kept to `--window` in flight; each must reach a final state
  within `--timeout-s`. Final states keep the state machines idle during the measurements
  (proposal Q28). Negotiations also create entities on the provider side.
- Every run writes a manifest to `results/background/` with the arguments, the commit, the
  payload sizes, the outcomes, the final states and up to 50 failures. The exit code is 0 only
  if nothing failed or timed out.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

The triplestore stores have their own JUnit tests (N1 of the test plan for branch
`fixes-2026-11-26`). They run the extension's store classes on an in-memory TDB2 dataset,
through a subclass of the extension's SPARQL client that formats results with the same Jena
calls as sparql-streamline, so no connector or Fuseki is needed:

```bash
runtime/triplestore/fetch_extension.sh                      # copies the tests next to the sources
(cd runtime && ./gradlew :launchers:triplestore:test)                 # T1-T7 (D52), T8 (FN-11), T9a-T9e (FN-16), T10a-T10b (FN-10a, FN-17), T11a-T11b (FN-9), T12a-T12d (FN-8), T13a-T13f (FN-2, FN-3), T14a-T14e (FN-10b), T15a-T15d (FN-20, FN-13), T16a-T16c (FN-21), T17a-T17b (FN-4): must pass
```

`EscapingTest` (T8, seven texts: plain, quote, line break, tab, backslash, backslash and quote, accents) guards the FN-11 fix, `ResultsParsingTest` (T9a-T9e) the FN-16 fix and `IdAndClockTest` (T10a-T10b) the FN-10a and FN-17 fixes, and `LeaseJsonTest` (T11a-T11b: a lease-store entity, and a negotiation with its agreement through the negotiation store) the FN-9 fix. `NextNotLeasedTest` (T12) guards FN-8, `QueryTest` (T13) FN-2 and FN-3, `LeaseByIdTest` (T14) FN-10b, `TransferFieldsTest` (T15) FN-20 and FN-13, `AssetResolverTest` (T16, including the service registration through a stub context) FN-21 and `PolicyDeleteTest` (T17) FN-4; each failed on the commit before its fix (control). All run with the default set. No known-defect test is left; `-PknownDefects` stays in the build for the next ones.

The tests check the payload sizes and run both tools against `tests/fake_edc.py`, a small
in-process stand-in for the catalogue part of the Management API (with a `broken` mode that
imitates FN-1 and FN-2). The negotiation and transfer code paths are not covered by the
tests: they need two real connectors.
