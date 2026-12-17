# Functional SPARQL query over the connector's state (RDF layout)

`agreements_odrl.rq` joins three entity types that TriplEDC stores with the RDF layout, each
entity in its own named graph: finalized negotiations, their agreements with the ODRL policy
(target, assigner, assignee, action) and the transfers started under each agreement.

Run on 2026-12-11 against the snapshots of experiments/local/snapshots (TriplEDC f492f32,
Fuseki 6.2.0), stack restored with `python3 scripts/stack.py restore triplestore-rdf --from ...`,
L3 run on 2026-12-17 against the converted snapshot (CONVERSION.md); query sent with `run_query.sh` (three runs each; the CSV keeps the last one):

| Population | Rows (agreements) | Action | Transfers counted | Fuseki time, three runs |
|---|---|---|---|---|
| L1 (`agreements_odrl_L1.csv`) | 101 | odrl:use (all) | 100, all under the benchmark's shared agreement | 0.15, 0.25, 0.23 s |
| L2 (`agreements_odrl_L2.csv`) | 997 | odrl:use (all) | 1,000, all under the benchmark's shared agreement | 4.44 (first), 1.72, 1.30 s |
| L3 (`agreements_odrl_L3.csv`) | 10,001 | odrl:use (all) | 10,000, all under the benchmark's shared agreement | 16.69 (first), 9.61, 8.51 s |

L2 has 1,001 negotiations: 997 FINALIZED (returned) and 4 TERMINATED (not returned).
The same question cannot be asked in SPARQL with the JSON layout, where the policy is a JSON
literal of the agreement's meta-subject.

## Name of every asset (`asset_names.rq`)

The two-line query of Sect. 3.5 of the paper reads the name of every asset from the RDF triples
of the RDF-native approach (`edc:properties/edc:name`). Run on 2026-12-17 against the L1 snapshot
(`experiments/local/snapshots/triplestore-rdf_L1`), restored with `scripts/stack.py restore`, with
`run_query.sh` (three runs; the CSV keeps the last one):

| Population | Rows (assets) | Fuseki time, three runs |
|---|---|---|
| L1 (`asset_names_L1.csv`) | 100 | 0.32 (first), 0.09, 0.05 s |
