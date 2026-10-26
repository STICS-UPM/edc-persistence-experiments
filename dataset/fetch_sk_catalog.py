#!/usr/bin/env python3
"""Freeze a snapshot of real dataset metadata from the Slovak National Open Data Catalogue.

Queries the public SPARQL endpoint of data.slovensko.sk (DCAT-AP) and stores a gzipped
JSON snapshot under sources/sk-catalog/ that generate_assets.py turns into EDC assets
offline. The live catalogue changes over time, so the benchmark always runs from a
committed snapshot; this script only needs to run again to build a new one.

The snapshot holds the whole eligible population, so assets can later be selected by
their size (the variable under study) instead of by any topical criterion. A dataset is
eligible when it has a Slovak title, a description, and at least one distribution with a
downloadURL whose terms of use license the author's work under CC BY 4.0 or CC0.
Records are ordered by dataset IRI; the output is deterministic for a given catalogue
state.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ENDPOINT = "https://data.slovensko.sk/api/sparql"
LICENCES = [
    "http://publications.europa.eu/resource/authority/licence/CC_BY_4_0",
    "http://publications.europa.eu/resource/authority/licence/CC0",
]
LEG = "https://data.gov.sk/def/ontology/legislation/"
PREFIXES = f"""PREFIX dcat: <http://www.w3.org/ns/dcat#>
PREFIX dct: <http://purl.org/dc/terms/>
PREFIX foaf: <http://xmlns.com/foaf/0.1/>
PREFIX leg: <{LEG}>
"""
# A distribution qualifies when it is downloadable under an open licence.
QUALIFYING_DISTRIBUTION = """
  ?x dcat:downloadURL ?dl ; leg:termsOfUse ?tou .
  ?tou leg:authorsWorkType ?lic .
  FILTER(?lic IN ({licences}))
