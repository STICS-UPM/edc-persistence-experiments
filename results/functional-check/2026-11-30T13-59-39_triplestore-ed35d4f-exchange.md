# Functional check: triplestore-ed35d4f-exchange

21 passed, 10 failed, 0 skipped (2026-11-30T13:59:39+00:00).

| Check | Part | What | Exposes | Result | Detail |
|---|---|---|---|---|---|
| AS-1 | catalogue | assets: create | - | PASS |  |
| AS-2 | catalogue | assets: duplicate create answers 409 | FN-1 | PASS |  |
| AS-3 | catalogue | assets: read by id | FN-1 | PASS |  |
| AS-4 | catalogue | assets: text with quotes, line breaks and accents read back unchanged | FN-11 | PASS |  |
| AS-5 | catalogue | assets: update, then read shows the new text | FN-1 | PASS |  |
| AS-6 | catalogue | assets: list with filter id = X returns only X | FN-2 | FAIL | returned 2: ['fc1130135939-as-1', 'fc1130135939-as-2'] |
| AS-7 | catalogue | assets: list sorted by id descending | FN-2 | FAIL | returned ['fc1130135939-as-1', 'fc1130135939-as-2'] |
| AS-8 | catalogue | assets: delete fc1130135939-as-1, then read answers 404 | FN-1, FN-12 | PASS |  |
| AS-9 | catalogue | assets: delete fc1130135939-as-2, then read answers 404 | FN-1, FN-12 | PASS |  |
| CD-1 | catalogue | contractdefinitions: create | - | PASS |  |
| CD-2 | catalogue | contractdefinitions: duplicate create answers 409 | FN-1 | PASS |  |
| CD-3 | catalogue | contractdefinitions: read by id | FN-1 | PASS |  |
| CD-4 | catalogue | contractdefinitions: text with quotes, line breaks and accents read back unchanged | FN-11 | PASS |  |
| CD-5 | catalogue | contractdefinitions: update, then read shows the new text | FN-1 | PASS |  |
| CD-6 | catalogue | contractdefinitions: list with filter id = X returns only X | FN-2 | FAIL | returned 2: ['fc1130135939-cd-1', 'fc1130135939-cd-2'] |
| CD-7 | catalogue | contractdefinitions: list sorted by id descending | FN-2 | FAIL | returned ['fc1130135939-cd-1', 'fc1130135939-cd-2'] |
| CD-8 | catalogue | contractdefinitions: delete fc1130135939-cd-1, then read answers 404 | FN-1, FN-12 | PASS |  |
| CD-9 | catalogue | contractdefinitions: delete fc1130135939-cd-2, then read answers 404 | FN-1, FN-12 | PASS |  |
| PD-1 | catalogue | policydefinitions: create | - | PASS |  |
| PD-2 | catalogue | policydefinitions: duplicate create answers 409 | FN-1 | PASS |  |
| PD-3 | catalogue | policydefinitions: read by id | FN-1 | PASS |  |
| PD-4 | catalogue | policydefinitions: text with quotes, line breaks and accents read back unchanged | FN-11 | PASS |  |
| PD-5 | catalogue | policydefinitions: update, then read shows the new text | FN-1 | PASS |  |
| PD-6 | catalogue | policydefinitions: list with filter id = X returns only X | FN-2 | FAIL | returned 3: ['fc1130135939-pd-shared', 'fc1130135939-pd-1', 'fc1130135939-pd-2'] |
| PD-7 | catalogue | policydefinitions: list sorted by id descending | FN-2 | FAIL | returned ['fc1130135939-pd-shared', 'fc1130135939-pd-1', 'fc1130135939-pd-2'] |
| PD-8 | catalogue | policydefinitions: delete fc1130135939-pd-1, then read answers 404 | FN-1, FN-12 | FAIL | delete HTTP 500: ; read after delete HTTP 404 |
| PD-9 | catalogue | policydefinitions: delete fc1130135939-pd-2, then read answers 404 | FN-1, FN-12 | FAIL | delete HTTP 500: ; read after delete HTTP 404 |
| PD-10 | catalogue | policy used by a contract definition: delete answers 409 | EDC rule | PASS |  |
| PD-11 | catalogue | unused policy, while other contract definitions exist: delete succeeds | FN-12 | FAIL | HTTP 409: [{"message":"PolicyDefinition fc1130135939-pd-free cannot be deleted as it is referenced by at least one contract definition","type":"ObjectConflict","path":null,"invalidValue":null}] |
| X-1 | exchange | catalogue: the provider offers the asset | FN-6 | PASS |  |
| X-2 | exchange | negotiation reaches FINALIZED with an agreement | FN-8, FN-9, FN-10 | FAIL | final state HTTP 400: [{"message":"https://w3id.org/edc/v0.0.1/ns/policy/@type was expected to be http://www.w3.org/ns/odrl/2/Offer but it was not","type":"ValidationFailure","path":"https://w3id.org/edc/v0.0.1/ns/policy/@ |
