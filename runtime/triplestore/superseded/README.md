# Superseded patches

Kept for the record; `fetch_extension.sh` does not apply them. All four are now in branch
`fixes-2026-11-26` of STICS-UPM/triplestore-extension-connector:

| Patch | What | In the branch as |
|---|---|---|
| 0001-add-sparqlString-and-ensureIsIRI.patch | helpers agreed with the author (plan decision D48) | commit 0bc31a9 |
| 0002-transfer-delete-returns-StoreResult.patch | `delete` returns `StoreResult<Void>` (FN-14) | commit 0bc31a9 (returns `notFound` for a blank id) |
| 0003-d52-meta-subject.patch | meta-subject in every store operation (D52) | commit 65188d4 |
| 0004-fn16-jackson-results.patch | SPARQL JSON results read with Jackson (FN-16) | commit ed35d4f |
