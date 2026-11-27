"""Vietnam observations from World Bank Indicators API v2 (WDI and GEM)."""

import json
import re
from decimal import Decimal
from pathlib import Path


_REGISTRY = Path(__file__).resolve().parents[2] / "data/metadata/wdi_series.json"


def _load_series():
    registry = json.loads(_REGISTRY.read_text(encoding="utf-8"))
    result = []
    for entry in registry["series"]:
        dataset = registry["datasets"][entry["source"]]
        spec = {**registry["rights"], **dataset, **entry}
        audit = registry["indicator_rights_audit"].get(entry["series_id"])
        if audit is None:
            continue  # A new indicator needs its own third-party rights review.
        spec["third_party_review"] = registry["audit_decisions"][audit]
        spec["indicator_metadata_url"] = (
            f"https://api.worldbank.org/v2/indicator/{entry['series_id']}"
            f"?source={dataset['database_id']}&format=json"
        )
        spec["attribution"] = "The World Bank: {}: {}".format(
            spec["dataset_name"], registry["providers"][spec["provider"]]
        )
        spec["endpoint"] = (
            "https://api.worldbank.org/v2/country/VNM/indicator/"
            f"{spec['series_id']}?source={spec['database_id']}&format=json"
        )
        if entry["source"] == "WDI":
            spec["license_evidence"] = (
                "https://api.worldbank.org/v2/sources/2/series/"
                f"{spec['series_id']}/metadata?format=json"
            )
        result.append(spec)
    return result


SERIES = _load_series()
_PERIODS = {
    "A": (r"([0-9]{4})", "", ""),
    "Q": (r"([0-9]{4})Q([1-4])", "Q1", "Q4"),
    "M": (r"([0-9]{4})M(0[1-9]|1[0-2])", "M01", "M12"),
}


def fetch(series, start_year, end_year, get):
    """Return source periods and values, retaining explicit nulls for withdrawals.

    API lastupdated refers to the database release, not an observation's date of
    publication. The HTTP client owns archival and conditional requests.
    """
    if start_year > end_year:
        raise ValueError("Reversed observation window")
    freq = series["frequency"]
    pattern, first_suffix, last_suffix = _PERIODS[freq]
    base = (f"{series['endpoint']}&date={start_year}{first_suffix}:"
            f"{end_year}{last_suffix}&per_page=1000")
    result = {}
    page = 1
    while True:
        payload = json.loads(get(f"{base}&page={page}"), parse_float=Decimal)
        if not (isinstance(payload, list) and len(payload) == 2
                and isinstance(payload[0], dict) and isinstance(payload[1], list)):
            raise ValueError(f"Invalid World Bank response for {series['series_id']}")
        meta, rows = payload
        if (meta.get("page") != page or meta.get("sourceid") != series["database_id"]
                or not rows):
            raise ValueError("Missing or mismatched World Bank page or database")
        vintage = (meta["lastupdated"], meta["pages"], meta["total"])
        if page == 1:
            expected = vintage
        if vintage != expected or not 1 <= page <= meta["pages"]:
            raise ValueError("World Bank pagination changed during download")
        for row in rows:
            if (row["indicator"]["id"] != series["series_id"]
                    or row["country"]["id"] not in ("VN", "VNM")
                    or row["countryiso3code"] not in ("", "VNM")):
                raise ValueError("Unexpected indicator or geography")
            date = row["date"]
            match = re.fullmatch(pattern, date)
            if not match or not start_year <= int(match[1]) <= end_year:
                raise ValueError(f"Unexpected {freq} observation period {date!r}")
            period = date.replace("Q", "-Q").replace("M", "-")
            if period in result:
                raise ValueError(f"Duplicate World Bank period {period}")
            value = row["value"]
            if value is not None and (type(value) not in (int, Decimal) or not Decimal(value).is_finite()):
                raise ValueError(f"Invalid World Bank observation at {period}")
            result[period] = value
        if page == meta["pages"]:
            break
        page += 1
    if len(result) != meta["total"]:
        raise ValueError("Incomplete World Bank response")
    return sorted(result.items())
