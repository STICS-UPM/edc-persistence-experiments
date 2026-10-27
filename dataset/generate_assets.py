#!/usr/bin/env python3
"""Deterministic generator of synthetic EDC assets with sizes calibrated on a real catalogue.

Assets are synthetic (English text, example.org identifiers, a local data endpoint) so
the benchmark depends on nothing outside our control and contains no third-party
content. They are calibrated on real metadata through calibration.json (see
calibrate.py), built from the Slovak National Open Data Catalogue:

  shape  every asset has the properties of a typical real asset: the mandatory ones plus
         the optional ones present in at least half of the real records, with the median
         number of values of the multi-valued ones (keywords, themes, spatial coverage);
  size   every asset of a size class has exactly the same size, in bytes of the compact
         JSON create payload, taken from a quantile of the real size distribution.

Size classes (default quantiles, change them with --class-quantiles):

  small   P10  of the real distribution (lower end of the typical range)
  medium  P90  of the real distribution (upper end of the typical range)
  large   max  of the real distribution (the largest real asset)
  xlarge  16,384 bytes: NOT a realistic size, a sensitivity level ~4x the largest real
          asset, to check whether the stores respond to size at all

The real minimum can't be used: an asset with the typical shape is already above it with
an empty description (the smallest real records lack optional properties). P10 and the
median differ by 32 bytes only, so the median would not add a distinct level.

Only the free-text description changes length to reach the target size, so size is the
only factor that differs between classes. Size is measured in bytes because the stores
under comparison persist each asset as one serialized JSON document (a JSON column in
PostgreSQL, a JSON literal in the SPARQL store).

Asset k of a class is the same whatever the count, so selections are nested (N=10 is the
first 10 assets of N=50). Text is drawn from a fixed word list with a SHA-256 counter
stream instead of the random module, whose algorithms may change between Python
versions; output is byte-identical for the same arguments and calibration.

Outputs, per dataset: one create and one update payload per asset (compact JSON; the
update has the same size as the create), an assets.csv index for JMeter's CSV Data Set
Config, and a manifest with SHA-256 hashes, the target size and the calibration used.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path

GENERATOR_VERSION = "4.1.0"
HERE = Path(__file__).resolve().parent
DEFAULT_CALIBRATION = HERE / "calibration.json"
SIZE_CLASSES = ("small", "medium", "large", "xlarge")
# A class maps to a quantile of the real distribution or to a fixed number of bytes.
DEFAULT_CLASS_QUANTILES = "small=p10,medium=p90,large=max,xlarge=16384"
DEFAULT_DATA_BASE_URL = "http://bench-data:8080/assets"
SEED = "edc-persistence-experiments"

EDC_NS = "https://w3id.org/edc/v0.0.1/ns/"
CONTEXT = {
    "@vocab": EDC_NS,
    "dct": "http://purl.org/dc/terms/",
    "dcat": "http://www.w3.org/ns/dcat#",
}
EU = "http://publications.europa.eu/resource/authority"
# Controlled vocabularies used by the real records; values are IRIs, not free text.
THEMES = ("AGRI", "ECON", "EDUC", "ENER", "ENVI", "GOVE", "HEAL", "JUST", "REGI", "SOCI",
          "TECH", "TRAN")
FREQUENCIES = ("DAILY", "WEEKLY", "MONTHLY", "QUARTERLY", "ANNUAL", "IRREG")
FORMATS = (("CSV", "text/csv"), ("JSON", "application/json"),
           ("GEOJSON", "application/geo+json"), ("XLSX",
           "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))
# Plain English words; ASCII only, so characters and bytes coincide.
WORDS = (
    "access address agency annual area budget building census city climate code count "
    "county data dataset district education energy environment estimate facility field "
    "forest health household income index land level list map market measure monthly "
    "municipality network number office open period permit population price public "
    "quality rate record region register report road school sector service site source "
    "station statistics street survey system table tax total traffic transport unit "
    "urban use value vehicle water weather year zone").split()


class Stream:
    """Deterministic integers from SHA-256(seed | label | counter)."""

    def __init__(self, *labels: str) -> None:
        self.key = "|".join((SEED, *labels)).encode()
        self.counter = 0

    def below(self, n: int) -> int:
        digest = hashlib.sha256(self.key + b"|" + str(self.counter).encode()).digest()
        self.counter += 1
        return int.from_bytes(digest[:8], "big") % n

    def pick(self, items):
        return items[self.below(len(items))]

    def words(self, count: int) -> str:
        return " ".join(self.pick(WORDS) for _ in range(count))


def text(asset_id: str, length: int) -> str:
    """Words joined by spaces, cut to exactly `length` characters (own stream, so the
    other fields don't depend on the length)."""
    s, out = Stream(asset_id, "description"), ""
    while len(out) < length:
        out += (" " if out else "") + s.pick(WORDS)
    return out[:length].rstrip().ljust(length, ".")


def compact(payload: dict) -> bytes:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def build_asset(asset_id: str, index: int, description_length: int, calibration: dict,
                data_base_url: str) -> dict:
    """A synthetic asset with the shape of a typical real one; only the description varies."""
    s = Stream(asset_id)
    counts = calibration["multi_valued_median"]
    title = f"{s.words(3).capitalize()} {index:04d}"
    fmt, media_type = s.pick(FORMATS)
    url = f"{data_base_url.rstrip('/')}/{asset_id}"
    properties = {
        "name": title,
        "version": "1.0.0",
        "shortDescription": s.words(4).capitalize(),
        "assetType": "dataset",
        "dct:title": title,
        "dct:description": text(asset_id, description_length),
        "dct:identifier": f"https://example.org/dataset/{asset_id}",
        "dct:source": f"https://example.org/catalogue/{asset_id}",
        "dct:language": f"{EU}/language/ENG",
        "dct:publisher": f"{s.words(2).title()} Office",
        "dct:license": f"{EU}/licence/CC_BY_4_0",
        "dcat:keyword": [s.pick(WORDS) for _ in range(counts["dcat:keyword"])],
        "dcat:downloadURL": url,
    }
    optional = {
        "contenttype": media_type,
        "dcat:mediaType": media_type,
        "dct:modified": "2026-10-22T00:00:00",
        "dct:accrualPeriodicity": f"{EU}/frequency/{s.pick(FREQUENCIES)}",
        "dct:format": f"{EU}/file-type/{fmt}",
        "dcat:theme": [f"{EU}/data-theme/{s.pick(THEMES)}" for _ in range(counts["dcat:theme"])],
        "dct:spatial": [f"https://example.org/spatial/{s.below(10000):04d}"
                        for _ in range(counts["dct:spatial"])],
    }
    missing = set(calibration["typical_optional"]) - set(optional)
    if missing:
        raise SystemExit(f"calibration lists optional properties the generator lacks: {missing}")
    properties.update({k: v for k, v in optional.items() if k in calibration["typical_optional"]})
    return {
        "@context": CONTEXT,
        "@id": asset_id,
        "@type": "Asset",
        "properties": properties,
        # A local endpoint we control; the asset stores never dereference it.
        "dataAddress": {"type": "HttpData", "baseUrl": url, "name": asset_id},
    }


def sized_asset(asset_id: str, index: int, target: int, calibration: dict,
                data_base_url: str) -> dict:
    base = len(compact(build_asset(asset_id, index, 0, calibration, data_base_url)))
    if base > target:
        raise SystemExit(f"{asset_id}: {base} bytes without description, above the "
                         f"{target}-byte target; choose a larger quantile")
    asset = build_asset(asset_id, index, target - base, calibration, data_base_url)
    assert len(compact(asset)) == target, asset_id
    return asset


def parse_class_quantiles(spec: str, sizes: dict) -> dict:
    mapping = dict(item.split("=", 1) for item in spec.split(","))
    if set(mapping) != set(SIZE_CLASSES):
        raise SystemExit(f"--class-quantiles must define {', '.join(SIZE_CLASSES)}")
    unknown = {q for q in mapping.values()
               if not q.isdigit() and (q not in sizes or q in ("n", "mean"))}
    if unknown:
        raise SystemExit(f"unknown quantiles {unknown}; available: {', '.join(sizes)} "
                         "or a number of bytes")
    return mapping


def write(path: Path, payload: dict) -> str:
    data = compact(payload) + b"\n"
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--size-class", choices=SIZE_CLASSES, default="medium",
                        help="size class (default: medium)")
    parser.add_argument("--count", type=int, default=10, help="number of assets (default: 10)")
    parser.add_argument("--class-quantiles", default=DEFAULT_CLASS_QUANTILES,
                        help=f"size class to quantile mapping (default: {DEFAULT_CLASS_QUANTILES})")
    parser.add_argument("--calibration", type=Path, default=DEFAULT_CALIBRATION)
    parser.add_argument("--id-prefix", default="stics-bench", help="asset @id prefix")
    parser.add_argument("--data-base-url", default=DEFAULT_DATA_BASE_URL,
                        help=f"HttpData base URL the assets point to (default: {DEFAULT_DATA_BASE_URL})")
    parser.add_argument("--out", type=Path, default=HERE / "generated",
                        help="output root; files go to <out>/<id-prefix>-<class>-n<count>-<bytes>B/")
    args = parser.parse_args(argv)
    if not 1 <= args.count <= 9999:
        parser.error("--count must be between 1 and 9999")

    calibration_bytes = args.calibration.read_bytes()
    calibration = json.loads(calibration_bytes)
    quantile = parse_class_quantiles(args.class_quantiles, calibration["size_bytes"])[args.size_class]
    target = int(quantile) if quantile.isdigit() else calibration["size_bytes"][quantile]
    if quantile.isdigit():
        quantile = "fixed"  # sensitivity level, outside the real distribution

    out_dir = args.out / f"{args.id_prefix}-{args.size_class}-n{args.count}-{target}B"
    (out_dir / "create").mkdir(parents=True, exist_ok=True)
    (out_dir / "update").mkdir(parents=True, exist_ok=True)

    files: dict[str, str] = {}
    rows = []
    prefix = f"{args.id_prefix}-{args.size_class[0]}"
    for index in range(args.count):
        asset_id = f"{prefix}{index:04d}"  # same id, same asset, whatever the count
        create = sized_asset(asset_id, index, target, calibration, args.data_base_url)
        # Same length as the create payload: the update must not change the size.
        update = json.loads(json.dumps(create))
        update["properties"]["version"] = "1.1.0"
        update["properties"]["dct:modified"] = "2026-10-23T00:00:00"
        assert len(compact(update)) == target, asset_id
        create_rel, update_rel = f"create/{asset_id}.json", f"update/{asset_id}.json"
        files[create_rel] = write(out_dir / create_rel, create)
        files[update_rel] = write(out_dir / update_rel, update)
        rows.append((asset_id, create_rel, update_rel, target))

    csv_path = out_dir / "assets.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["asset_id", "create_file", "update_file", "bytes"])
        writer.writerows(rows)
    files["assets.csv"] = hashlib.sha256(csv_path.read_bytes()).hexdigest()

    dataset_sha = hashlib.sha256(
        "".join(f"{name}:{digest}\n" for name, digest in sorted(files.items())).encode()
    ).hexdigest()
    manifest = {
        "generator": "dataset/generate_assets.py",
        "generator_version": GENERATOR_VERSION,
        "size_class": args.size_class,
        "size_quantile": quantile,
        "target_bytes": target,
        "count": args.count,
        "id_prefix": args.id_prefix,
        "data_base_url": args.data_base_url,
        "size_metric": calibration["size_metric"],
        "selection_bytes": {"n": args.count, "min": target, "median": target, "max": target},
        "population_bytes": calibration["size_bytes"],
        "calibration": {"file": args.calibration.name,
                        "sha256": hashlib.sha256(calibration_bytes).hexdigest(),
                        "version": calibration["calibration_version"]},
        "snapshot": calibration["snapshot"],
        "dataset_sha256": dataset_sha,
        "files": dict(sorted(files.items())),
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    origin = ("fixed size, outside the real distribution" if quantile == "fixed"
              else f"{quantile} of the real distribution")
    print(f"{out_dir}\n{args.count} {args.size_class} assets of {target} bytes ({origin}), "
          f"dataset_sha256={dataset_sha}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
