"""Year-end SBV system totals manually checked against the annual reports."""

import json
from pathlib import Path


_PATH = Path(__file__).resolve().parents[2] / "data/legacy/phase2/metadata/sbv_assets.json"
_LEDGER = json.loads(_PATH.read_text(encoding="utf-8")) if _PATH.is_file() else None
SERIES = [_LEDGER["series"]] if _LEDGER is not None else []


def fetch(series, start_year, end_year, get):
    if _LEDGER is None:
        raise FileNotFoundError(_PATH)
    if series["code"] != SERIES[0]["code"]:
        raise ValueError("Unknown SBV asset series")
    return [
        (row["as_of"][:4], row["value"], row["published_at"], row["source_url"], row["page"])
        for row in _LEDGER["observations"]
        if start_year <= int(row["as_of"][:4]) <= end_year
    ]
