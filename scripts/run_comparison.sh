#!/usr/bin/env bash
# Runs the same S1/S2 matrix against each local EDC 0.15.1 variant (runtime/docker-compose.yml),
# one at a time, each on a freshly started stack (empty store, fresh JVM):
#
#   scripts/run_comparison.sh [-v "memory postgres"] [run_create.sh options...]
#
# e.g. scripts/run_comparison.sh -z "small" -n "10" -t "1" -r 1   (quick check)
# Every variant gets its own experiments/perf_store_concurrency_<timestamp>/ folder; the
# folders are listed at the end, ready for analysis/compare.py:
#   python3 analysis/compare.py memory=<dir> postgres=<dir>
set -euo pipefail

BENCH_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE=(docker compose -f "${BENCH_DIR}/runtime/docker-compose.yml")
VARIANTS="memory postgres"
if [[ "${1:-}" == "-v" ]]; then
  VARIANTS="$2"
  shift 2
fi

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
for v in ${VARIANTS}; do
  env_file="${BENCH_DIR}/env/edc-${v}.properties"
  [[ -f "${env_file}" ]] || cp "${env_file}.example" "${env_file}"
  echo "=== ${v}: starting a fresh stack"
  "${COMPOSE[@]}" --profile "${v}" up -d --build --force-recreate
  wait_healthy "runtime-edc-${v}-1"
  out="$("${BENCH_DIR}/scripts/run_create.sh" -e "${env_file}" "$@" | tee /dev/stderr | sed -n 's/^Results: //p')"
  results+=("${v}=${out}")
  "${COMPOSE[@]}" --profile "${v}" down -v
done
printf '%s\n' "${results[@]}"
