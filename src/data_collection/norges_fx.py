"""Daily indicative VND per USD from two same-fixing Norges Bank SDMX quotes."""

import csv
import io
import json
from datetime import date
from decimal import Decimal, ROUND_HALF_EVEN
from pathlib import Path


REGISTRY = Path(__file__).resolve().parents[2] / "data/metadata/source_review.json"
SPEC = json.loads(REGISTRY.read_text("utf8"))["norges_daily_fx"]
PARSER_VERSION = "nb-exr-cross-1"
MULTIPLIERS = {"USD": "0", "VND": "2"}


def quotes(payload):
    reader = csv.DictReader(io.StringIO(payload.decode("utf-8-sig")), delimiter=";")
    required = {"FREQ", "BASE_CUR", "QUOTE_CUR", "TENOR", "UNIT_MULT", "COLLECTION",
                "TIME_PERIOD", "OBS_VALUE"}
    if not required.issubset(reader.fieldnames or ()):
        raise ValueError("Missing Norges Bank SDMX dimensions")
    days = {}
    currencies = set()
    for row in reader:
        currency = row["BASE_CUR"]
        if (currency not in MULTIPLIERS or row["UNIT_MULT"] != MULTIPLIERS[currency]
                or (row["FREQ"], row["QUOTE_CUR"], row["TENOR"], row["COLLECTION"]) != ("B", "NOK", "SP", "C")):
            raise ValueError("Unexpected currency, unit, frequency or fixing in Norges Bank EXR")
        day = row["TIME_PERIOD"]
        if date.fromisoformat(day).isoformat() != day:
            raise ValueError("Invalid SDMX reference date")
        pair = days.setdefault(day, {})
        if currency in pair or row["OBS_VALUE"] is None:
            raise ValueError("Duplicate or truncated SDMX row")
        value = Decimal(row["OBS_VALUE"]) if row["OBS_VALUE"] else None
        if value is not None and (not value.is_finite() or value <= 0):
            raise ValueError("Invalid NOK spot rate")
        pair[currency] = value
        currencies.add(currency)
    if currencies != MULTIPLIERS.keys() or not any(all(pair.get(c) for c in MULTIPLIERS) for pair in days.values()):
        raise ValueError("Norges Bank response has no complete fixing")
    return days


def observation(day, pair):
    usd, vnd = pair.get("USD"), pair.get("VND")
    if usd is None or vnd is None:
        return None, ""
    value = (100 * usd / vnd).quantize(Decimal(1), rounding=ROUND_HALF_EVEN)
    evidence = (f"TIME_PERIOD={day};COLLECTION=C;B.USD.NOK.SP:OBS_VALUE={usd},UNIT_MULT=0;"
                f"B.VND.NOK.SP:OBS_VALUE={vnd},UNIT_MULT=2")
    return value, evidence


def fetch(series, start, end, get):
    url = f"{series['endpoint']}&startPeriod={start}-01-01&endPeriod={end}-12-31"
    for day, pair in quotes(get(url)).items():
        value, evidence = observation(day, pair)
        yield day, value, "", url, "", "", evidence
