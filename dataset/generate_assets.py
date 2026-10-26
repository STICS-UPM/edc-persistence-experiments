#!/usr/bin/env python3
"""Deterministic builder of EDC assets from real catalogue metadata, selected by size.

Reads a committed snapshot of the Slovak National Open Data Catalogue (see
fetch_sk_catalog.py), maps every record to an EDC Management API v3 asset, measures its
size (bytes of the compact JSON payload), and selects N assets of a size class.

Each size class is a fixed pool of P assets (default 100) of the population:

  small   the P smallest assets
  medium  the P assets closest to the population median
  large   the P largest assets

N assets are drawn from the pool by systematic sampling over the pool's size ranks
(ranks floor((k + 0.5) * P / N)), so the size distribution of a class is the same
whatever N is. Without this, "the N largest" would get smaller on average as N grows
and asset size would be confounded with the number of assets. Selections are nested
(N=10 is contained in N=50 when P is a multiple of both), a record keeps the same asset
id (its rank in the pool) in every selection, and ties are broken by the record's IRI,
so selections are deterministic.

Size is measured in bytes because the stores under comparison persist each asset as one
serialized JSON document (a JSON column in PostgreSQL, a JSON literal in the SPARQL
store), so the payload size, not the number of properties, is what they handle.

Outputs, per run: one create and one update payload per asset (compact JSON), an
assets.csv index for JMeter's CSV Data Set Config, and a manifest with SHA-256 hashes and
the size statistics of the selection and of the whole population.

Only the standard library is used; output is byte-identical for the same arguments.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import statistics
import sys
from pathlib import Path

GENERATOR_VERSION = "3.0.0"
SNAPSHOT_DIR = Path(__file__).resolve().parent / "sources" / "sk-catalog"
SIZE_CLASSES = ("small", "medium", "large")

EDC_NS = "https://w3id.org/edc/v0.0.1/ns/"
CONTEXT = {
    "@vocab": EDC_NS,
    "dct": "http://purl.org/dc/terms/",
    "dcat": "http://www.w3.org/ns/dcat#",
}


def compact(payload: dict) -> bytes:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def eligible(record: dict) -> bool:
    # The connector's asset validator rejects assets without keywords (HTTP 400); such
    # records are left out of the population rather than given invented keywords.
    return bool(record["keywords"]) and bool(record["description"])


def build_asset(asset_id: str, record: dict, data_base_url: str | None) -> dict:
    title = record["title"].get("sk") or next(iter(record["title"].values()))
    description = record["description"].get("sk") or next(iter(record["description"].values()))
    dist = record["distribution"]
    properties = {
        "name": title,
        "version": "1.0.0",
        "shortDescription": description[:120],
        "assetType": "dataset",
        "dct:title": title,
        "dct:description": description,
        "dct:identifier": record.get("identifier") or record["iri"],
        "dct:source": record["iri"],
        "dct:language": "http://publications.europa.eu/resource/authority/language/SLK",
        "dct:publisher": record.get("publisher_name") or record.get("publisher", ""),
        "dct:license": dist["licence"],
        "dcat:keyword": record["keywords"],
        "dcat:downloadURL": dist["download_url"],
    }
    optional = {
        "contenttype": dist.get("media_type"),
        "dcat:mediaType": dist.get("media_type"),
        "dct:alternative": record["title"].get("en"),
        "dct:issued": record.get("issued"),
        "dct:modified": record.get("modified"),
        "dct:accrualPeriodicity": record.get("accrual_periodicity"),
        "dcat:landingPage": record.get("landing_page"),
        "dct:format": dist.get("format"),
        "dcat:theme": record["themes"] or None,
        "dct:spatial": record["spatial"] or None,
    }
    properties.update({key: value for key, value in optional.items() if value})
    return {
        "@context": CONTEXT,
        "@id": asset_id,
        "@type": "Asset",
        "properties": properties,
        "dataAddress": {
            "type": "HttpData",
            # Original distribution unless a local endpoint is given; the asset stores
            # only measure metadata persistence, the address is never dereferenced there.
            "baseUrl": (f"{data_base_url.rstrip('/')}/{asset_id}" if data_base_url
                        else dist["download_url"]),
            "name": asset_id,
        },
    }


def select(population: list[tuple[int, str, dict]], size_class: str, count: int, pool_size: int):
    """population items are (bytes, iri, record), already sorted by (bytes, iri)."""
    if count > pool_size:
        raise SystemExit(f"--count {count} is larger than the size-class pool ({pool_size})")
    if pool_size > len(population):
        raise SystemExit(f"population has {len(population)} assets, pool of {pool_size} requested")
    if size_class == "small":
        pool = population[:pool_size]
    elif size_class == "large":
        pool = population[-pool_size:]
    else:
        median = statistics.median(size for size, _, _ in population)
        pool = sorted(population, key=lambda item: (abs(item[0] - median), item[0], item[1]))[:pool_size]
        pool.sort(key=lambda item: (item[0], item[1]))
    # (pool rank, item): the rank gives each record a stable asset id across selections
    return [(rank, pool[rank]) for rank in (int((k + 0.5) * pool_size / count) for k in range(count))]


def latest_snapshot() -> Path:
    snapshots = sorted(SNAPSHOT_DIR.glob("snapshot-*.json.gz"))
    if not snapshots:
        raise SystemExit(f"no snapshot in {SNAPSHOT_DIR}; run fetch_sk_catalog.py first")
    return snapshots[-1]


def describe(sizes: list[int]) -> dict:
    ordered = sorted(sizes)
    pick = lambda q: ordered[round(q * (len(ordered) - 1))]  # noqa: E731
    return {"n": len(ordered), "min": ordered[0], "p10": pick(0.10), "median": pick(0.5),
            "p90": pick(0.90), "max": ordered[-1], "mean": round(statistics.fmean(ordered), 1)}


def write(path: Path, payload: dict) -> str:
    data = compact(payload) + b"\n"
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--size-class", choices=SIZE_CLASSES, default="medium",
                        help="which part of the size distribution to take (default: medium)")
    parser.add_argument("--count", type=int, default=10, help="number of assets (default: 10)")
    parser.add_argument("--pool-size", type=int, default=100,
                        help="assets per size class the selection is drawn from (default: 100)")
    parser.add_argument("--snapshot", type=Path,
                        help="snapshot file (default: latest in dataset/sources/sk-catalog/)")
    parser.add_argument("--id-prefix", default="stics-bench", help="asset @id prefix")
    parser.add_argument("--data-base-url",
                        help="HttpData base URL the assets point to (default: original downloadURL)")
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parent / "generated",
                        help="output root; files go to <out>/<id-prefix>-<class>-n<count>-<snapshot>/")
    args = parser.parse_args(argv)
    if args.count < 1:
        parser.error("--count must be >= 1")

    snapshot_path = (args.snapshot or latest_snapshot()).resolve()
    snapshot_bytes = snapshot_path.read_bytes()
    snapshot = json.loads(gzip.decompress(snapshot_bytes) if snapshot_path.suffix == ".gz"
                          else snapshot_bytes)

    # Size is measured with a placeholder id of the same length as the final ids, so the
    # population and selection statistics are directly comparable.
    placeholder_id = f"{args.id_prefix}-x0000"
    population = []
    for record in snapshot["records"]:
        if eligible(record):
            size = len(compact(build_asset(placeholder_id, record, args.data_base_url)))
            population.append((size, record["iri"], record))
    population.sort(key=lambda item: (item[0], item[1]))

    selected = select(population, args.size_class, args.count, args.pool_size)
    stem = snapshot_path.name.split(".")[0]
    out_dir = args.out / f"{args.id_prefix}-{args.size_class}-n{args.count}-{stem}"
    (out_dir / "create").mkdir(parents=True, exist_ok=True)
    (out_dir / "update").mkdir(parents=True, exist_ok=True)

    files: dict[str, str] = {}
    rows, sizes = [], []
    prefix = f"{args.id_prefix}-{args.size_class[0]}"
    for rank, (_, iri, record) in selected:
        asset_id = f"{prefix}{rank:04d}"  # same record, same id, whatever the count
        create = build_asset(asset_id, record, args.data_base_url)
        update = json.loads(json.dumps(create))
        update["properties"]["version"] = "1.1.0"
        update["properties"]["dct:modified"] = snapshot["retrieved_at"]
        create_rel, update_rel = f"create/{asset_id}.json", f"update/{asset_id}.json"
        files[create_rel] = write(out_dir / create_rel, create)
        files[update_rel] = write(out_dir / update_rel, update)
        size = len(compact(create))
        sizes.append(size)
        rows.append((asset_id, create_rel, update_rel, size, iri))

    csv_path = out_dir / "assets.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["asset_id", "create_file", "update_file", "bytes", "source_iri"])
        writer.writerows(rows)
    files["assets.csv"] = hashlib.sha256(csv_path.read_bytes()).hexdigest()

    dataset_sha = hashlib.sha256(
        "".join(f"{name}:{digest}\n" for name, digest in sorted(files.items())).encode()
    ).hexdigest()
    manifest = {
        "generator": "dataset/generate_assets.py",
        "generator_version": GENERATOR_VERSION,
        "size_class": args.size_class,
        "count": args.count,
        "pool_size": args.pool_size,
        "id_prefix": args.id_prefix,
        "data_base_url": args.data_base_url,
        "size_metric": "bytes of the compact UTF-8 JSON create payload",
        "selection_bytes": describe(sizes),
        "population_bytes": describe([size for size, _, _ in population]),
        "population_excluded": len(snapshot["records"]) - len(population),
        "snapshot": {"file": snapshot_path.name,
                     "sha256": hashlib.sha256(snapshot_bytes).hexdigest(),
                     "retrieved_at": snapshot["retrieved_at"],
                     "endpoint": snapshot["endpoint"],
                     "records_sha256": snapshot["records_sha256"]},
        "dataset_sha256": dataset_sha,
        "files": dict(sorted(files.items())),
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    sel = manifest["selection_bytes"]
    print(f"{out_dir}\n{args.count} {args.size_class} assets, {sel['min']}-{sel['max']} bytes "
          f"(median {sel['median']}), dataset_sha256={dataset_sha}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
