#!/usr/bin/env bash
# Runs one operation over the factor matrix
#   asset size class x number of assets x threads x repetition
# and stores raw JTL + metadata under experiments/perf_store_<operation>_<timestamp>/.
#
#   scripts/run_matrix.sh -e env/edc-memory.properties [-s create]          # API-key target
#   BENCH_PASSWORD=... scripts/run_matrix.sh -e env/inesdata.properties     # Keycloak target
#
# -s create runs jmeter/S1_S2_create_assets.jmx (runs named S1_* with threads=1, S2_*
# otherwise); -s read|update|delete|list runs jmeter/S3_S5_read_update_delete_list.jmx
# (runs named READ_*, UPDATE_*, ...). Each run pre-cleans and tears down its assets so
# every repetition starts from the same store state. Configurations run in a shuffled
# order (fixed seed) so slow drifts of the environment don't line up with one factor.
set -euo pipefail

BENCH_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REPO_ROOT="$(git -C "${BENCH_DIR}" rev-parse --show-toplevel)"

ENV_FILE=""
OP="create"
SIZES="small medium large xlarge"
COUNTS="10 50 100"
THREADS="1 5 10"
REPS=10
WARMUP=1
ORDER_SEED=20261022
PAUSE=5

usage() {
  sed -n '2,13p' "$0"
  echo "Options: -e env file (required)  -s operation: create|read|update|delete|list (default ${OP})"
  echo "         -z size classes (default \"${SIZES}\")  -n asset counts (default \"${COUNTS}\")"
  echo "         -t thread counts (default \"${THREADS}\"; combinations with threads > assets are skipped)"
  echo "         -r repetitions (default ${REPS})  -w warm-up runs per configuration (default ${WARMUP})"
  echo "         -o run-order seed (default ${ORDER_SEED})  -p pause between runs in s (default ${PAUSE})"
  exit 1
}
while getopts "e:s:z:n:t:r:w:o:p:h" opt; do
  case "${opt}" in
    e) ENV_FILE="${OPTARG}" ;;
    s) OP="${OPTARG}" ;;
    z) SIZES="${OPTARG}" ;;
    n) COUNTS="${OPTARG}" ;;
    t) THREADS="${OPTARG}" ;;
    r) REPS="${OPTARG}" ;;
    w) WARMUP="${OPTARG}" ;;
    o) ORDER_SEED="${OPTARG}" ;;
    p) PAUSE="${OPTARG}" ;;
    *) usage ;;
  esac
done
[[ -n "${ENV_FILE}" && -f "${ENV_FILE}" ]] || usage
case "${OP}" in
  create) PLAN_FILE="S1_S2_create_assets.jmx" ;;
  read | update | delete | list) PLAN_FILE="S3_S5_read_update_delete_list.jmx" ;;
  *) usage ;;
esac
if ! grep -q '^api_key=' "${ENV_FILE}"; then
  : "${BENCH_PASSWORD:?export BENCH_PASSWORD with the connector user password}"
fi

JMETER="$("${BENCH_DIR}/scripts/install_jmeter.sh")"
OUT_DIR="${REPO_ROOT}/experiments/perf_store_${OP}_$(date +%Y-%m-%d_%H-%M-%S)"
mkdir -p "${OUT_DIR}/jtl" "${OUT_DIR}/logs" "${OUT_DIR}/datasets"

# One dataset per (size class, count); its manifest is kept with the experiment.
declare -A DATASET_DIRS
for z in ${SIZES}; do
  for n in ${COUNTS}; do
    dir="$(python3 -I "${BENCH_DIR}/dataset/generate_assets.py" --size-class "${z}" --count "${n}" | head -1)"
    DATASET_DIRS["${z}_${n}"]="${dir}"
    cp "${dir}/manifest.json" "${OUT_DIR}/datasets/${z}_n${n}.json"
  done
done

# Connection properties; the password goes into a private file instead of the command line.
PROPS="$(mktemp)"
chmod 600 "${PROPS}"
trap 'rm -f "${PROPS}"' EXIT
python3 -I - "${ENV_FILE}" > "${PROPS}" <<'PY'
import sys, os
from urllib.parse import urlsplit
env = {}
for line in open(sys.argv[1], encoding="utf-8"):
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        key, value = line.split("=", 1)
        env[key.strip()] = value.strip()
def split(prefix, url):
    u = urlsplit(url)
    port = u.port or (443 if u.scheme == "https" else 80)
    return {f"{prefix}_protocol": u.scheme, f"{prefix}_host": u.hostname, f"{prefix}_port": port}, u.path.rstrip("/")
mgmt, mgmt_path = split("mgmt", env["mgmt_url"])
props = {**mgmt, "mgmt_base_path": mgmt_path}
if env.get("api_key"):  # vanilla EDC: static key of the token-based auth extension
    props.update(api_key=env["api_key"], api_key_header=env.get("api_key_header", "X-Api-Key"))
else:  # Keycloak password grant
    kc, _ = split("kc", env["kc_url"])
    props.update(**kc, kc_realm=env["kc_realm"],
                 kc_client_id=env.get("kc_client_id", "dataspace-users"),
                 user=env["user"], password=os.environ["BENCH_PASSWORD"])
for key, value in props.items():
    print(f"{key}={str(value).replace(chr(92), chr(92) * 2)}")
PY

# Shuffled, reproducible run order: one line per configuration "size count threads".
PLAN="$(python3 -I - "${SIZES}" "${COUNTS}" "${THREADS}" "${ORDER_SEED}" <<'PY'
import random, sys
sizes, counts, threads = (s.split() for s in sys.argv[1:4])
configs = [(z, int(n), int(t)) for z in sizes for n in counts for t in threads if int(t) <= int(n)]
random.Random(int(sys.argv[4])).shuffle(configs)
for z, n, t in configs:
    print(z, n, t)
