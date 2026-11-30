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
PARSER_VERSION = "wb-v2.1"
DERIVATIONS = (
    ("cpi_growth_mom_nsa_m", "cpi_index_nsa_m", 1),
    ("cpi_growth_yoy_nsa_m", "cpi_index_nsa_m", 12),
    ("gdp_real_growth_yoy_sa_q", "gdp_real_sa_million_vnd_q", 4),
)


def derived_series():
    parents = {s["code"]: s for s in SERIES}
    for code, parent_code, lag in DERIVATIONS:
        parent = parents[parent_code]
        yield {**parent, "code": code, "source": "BIZMATH derived",
               "series_id": f"{parent['series_id']}:growth:{lag}", "unit": "%",
               "parent_code": parent_code, "input_series_id": parent["series_id"], "lag": lag,
               "observation_type": "period_growth",
               "definition": f"100 × (x[t] / x[t-{lag}] − 1), x = {parent_code}. "
                             "Exact calendar periods, original seasonal treatment, rounded to six decimal places."}


def previous_period(period, frequency, lag):
    per_year = {"M": 12, "Q": 4}[frequency]
    pos = int(period[:4]) * per_year + int(period.split("-")[1].lstrip("Q")) - 1 - lag
    year, index = divmod(pos, per_year)
    return f"{year}-{index + 1:02}" if frequency == "M" else f"{year}-Q{index + 1}"


def fetch_growth(series, start_year, end_year, get):
    parent = next(s for s in SERIES if s["code"] == series["parent_code"])
    levels = dict(fetch(parent, start_year - 1, end_year, get))
    for period, value in levels.items():
        if int(period[:4]) < start_year:
            continue
        base = levels.get(previous_period(period, series["frequency"], series["lag"]))
        if base is None or base <= 0 or value is None:
            yield period, None
        else:
            yield period, ((Decimal(value) / Decimal(base) - 1) * 100).quantize(Decimal("0.000001"))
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
    _, first_suffix, last_suffix = _PERIODS[series["frequency"]]
    return fetch_window(series, f"{start_year}{first_suffix}", f"{end_year}{last_suffix}", get)


def fetch_window(series, first, last, get):
    """Read a bounded native-period window with complete pagination and provenance via get."""
    freq = series["frequency"]
    pattern = _PERIODS[freq][0]
    if first > last or not all(re.fullmatch(pattern, token) for token in (first, last)):
        raise ValueError(f"Invalid {freq} query bounds: {first}, {last}")
    base = f"{series['endpoint']}&date={first}:{last}&per_page=1000"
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
            if not match or not first <= date <= last:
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
