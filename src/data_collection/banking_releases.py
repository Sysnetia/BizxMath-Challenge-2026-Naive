"""Selected official banking observations checked against individual releases."""

import json
from decimal import Decimal
from pathlib import Path


_PATH = Path(__file__).resolve().parents[2] / "data/legacy/phase2/metadata/banking_releases.json"
_REGISTRY = json.loads(_PATH.read_text(encoding="utf-8")) if _PATH.is_file() else None
SERIES = [{**_REGISTRY["rights"], **item} for item in _REGISTRY["series"]] if _REGISTRY is not None else []


def fetch(series, start_year, end_year, get):
    """Keep the actual reporting cutoff, even when a quarterly release cites it."""
    if _REGISTRY is None:
        raise FileNotFoundError(_PATH)
    field = series["series_id"]
    observations = []
    for release in _REGISTRY["releases"]:
        period = release["period"]
        if field in release["facts"] and start_year <= int(period[:4]) <= end_year:
            value = release["facts"][field]
            if field in release.get("amount_multiplier", {}):
                value = Decimal(str(value)) * release["amount_multiplier"][field]
            observations.append((period, value, release.get("published_at"),
                                 release["url"], release.get("page"), release.get("status", "")))
    return observations