""".format(licences=", ".join(f"<{iri}>" for iri in LICENCES))

CANDIDATES_QUERY = PREFIXES + """SELECT DISTINCT ?d WHERE {{
  ?d a dcat:Dataset ; dct:title ?t ; dct:description ?desc ; dcat:distribution ?x .
  FILTER(LANG(?t) = "sk")
""" + QUALIFYING_DISTRIBUTION + """}}
ORDER BY STR(?d)
OFFSET {offset}
LIMIT {limit}"""

DATASET_QUERY = PREFIXES + """SELECT ?d ?p ?o ?pubName WHERE {{
  VALUES ?d {{ {values} }}
  VALUES ?p {{ dct:title dct:description dcat:keyword dct:publisher dct:spatial dct:issued dct:modified
              dct:accrualPeriodicity dct:identifier dcat:landingPage dcat:theme
              <http://data.europa.eu/r5r/hvdCategory> }}
  ?d ?p ?o .
  OPTIONAL {{ FILTER(?p = dct:publisher) ?o foaf:name ?pubName }}
}}"""

DISTRIBUTION_QUERY = PREFIXES + """SELECT ?d ?x ?dl ?mt ?fmt ?lic ?personal ?title WHERE {{
  VALUES ?d {{ {values} }}
  ?d dcat:distribution ?x .
""" + QUALIFYING_DISTRIBUTION + """  OPTIONAL {{ ?x dcat:mediaType ?mt }}
  OPTIONAL {{ ?x dct:format ?fmt }}
  OPTIONAL {{ ?x dct:title ?title }}
  OPTIONAL {{ ?tou leg:personalDataContainmentType ?personal }}
}}"""


def sparql(query: str, timeout: int, retries: int = 3) -> list[dict]:
    data = urllib.parse.urlencode({"query": query}).encode()
    request = urllib.request.Request(ENDPOINT, data=data, headers={
        "Accept": "application/sparql-results+json",
        "Content-Type": "application/x-www-form-urlencoded",
        "User-Agent": "stics-validation-benchmark/1.0",
    })
    for attempt in range(1, retries + 1):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.load(response)["results"]["bindings"]
        except OSError as exc:
            if attempt == retries:
                raise
            print(f"  retry {attempt}/{retries - 1} after {exc}", file=sys.stderr)
    raise AssertionError("unreachable")


def chunks(items: list[str], size: int):
    for start in range(0, len(items), size):
        yield items[start:start + size]


def build_record(iri: str, rows: list[dict], dists: list[dict]) -> dict:
    titles, descriptions, keywords = {}, {}, set()
    record: dict = {"iri": iri, "themes": set(), "spatial": set(), "hvd_category": set()}
    for row in rows:
        prop, value, lang = row["p"]["value"], row["o"]["value"], row["o"].get("xml:lang")
        name = prop.rsplit("/", 1)[-1].rsplit("#", 1)[-1]
        if name == "title":
            titles.setdefault(lang or "", value)
        elif name == "description":
            descriptions.setdefault(lang or "", value)
        elif name == "keyword" and lang in (None, "", "sk"):
            keywords.add(value.strip())
        elif name == "publisher":
            record["publisher"] = value
            if "pubName" in row:
                record["publisher_name"] = row["pubName"]["value"]
        elif name == "spatial":
            record["spatial"].add(value)
        elif name == "theme":
            record["themes"].add(value)
        elif name == "hvdCategory":
            record["hvd_category"].add(value)
        else:
            key = {"accrualPeriodicity": "accrual_periodicity", "landingPage": "landing_page"}.get(name, name)
            # setdefault + min keeps the choice deterministic when a value is repeated
            record[key] = min(record.get(key, value), value)

    # Deterministic choice among qualifying distributions: smallest downloadURL.
    best = min(dists, key=lambda r: (r["dl"]["value"], r["x"]["value"]))
    media_type = best.get("mt", {}).get("value")
    record.update({
        "title": titles,
        "description": descriptions,
        "keywords": sorted(k for k in keywords if k),
        "distribution": {
            "iri": best["x"]["value"],
            "download_url": best["dl"]["value"],
            "media_type": media_type.rsplit("media-types/", 1)[-1] if media_type else None,
            "format": best.get("fmt", {}).get("value"),
            "licence": best["lic"]["value"],
            "personal_data_occurrence": best.get("personal", {}).get("value"),
            "title": best.get("title", {}).get("value"),
        },
    })
    for key in ("themes", "spatial", "hvd_category"):
        record[key] = sorted(record[key])
    return record


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--page-size", type=int, default=5000, help="candidate query page size")
    parser.add_argument("--batch-size", type=int, default=40, help="datasets per detail query")
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--out", type=Path,
                        default=Path(__file__).resolve().parent / "sources" / "sk-catalog")
    args = parser.parse_args(argv)
    retrieved = datetime.now(timezone.utc)

    order: list[str] = []
    offset = 0
    while True:
        rows = sparql(CANDIDATES_QUERY.format(offset=offset, limit=args.page_size), args.timeout)
        order.extend(r["d"]["value"] for r in rows)
        print(f"candidates: {len(order)}", file=sys.stderr)
        if len(rows) < args.page_size:
            break
        offset += args.page_size
    if len(order) != len(set(order)):
        raise SystemExit("duplicate IRIs across pages; the endpoint ordering is not stable")

    details: dict[str, list[dict]] = {iri: [] for iri in order}
    distributions: dict[str, list[dict]] = {iri: [] for iri in order}
    for done, batch in enumerate(chunks(order, args.batch_size), start=1):
        values = " ".join(f"<{iri}>" for iri in batch)
        for row in sparql(DATASET_QUERY.format(values=values), args.timeout):
            details[row["d"]["value"]].append(row)
        for row in sparql(DISTRIBUTION_QUERY.format(values=values), args.timeout):
            distributions[row["d"]["value"]].append(row)
        if done % 50 == 0:
            print(f"details: {done * args.batch_size}/{len(order)}", file=sys.stderr)

    records = [build_record(iri, details[iri], distributions[iri])
               for iri in order if distributions[iri] and details[iri]]
    queries = {
        "candidates": CANDIDATES_QUERY.format(offset="<page offset>", limit=args.page_size),
        "dataset_details": DATASET_QUERY.format(values="?_"),
        "distributions": DISTRIBUTION_QUERY.format(values="?_"),
    }
    snapshot = {
        "source": "Národný katalóg otvorených dát (Slovak National Open Data Catalogue)",
        "endpoint": ENDPOINT,
        "retrieved_at": retrieved.isoformat(timespec="seconds"),
        "selection": {"licences": LICENCES, "title_language": "sk",
                      "requires": ["description", "distribution downloadURL"],
                      "order": "STR(?dataset) ascending"},
        "queries": queries,
        "queries_sha256": hashlib.sha256(json.dumps(queries, sort_keys=True).encode()).hexdigest(),
        "record_count": len(records),
        "records_sha256": hashlib.sha256(
            json.dumps(records, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
        "records": records,
    }
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / f"snapshot-{retrieved.date().isoformat()}.json.gz"
    payload = (json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
    # mtime=0 and no filename keep the gzip bytes identical for identical content
    with open(path, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0, filename="") as gz:
        gz.write(payload)
    print(path)
    print(f"{len(records)} records, records_sha256={snapshot['records_sha256']}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
