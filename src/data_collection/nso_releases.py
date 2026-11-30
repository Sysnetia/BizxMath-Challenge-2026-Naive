"""Manually reviewed, individual facts from dated Vietnamese NSO releases."""

import json
from datetime import date
from pathlib import Path


_PATH = Path(__file__).resolve().parents[2] / "data/legacy/phase2/metadata/nso_releases.json"
_REGISTRY = json.loads(_PATH.read_text(encoding="utf-8")) if _PATH.is_file() else None
SERIES = [{**_REGISTRY["source"], **s} for s in _REGISTRY["series"]] if _REGISTRY is not None else []


def fetch(series, start_year, end_year, get):
    if _REGISTRY is None:
        raise FileNotFoundError(_PATH)
    field = series["series_id"]
    observations = {}
    for edition in sorted(_REGISTRY["releases"].values(), key=lambda r: r["published_at"]):
        month = edition["reference_period"]
        release = date.fromisoformat(edition["published_at"])
        if month > release.strftime("%Y-%m"):
            raise ValueError(f"Release predates observation month {month}")
        period = month
        if series["frequency"] == "Q":
            period = f"{month[:4]}-Q{(int(month[-2:]) - 1) // 3 + 1}"
        latest = dict(edition.get("revisions", {}).get(field, {}))
        if field in edition["values"]:
            if field == "registered":
                cutoff = date.fromisoformat(edition["registered_cutoff"])
                if cutoff.strftime("%Y-%m") != month or cutoff > release:
                    raise ValueError("Registration cutoff inconsistent with release")
            latest[period] = edition["values"][field]
        for key, value in latest.items():
            if not start_year <= int(key[:4]) <= end_year:
                continue
            if key > period:
                raise ValueError(f"Revision references a later period: {key}")
            if key in observations and observations[key][2] == release.isoformat():
                raise ValueError(f"Conflicting releases for {field} {key}")
            status = ("reported" if field in ("cpi_mom", "cpi_yoy", "registered")
                      else "preliminary")
            observations[key] = (key, value, release.isoformat(), edition["source_url"], "", status)
    return sorted(observations.values())
