"""Reviewed NSO yearbook figures. Published deposit totals and their components."""

import csv
import json
from decimal import Decimal
from pathlib import Path


_META = Path(__file__).resolve().parents[2] / "data/legacy/phase2/metadata"
_PATH = _META / "nso_series.json"
_REGISTRY = json.loads(_PATH.read_text(encoding="utf-8")) if _PATH.is_file() else None
SERIES = [{**_REGISTRY["source"], **series} for series in _REGISTRY["series"]] if _REGISTRY is not None else []


def fetch(series, start_year, end_year, get):
    if _REGISTRY is None:
        raise FileNotFoundError(_PATH)
    records = []
    with (_META / "nso_reviewed_facts.csv").open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            if row["series_id"] != series["series_id"] or not start_year <= int(row["period"]) <= end_year:
                continue
            edition = _REGISTRY["editions"][row["edition"]]
            value = row["value"]
            if row["series_id"] in ("deposits_vnd_plus_fx", "deposits_revised"):
                components = [Decimal(row[key]) for key in ("component_vnd", "component_fx")]
                if any(x < 0 for x in components):
                    raise ValueError(f"Negative deposit balance in {row['period']}")
                if value and Decimal(value) != sum(components):
                    raise ValueError(f"Deposit components disagree with total in {row['period']}")
                value = value or sum(components)
            if row["status"] not in ("reported", "preliminary"):
                raise ValueError(f"Invalid source status {row['status']!r}")
            records.append((row["period"], value, edition["published_at"], edition["url"],
                            edition["tables"][row["table"]], row["status"]))
    return records
