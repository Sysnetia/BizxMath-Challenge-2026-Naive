"""Versioned public indicator methodology. This catalog contains no observations."""
import hashlib
import json
from datetime import date
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from .db import search_key

CATALOG_PATH = Path(__file__).resolve().parents[2] / "data/metadata/indicator_dictionary.json"
TEXT_FIELDS = (
    "indicator_id", "indicator_code", "resource", "definition_id",
    "name_vi", "name_en", "definition_vi", "definition_en", "calculation_method",
    "indicator_type", "unit", "frequency", "methodology_source", "source_url", "updated_at", "mvp_status",
)
OPTIONAL_FIELDS = ("formula_text", "formula_latex", "statement_scope", "limitations", "effective_date", "method")
FIELDS = {*TEXT_FIELDS, *OPTIONAL_FIELDS, "formula_inputs"}


def validate_catalog(records):
    """Reject incomplete, ambiguous, or unreviewed fields before serving a release."""
    if not isinstance(records, list) or not records:
        raise ValueError("An indicator dictionary must be a non-empty JSON array")
    seen = set()
    for row in records:
        if not isinstance(row, dict) or set(row) != FIELDS:
            raise ValueError("Unexpected indicator metadata schema")
        if not all(isinstance(row[k], str) and row[k].strip() for k in TEXT_FIELDS):
            raise ValueError("Indicator is missing bilingual or methodological metadata")
        if any(row[k] is not None and not isinstance(row[k], str) for k in OPTIONAL_FIELDS):
            raise ValueError("Optional indicator fields must be text or null")
        key = [row["resource"], row["indicator_code"], row["definition_id"]]
        if row["method"]:
            key.append(row["method"])
        if row["indicator_id"] != ":".join(key) or row["indicator_id"].casefold() in seen:
            raise ValueError("Duplicate or inconsistent indicator identifier")
        seen.add(row["indicator_id"].casefold())
        kind = row["indicator_type"]
        inputs = row["formula_inputs"]
        if kind not in {"published", "calculated", "benchmark"} or not isinstance(inputs, dict):
            raise ValueError("Invalid indicator type or formula inputs")
        if (kind == "benchmark") != bool(row["method"]):
            raise ValueError("Benchmark definitions must identify the aggregation method")
        if kind == "published":
            if row["formula_text"] is not None or row["formula_latex"] is not None or inputs:
                raise ValueError("A publisher observation has no platform calculation")
        elif not (row["formula_text"] and row["formula_text"].strip() and inputs and all(
            isinstance(v, str) and v.strip() and k.strip() for k, v in inputs.items()
        )):
            raise ValueError("A derived definition requires a formula and its inputs")
        if row["mvp_status"] not in {"IN_SCOPE", "SUPPORTING", "ARCHIVED", "DEFERRED_BY_MVP_SCOPE"}:
            raise ValueError("Invalid indicator scope")
        url = urlsplit(row["source_url"])
        if url.scheme != "https" or not url.hostname or url.username or url.password:
            raise ValueError("Invalid methodology reference")
        date.fromisoformat(row["updated_at"])
        if row["effective_date"]:
            date.fromisoformat(row["effective_date"])


@lru_cache(maxsize=1)
def load_catalog():
    """A running instance serves the immutable metadata shipped with its software."""
    records = json.loads(CATALOG_PATH.read_bytes())
    validate_catalog(records)
    return tuple(records)


@lru_cache(maxsize=1)
def edition_sha256():
    return hashlib.sha256(CATALOG_PATH.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def read_postgres_edition(db):
    """Return the exact software edition, or None on an older schema or backup."""
    if db.execute("SELECT to_regclass('bizmath_metadata.indicator_edition')").fetchone()[0] is None:
        return None
    sha = edition_sha256()
    if not db.execute("SELECT 1 FROM bizmath_metadata.indicator_edition WHERE source_sha256=?", (sha,)).fetchone():
        return None
    records = tuple(row["payload"] for row in db.execute(
        "SELECT d.payload FROM bizmath_metadata.indicator_edition e "
        "CROSS JOIN LATERAL unnest(e.definition_hashes) WITH ORDINALITY AS h(sha, n) "
        "JOIN bizmath_metadata.indicator_definition d ON d.definition_sha256=h.sha "
        "WHERE e.source_sha256=? ORDER BY h.n", (sha,)))
    if records != load_catalog():
        raise ValueError("PostgreSQL dictionary contents differ from the pinned edition")
    return records


def lookup(*, records=None, indicator_id=None, indicator_code=None, resource=None, definition_id=None,
           method=None, search=None, limit=50, offset=0):
    filters = {"indicator_id": indicator_id, "indicator_code": indicator_code,
               "resource": resource, "definition_id": definition_id, "method": method}
    needle = search_key(search)
    result = []
    for row in (load_catalog() if records is None else records):
        if any(value is not None and (row[key] or "").casefold() != value.casefold()
               for key, value in filters.items()):
            continue
        if needle and needle not in search_key(" ".join(row[k] for k in
                ("indicator_code", "name_vi", "name_en", "definition_vi", "definition_en"))):
            continue
        result.append(row)
    return {"items": result[offset:offset + limit], "total": len(result), "offset": offset, "limit": limit}
