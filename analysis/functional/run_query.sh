#!/usr/bin/env bash
# Run a SPARQL query file against the Fuseki of a running triplestore-rdf stack (scripts/stack.py)
# and write the CSV result plus the time Fuseki took (curl time_total) to OUT.
# Usage: analysis/functional/run_query.sh QUERY.rq OUT.csv
set -euo pipefail
docker exec -i runtime-fuseki-1 sh -c \
  'curl -s -w "\n# time_total_s=%{time_total}\n" http://127.0.0.1:3030/edc/query --data-urlencode query@- -H "Accept: text/csv"' \
  < "$1" > "$2"
tail -1 "$2"
