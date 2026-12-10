#!/usr/bin/env bash
# Measures the triplestore-rdf variant (D92) and, for comparison on the same machine, the
# triplestore variant, at population levels 1 and 2. See docs/RUN_TRIPLESTORE_RDF.md.
#
#   scripts/run_rdf_local.sh check                      # requirements and machine description only
#   scripts/run_rdf_local.sh build                      # extension sources + Docker images
#   scripts/run_rdf_local.sh run [BACKEND...]           # default: triplestore-rdf triplestore
#
# For each back-end and level: load the background population and snapshot it (skipped when
# experiments/local/snapshots/<backend>_L<level> exists, e.g. copied from another machine),
# then restore a fresh stack from the snapshot and run the blocks of stack 1:
#   L1: the 30 pairs at the base configuration (S2, one client);
#   L2: the 30 pairs at S2 with 1, 8 and 32 clients (90 blocks; S1 and S4 skipped, D92).
# Everything is written under experiments/local/ (ignored by git); progress in
# experiments/local/status.log. A failed step is logged and the next one runs.
set -u
cd "$(dirname "$0")/.."
R=experiments/local
S=scripts/stack.py
mkdir -p "$R/main" "$R/loads" "$R/snapshots"
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$R/status.log"; }

check() {
  local ok=1
  for t in git docker python3 java curl; do
    command -v "$t" >/dev/null || { echo "missing: $t"; ok=0; }
  done
  docker compose version >/dev/null 2>&1 || { echo "missing: docker compose v2"; ok=0; }
  {
    echo "date: $(date -u +%FT%TZ)"
    echo "commit: $(git rev-parse HEAD)"
    echo "uname: $(uname -a)"
    echo "cpus: $(nproc 2>/dev/null || sysctl -n hw.ncpu)"
    (lscpu 2>/dev/null | grep -E 'Model name|^CPU\(s\)') || sysctl -n machdep.cpu.brand_string 2>/dev/null
    (free -g 2>/dev/null | head -2) || echo "mem bytes: $(sysctl -n hw.memsize 2>/dev/null)"
    docker info --format 'docker: {{.ServerVersion}} cpus={{.NCPU}} mem={{.MemTotal}}'
  } > "$R/machine.txt"
  cat "$R/machine.txt"
  local cpus mem
  cpus=$(docker info --format '{{.NCPU}}'); mem=$(docker info --format '{{.MemTotal}}')
  [ "$cpus" -ge 8 ] || echo "WARNING: Docker has $cpus CPUs; the stack needs 8 (VM of the campaign: 8 vCPU)"
  [ "$mem" -ge 15000000000 ] || echo "WARNING: Docker has $((mem / 1000000000)) GB; the stack needs about 15 GB"
  scripts/install_jmeter.sh >/dev/null && echo "jmeter: ok"
  [ $ok -eq 1 ]
}

build() {
  runtime/triplestore/fetch_extension.sh
  runtime/triplestore/fetch_extension.sh --rdf
  docker compose -f runtime/docker-compose.yml --profile triplestore --profile triplestore-rdf \
    --profile provider-postgres build
}

load() {  # backend level
  local b=$1 l=$2 out="$R/loads/$1_L$2" ok=0
  python3 $S down >/dev/null 2>&1
  for i in 1 2 3; do
    python3 $S up "$b" > "$out.containers" && { ok=1; break; }
    say "$b L$l up failed (try $i), restarting the provider"
    docker restart runtime-edc-provider-postgres-1 >/dev/null
  done
  [ $ok -eq 1 ] || return 1
  # shellcheck disable=SC2046
  python3 scripts/sample_resources.py sample --out "$out.resources.csv" \
    $(grep '=' "$out.containers" | sed 's/^/--container /') &
  local sp=$!
  python3 $S load "$b" "$l" --out "$out" > "$out.log" 2>&1
  local rc=$?
  kill $sp 2>/dev/null
  [ $rc -eq 0 ] && python3 $S snapshot "$b" --to "$R/snapshots/$1_L$2" > /dev/null
  rc=$?
  python3 $S down >/dev/null 2>&1
  return $rc
}

run() {
  local backends=("$@")
  [ ${#backends[@]} -gt 0 ] || backends=(triplestore-rdf triplestore)
  git rev-parse HEAD > "$R/run.commit"; git diff > "$R/run.diff"
  for b in "${backends[@]}"; do
    for l in 1 2; do
      if [ ! -d "$R/snapshots/${b}_L$l" ]; then
        say "$b L$l load start"
        load "$b" "$l"; say "$b L$l load rc=$?"
      fi
      [ -d "$R/snapshots/${b}_L$l" ] || { say "$b L$l no snapshot, skipped"; continue; }
      local opt=""
      [ "$l" = 2 ] && opt="--skip-sizes=S1,S4"
      say "$b L$l stack1 start $opt"
      python3 $S down >/dev/null 2>&1
      python3 $S restore "$b" --from "$R/snapshots/${b}_L$l" > /dev/null \
        || { say "$b L$l restore FAILED"; continue; }
      # shellcheck disable=SC2086
      python3 scripts/run_block.py --backend "$b" --level "$l" --stack 1 --out "$R/main" $opt \
        > "$R/main/${b}_L${l}_stack1.log" 2>&1
      say "$b L$l stack1 run_block rc=$? failed_lines=$(grep -c 'failed [1-9]' "$R/main/${b}_L${l}_stack1.log")"
    done
  done
  python3 $S down >/dev/null 2>&1
  say "done"
}

case "${1:-}" in
  check) check ;;
  build) check && build ;;
  run) shift; run "$@" ;;
  *) sed -n '2,15p' "$0"; exit 2 ;;
esac
