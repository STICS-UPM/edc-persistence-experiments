# Functional check reports

Reports written by `scripts/functional_check.py` (see `docs/background_and_functional_check.md`).

| Report | Back-end | Text | Result | Status |
|---|---|---|---|---|
| `2026-11-30T13-45-09_triplestore-ed35d4f-plain` | triplestore, extension `ed35d4f` | plain | 17 passed, 12 failed, 1 skipped | Discarded: the update check (-5) sent special characters despite `--plain-text` (script bug, fixed in 88b3532) |
| `2026-11-30T13-46-55_triplestore-ed35d4f-plain` | triplestore, extension `ed35d4f` | plain | 20 passed, 9 failed, 1 skipped | Valid. Failures: -6 and -7 (FN-2), PD-8 and PD-9 (FN-4), PD-11 (FN-12d) |
| `2026-11-30T13-47-30_triplestore-ed35d4f-special` | triplestore, extension `ed35d4f` | special | 0 passed, 3 failed, 2 skipped | Valid. No catalogue entity with a quote can be created (FN-11) |
| `2026-11-30T13-59-39_triplestore-ed35d4f-exchange` | two triplestore connectors | plain | X-2 fails with HTTP 400 | Discarded: the offer was sent with the DSP context of the catalogue response, which the Management API does not resolve (script bug, fixed in 19e6925) |
| `2026-11-30T14-00-19_memory-control-exchange` | two in-memory connectors | plain | X-2 fails with HTTP 400 | Control run that showed the bug above is in the script |
| `2026-11-30T14-02-43_memory-control-exchange` | two in-memory connectors | plain | X-5 and X-7 fail | Discarded: the checks looked for the consumer's agreement id on the provider; in EDC 0.15.1 each side stores the agreement under its own id (script bug, fixed in 19e6925) |
| `2026-11-30T14-04-06_memory-control-exchange` | two in-memory connectors | plain | all pass, X-8 skipped (no data plane) | Valid control: the exchange checks work on EDC's own stores |
| `2026-11-30T14-04-35_triplestore-ed35d4f-exchange` | two triplestore connectors | plain | catalogue as in N2.1; X-1 passes, X-2 fails | Valid. X-1: the catalogue offers the asset (FN-6 resolved). X-2: the negotiation is not stored (FN-9) |
| `2026-11-30T15-40-12_triplestore-ec6dc55-plain` | triplestore, extension `ec6dc55` | plain | 20 passed, 9 failed, 1 skipped | Valid. Same as with `ed35d4f`: the FN-10a and FN-17 fixes change nothing in the catalogue checks; the connector log has no `MalformedURLException` any more |
| `2026-11-30T16-24-33_triplestore-4f68836-plain` | triplestore, extension `4f68836` | plain | 20 passed, 9 failed, 1 skipped | Valid. Same as before |
| `2026-11-30T16-24-56_triplestore-4f68836-special` | triplestore, extension `4f68836` | special | 20 passed, 9 failed, 1 skipped | Valid. FN-11 fixed: every catalogue entity with quotes, line breaks, tabs, backslashes and accents is created, read back unchanged and updated; the failures are FN-2, FN-4 and FN-12d as with plain text |
| `2026-11-30T17-24-05_triplestore-b83184d-exchange` | two triplestore connectors, extension `b83184d` | plain | catalogue as N2.1; X-1 passes, X-2 fails (state INITIAL) | Valid. FN-9 fixed: the negotiation is stored and readable. It stays INITIAL because of FN-8 (stored edc:state "50", the lease query asks for "https://w3id.org/edc/state/50") |
| `2026-12-01T12-22-50_triplestore-f3bf329-exchange` | two triplestore connectors, extension `f3bf329` | plain | 21 passed, 10 failed | Valid. FN-8 fixed: the consumer negotiation leaves INITIAL; the provider refuses the offer because countAssets is always 0 (FN-3) |
| `2026-12-01T13-54-51_triplestore-3e346a6-exchange` | two triplestore connectors, extension `3e346a6` (same sources as `46c91d0`) | plain | 27 passed, 4 failed | Valid. FN-2 and FN-3 fixed: the provider accepts and sends the agreement; the consumer refuses it as "currently leased" (FN-10b). Catalogue failures: PD-8, PD-9, PD-11 (FN-4) |
| `2026-12-01T13-56-21_triplestore-3e346a6-special` | triplestore, extension `3e346a6` | special | 26 passed, 3 failed, 1 skipped | Valid. Only FN-4 fails in the catalogue |
| `2026-12-01T16-33-20_triplestore-b1ea20c-exchange` | two triplestore connectors, extension `b1ea20c` | special | 34 passed, 4 failed, 1 skipped | Valid. FN-10b fixed: the negotiation reaches FINALIZED. X-7 fails: the transfer loses its contract id in the JSON (FN-20) |
| `2026-12-01T17-20-37_triplestore-7260d28-exchange` | two triplestore connectors, extension `7260d28` | special | 35 passed, 3 failed, 1 skipped | Valid. FN-20 and FN-13 fixed: X-7 passes. The provider transfer ends with "Asset not found" (FN-21) |
| `2026-12-01T17-29-33_triplestore-6831e35-exchange` | two triplestore connectors, extension `6831e35` | special | 35 passed, 3 failed, 1 skipped | Valid. FN-21 fixed: the provider transfer ends with "No dataplane found", as in memory |
| `2026-12-01T17-45-08_triplestore-70eb693-special` | triplestore, extension `70eb693` | special | 29 passed, 0 failed, 1 skipped | Valid. FN-4 fixed: the catalogue checks all pass |
| `2026-12-01T17-45-17_triplestore-70eb693-exchange` | two triplestore connectors, extension `70eb693` | special | 38 passed, 0 failed, 1 skipped | Valid. Same as the in-memory control of the same day (38/0/1; X-8 needs a data plane in both) |
