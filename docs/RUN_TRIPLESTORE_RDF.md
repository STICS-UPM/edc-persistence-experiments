# Measuring the triplestore-rdf variant on another machine

This guide runs the measurements of plan decision D92 on a machine other than the campaign VM.
It is written so that a person, or an assistant with shell access to a clone of this
repository, can follow it step by step.

## What is measured

| Back-end | What it is | Extension commit |
|---|---|---|
| `triplestore-rdf` | The SPARQL stores with `edc.triplestore.rdf.enabled=true`: each write also stores the entity as RDF triples in its own named graph; listings with the criteria EDC uses internally run in SPARQL | `f492f32` on branch `rdf-triples` of STICS-UPM/triplestore-extension-connector |
| `triplestore` | The measured layout: each entity only as a JSON literal | `70eb693` |

Both back-ends are measured **on the same machine**, so they can be compared with each other.
Their absolute latencies cannot be compared with the numbers measured on the campaign VM
(Xeon Silver 4314, 8 vCPU, 15 GiB). To place PostgreSQL on the same machine too, add it to
the run (step 5).

| Level | Population (catalogue / negotiations and transfers) | Blocks per back-end |
|---|---|---|
| L1 | 100 / 100 | 30: every entity–operation pair at S2, one client |
| L2 | 10,000 / 1,000 | 90: every pair at S2 with 1, 8 and 32 clients |

Each block sends 50 warm-up and 200 measured requests (fewer for the whole-graph operations
of `triplestore` at L2, as on the VM).

## 1. Requirements

| Item | Needed |
|---|---|
| OS | Linux, or Windows with WSL2. On macOS: `brew install bash coreutils` |
| Docker | Docker Engine or Desktop with `docker compose` v2, **at least 8 CPUs and 16 GB of memory available to Docker** (the containers are capped at 2 CPUs and 5–7 GB each) |
| Disk | about 20 GB free |
| Tools | `git`, `python3` (3.9+, standard library only), Java 17 (for JMeter), `curl` |
| Power | the machine must not sleep during the run (several hours); close other heavy programs |

## 2. Clone and check out

```bash
git clone git@github.com:STICS-UPM/edc-persistence-experiments.git
cd edc-persistence-experiments
git checkout feature/edc-0.15.1-runtime-variants
```

## 3. Check the machine and build

```bash
scripts/run_rdf_local.sh check
```

It prints the machine description (saved in `experiments/local/machine.txt`), warns if Docker
has fewer than 8 CPUs or 15 GB, and downloads JMeter into `.tools/`. Then:

```bash
scripts/run_rdf_local.sh build
```

This fetches both extension commits into `runtime/launchers/triplestore*/src` and builds the
images (the first build downloads EDC and takes several minutes).

## 4. Optional: reuse the triplestore snapshots of the VM

Loading the `triplestore` populations takes long (L2 took about 2 h on the VM). The VM's
snapshots can be copied instead (70 MB for L1, 269 MB for L2) into
`experiments/local/snapshots/triplestore_L1` and `experiments/local/snapshots/triplestore_L2`;
the script then skips those loads. `triplestore-rdf` is always loaded on this machine, because
its database also holds the triples.

## 5. Run

```bash
nohup scripts/run_rdf_local.sh run > experiments/local/run.out 2>&1 &
tail -f experiments/local/status.log
```

Order: `triplestore-rdf` L1, L2, then `triplestore` L1, L2. One back-end only:
`scripts/run_rdf_local.sh run triplestore-rdf`. With PostgreSQL as well:
`scripts/run_rdf_local.sh run triplestore-rdf triplestore postgres`.

Each line of `status.log` says when a load or a stack starts and ends, with the return code and
the number of blocks with failed requests. Do not change code or the Docker settings while it
runs: the commit and the diff are recorded in `experiments/local/run.commit` and `run.diff`.

Estimated time (not measured on this machine): `triplestore-rdf` load L1 minutes, L2 2–3 h;
each L1 stack 1–2 h; each L2 stack 5–8 h.

## 6. Bring the results back

```bash
tar czf rdf-local-results.tgz experiments/local --exclude experiments/local/snapshots
```

The archive holds the requests (`requests.jtl`), the resource samples and the metadata of every
block. The result tables are generated with `analysis/paper_tables.py` on the `experiments/local`
folder.

## If something fails

| Symptom | What to do |
|---|---|
| `up failed` three times | `python3 scripts/stack.py down`, then run again passing only the back-ends still missing (the script reruns every stack of the back-ends it is given; existing snapshots are reused) |
| A block is `skipped` in its `meta.json` | its preparation took more than 20 min (D89); the run goes on |
| Docker runs out of memory | give Docker more memory; Fuseki needs up to 7 GB at L2 |