PY
)"

TARGET_LABEL="$(sed -n 's/^target_label=//p' "${ENV_FILE}")"
TARGET_CONTAINER="$(sed -n 's/^target_container=//p' "${ENV_FILE}")"
python3 -I - "${OUT_DIR}" "${PLAN}" <<PY
import json, glob, platform, os, subprocess, sys, datetime
def sh(*cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, check=False).stdout.strip() or None
    except OSError:
        return None
out_dir, plan = sys.argv[1], [line.split() for line in sys.argv[2].splitlines()]
datasets = {}
for path in sorted(glob.glob(os.path.join(out_dir, "datasets", "*.json"))):
    m = json.load(open(path))
    datasets[os.path.basename(path)[:-5]] = {
        "size_class": m["size_class"], "count": m["count"], "bytes": m["selection_bytes"],
        "dataset_sha256": m["dataset_sha256"]}
first = json.load(open(sorted(glob.glob(os.path.join(out_dir, "datasets", "*.json")))[0]))
def container(name):
    """Image and resource limits of the system under test, when it runs in a local container."""
    if not name:
        return None
    raw = sh("docker", "inspect", name)
    if not raw:
        return {"name": name, "error": "not found"}
    c = json.loads(raw)[0]
    image = json.loads(sh("docker", "image", "inspect", c["Image"]) or "[{}]")[0]
    return {"name": name, "image": c["Config"]["Image"], "image_id": c["Image"],
            "image_digests": image.get("RepoDigests"), "nano_cpus": c["HostConfig"]["NanoCpus"],
            "memory_bytes": c["HostConfig"]["Memory"],
            "java_opts": next((e.split("=", 1)[1] for e in c["Config"]["Env"]
                               if e.startswith("JAVA_OPTS=")), None),
            "started_at": c["State"]["StartedAt"]}
meta = {
    "experiment_id": os.path.basename(out_dir),
    "timestamp": datetime.datetime.now().isoformat(),
    "measurement_type": "store_concurrency",
    "scenario": "${PLAN_FILE%.jmx}",
    "operation": "${OP}",
    "target_label": "${TARGET_LABEL:-unknown}",
    "target_containers": [container(n) for n in "${TARGET_CONTAINER}".split(",") if n],
    "mgmt_url": "$(sed -n 's/^mgmt_url=//p' "${ENV_FILE}")",
    "factors": {"size_class": "${SIZES}".split(), "asset_count": [int(n) for n in "${COUNTS}".split()],
                "threads": [int(t) for t in "${THREADS}".split()]},
    "repetitions": ${REPS},
    "warmup_runs_per_configuration": ${WARMUP},
    "run_order_seed": ${ORDER_SEED},
    "run_order": [{"size_class": z, "asset_count": int(n), "threads": int(t)} for z, n, t in plan],
    "datasets": datasets,
    "snapshot": first["snapshot"],
    "population_bytes": first["population_bytes"],
    "calibration": first.get("calibration"),
    "generator_version": first["generator_version"],
    "git_commit": sh("git", "-C", "${REPO_ROOT}", "rev-parse", "HEAD"),
    "git_dirty": bool(sh("git", "-C", "${REPO_ROOT}", "status", "--porcelain", "--", "${BENCH_DIR}")),
    "jmeter": "${JMETER}".split("apache-jmeter-")[-1].split("/")[0],
    "java": (subprocess.run(["java", "-version"], capture_output=True, text=True).stderr.splitlines() or [None])[0],
    "client_host": {"hostname": platform.node(), "os": platform.platform(), "cpus": os.cpu_count(),
                    "mem_total_kb": next((int(l.split()[1]) for l in open("/proc/meminfo") if l.startswith("MemTotal")), None)},
}
json.dump(meta, open(os.path.join(out_dir, "metadata.json"), "w"), indent=2)
PY

run_jmeter() {  # $1 = run name, $2 = dataset dir, $3 = asset count, $4 = threads
  "${JMETER}" -n -t "${BENCH_DIR}/jmeter/${PLAN_FILE}" \
    -q "${PROPS}" -Jop="${OP}" -Jdataset_dir="$2" -Jasset_count="$3" -Jthreads="$4" -Jrampup=0 \
    -Jjmeter.save.saveservice.output_format=csv \
    -l "${OUT_DIR}/jtl/$1.jtl" -j "${OUT_DIR}/logs/$1.log" > "${OUT_DIR}/logs/$1.console.log"
}

total="$(wc -l <<< "${PLAN}")"
i=0
while read -r z n t; do
  i=$((i + 1))
  if [[ "${OP}" == create ]]; then
    scenario=$([[ "${t}" -eq 1 ]] && echo S1 || echo S2)
  else
    scenario="${OP^^}"
  fi
  name="${scenario}_${z}_n${n}_t${t}"
  for ((w = 1; w <= WARMUP; w++)); do
    echo "[${i}/${total}] warm-up ${name} (${w}/${WARMUP})"
    run_jmeter "warmup_${name}_w${w}" "${DATASET_DIRS[${z}_${n}]}" "${n}" "${t}"
    sleep "${PAUSE}"
  done
  for ((r = 1; r <= REPS; r++)); do
    echo "[${i}/${total}] ${name} rep ${r}/${REPS}"
    run_jmeter "${name}_r${r}" "${DATASET_DIRS[${z}_${n}]}" "${n}" "${t}"
    sleep "${PAUSE}"
  done
done <<< "${PLAN}"

python3 -I "${BENCH_DIR}/analysis/summarize.py" "${OUT_DIR}"
echo "Results: ${OUT_DIR}"
