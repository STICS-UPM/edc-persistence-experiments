#!/usr/bin/env python3
"""Run every configuration of one loaded stack: prepare, measure with JMeter, clean up.

A stack (scripts/stack.py) is one back-end at one population level, started clean and
loaded once (plan D62, D63). This script runs on it every configuration that the one-factor-
at-a-time design (D59) assigns to that level, in random order:

  level 2 (base):  size S1, S2, S4 at concurrency 1, and S2 at concurrency 8 and 32
  level 1 and 3:   size S2 at concurrency 1

For each configuration it prepares the requests in Python (bench/payloads.py, bench/edc.py),
including the entities they consume (D67), writes them to a requests file, and lets
jmeter/requests.jmx send them: the first --warmup requests labelled "warmup", then
--measured requests labelled "measured". It records the time window of the block, so the
resource samples (scripts/sample_resources.py, started here for the whole stack) and the JTL
can be cut per configuration.

  python3 scripts/run_block.py --backend postgres --level 2 --stack 1 --out results/main
  python3 scripts/run_block.py ... --only asset:read,transfer:resume --scale 10   # smoke test

Rules (D67): create and initiate send new entities of the configuration's size; read and
update act on "probe" entities of that size created before the block (so the size factor
reaches them; the background population itself is S2); list sends EDC's default query
(limit 50) and has no size factor, so it runs at S2 only; delete, terminate, suspend, resume
and deprovision consume one prepared entity per request. Created catalogue entities are
deleted after their block so the population stays at its level; negotiations and transfers
cannot be removed that way, so their initiate blocks run last on each stack and the
population before every block is recorded.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from bench import payloads  # noqa: E402
from bench.edc import (DEFAULT_PROTOCOL, FINAL_NEGOTIATION_STATES,  # noqa: E402
                       FINAL_TRANSFER_STATES, Edc, field_of)
import load_background as lb  # noqa: E402
import stack  # noqa: E402

JMETER = ROOT / ".tools" / "apache-jmeter-5.6.3" / "bin" / "jmeter"
PLAN = ROOT / "jmeter" / "requests.jmx"
EDC_NS = payloads.EDC_NS
PROVIDER_ID = "bench-provider"
# Counterparty that accepts the contract request and never answers (runtime/dsp-stub): the
# consumer negotiation waits in REQUESTED without a lease, so the measured terminate applies.
# An unreachable address does not work: the negotiation stays REQUESTING under the state
# machine's lease and terminate gets 409 on PostgreSQL and Fuseki (checked 2026-12-02).
STUB_DSP = "http://dsp-stub:8080/protocol/2025-1"

KIND = {"asset": "assets", "policy": "policydefinitions", "contract-definition": "contractdefinitions",
        "negotiation": "contractnegotiations", "agreement": "contractagreements",
        "transfer": "transferprocesses"}
PAIRS = {
    "asset": ("create", "read", "update", "delete", "list"),
    "policy": ("create", "read", "update", "delete", "list"),
    "contract-definition": ("create", "read", "update", "delete", "list"),
    "negotiation": ("initiate", "read", "list", "terminate", "delete"),
    "agreement": ("read", "list", "read-negotiation"),
    "transfer": ("initiate", "read", "list", "terminate", "suspend", "resume", "deprovision"),
}
NO_SIZE = {"list"}                     # operations without a size factor
GROWING = {("negotiation", "initiate"), ("transfer", "initiate")}
PROBES = 50                            # probe entities per entity type and size
PREPARE_TIMEOUT_S = 300.0              # per request, preparation (not measured)
CLEANUP_TIMEOUT_S = 900.0              # per request, cleanup only (not measured)
# D79 (2026-12-07): on the triplestore these operations read the whole graph per request (any
# query not by id: AbstractSparqlStore.internalFindAll; policy delete scans contract definitions,
# PolicyDefinitionServiceImpl.java:88-103; asset delete scans negotiations, AssetServiceImpl.java:97-101;
# agreement read-negotiation scans negotiations, ContractAgreementServiceImpl.java:58-60, EDC 0.15.1).
# At level 2 and 3 they run with fewer requests and a long response timeout, so the real latency is
# recorded instead of JMeter's 60 s timeout. Warm-up covers at least one request per thread.
SCAN_BOUND = {(e, "list") for e, ops in PAIRS.items() if "list" in ops} | {
    ("policy", "delete"), ("asset", "delete"), ("agreement", "read-negotiation")}
SCAN_WARMUP, SCAN_MEASURED, SCAN_TIMEOUT_MS = 5, 30, 600_000
DEFAULT_TIMEOUT_MS = 60_000
# D89 (2026-12-09): a block whose preparation exceeds this is abandoned and the stack goes on.
# Triplestore L2 stack 1 sat 3 h in the preparation of agreement_read-negotiation_S4_c1 while
# Fuseki grew to its 7 GiB limit and was OOM-killed (15:53 UTC).
PREPARE_LIMIT_S = 20 * 60


class PrepareTimeout(Exception):
    pass


def _alarm(_sig, _frame):
    raise PrepareTimeout(f"preparation exceeded {PREPARE_LIMIT_S} s")


def ensure_db(backend: str) -> bool:
    """D89: start the database container again if it died (e.g. OOM-killed); True if restarted."""
    svc = stack.BACKENDS[backend].get("db")
    if svc is None:
        return False
    running = stack.compose(*stack.profiles(backend), "ps", "--services", "--status", "running",
                            capture=True).split()
    if svc in running:
        return False
    print(f"    {svc} not running, starting it again (D89)", flush=True)
    stack.start(backend)
    return True


def level_configs(level: int) -> list[tuple[str, int]]:
    if level == 2:
        return [("S1", 1), ("S2", 1), ("S4", 1), ("S2", 8), ("S2", 32)]
    return [("S2", 1)]


# --------------------------------------------------------------------------- helpers

def parallel(fn, items, workers: int = 8) -> list:
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(fn, items))


def wait_states(get_state, ids: list[str], targets: set, timeout_s: float = 300.0) -> dict:
    """Poll until every id is in one of the target states (or timeout); id -> last state."""
    state = {i: None for i in ids}
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        todo = [i for i, s in state.items() if s not in targets]
        if not todo:
            break
        for i, s in zip(todo, parallel(get_state, todo)):
            state[i] = s
        time.sleep(0.5)
    return state


def body_id(resp) -> str | None:
    return field_of(resp.body, "@id") if resp.ok else None


class Ctx:
    """Clients, offers and probes of one stack, cached across configurations."""

    def __init__(self, a):
        self.a = a
        # Preparation is not measured; on the triplestore, queries other than by id read the
        # whole graph (AbstractSparqlStore.internalFindAll), so the 30 s default is too short.
        self.c = Edc(stack.CONSUMER_MGMT, stack.API_KEY, timeout=PREPARE_TIMEOUT_S)
        self.p = Edc(stack.PROVIDER_MGMT, stack.API_KEY, timeout=PREPARE_TIMEOUT_S)
        self.offers: dict[str, dict] = {}
        self.probes: dict[tuple[str, str], list[str]] = {}
        self.seq = 0
        # Background entities are S2 (D63): they are the S2 probes, so S2 reads and updates
        # add nothing to the population. Snapshot before any block adds entities.
        self.bg_negotiations = [field_of(x, "@id") for x in self.all("contractnegotiations")
                                if field_of(x, "state") == "FINALIZED"]
        self.bg_transfers = [field_of(x, "@id") for x in self.all("transferprocesses")
                             if field_of(x, "state") == "TERMINATED"]

    def all(self, kind: str) -> list[dict]:
        out, offset = [], 0
        while True:
            r = self.c.query(kind, payloads.query_spec(limit=1000, offset=offset))
            page = r.body if r.ok and isinstance(r.body, list) else []
            out += page
            if len(page) < 1000:
                return out
            offset += 1000

    def ids(self, tag: str, n: int) -> list[str]:
        self.seq += 1
        return [f"m{self.a.stack}-{tag}-{self.seq:03d}-{i:04d}" for i in range(n)]

    # -- catalogue
    def catalogue_body(self, entity: str, eid: str, nbytes: int) -> dict:
        if entity == "asset":
            return payloads.asset(eid, nbytes)
        if entity == "policy":
            return payloads.policy_definition(eid, nbytes)
        shared = "bg-shared-policy"    # created by load_background.py with the background
        return payloads.contract_definition(eid, nbytes, shared, shared, None)

    def create_catalogue(self, entity: str, ids: list[str], nbytes: int) -> list[str]:
        resps = parallel(lambda i: self.c.create(KIND[entity],
                                                 self.catalogue_body(entity, i, nbytes)), ids)
        return [i for i, r in zip(ids, resps) if r.ok]

    def delete_catalogue(self, entity: str, ids: list[str]) -> None:
        # Not measured. On the triplestore a policy delete reads every contract definition twice
        # (PolicyDefinitionServiceImpl.deleteById, EDC 0.15.1, lines 88-103; the extension filters
        # in Java), which took over 30 s per request at level 2 with 8 in parallel (2026-12-07):
        # 2 workers and a client with a long timeout.
        cleaner = Edc(stack.CONSUMER_MGMT, stack.API_KEY, timeout=CLEANUP_TIMEOUT_S)
        parallel(lambda i: cleaner.delete(KIND[entity], i), ids, workers=2)

    # -- negotiations
    def offer(self, size: str) -> dict:
        if size not in self.offers:
            ns = SimpleNamespace(prefix=f"m{size}", plain_text=False,
                                 target_bytes=payloads.resolve_size(size),
                                 provider_id=PROVIDER_ID, provider_dsp=stack.PROVIDER_DSP,
                                 protocol=DEFAULT_PROTOCOL)
            self.offers[size] = lb.get_offer(ns, self.c, lb.ensure_offer(ns, self.p))
        return self.offers[size]

    def negotiation_body(self, size: str, dsp: str = stack.PROVIDER_DSP) -> dict:
        return {"@context": {"@vocab": EDC_NS}, "@type": "ContractRequest",
                "counterPartyAddress": dsp, "protocol": DEFAULT_PROTOCOL,
                "policy": self.offer(size)}

    def negotiations(self, size: str, n: int, *, dsp: str = stack.PROVIDER_DSP,
                     terminate: bool = False, targets=FINAL_NEGOTIATION_STATES,
                     want: str | None = "FINALIZED") -> list[str]:
        """Start n negotiations (in windows of 20) and return those that reach `want`."""
        out: list[str] = []
        body = self.negotiation_body(size, dsp)
        while len(out) < n:
            batch = []
            for _ in range(min(20, n - len(out))):
                nid = body_id(self.c.request("POST", "/v3/contractnegotiations", body))
                if nid and terminate:
                    self.c.terminate_negotiation(nid)
                if nid:
                    batch.append(nid)
            if not batch:
                raise SystemExit("cannot start negotiations")
            states = wait_states(self.c.negotiation_state, batch, targets)
            out += [i for i, s in states.items() if want is None or s == want]
        return out[:n]

    def agreement_of(self, nid: str) -> str | None:
        return field_of(self.c.request("GET", f"/v3/contractnegotiations/{nid}").body,
                        "contractAgreementId")

    # -- transfers
    def transfer_body(self, size: str) -> dict:
        agreement = self.agreement_of(self.probe("negotiation", "S2")[0])
        return payloads.transfer_request(payloads.resolve_size(size), agreement, PROVIDER_ID,
                                         stack.PROVIDER_DSP, DEFAULT_PROTOCOL, "HttpData-PULL")

    def transfers(self, size: str, n: int, end: str) -> list[str]:
        """n transfers of the given size brought to `end`: STARTED, SUSPENDED or TERMINATED."""
        body = self.transfer_body(size)
        out: list[str] = []
        while len(out) < n:
            batch = [t for t in (body_id(self.c.initiate_transfer(body))
                                 for _ in range(min(20, n - len(out)))) if t]
            if not batch:
                # Same guard as negotiations(): without it a dead store (Fuseki OOM-killed,
                # triplestore L2 stack 2, 2026-12-08) kept this loop retrying for 6.5 h.
                raise SystemExit("cannot start transfers")
            states = wait_states(self.c.transfer_state, batch, {"STARTED"} | FINAL_TRANSFER_STATES)
            started = [t for t, s in states.items() if s == "STARTED"]
            if end == "TERMINATED":
                parallel(lambda t: self.c.transfer_command(t, "terminate"), started)
                states = wait_states(self.c.transfer_state, started, FINAL_TRANSFER_STATES)
                started = [t for t, s in states.items() if s == "TERMINATED"]
            elif end == "SUSPENDED":
                parallel(lambda t: self.c.transfer_command(t, "suspend"), started)
                states = wait_states(self.c.transfer_state, started, {"SUSPENDED"} | FINAL_TRANSFER_STATES)
                started = [t for t, s in states.items() if s == "SUSPENDED"]
                started = self.provider_suspended(started)
            out += started
        return out[:n]

    def provider_suspended(self, ids: list[str], timeout_s: float = 120.0) -> list[str]:
        """Keep the ids whose provider-side transfer is SUSPENDED too: a resume that arrives
        before is refused with 409 (functional check X-8)."""
        want, deadline = set(ids), time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            states, offset = {}, 0
            while True:
                r = self.p.query("transferprocesses", payloads.query_spec(limit=1000, offset=offset))
                page = r.body if r.ok and isinstance(r.body, list) else []
                states.update({field_of(t, "correlationId"): field_of(t, "state") for t in page})
                if len(page) < 1000:
                    break
                offset += 1000
            if all(states.get(i) == "SUSPENDED" for i in want):
                break
            time.sleep(1)
        return [i for i in ids if states.get(i) == "SUSPENDED"]

    def background_probes(self, entity: str) -> list[str]:
        rnd = random.Random(self.a.seed)
        if entity == "negotiation":
            pool = self.bg_negotiations
        elif entity == "transfer":
            pool = self.bg_transfers
        else:
            # load_background.py ids: bg-<entity>-<n>; keep the ones that exist.
            cand = [lb.entity_id("bg", entity, n) for n in range(PROBES)]
            ok = parallel(lambda i: self.c.get(KIND[entity], i).ok, cand)
            pool = [i for i, good in zip(cand, ok) if good]
        if not pool:
            raise SystemExit(f"no background {entity} to use as S2 probes")
        return rnd.sample(pool, min(PROBES, len(pool)))

    # -- probes: entities of a given size that read and update act on
    def probe(self, entity: str, size: str) -> list[str]:
        key = (entity, size)
        if key not in self.probes:
            nbytes = payloads.resolve_size(size)
            if size == "S2" and entity != "agreement":
                self.probes[key] = self.background_probes(entity)
                return self.probes[key]
            if entity in ("asset", "policy", "contract-definition"):
                ids = self.create_catalogue(entity, [f"p{self.a.stack}-{entity}-{size}-{i:03d}"
                                                     for i in range(PROBES)], nbytes)
            elif entity == "negotiation":
                ids = self.negotiations(size, PROBES)
            elif entity == "agreement":
                ids = [a for a in parallel(self.agreement_of, self.probe("negotiation", size)) if a]
            else:
                ids = self.transfers(size, PROBES, "TERMINATED")
            self.probes[key] = ids
        return self.probes[key]


# --------------------------------------------------------------------------- requests

Req = tuple[str, str, dict | None]     # method, path, body


def prepare(ctx: Ctx, entity: str, op: str, size: str, n: int) -> tuple[list[Req], dict]:
    """The n requests of one configuration, and what to clean up afterwards."""
    kind, nbytes, rnd = KIND[entity], payloads.resolve_size(size), random.Random(ctx.a.seed)
    cleanup: dict = {}
    if op == "list":
        return [("POST", f"/v3/{kind}/request", payloads.query_spec())] * n, cleanup

    if entity in ("asset", "policy", "contract-definition"):
        if op == "create":
            ids = ctx.ids(f"{entity}-new", n)
            cleanup["delete"] = ids
            return [("POST", f"/v3/{kind}", ctx.catalogue_body(entity, i, nbytes)) for i in ids], cleanup
        if op == "read":
            return [("GET", f"/v3/{kind}/{rnd.choice(ctx.probe(entity, size))}", None)
                    for _ in range(n)], cleanup
        if op == "update":
            reqs = []
            for _ in range(n):
                pid = rnd.choice(ctx.probe(entity, size))
                path = f"/v3/{kind}/{pid}" if entity == "policy" else f"/v3/{kind}"
                reqs.append(("PUT", path, ctx.catalogue_body(entity, pid, nbytes)))
            return reqs, cleanup
        if op == "delete":
            ids = ctx.create_catalogue(entity, ctx.ids(f"{entity}-del", n), nbytes)
            return [("DELETE", f"/v3/{kind}/{i}", None) for i in ids], cleanup

    if entity == "negotiation":
        if op == "initiate":
            cleanup["await_negotiations"] = True
            return [("POST", f"/v3/{kind}", ctx.negotiation_body(size))] * n, cleanup
        if op == "read":
            return [("GET", f"/v3/{kind}/{rnd.choice(ctx.probe(entity, size))}", None)
                    for _ in range(n)], cleanup
        if op == "terminate":
            ids = ctx.negotiations(size, n, dsp=STUB_DSP, targets={"REQUESTED"}, want="REQUESTED")
            return [("POST", f"/v3/{kind}/{i}/terminate",
                     {"@context": {"@vocab": EDC_NS}, "@type": "TerminateNegotiation",
                      "@id": i, "reason": "benchmark"}) for i in ids], cleanup
        if op == "delete":
            ids = ctx.negotiations(size, n, terminate=True, want="TERMINATED")
            return [("DELETE", f"/v3/{kind}/{i}", None) for i in ids], cleanup

    if entity == "agreement":
        ags = ctx.probe("agreement", size)
        suffix = "/negotiation" if op == "read-negotiation" else ""
        return [("GET", f"/v3/{kind}/{rnd.choice(ags)}{suffix}", None) for _ in range(n)], cleanup

    if entity == "transfer":
        if op == "initiate":
            cleanup["terminate_new_transfers"] = True
            return [("POST", f"/v3/{kind}", ctx.transfer_body(size))] * n, cleanup
        if op == "read":
            return [("GET", f"/v3/{kind}/{rnd.choice(ctx.probe(entity, size))}", None)
                    for _ in range(n)], cleanup
        end = {"terminate": "STARTED", "suspend": "STARTED", "resume": "SUSPENDED",
               "deprovision": "TERMINATED"}[op]
        ids = ctx.transfers(size, n, end)
        if op in ("suspend", "resume"):
            cleanup["terminate"] = ids
        types = {"terminate": "TerminateTransfer", "suspend": "SuspendTransfer"}
        body = ({"@context": {"@vocab": EDC_NS}, "@type": types[op], "reason": "benchmark"}
                if op in types else None)
        return [("POST", f"/v3/{kind}/{i}/{op}", body) for i in ids], cleanup
    raise ValueError(f"unknown pair {entity}:{op}")


def write_requests(reqs: list[Req], warmup: int, folder: Path) -> list[int]:
    """requests.tsv + one body file per distinct body; returns the body sizes (bytes)."""
    bodies = folder / "bodies"
    bodies.mkdir(parents=True, exist_ok=True)
    empty = bodies / "empty.json"
    empty.write_text("")
    files: dict[str, Path] = {}
    sizes, lines = [], []
    for k, (method, path, body) in enumerate(reqs):
        f = empty
        if body is not None:
            text = payloads.compact(body).decode("utf-8")
            if text not in files:
                files[text] = bodies / f"{len(files):05d}.json"
                files[text].write_text(text, encoding="utf-8")
            f = files[text]
            sizes.append(len(text.encode("utf-8")))
        lines.append("\t".join(("warmup" if k < warmup else "measured", method, path, str(f))))
    (folder / "requests.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return sizes


def block_counts(a, entity: str, op: str, conc: int) -> tuple[int, int, int]:
    """(warm-up, measured, response timeout in ms) of one configuration (D73, D79)."""
    if a.backend == "triplestore" and a.level >= 2 and (entity, op) in SCAN_BOUND:
        return (max(SCAN_WARMUP // a.scale, 1, conc), max(SCAN_MEASURED // a.scale, 1),
                SCAN_TIMEOUT_MS)
    return a.warmup, a.measured, DEFAULT_TIMEOUT_MS


def run_jmeter(folder: Path, threads: int, timeout_ms: int = DEFAULT_TIMEOUT_MS) -> dict:
    jtl = folder / "requests.jtl"
    cmd = [str(JMETER), "-n", "-t", str(PLAN), f"-Jrequests={folder / 'requests.tsv'}",
           f"-Japi_key={stack.API_KEY}", f"-Jthreads={threads}", f"-Jresponse_timeout={timeout_ms}",
           "-Jjmeter.save.saveservice.output_format=csv", "-l", str(jtl),
           "-j", str(folder / "jmeter.log")]
    t0 = time.time()
    with (folder / "jmeter.console.log").open("w") as log:
        subprocess.run(cmd, check=True, stdout=log, stderr=subprocess.STDOUT)
    t1 = time.time()
    counts = {"warmup": 0, "measured": 0, "measured_failed": 0}
    first = last = None
    with jtl.open(newline="", encoding="utf-8") as h:
        for r in csv.DictReader(h):
            counts[r["label"]] = counts.get(r["label"], 0) + 1
            if r["label"] == "measured":
                ts = int(r["timeStamp"]) / 1000
                first = ts if first is None else min(first, ts)
                last = max(last or ts, ts + int(r["elapsed"]) / 1000)
                if r["success"] != "true":
                    counts["measured_failed"] += 1
    return {"jmeter_start": t0, "jmeter_end": t1, "measured_from": first,
            "measured_to": last, **counts}


def do_cleanup(ctx: Ctx, entity: str, cleanup: dict, before_ids: set) -> None:
    if "delete" in cleanup:
        ctx.delete_catalogue(entity, cleanup["delete"])
    if "terminate" in cleanup:
        # Suspended or just resumed transfers: terminate once each is STARTED or SUSPENDED
        # (a RESUMED one refuses the command), until all are final.
        ids = cleanup["terminate"]
        for _ in range(3):
            states = wait_states(ctx.c.transfer_state, ids,
                                 {"STARTED", "SUSPENDED"} | FINAL_TRANSFER_STATES, 120)
            live = [t for t, st in states.items() if st not in FINAL_TRANSFER_STATES]
            if not live:
                break
            parallel(lambda t: ctx.c.transfer_command(t, "terminate"), live)
            wait_states(ctx.c.transfer_state, live, FINAL_TRANSFER_STATES, 60)
    if cleanup.get("terminate_new_transfers") or cleanup.get("await_negotiations"):
        # The new entities are the most recent ones; wait for them and stop the transfers.
        kind = "transfer" if "terminate_new_transfers" in cleanup else "negotiation"
        get = ctx.c.transfer_state if kind == "transfer" else ctx.c.negotiation_state
        ids = [field_of(x, "@id") for x in ctx.all(KIND[kind])
               if field_of(x, "@id") not in before_ids]
        if kind == "transfer":
            states = wait_states(get, ids, {"STARTED"} | FINAL_TRANSFER_STATES)
            parallel(lambda t: ctx.c.transfer_command(t, "terminate"),
                     [t for t, s in states.items() if s == "STARTED"])
            wait_states(get, ids, FINAL_TRANSFER_STATES)
        else:
            wait_states(get, ids, FINAL_NEGOTIATION_STATES)


def population(ctx: Ctx) -> dict:
    return {e: ctx.c.count(KIND[e]) for e in ("negotiation", "agreement", "transfer")}


def save_logs(backend: str, run_dir: Path) -> None:
    """Copy the stack's container logs into run_dir/logs before the campaign tears it down.

    `stack.py down` removes the containers and their logs, so the cause of a crash could not
    be confirmed (Fuseki, 2026-12-08; D80). Includes stopped containers. Never raises.
    """
    logs = run_dir / "logs"
    try:
        logs.mkdir(exist_ok=True)
        out = subprocess.run(["docker", "compose", "-f", str(stack.COMPOSE),
                              *stack.profiles(backend), "ps", "-a", "--format",
                              "{{.Service}} {{.Name}}"],
                             capture_output=True, text=True, timeout=60).stdout
        for line in out.splitlines():
            svc, name = line.split()
            # Streamed through gzip: Fuseki logs every request (~20 MB per 15 min at L2).
            with open(logs / f"{svc}.log.gz", "wb") as f:
                src = subprocess.Popen(["docker", "logs", "--timestamps", name],
                                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                subprocess.run(["gzip", "-c"], stdin=src.stdout, stdout=f, check=True,
                               timeout=900)
                src.stdout.close()
                src.wait(timeout=60)
    except Exception as err:   # diagnostic only
        try:
            (logs / "error.txt").write_text(f"{type(err).__name__}: {err}\n")
        except OSError:
            pass


CENSUS_IDLE_S = 60
CENSUS_DUMPS = 3


def state_census(ctx: Ctx, backend: str, run_dir: Path) -> None:
    """After the last block of an in-memory stack: what keeps its state machines busy.

    At level 3 the in-memory consumer uses ~1.35 of its 2 cores with no request in flight
    (2026-12-08). This records, once measuring is over: an idle window (the resource sampler
    is still running, so resources.csv covers it), three JVM thread dumps 5 s apart (SIGQUIT:
    the image has a JRE without jcmd; the JVM prints the dump to stdout and keeps running),
    and the consumer's negotiations and transfers counted by state. Never raises.
    """
    out: dict = {"backend": backend}
    try:
        out["idle_from"] = time.time()
        time.sleep(CENSUS_IDLE_S)
        out["idle_to"] = time.time()
        name = stack.container_names(backend)["consumer"]
        since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 1))
        for _ in range(CENSUS_DUMPS):
            subprocess.run(["docker", "kill", "--signal=QUIT", name], check=True,
                           capture_output=True, timeout=30)
            time.sleep(5)
        logs = subprocess.run(["docker", "logs", "--since", since, name],
                              capture_output=True, text=True, timeout=120)
        (run_dir / "census_threads.txt").write_text(logs.stdout + logs.stderr)
        for kind in ("contractnegotiations", "transferprocesses"):
            counts: dict = {}
            for x in ctx.all(kind):
                state = str(field_of(x, "state"))
                counts[state] = counts.get(state, 0) + 1
            out[kind] = counts
    except Exception as err:   # diagnostic only: must not fail the stack
        out["error"] = f"{type(err).__name__}: {err}"
    (run_dir / "state_census.json").write_text(json.dumps(out, indent=2) + "\n")


# --------------------------------------------------------------------------- main

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog=__doc__.split("\n\n", 1)[1])
    p.add_argument("--backend", required=True, choices=sorted(stack.BACKENDS))
    p.add_argument("--level", type=int, required=True, choices=(1, 2, 3))
    p.add_argument("--stack", type=int, required=True, help="stack repetition number (1-3)")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--warmup", type=int, default=50)
    p.add_argument("--measured", type=int, default=200)
    p.add_argument("--seed", type=int, default=20261202)
    p.add_argument("--only", help="comma-separated entity:operation pairs (default: all 30)")
    p.add_argument("--scale", type=int, default=1,
                   help="divide warm-up and measured counts (smoke tests only)")
    p.add_argument("--no-sampler", action="store_true")
    p.add_argument("--skip-sizes", default="",
                   help="comma-separated sizes not to run, e.g. S4 (D88)")
    p.add_argument("--skip", default="",
                   help="comma-separated entity:operation pairs not to run (D88)")
    a = p.parse_args(argv)
    a.warmup, a.measured = max(a.warmup // a.scale, 1), max(a.measured // a.scale, 1)
    pairs = [(e, o) for e, ops in PAIRS.items() for o in ops]
    if a.only:
        wanted = {tuple(x.split(":")) for x in a.only.split(",")}
        pairs = [x for x in pairs if x in wanted]
    skip = {tuple(x.split(":")) for x in a.skip.split(",") if x}
    pairs = [x for x in pairs if x not in skip]
    skip_sizes = {x for x in a.skip_sizes.split(",") if x}
    configs = [(e, o, s, c) for e, o in pairs for s, c in level_configs(a.level)
               if not (o in NO_SIZE and s != "S2") and s not in skip_sizes]
    rnd = random.Random(f"{a.seed}-{a.backend}-{a.level}-{a.stack}")
    rnd.shuffle(configs)
    configs.sort(key=lambda x: (x[0], x[1]) in GROWING)      # stable: growing ones last

    run_dir = a.out / f"{a.backend}_L{a.level}_stack{a.stack}"
    run_dir.mkdir(parents=True, exist_ok=True)
    sampler = None
    if not a.no_sampler:
        labels = stack.container_names(a.backend)
        sampler = subprocess.Popen([sys.executable, str(ROOT / "scripts" / "sample_resources.py"),
                                    "sample", "--out", str(run_dir / "resources.csv"), "--others",
                                    *[x for lbl, n in labels.items() for x in ("--container", f"{lbl}={n}")]])
    ctx = Ctx(a)
    index = []
    try:
        for k, (entity, op, size, conc) in enumerate(configs, 1):
            name = f"{entity}_{op}_{size}_c{conc}"
            folder = run_dir / name
            print(f"[{k}/{len(configs)}] {name}", flush=True)
            db_restarted = ensure_db(a.backend)
            t_prep = time.time()
            warmup, measured, timeout_ms = block_counts(a, entity, op, conc)
            old = signal.signal(signal.SIGALRM, _alarm)
            signal.alarm(PREPARE_LIMIT_S)
            try:
                reqs, cleanup = prepare(ctx, entity, op, size, warmup + measured)
            except (Exception, SystemExit) as err:   # D89: abandon the block, keep the stack
                meta = {"backend": a.backend, "level": a.level, "stack": a.stack,
                        "entity": entity, "operation": op, "size": size, "concurrency": conc,
                        "skipped": f"preparation failed: {type(err).__name__}: {err}",
                        "prepare_s": round(time.time() - t_prep, 1),
                        "db_restarted_before": db_restarted}
                folder.mkdir(parents=True, exist_ok=True)
                (folder / "meta.json").write_text(json.dumps(meta, indent=2) + "\n")
                index.append(meta)
                print(f"    skipped: {meta['skipped']}", flush=True)
                ensure_db(a.backend)
                continue
            finally:
                signal.alarm(0)
                signal.signal(signal.SIGALRM, old)
            sizes = write_requests(reqs, warmup, folder)
            # D80: on the triplestore every page of the count reads the whole graph (~33 reads
            # per block at L3), which drove Fuseki to its memory limit; the counts are metadata.
            before = None if a.backend == "triplestore" and a.level >= 2 else population(ctx)
            grows = {"await_negotiations": "contractnegotiations",
                     "terminate_new_transfers": "transferprocesses"}
            before_ids = {field_of(x, "@id") for k, kind in grows.items() if k in cleanup
                          for x in ctx.all(kind)}
            since = time.time()
            res = run_jmeter(folder, conc, timeout_ms)
            cleanup_error = None
            t_clean = time.time()
            try:
                do_cleanup(ctx, entity, cleanup, before_ids)
            except Exception as err:   # a failed cleanup must not end the stack (2026-12-07)
                cleanup_error = f"{type(err).__name__}: {err}"
                print(f"    cleanup failed: {cleanup_error}", flush=True)
            meta = {"backend": a.backend, "level": a.level, "stack": a.stack, "entity": entity,
                    "operation": op, "size": size, "concurrency": conc,
                    "requests": len(reqs), "body_bytes": sorted(set(sizes)),
                    "population_before": before, "prepare_s": round(since - t_prep, 1),
                    "cleanup_s": round(time.time() - t_clean, 1), "cleanup_error": cleanup_error,
                    "response_timeout_ms": timeout_ms, "db_restarted_before": db_restarted,
                    **res}
            (folder / "meta.json").write_text(json.dumps(meta, indent=2) + "\n")
            index.append(meta)
            print(f"    measured {res['measured']} failed {res['measured_failed']}", flush=True)
    finally:
        if a.backend == "memory":
            state_census(ctx, a.backend, run_dir)
        if sampler:
            sampler.terminate()
            sampler.wait()
        (run_dir / "index.json").write_text(json.dumps(index, indent=2) + "\n")
        save_logs(a.backend, run_dir)
        try:
            disk = stack.disk_bytes(a.backend)
        except Exception as err:   # e.g. the database container is gone (2026-12-08)
            disk = {"error": f"{type(err).__name__}: {err}"}
        (run_dir / "disk_end.json").write_text(json.dumps(disk) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
