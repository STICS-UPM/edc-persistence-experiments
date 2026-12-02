#!/usr/bin/env python3
"""Sample CPU and memory of Docker containers, and summarise them over time windows.

Resource use is read per container (plan D57), so the connector and its database are
reported apart; only the database container's figures belong to the database alone (D55).
The samples come from the Docker Engine API (GET /containers/{id}/stats), the same source
as `docker stats`, so the tool works unchanged on a Linux host and on Docker Desktop for
macOS, where the containers run inside a Linux VM and their cgroup files are not visible.

  sample   streams one row per container and second to a CSV until interrupted
           (SIGINT/SIGTERM) or until --duration seconds:
             python3 scripts/sample_resources.py sample --out res.csv \\
                 --container consumer=runtime-edc-postgres-1 --container db=runtime-postgres-1 \\
                 --others
  summary  CPU seconds and memory mean/peak per container inside [--from, --to] (epoch s,
           e.g. the first and last timestamps of a JMeter JTL, which are epoch ms / 1000):
             python3 scripts/sample_resources.py summary res.csv --from 1764688000 --to 1764688060

Columns of the CSV: ts (epoch s, host clock when the sample arrived), label, container,
cpu_ns (cumulative CPU time of the container since it started, from cpu_usage.total_usage),
mem_bytes (working set = usage minus inactive file cache, as `docker stats` shows it),
mem_usage_bytes (raw usage) and mem_limit_bytes.

--others also samples every other running container, labelled other:<name>, so the load of
unrelated services on a shared host can be reported (a threat to validity).
"""

from __future__ import annotations

import argparse
import csv
import http.client
import json
import os
import signal
import socket
import sys
import threading
import time
from pathlib import Path
from urllib.parse import quote

FIELDS = ("ts", "label", "container", "cpu_ns", "mem_bytes", "mem_usage_bytes", "mem_limit_bytes")


# --------------------------------------------------------------------------- Docker API

def socket_path() -> str:
    """DOCKER_HOST=unix://..., else the Linux default, else Docker Desktop's user socket."""
    host = os.environ.get("DOCKER_HOST", "")
    if host.startswith("unix://"):
        return host[len("unix://"):]
    for candidate in ("/var/run/docker.sock", str(Path.home() / ".docker/run/docker.sock")):
        if os.path.exists(candidate):
            return candidate
    sys.exit("no Docker socket found; set DOCKER_HOST=unix:///path/to/docker.sock")


class UnixConnection(http.client.HTTPConnection):
    def __init__(self, path: str, timeout: float | None = None):
        super().__init__("localhost", timeout=timeout)
        self.path = path

    def connect(self) -> None:
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.connect(self.path)


def api_get(path: str):
    conn = UnixConnection(socket_path(), timeout=10)
    conn.request("GET", path)
    resp = conn.getresponse()
    body = resp.read()
    conn.close()
    if resp.status != 200:
        sys.exit(f"Docker API {path}: {resp.status} {body[:200]!r}")
    return json.loads(body)


def running_containers() -> dict[str, str]:
    """name -> id of every running container."""
    return {c["Names"][0].lstrip("/"): c["Id"] for c in api_get("/containers/json")}


def working_set(mem: dict) -> int:
    """usage minus inactive file cache: cgroup v2 'inactive_file', v1 'total_inactive_file'."""
    usage = mem.get("usage", 0)
    stats = mem.get("stats", {})
    inactive = stats.get("inactive_file", stats.get("total_inactive_file", 0))
    return max(usage - inactive, 0)


# --------------------------------------------------------------------------- sample

def stream(label: str, name: str, writer, lock: threading.Lock, stop: threading.Event) -> None:
    conn = UnixConnection(socket_path(), timeout=None)
    conn.request("GET", f"/containers/{quote(name)}/stats?stream=true")
    resp = conn.getresponse()
    if resp.status != 200:
        print(f"{label}: Docker API {resp.status}", file=sys.stderr)
        return
    while not stop.is_set():
        line = resp.readline()
        if not line:
            break                                   # container stopped
        s = json.loads(line)
        mem = s.get("memory_stats", {})
        row = (f"{time.time():.3f}", label, name, s["cpu_stats"]["cpu_usage"]["total_usage"],
               working_set(mem), mem.get("usage", 0), mem.get("limit", 0))
        with lock:
            writer.writerow(row)
    conn.close()


def sample(args) -> int:
    targets = {}
    for item in args.container:
        label, _, name = item.partition("=")
        if not name:
            sys.exit(f"--container wants label=name, got {item!r}")
        targets[label] = name
    names = running_containers()
    missing = [n for n in targets.values() if n not in names]
    if missing:
        sys.exit(f"not running: {missing}")
    if args.others:
        mine = set(targets.values())
        targets.update({f"other:{n}": n for n in names if n not in mine})
    args.out.parent.mkdir(parents=True, exist_ok=True)
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer, lock = csv.writer(handle), threading.Lock()
        writer.writerow(FIELDS)
        threads = [threading.Thread(target=stream, args=(lbl, n, writer, lock, stop), daemon=True)
                   for lbl, n in targets.items()]
        for t in threads:
            t.start()
        deadline = time.monotonic() + args.duration if args.duration else None
        while not stop.is_set() and (deadline is None or time.monotonic() < deadline):
            time.sleep(0.5)
            handle.flush()
        stop.set()
    print(f"{args.out}: {len(targets)} containers", file=sys.stderr)
    return 0


# --------------------------------------------------------------------------- summary

def summarise(path: Path, t_from: float | None, t_to: float | None) -> list[dict]:
    rows: dict[str, list[dict]] = {}
    with path.open(newline="", encoding="utf-8") as handle:
        for r in csv.DictReader(handle):
            ts = float(r["ts"])
            if (t_from is not None and ts < t_from) or (t_to is not None and ts > t_to):
                continue
            rows.setdefault(r["label"], []).append(r)
    out = []
    for label, rs in sorted(rows.items()):
        rs.sort(key=lambda r: float(r["ts"]))
        mem = [int(r["mem_bytes"]) for r in rs]
        out.append({
            "label": label, "container": rs[0]["container"], "samples": len(rs),
            "seconds": round(float(rs[-1]["ts"]) - float(rs[0]["ts"]), 3),
            # CPU time used inside the window: difference of the cumulative counter.
            "cpu_s": round((int(rs[-1]["cpu_ns"]) - int(rs[0]["cpu_ns"])) / 1e9, 3),
            "mem_mean_mib": round(sum(mem) / len(mem) / 2**20, 1),
            "mem_peak_mib": round(max(mem) / 2**20, 1),
        })
    return out


def summary(args) -> int:
    result = summarise(args.csv, args.t_from, args.t_to)
    writer = csv.DictWriter(sys.stdout, fieldnames=list(result[0]) if result else ["label"])
    writer.writeheader()
    writer.writerows(result)
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog=__doc__.split("\n\n", 1)[1])
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sample", help="stream samples to a CSV")
    s.add_argument("--out", type=Path, required=True)
    s.add_argument("--container", action="append", default=[], help="label=container name")
    s.add_argument("--others", action="store_true", help="also every other running container")
    s.add_argument("--duration", type=float, help="stop after this many seconds")
    s.set_defaults(func=sample)
    m = sub.add_parser("summary", help="CPU seconds and memory per container in a window")
    m.add_argument("csv", type=Path)
    m.add_argument("--from", dest="t_from", type=float, help="window start, epoch s")
    m.add_argument("--to", dest="t_to", type=float, help="window end, epoch s")
    m.set_defaults(func=summary)
    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
