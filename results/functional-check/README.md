# Functional check reports

Reports written by `scripts/functional_check.py` (see `docs/background_and_functional_check.md`).

| Report | Back-end | Text | Result | Status |
|---|---|---|---|---|
| `2026-11-30T13-45-09_triplestore-ed35d4f-plain` | triplestore, extension `ed35d4f` | plain | 17 passed, 12 failed, 1 skipped | Discarded: the update check (-5) sent special characters despite `--plain-text` (script bug, fixed in the next commit) |
| `2026-11-30T13-46-55_triplestore-ed35d4f-plain` | triplestore, extension `ed35d4f` | plain | 20 passed, 9 failed, 1 skipped | Valid. Failures: -6 and -7 (FN-2), PD-8 and PD-9 (FN-4), PD-11 (FN-12d) |
| `2026-11-30T13-47-30_triplestore-ed35d4f-special` | triplestore, extension `ed35d4f` | special | 0 passed, 3 failed, 2 skipped | Valid. No catalogue entity with a quote can be created (FN-11) |
