#!/usr/bin/env python3
"""Derive the calibration of the synthetic assets from the real catalogue snapshot.

The benchmark measures synthetic assets (generate_assets.py), but their size and shape
are calibrated on real metadata so the measured payloads are realistic. This script maps
every eligible record of the committed snapshot of the Slovak National Open Data
Catalogue (see fetch_sk_catalog.py) to the EDC Management API v3 asset our connectors
would publish, and records only aggregate statistics in calibration.json:

  - the size distribution of the population (bytes of the compact JSON create payload),
    with the quantiles the size classes are drawn from;
  - the shape of a typical asset: which optional properties are present in at least half
    of the records, and the median number of values of the multi-valued ones.

No record content is copied into calibration.json, so the synthetic datasets and the
calibration can be published even though the catalogue declares no licence for its
metadata records.

Only the standard library is used; output is byte-identical for the same snapshot.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import statistics
import sys
from pathlib import Path

CALIBRATION_VERSION = "1.0.0"
HERE = Path(__file__).resolve().parent
SNAPSHOT_DIR = HERE / "sources" / "sk-catalog"
DEFAULT_OUT = HERE / "calibration.json"

EDC_NS = "https://w3id.org/edc/v0.0.1/ns/"
CONTEXT = {
    "@vocab": EDC_NS,
    "dct": "http://purl.org/dc/terms/",
    "dcat": "http://www.w3.org/ns/dcat#",
}
# Id with the same length as the generated ids, so real and synthetic sizes are comparable.
PLACEHOLDER_ID = "stics-bench-x0000"
QUANTILES = {"min": 0.0, "p10": 0.10, "p25": 0.25, "median": 0.50, "p75": 0.75, "p90": 0.90,
             "max": 1.0}
OPTIONAL = ("contenttype", "dcat:mediaType", "dct:alternative", "dct:issued", "dct:modified",
            "dct:accrualPeriodicity", "dcat:landingPage", "dct:format", "dcat:theme",
            "dct:spatial")
MULTI_VALUED = ("dcat:keyword", "dcat:theme", "dct:spatial")


def compact(payload: dict) -> bytes:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def eligible(record: dict) -> bool:
    # The connector's asset validator rejects assets without keywords (HTTP 400); such
    # records are left out of the population rather than given invented keywords.
    return bool(record["keywords"]) and bool(record["description"])


def real_asset(record: dict) -> dict:
    """The asset our connectors publish for a catalogue record (the pre-synthetic mapping)."""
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
        "@id": PLACEHOLDER_ID,
        "@type": "Asset",
        "properties": properties,
        "dataAddress": {"type": "HttpData", "baseUrl": dist["download_url"],
                        "name": PLACEHOLDER_ID},
    }


def quantiles(values: list[int]) -> dict:
    ordered = sorted(values)
    stats = {name: ordered[round(q * (len(ordered) - 1))] for name, q in QUANTILES.items()}
    return {"n": len(ordered), **stats, "mean": round(statistics.fmean(ordered), 1)}


def latest_snapshot() -> Path:
    snapshots = sorted(SNAPSHOT_DIR.glob("snapshot-*.json.gz"))
    if not snapshots:
        raise SystemExit(f"no snapshot in {SNAPSHOT_DIR}; run fetch_sk_catalog.py first")
    return snapshots[-1]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--snapshot", type=Path,
                        help="snapshot file (default: latest in dataset/sources/sk-catalog/)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)

    snapshot_path = (args.snapshot or latest_snapshot()).resolve()
    snapshot_bytes = snapshot_path.read_bytes()
    snapshot = json.loads(gzip.decompress(snapshot_bytes) if snapshot_path.suffix == ".gz"
                          else snapshot_bytes)

    assets = [real_asset(r) for r in snapshot["records"] if eligible(r)]
    sizes = [len(compact(a)) for a in assets]
    props = [a["properties"] for a in assets]
    presence = {key: round(sum(key in p for p in props) / len(props), 4) for key in OPTIONAL}
    cardinality = {key: statistics.median_low(len(p[key]) for p in props if key in p)
                   for key in MULTI_VALUED}
    description_bytes = quantiles([len(p["dct:description"].encode("utf-8")) for p in props])

    calibration = {
        "calibration": "dataset/calibrate.py",
        "calibration_version": CALIBRATION_VERSION,
        "size_metric": "bytes of the compact UTF-8 JSON create payload, id of "
                       f"{len(PLACEHOLDER_ID)} characters",
        "population": len(assets),
        "population_excluded": len(snapshot["records"]) - len(assets),
        "size_bytes": quantiles(sizes),
        "description_bytes": description_bytes,
        "optional_presence": presence,
        "typical_optional": sorted(k for k, share in presence.items() if share >= 0.5),
        "multi_valued_median": cardinality,
        "snapshot": {"file": snapshot_path.name,
                     "sha256": hashlib.sha256(snapshot_bytes).hexdigest(),
                     "retrieved_at": snapshot["retrieved_at"],
                     "endpoint": snapshot["endpoint"],
                     "records_sha256": snapshot["records_sha256"]},
    }
    args.out.write_text(json.dumps(calibration, indent=2) + "\n", encoding="utf-8")
    s = calibration["size_bytes"]
    print(f"{args.out}\n{len(assets)} real assets, {s['min']}-{s['max']} bytes "
          f"(P10 {s['p10']}, median {s['median']}, P90 {s['p90']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
