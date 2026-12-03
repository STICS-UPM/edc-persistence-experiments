#!/usr/bin/env python3
"""Machine noise test: how stable are the measurements on this host? (plan D62, machine choice)

The same short workload runs on each candidate machine (stics2, the user's Mac) and the
reports are compared. It measures two things:

  1. background load: every running container and the host load average sampled for
     --idle seconds before the stack starts (what else competes for the CPUs);
  2. dispersion: one PostgreSQL stack at population level 1, then --rounds rounds of the
     same three operations (asset read, asset create, negotiation read; 50 warm-up + 200
     measured requests each, concurrency 1) through scripts/run_block.py. Within a round the
     spread is IQR / median; between rounds it is the spread of the round medians.

Lower dispersion means fewer repetitions are needed for the same precision; the machine with
the lower dispersion and less background load is the better host. Nothing here is a study
result: it only chooses where to run.

    python3 scripts/noise_test.py --out results/noise/$(hostname -s)

Needs Docker (Linux or Docker Desktop), Python 3.10+, Java 17+ for JMeter
(scripts/install_jmeter.sh downloads JMeter) and nothing else running on the stack's ports.
Takes about 10 minutes. Writes noise_report.json and noise_report.md in --out.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import platform
import statistics
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import sample_resources  # noqa: E402
import stack  # noqa: E402

PAIRS = "asset:read,asset:create,negotiation:read"


def run(cmd: list[str]) -> None:
    print("$ " + " ".join(cmd), file=sys.stderr, flush=True)
    subprocess.run(cmd, check=True)


def host_info() -> dict:
    d = sample_resources.api_get("/info")
    info = {"hostname": platform.node(), "system": platform.system(),
            "release": platform.release(), "machine": platform.machine(),
            "host_cpus": os.cpu_count(), "python": platform.python_version(),
            "docker": {k: d.get(k) for k in ("ServerVersion", "OperatingSystem", "Architecture",
                                              "NCPU", "MemTotal", "KernelVersion", "CgroupVersion")}}
    if platform.system() == "Darwin":
        out = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string", "hw.memsize",
                              "hw.perflevel0.physicalcpu", "hw.perflevel1.physicalcpu"],
                             text=True, capture_output=True).stdout.split("\n")
        info.update(cpu=out[0], host_mem_bytes=int(out[1] or 0),
                    performance_cores=out[2], efficiency_cores=out[3])
    elif Path("/proc/cpuinfo").exists():
        model = [l.split(":", 1)[1].strip() for l in Path("/proc/cpuinfo").read_text().splitlines()
                 if l.startswith("model name")]
        info.update(cpu=model[0] if model else None,
                    host_mem_bytes=os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES"))
    try:
        java = subprocess.run(["java", "-version"], text=True, capture_output=True).stderr
        info["java"] = java.splitlines()[0] if java else None
    except FileNotFoundError:
        info["java"] = None
    return info


def background(out: Path, seconds: float) -> dict:
    """Every running container for `seconds`, before the stack starts."""
    csv_path = out / "idle_resources.csv"
    names = sample_resources.running_containers()
    load_before = os.getloadavg()
    if names:
        run([sys.executable, str(ROOT / "scripts" / "sample_resources.py"), "sample",
             "--out", str(csv_path), "--others", "--duration", str(seconds)])
        rows = sample_resources.summarise(csv_path, None, None)
    else:
        time.sleep(seconds)
        rows = []
    busy = sum(r["cpu_s"] for r in rows) / seconds if rows else 0.0
    return {"seconds": seconds, "containers": len(names), "cores_busy": round(busy, 3),
            "load_avg_before": [round(x, 2) for x in load_before],
            "load_avg_after": [round(x, 2) for x in os.getloadavg()],
            "top": sorted(rows, key=lambda r: -r["cpu_s"])[:5]}


def percentile(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    k = (len(xs) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def round_stats(run_dir: Path) -> dict:
    stats = {}
    for meta_path in sorted(run_dir.glob("*/meta.json")):
        meta = json.loads(meta_path.read_text())
        with (meta_path.parent / "requests.jtl").open(newline="") as h:
            xs = [float(r["elapsed"]) for r in csv.DictReader(h)
                  if r["label"] == "measured" and r["success"] == "true"]
        if not xs:
            continue
        med = statistics.median(xs)
        q1, q3 = percentile(xs, 0.25), percentile(xs, 0.75)
        stats[f"{meta['entity']} {meta['operation']}"] = {
            "n": len(xs), "failed": meta.get("measured_failed"), "median_ms": med,
            "iqr_ms": q3 - q1, "iqr_over_median": round((q3 - q1) / med, 4) if med else None,
            "p95_ms": percentile(xs, 0.95), "p99_ms": percentile(xs, 0.99), "max_ms": max(xs)}
    return stats


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog=__doc__.split("\n\n", 1)[1])
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--rounds", type=int, default=3)
    p.add_argument("--idle", type=float, default=120, help="seconds of background sampling")
    p.add_argument("--keep-stack", action="store_true", help="leave the stack running")
    a = p.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    report = {"started": datetime.now(timezone.utc).isoformat(), "host": host_info(),
              "pairs": PAIRS, "rounds": a.rounds}
    print(json.dumps(report["host"], indent=2), file=sys.stderr)

    report["background"] = background(a.out, a.idle)
    py = sys.executable
    try:
        run([py, str(ROOT / "scripts" / "stack.py"), "down"])
        t0 = time.monotonic()
        run([py, str(ROOT / "scripts" / "stack.py"), "up", "postgres", "--build"])
        report["up_s"] = round(time.monotonic() - t0, 1)
        t0 = time.monotonic()
        run([py, str(ROOT / "scripts" / "stack.py"), "load", "postgres", "1",
             "--out", str(a.out / "load")])
        report["load_s"] = round(time.monotonic() - t0, 1)
        report["round_stats"] = {}
        for r in range(1, a.rounds + 1):
            run([py, str(ROOT / "scripts" / "run_block.py"), "--backend", "postgres",
                 "--level", "1", "--stack", str(r), "--out", str(a.out / "rounds"),
                 "--only", PAIRS])
            report["round_stats"][r] = round_stats(a.out / "rounds" / f"postgres_L1_stack{r}")
    finally:
        if not a.keep_stack:
            run([py, str(ROOT / "scripts" / "stack.py"), "down"])

    between = {}
    for pair in report["round_stats"].get(1, {}):
        meds = [report["round_stats"][r][pair]["median_ms"] for r in report["round_stats"]
                if pair in report["round_stats"][r]]
        m = statistics.mean(meds)
        between[pair] = {"medians_ms": meds,
                         "range_over_mean": round((max(meds) - min(meds)) / m, 4) if m else None}
    report["between_rounds"] = between
    report["finished"] = datetime.now(timezone.utc).isoformat()
    (a.out / "noise_report.json").write_text(json.dumps(report, indent=2) + "\n")

    h, b = report["host"], report["background"]
    lines = [f"# Noise test {h['hostname']} ({report['started'][:16]})", "",
             f"{h.get('cpu')}; host CPUs {h['host_cpus']}; Docker {h['docker']['ServerVersion']} "
             f"on {h['docker']['OperatingSystem']} ({h['docker']['Architecture']}), "
             f"{h['docker']['NCPU']} CPUs and {h['docker']['MemTotal'] / 2**30:.1f} GiB for "
             f"Docker; {h.get('java')}.", "",
             f"Background before the stack ({b['seconds']:.0f} s): {b['containers']} containers, "
             f"{b['cores_busy']} cores busy; load average {b['load_avg_before']} -> "
             f"{b['load_avg_after']}.", "",
             "| operation | round | n | failed | median ms | IQR/median | p95 ms | p99 ms | max ms |",
             "|---|---|---|---|---|---|---|---|---|"]
    for r, stats in report["round_stats"].items():
        for pair, s in stats.items():
            lines.append(f"| {pair} | {r} | {s['n']} | {s['failed']} | {s['median_ms']:.1f} | "
                         f"{s['iqr_over_median']} | {s['p95_ms']:.1f} | {s['p99_ms']:.1f} | "
                         f"{s['max_ms']:.0f} |")
    lines += ["", "Between rounds (spread of the round medians / mean):", ""]
    lines += [f"- {pair}: {v['medians_ms']} -> {v['range_over_mean']}" for pair, v in between.items()]
    (a.out / "noise_report.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
