#!/usr/bin/env bash
# Runs the same S1/S2 matrix against each local EDC 0.15.1 variant (runtime/docker-compose.yml),
# one at a time, each on a freshly started stack (empty store, fresh JVM):
#
#   scripts/run_comparison.sh [-v "memory postgres"] [-S "create read ..."] [run_matrix.sh options...]
#
# e.g. scripts/run_comparison.sh -z "small" -n "10" -t "1" -r 1   (quick check)
# -S lists the operations (default: create); each (variant, operation) gets a fresh stack
# and its own experiments/perf_store_<operation>_<timestamp>/ folder; the
# folders are listed at the end, ready for analysis/compare.py:
#   python3 analysis/compare.py memory=<dir> postgres=<dir>
set -euo pipefail

BENCH_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE=(docker compose -f "${BENCH_DIR}/runtime/docker-compose.yml")
VARIANTS="memory postgres"
OPERATIONS="create"
while [[ "${1:-}" == "-v" || "${1:-}" == "-S" ]]; do
  [[ "$1" == "-v" ]] && VARIANTS="$2" || OPERATIONS="$2"
  shift 2
done

wait_healthy() {  # $1 = container
  for _ in $(seq 1 90); do
    [[ "$(docker inspect -f '{{.State.Health.Status}}' "$1" 2>/dev/null)" == healthy ]] && return 0
    sleep 2
  done
  echo "$1 did not become healthy" >&2
  return 1
}

for v in ${VARIANTS}; do
  "${COMPOSE[@]}" --profile memory --profile postgres down -v --remove-orphans >/dev/null 2>&1
done
results=()
for op in ${OPERATIONS}; do
  for v in ${VARIANTS}; do
    env_file="${BENCH_DIR}/env/edc-${v}.properties"
    [[ -f "${env_file}" ]] || cp "${env_file}.example" "${env_file}"
    echo "=== ${op} on ${v}: starting a fresh stack"
    "${COMPOSE[@]}" --profile "${v}" up -d --build --force-recreate
    wait_healthy "runtime-edc-${v}-1"
    out="$("${BENCH_DIR}/scripts/run_matrix.sh" -e "${env_file}" -s "${op}" "$@" \
           | tee /dev/stderr | sed -n 's/^Results: //p')"
    results+=("${op} ${v}=${out}")
    "${COMPOSE[@]}" --profile "${v}" down -v
  done
done
printf '%s\n' "${results[@]}"
