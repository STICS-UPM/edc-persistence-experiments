#!/usr/bin/env python3
"""Start, load, inspect and stop one measurement stack (plan D61-D63).

A stack is the consumer connector under test with its back-end (memory, postgres or
triplestore) plus the fixed counterpart, a provider connector on PostgreSQL (D61), all from
runtime/docker-compose.yml. Each stack is started clean, loaded once with the background
population of one level (D62, D63), measured, and stopped with its volumes removed.

  python3 scripts/stack.py up postgres [--build]       # start consumer + provider, wait healthy
  python3 scripts/stack.py containers postgres         # label=container lines for the sampler
  python3 scripts/stack.py load postgres 2 --out DIR   # background population of level 2
  python3 scripts/stack.py disk postgres               # size of the database data directory
  python3 scripts/stack.py compact triplestore         # reclaim old data (TDB2 / VACUUM FULL)
  python3 scripts/stack.py snapshot postgres --to DIR  # stop the stack, copy both databases
  python3 scripts/stack.py restore postgres --from DIR # fresh stack from a snapshot
  python3 scripts/stack.py down                        # stop everything, remove volumes

Snapshots (D72): a level is loaded once per back-end, compacted, and copied; each of the 3
stacks of that level is then a fresh set of containers (new JVMs, new database processes)
restored from the copy, instead of a new load. The copy holds the consumer's database and the
provider's, so both sides of the background negotiations and transfers stay consistent. The
in-memory back-end has nothing to copy and is loaded for every stack.

Population levels (D43, D59): catalogue entities (asset, policy definition, contract
definition) 100 / 10,000 / 100,000; negotiations and transfers 100 / 1,000 / 10,000. Agreements
are not loaded on their own: each FINALIZED negotiation leaves one. --scale divides every
count, for smoke tests only (never for measurements).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = ROOT / "runtime" / "docker-compose.yml"
API_KEY = "bench-api-key"
CONSUMER_MGMT = "http://127.0.0.1:29193/management"
PROVIDER_MGMT = "http://127.0.0.1:39193/management"
PROVIDER_DSP = "http://edc-provider:19194/protocol/2025-1"
PROVIDER_PROFILE = "provider-postgres"
ALL_PROFILES = ("memory", "postgres", "triplestore", "provider-memory", "provider-postgres",
                "provider-triplestore")

# Compose services per role. Database data directories: PostgreSQL's PGDATA default of the
# official image; Fuseki's TDB2 location (runtime/fuseki/Dockerfile, --loc=/data/edc).
BACKENDS = {
    "memory": {"consumer": "edc-memory"},
    "postgres": {"consumer": "edc-postgres", "db": "postgres"},
    "triplestore": {"consumer": "edc-triplestore", "db": "fuseki"},
}
PROVIDER = {"provider": "edc-provider-postgres", "provider-db": "postgres-provider",
            "data-server": "data-server"}
DATA_DIR = {"postgres": "/var/lib/postgresql/data", "postgres-provider": "/var/lib/postgresql/data",
            "fuseki": "/data/edc"}
# Database roles copied by snapshot/restore, with the compose service of each.
SNAPSHOT_ROLES = ("db", "provider-db")

CATALOGUE = ("asset", "policy", "contract-definition")
RUNTIME = ("negotiation", "transfer")
LEVELS = {1: (100, 100), 2: (10_000, 1_000), 3: (100_000, 10_000)}


def compose(*args: str, capture: bool = False) -> str:
    cmd = ["docker", "compose", "-f", str(COMPOSE), *args]
    res = subprocess.run(cmd, check=True, text=True,
                         stdout=subprocess.PIPE if capture else None)
    return res.stdout if capture else ""


def profiles(backend: str) -> list[str]:
    return ["--profile", backend, "--profile", PROVIDER_PROFILE]


def roles(backend: str) -> dict[str, str]:
    return {**BACKENDS[backend], **PROVIDER}


def container_names(backend: str) -> dict[str, str]:
    """label -> running container name, from `docker compose ps`."""
    out = compose(*profiles(backend), "ps", "--format", "json", capture=True)
    # Compose prints one JSON object per line (or a JSON array in older versions).
    items = json.loads(out) if out.lstrip().startswith("[") else \
        [json.loads(line) for line in out.splitlines() if line.strip()]
    by_service = {i["Service"]: i["Name"] for i in items}
    return {label: by_service[svc] for label, svc in roles(backend).items() if svc in by_service}


def cmd_up(a) -> int:
    t0 = time.monotonic()
    up = [*profiles(a.backend), "up", "-d", "--wait", *(["--build"] if a.build else [])]
    # Seen on 2026-12-02 and twice in a row on 2026-12-03, right after a `down` (the stack then
    # came up healthy on a later try): up to three attempts before giving up.
    for attempt in range(3):
        try:
            compose(*up)
            break
        except subprocess.CalledProcessError:
            if attempt == 2:
                raise
            time.sleep(10)
    print(f"up {a.backend} in {time.monotonic() - t0:.1f} s", file=sys.stderr)
    for label, name in container_names(a.backend).items():
        print(f"{label}={name}")
    return 0


def cmd_containers(a) -> int:
    for label, name in container_names(a.backend).items():
        print(f"{label}={name}")
    return 0


def cmd_down(_a) -> int:
    args = [x for p in ALL_PROFILES for x in ("--profile", p)]
    compose(*args, "down", "-v", "--remove-orphans")
    return 0


def disk_bytes(backend: str) -> dict:
    """Size of the database data directory (bytes), or {} for the in-memory back-end."""
    svc = BACKENDS[backend].get("db")
    if not svc:
        return {}
    name = container_names(backend)["db"]
    def du(*flags: str) -> int:
        out = subprocess.run(["docker", "exec", name, "du", "-s", *flags, DATA_DIR[svc]],
                             check=True, text=True, stdout=subprocess.PIPE).stdout
        return int(out.split()[0])
    # Allocated blocks are the disk actually used; TDB2 pre-sizes sparse files, so their
    # apparent size (what ls shows) is much larger and is kept only for reference.
    return {"container": name, "path": DATA_DIR[svc], "bytes": du("-B1"),
            "apparent_bytes": du("-b")}


def cmd_disk(a) -> int:
    print(json.dumps(disk_bytes(a.backend)))
    return 0


def db_services(backend: str) -> dict[str, str]:
    """role -> compose service of every database copied by snapshot/restore."""
    if "db" not in BACKENDS[backend]:
        sys.exit(f"{backend}: no database to copy (the in-memory back-end is loaded per stack)")
    r = roles(backend)
    return {role: r[role] for role in SNAPSHOT_ROLES}


def docker(*args: str, capture: bool = False) -> str:
    res = subprocess.run(["docker", *args], check=True, text=True,
                         stdout=subprocess.PIPE if capture else None)
    return res.stdout if capture else ""


def container_ids(backend: str) -> dict[str, str]:
    """service -> container id, also for stopped or only created containers."""
    out = compose(*profiles(backend), "ps", "-a", "--format", "json", capture=True)
    items = json.loads(out) if out.lstrip().startswith("[") else \
        [json.loads(line) for line in out.splitlines() if line.strip()]
    return {i["Service"]: i["ID"] for i in items}


def helper(container: str, script: str, mount: Path | None = None) -> None:
    """Run `script` in a throw-away container that shares `container`'s volumes, as root, with
    the same image (so tar and the file owners match) and the snapshot folder on /snap."""
    image = docker("inspect", "-f", "{{.Config.Image}}", container, capture=True).strip()
    args = ["run", "--rm", "--user", "0", "--volumes-from", container, "--entrypoint", "sh"]
    if mount:
        args += ["-v", f"{mount.resolve()}:/snap"]
    docker(*args, image, "-c", script)


def compact(backend: str) -> dict:
    """Reclaim the space of old data in the consumer's database (D72).

    TDB2 keeps every old version until it is compacted: the Fuseki admin endpoint
    POST /$/compact/<dataset>?deleteOld=true (checked on Fuseki 6.2.0, 2026-12-03) writes a new
    generation and deletes the old one. PostgreSQL gets the counterpart, VACUUM FULL ANALYZE,
    which rewrites every table and its indexes without dead rows.
    """
    if "db" not in BACKENDS[backend]:
        return {}
    name = container_names(backend)["db"]
    t0 = time.monotonic()
    if backend == "triplestore":
        base = "http://127.0.0.1:3030/$"
        task = json.loads(docker("exec", name, "curl", "-fsS", "-X", "POST",
                                 f"{base}/compact/edc?deleteOld=true", capture=True))
        while True:
            info = json.loads(docker("exec", name, "curl", "-fsS",
                                     f"{base}/tasks/{task['taskId']}", capture=True))
            if "finished" in info:
                break
            time.sleep(2)
        if not info.get("success"):
            sys.exit(f"Fuseki compaction failed: {info}")
    else:
        docker("exec", name, "psql", "-U", "edc", "-d", "edc", "-q", "-c", "VACUUM FULL ANALYZE")
    return {"seconds": round(time.monotonic() - t0, 1)}


def cmd_compact(a) -> int:
    before = disk_bytes(a.backend)
    step = compact(a.backend)
    print(json.dumps({"disk_before": before, **step, "disk_after": disk_bytes(a.backend)}))
    return 0


def cmd_snapshot(a) -> int:
    dbs = db_services(a.backend)
    ids = container_ids(a.backend)
    a.to.mkdir(parents=True, exist_ok=True)
    # Connectors first, so nothing writes while the databases shut down cleanly.
    r = roles(a.backend)
    compose(*profiles(a.backend), "stop", r["consumer"], r["provider"])
    compose(*profiles(a.backend), "stop", *dbs.values())
    meta = {"backend": a.backend, "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "files": {}}
    for role, svc in dbs.items():
        # tdb.lock holds the PID of the old Fuseki process: left out, a new one is written.
        # --sparse: TDB2 pre-sizes its files (sparse), so their apparent size is ~200 MB.
        helper(ids[svc], f"tar --sparse -cf /snap/{role}.tar --exclude=./tdb.lock -C {DATA_DIR[svc]} .",
               a.to)
        meta["files"][role] = {"service": svc, "path": DATA_DIR[svc],
                               "bytes": (a.to / f"{role}.tar").stat().st_size}
    (a.to / "snapshot.json").write_text(json.dumps(meta, indent=2) + "\n")
    print(json.dumps(meta, indent=2))
    return 0


def cmd_restore(a) -> int:
    dbs = db_services(a.backend)
    meta = json.loads((a.src / "snapshot.json").read_text())
    if meta["backend"] != a.backend:
        sys.exit(f"snapshot is of {meta['backend']}, not {a.backend}")
    t0 = time.monotonic()
    # Fresh containers and empty volumes, not started; fill the volumes, then start.
    cmd_down(a)
    compose(*profiles(a.backend), "create")
    ids = container_ids(a.backend)
    for role, svc in dbs.items():
        path = DATA_DIR[svc]
        helper(ids[svc], f"find {path} -mindepth 1 -delete && tar -xpf /snap/{role}.tar -C {path}",
               a.src)
    compose(*profiles(a.backend), "up", "-d", "--wait")
    print(f"restore {a.backend} in {time.monotonic() - t0:.1f} s", file=sys.stderr)
    for label, name in container_names(a.backend).items():
        print(f"{label}={name}")
    return 0


def cmd_load(a) -> int:
    catalogue, runtime = LEVELS[a.level]
    catalogue, runtime = max(catalogue // a.scale, 1), max(runtime // a.scale, 1)
    a.out.mkdir(parents=True, exist_ok=True)
    # Disk before and after: an empty PostgreSQL cluster already holds its system catalogues
    # and WAL, so the growth is the population's own footprint.
    report = {"backend": a.backend, "level": a.level, "scale": a.scale,
              "disk_before_load": disk_bytes(a.backend), "steps": []}
    # TDB2 keeps every old version until compacted (~67 KB per write transaction, D72): level 3
    # would need ~157 GB before the final compaction (extrapolated). The Fuseki store is
    # therefore compacted every --compact-every seconds while loading; Fuseki compacts a live
    # dataset (checked 2026-12-03: 6 compactions under 8 writers, 0 errors).
    every = a.compact_every if a.compact_every is not None else \
        (600 if a.backend == "triplestore" else 0)
    periodic = {"every_s": every, "runs": []}
    stop = threading.Event()

    def compactor() -> None:
        while not stop.wait(every):
            before = disk_bytes(a.backend).get("bytes")
            step = compact(a.backend)
            periodic["runs"].append({"disk_before": before, **step,
                                     "disk_after": disk_bytes(a.backend).get("bytes")})
            print(json.dumps({"periodic_compaction": periodic["runs"][-1]}), file=sys.stderr)

    worker = threading.Thread(target=compactor, daemon=True) if every > 0 else None
    if worker:
        worker.start()
    for entity in CATALOGUE + RUNTIME:
        count = catalogue if entity in CATALOGUE else runtime
        cmd = [sys.executable, str(ROOT / "scripts" / "load_background.py"), "--entity", entity,
               "--count", str(count), "--size", "S2", "--mgmt", CONSUMER_MGMT,
               "--api-key", API_KEY, "--out", str(a.out), "--workers", str(a.workers)]
        if entity in RUNTIME:
            cmd += ["--provider-mgmt", PROVIDER_MGMT, "--provider-api-key", API_KEY,
                    "--provider-dsp", PROVIDER_DSP, "--outcome", "finalized"]
        t0 = time.monotonic()
        rc = subprocess.run(cmd).returncode
        step = {"entity": entity, "count": count, "seconds": round(time.monotonic() - t0, 1),
                "returncode": rc}
        report["steps"].append(step)
        print(json.dumps(step), file=sys.stderr)
        if rc != 0:
            break
    stop.set()
    if worker:
        worker.join()
    report["periodic_compaction"] = periodic
    report["disk_after_load"] = disk_bytes(a.backend)
    if all(st["returncode"] == 0 for st in report["steps"]):
        # Every loaded level is compacted before it is measured or copied (D72).
        report["compaction"] = compact(a.backend)
        report["disk_after_compaction"] = disk_bytes(a.backend)
    (a.out / "load_report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    return 0 if all(s["returncode"] == 0 for s in report["steps"]) else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog=__doc__.split("\n\n", 1)[1])
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, func in (("up", cmd_up), ("containers", cmd_containers), ("disk", cmd_disk),
                       ("load", cmd_load), ("compact", cmd_compact), ("snapshot", cmd_snapshot),
                       ("restore", cmd_restore)):
        s = sub.add_parser(name)
        s.add_argument("backend", choices=sorted(BACKENDS))
        s.set_defaults(func=func)
        if name == "up":
            s.add_argument("--build", action="store_true", help="rebuild the images first")
        if name == "load":
            s.add_argument("level", type=int, choices=sorted(LEVELS))
            s.add_argument("--out", type=Path, required=True, help="folder for the manifests")
            s.add_argument("--workers", type=int, default=8)
            s.add_argument("--scale", type=int, default=1,
                           help="divide every count (smoke tests only)")
            s.add_argument("--compact-every", type=float,
                           help="seconds between compactions while loading "
                                "(default 600 for triplestore, 0 = never)")
        if name == "snapshot":
            s.add_argument("--to", type=Path, required=True, help="folder for the copy")
        if name == "restore":
            s.add_argument("--from", dest="src", type=Path, required=True,
                           help="folder written by snapshot")
    sub.add_parser("down").set_defaults(func=cmd_down)
    a = p.parse_args(argv)
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
