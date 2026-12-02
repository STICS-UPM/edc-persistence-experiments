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
  python3 scripts/stack.py down                        # stop everything, remove volumes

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
DATA_DIR = {"postgres": "/var/lib/postgresql/data", "fuseki": "/data/edc"}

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
    try:
        compose(*up)
    except subprocess.CalledProcessError:
        # Seen once on 2026-12-02 right after a `down` (the stack then came up healthy on
        # the next try): retry once before giving up.
        time.sleep(5)
        compose(*up)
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


def cmd_load(a) -> int:
    catalogue, runtime = LEVELS[a.level]
    catalogue, runtime = max(catalogue // a.scale, 1), max(runtime // a.scale, 1)
    a.out.mkdir(parents=True, exist_ok=True)
    # Disk before and after: an empty PostgreSQL cluster already holds its system catalogues
    # and WAL, so the growth is the population's own footprint.
    report = {"backend": a.backend, "level": a.level, "scale": a.scale,
              "disk_before_load": disk_bytes(a.backend), "steps": []}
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
    report["disk_after_load"] = disk_bytes(a.backend)
    (a.out / "load_report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    return 0 if all(s["returncode"] == 0 for s in report["steps"]) else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog=__doc__.split("\n\n", 1)[1])
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, func in (("up", cmd_up), ("containers", cmd_containers), ("disk", cmd_disk),
                       ("load", cmd_load)):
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
    sub.add_parser("down").set_defaults(func=cmd_down)
    a = p.parse_args(argv)
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
