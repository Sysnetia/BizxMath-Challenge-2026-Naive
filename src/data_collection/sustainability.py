"""Publish the current MVP and historical series from validated API/PDF observations."""
import argparse
import calendar
import csv
import json
import re
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .macro_collector import DATA, FIELDS, indicator_catalog, period_date, read_observations, save_csv
from .macro_http import writer_lock
from .report_parser import FIELDS as FACT_FIELDS

OUTPUT_FIELDS = (*dict.fromkeys((*FIELDS, *FACT_FIELDS)), "sustainability_status")
WB_RELEASES = "https://datahelpdesk.worldbank.org/knowledgebase/articles/906522-data-updates-and-errata"
GEM = "https://datacatalog.worldbank.org/search/dataset/0037798/global-economic-monitor"
MONITOR_CREDIT = "wb_monitor_credit_growth_yoy_m"
MONITOR_FIELDS = (
    "code", "as_of", "frequency", "first_period", "latest_reference_period", "observation_count",
    "latest_publication_date", "expected_publication_frequency", "expected_reporting_lag",
    "expected_next_release", "age_days_from_period_end", "alert_after_days", "stale_after_days",
    "missing_periods", "calendar", "last_attempt", "last_successful_fetch",
    "last_successful_extraction", "last_new_observation", "consecutive_failed_updates",
    "last_poll_result", "update_result", "freshness_status", "sustainability_status",
    "dataset", "evidence", "evidence_url", "error",
)


def read_csv(path):
    if path.exists():
        with path.open(encoding="utf8", newline="") as stream:
            yield from csv.DictReader(stream)


def read_state(path):
    return json.loads(path.read_text("utf8")) if path.is_file() else {}


def period_end(period, freq):
    first = period_date(period, freq)
    if freq in ("D", "event"):
        return first
    month = {"A": 12, "Q": first.month + 2, "M": first.month}[freq]
    return date(first.year, month, calendar.monthrange(first.year, month)[1])


def policy(spec, pdf):
    """Local reference-age alert and expiration limits in days, never publisher deadlines."""
    if pdf:
        return None, None, "Periodic report; individual statistic irregular", ""
    if spec.get("extraction_method") == "api_cross_rate":
        return 5, 14, spec["publication_frequency"], spec["endpoint"]
    if spec.get("source") == "WDI":
        return 400, 630, "Annual observations; WDI releases vary", WB_RELEASES
    if spec.get("database_id") == "15":
        freq = spec["frequency"]
        return (*({"M": (65, 185), "Q": (120, 275)}[freq]),
                "GEM database refreshed regularly; country release date unspecified", GEM)
    return None, None, "Unverified", ""


def summarize(code, rows, spec, cov, runtime, today, report_not_due=False, editions=()):
    pdf = bool(rows and rows[0].get("document_id")) or code == MONITOR_CREDIT
    ordered = sorted({r["period"] for r in rows})
    freq = rows[0]["frequency"] if rows else spec.get("frequency", "")
    limit, expiry, cadence, link = policy(spec, pdf)
    annual_table = bool(spec.get("yearbook"))
    if annual_table:
        limit, expiry = 400, 630
        cadence = "Annual national statistical yearbook"
        link = rows[-1]["source_url"] if rows else ""
    editions = sorted((r for r in editions if r["latest_reference_period"] and
                       0 <= (today - date.fromisoformat(r["as_of"])).days <= 90), key=lambda r: r["edition"])
    if code == "banking_npl_gross_pct_a" and ordered and editions:
        latest = editions[-1]["latest_reference_period"]
        # The national FSI return can arrive several years after the reference year.
        # Extend tolerance only while official vintages demonstrate a recent new period.
        recent_progress = any(0 <= (today - datetime.strptime(r["edition"], "%Y%m").date()).days <= 400
                              and r["latest_reference_period"] < latest for r in editions[:-1])
        if recent_progress and latest == ordered[-1]:
            expiry = 1095
    age = (today - period_end(ordered[-1], freq)).days if ordered else None
    missing = cov.get("unobserved_closed_periods", "").split()
    first = ordered[0] if ordered else ""
    if code == MONITOR_CREDIT and not rows:
        status, freshness = "BLOCKED", "UNVERIFIED"
        reason = "Monthly brief contains credit figures attributed to SBV; underlying data reuse is unverified."
        link = "https://openknowledge.worldbank.org/"
    elif pdf and not annual_table:
        status = freshness = "IRREGULAR"
        reason = "Explicit dated facts occur in only a subset of eligible editions. Future occurrences unverified."
        link = rows[-1]["source_url"]
    elif age is None or limit is None:
        status = freshness = "UNVERIFIED"
        reason = "No observations or reviewed publication policy."
    else:
        freshness = "STALE" if age > expiry else "DELAYED" if age > limit else "CURRENT"
        # Require observed continuity in the recent tail, beyond a responsive API.
        # Annual lending commentary contributes one value per edition. Two
        # consecutive independently archived editions demonstrate recurrence.
        span = 2 if annual_table else {"A": 3, "Q": 4, "M": 12, "D": 20}[freq]
        continuous = len(ordered) >= span and not any(ordered[-span] < p < ordered[-1] for p in missing)
        status = ("STALE" if freshness == "STALE" else "UNVERIFIED" if not continuous
                  else "DELAYED" if freshness == "DELAYED" else "ACTIVE")
        reason = (f"Latest {ordered[-1]}; {len(ordered)} distinct {freq} observations since {first}. "
                  f"Last {span} reference periods: " + ("continuous on observed calendar." if continuous else "continuity unverified."))
        if annual_table:
            issues = sorted({r["document_id"] for r in rows})
            if len(issues) < 2 or ordered[-1] != spec["latest_issue"]:
                status = "UNVERIFIED"
            reason += " Contributing editions: " + ", ".join(issues) + "."
            if ordered[-1] < "2025" and spec["latest_issue"] >= "2025":
                reason += " The December 2025 monetary methodology and sector classifications changed (Yearbook 2025, Table 92)."
        if editions:
            reason += " WDI edition/latest Vietnam year: " + ", ".join(
                r["edition"] + "/" + r["latest_reference_period"] for r in editions) + "."
            link = editions[-1]["source_url"]
    if runtime.get("update_result") == "BLOCKED":
        status = "BLOCKED"
    # Only an explicit, documented provider notice can establish discontinuation.
    notice = spec.get("discontinuation_notice")
    if notice and notice.get("url") and notice.get("reason"):
        status, link, reason = "DISCONTINUED", notice["url"], notice["reason"]
    admitted = status in ("ACTIVE", "DELAYED")
    poll = runtime.get("update_result", "")
    outcome = "NOT_DUE" if pdf and report_not_due else poll
    if outcome == "NO_NEW_DATA" and freshness in ("DELAYED", "STALE"):
        outcome = "DELAYED"
    row = dict.fromkeys(MONITOR_FIELDS, "")
    row.update(code=code, as_of=today.isoformat(), frequency=freq, first_period=first, latest_reference_period=ordered[-1] if ordered else "",
               observation_count=len(ordered), latest_publication_date=max((r.get("publication_date") or
               r.get("published_at", "") for r in rows), default=""), expected_publication_frequency=cadence,
               expected_reporting_lag=("Normally same fixing day, about 16:00 CET" if
                   spec.get("extraction_method") == "api_cross_rate" else
                   "Unknown; provider gives no observation-level release deadline"),
               age_days_from_period_end=age, alert_after_days=limit, stale_after_days=expiry,
               missing_periods=" ".join(missing), calendar=cov.get("calendar", "irregular_document_mentions" if pdf else ""),
               last_poll_result=poll, update_result=outcome, freshness_status=freshness, sustainability_status=status,
               dataset="mvp" if admitted else "supporting" if rows else "backlog", evidence=reason, evidence_url=link)
    for k in ("last_attempt", "last_successful_fetch", "last_successful_extraction",
              "last_new_observation", "consecutive_failed_updates", "error"):
        row[k] = runtime.get(k, "")
    return row


ARCHIVE_EVIDENCE = " Archived acquisition; supporting use only."


def classification(data, today, report_not_due=False, *, runtime=None, archived_supporting=True):
    specs = indicator_catalog()
    by_code = defaultdict(list)
    if (data / "processed/macro_observations.csv").exists():
        for r in read_observations(data):
            spec = specs.get(r["code"])
            hashes = r["raw_sha256"].split()
            if (not spec or r["validation_status"] != "validated" or not hashes
                    or not all(re.fullmatch(r"[a-f0-9]{64}", h) for h in hashes)
                    or not all(r[k] for k in ("retrieved_at", "field_reference", "parser_version"))
                    or any(r[k] != spec[k] for k in ("series_id", "source", "scope", "unit", "frequency"))):
                raise ValueError(f"Unapproved API input or missing provenance: {r['code']}")
            by_code[r["code"]].append(r)
    latest = {}
    for doc in read_csv(data / "metadata/document_catalog.csv"):
        key = doc["document_id"]
        if key not in latest or int(doc["version"]) > int(latest[key]["version"]):
            latest[key] = doc
    for r in read_csv(data / "processed/report_extracted_facts.csv"):
        doc = latest.get(r["document_id"], {})
        permitted = doc.get("rights_status") == "commercial_cc_by" and r["code"].startswith("wb_report_")
        if doc.get("report_type") == "statistical_yearbook":
            from . import nso_yearbook
            definition = nso_yearbook.SERIES.get(r["code"], {})
            permitted = (nso_yearbook.cleared_document(doc) and r["frequency"] == "A"
                         and definition.get("unit") == r["unit"] and bool(r["source_locator"])
                         and r["parser_version"] == doc["parser_version"] and r["scope"] == "banking_system"
                         and r["extraction_method"] in ("native_pdf_table", "native_pdf_text")
                         and all(r[k] == doc[k] for k in ("source_url", "publication_date", "rights_url")))
        if (not permitted or doc.get("download_status") != "archived"
                or doc.get("extraction_status") != "selected_facts_verified"
                or (r["sha256"], r["document_version"]) != (doc.get("sha256"), doc.get("version"))
                or r["validation_status"] != "validated" or not r["evidence"] or int(r["page"]) < 1):
            raise ValueError(f"Unapproved PDF input or missing version evidence: {r['code']}")
        by_code[r["code"]].append(r)
    cov = {r["code"]: r for r in read_csv(data / "processed/macro_coverage.csv")}
    editions = defaultdict(list)
    for r in read_csv(data / "metadata/wdi_vintages.csv"):
        editions[r["code"]].append(r)
    state = runtime
    if state is None:
        state = read_state(data / "raw/macro/series_state.json")
        state.update(read_state(data / "raw/reports/series_state.json"))
    yearbook_config = read_state(DATA / "metadata/report_sources.json").get("nso_yearbook", {})
    retired_yearbook = not yearbook_config.get("collect_new_editions")
    summary = []
    partitions = {"mvp": [], "supporting": []}
    for code in sorted(set(cov) | set(by_code) | ({MONITOR_CREDIT} & state.keys())):
        rows = sorted(by_code[code], key=lambda r: r["period"])
        if len(rows) != len({r["period"] for r in rows}):
            raise ValueError(f"Duplicate key in {code}")
        spec = {"frequency": "M"} if code == MONITOR_CREDIT else specs.get(code, {})
        if rows and latest.get(rows[-1].get("document_id"), {}).get("report_type") == "statistical_yearbook":
            latest_issue = max(d["reference_period"] for d in latest.values()
                               if d["report_type"] == "statistical_yearbook" and d["publisher"] == "NSO")
            spec = {"yearbook": True, "latest_issue": latest_issue}
            periods = {r["period"] for r in rows}
            cov[code] = {"calendar": "year_end", "unobserved_closed_periods": " ".join(
                str(y) for y in range(int(min(periods)), today.year) if str(y) not in periods)}
        audit = summarize(code, rows, spec, cov.get(code, {}), state.get(code, {}),
                          today, report_not_due, editions[code])
        if rows and spec.get("yearbook") and archived_supporting and retired_yearbook:
            audit["dataset"] = "supporting"
            audit["evidence"] += ARCHIVE_EVIDENCE
        summary.append(audit)
        if rows:
            partitions[audit["dataset"]].extend({**r, "sustainability_status": audit["sustainability_status"]}
                                                for r in rows)
    return summary, partitions


def publish(data=DATA, *, today=None, report_not_due=False):
    data = Path(data)
    today = today or datetime.now(timezone(timedelta(hours=7))).date()
    with writer_lock(data / "raw/macro/writer.lock"), writer_lock(data / "raw/reports/.lock"):
        audit, partitions = classification(data, today, report_not_due)
        for tier, rows in partitions.items():
            save_csv(data / f"processed/{tier}_observations.csv", OUTPUT_FIELDS, rows)
        save_csv(data / "metadata/series_freshness.csv", MONITOR_FIELDS, audit)
    return audit


def read_published_observations(data=DATA, *, layer="mvp", code=None, scope=None,
                                frequency=None, unit=None, validation_status=None, source=None,
                                start=None, end=None):
    """Filter a published CSV. Inclusive ISO dates refer to the end of the observed period."""
    if layer not in {"mvp", "supporting"}:
        raise ValueError("Expected the mvp or supporting view")
    first = date.fromisoformat(start) if isinstance(start, str) else start
    last = date.fromisoformat(end) if isinstance(end, str) else end
    if first and last and first > last:
        raise ValueError("The start date follows the end date")
    filters = {"code": code, "scope": scope, "frequency": frequency, "unit": unit,
               "validation_status": validation_status}
    publishers = None
    from .pipeline_release import view_paths
    table, catalog = view_paths(Path(data), f"processed/{layer}_observations.csv", "metadata/document_catalog.csv")
    with table.open(encoding="utf8", newline="") as stream:
        reader = csv.DictReader(stream)
        if tuple(reader.fieldnames or ()) != OUTPUT_FIELDS:
            raise ValueError(f"Unexpected {layer} schema")
        for row in reader:
            if any(value is not None and row[key] != value for key, value in filters.items()):
                continue
            if source is not None:
                publisher = row["source"]
                if not publisher and row["document_id"]:
                    if publishers is None:
                        publishers = {(d["document_id"], d["version"]): d["publisher"]
                                      for d in read_csv(catalog)}
                    publisher = publishers.get((row["document_id"], row["document_version"]))
                if publisher != source:
                    continue
            if first or last:
                day = period_end(row["period"], row["frequency"])
                if (first and day < first) or (last and day > last):
                    continue
            yield row


def read_mvp_observations(data=DATA, *, code=None, scope=None):
    """Read the original MVP interface. Join series_freshness.csv by code for reporting delays."""
    yield from read_published_observations(data, code=code, scope=scope)


def published_runtime(rows):
    """Read validated update telemetry retained in a published snapshot."""
    runtime = {}
    for r in rows:
        if (r["error"] or r["last_poll_result"] not in {"", "UPDATED", "REVISED", "REVIEW_REQUIRED", "NO_NEW_DATA", "BLOCKED", "NOT_DUE",
                                                       "DELAYED", "SCHEMA_CHANGED", "FAILED"}
                or not re.fullmatch(r"\d*", r["consecutive_failed_updates"])):
            raise ValueError("Freshness contains unreviewed diagnostics or invalid telemetry")
        state = {"update_result": r["last_poll_result"], "consecutive_failed_updates": r["consecutive_failed_updates"]}
        for key in ("last_attempt", "last_successful_fetch", "last_successful_extraction", "last_new_observation"):
            if r[key]:
                datetime.fromisoformat(r[key])
            state[key] = r[key]
        runtime[r["code"]] = state
    return runtime


def verify_partition(data, *, runtime=None, verify_telemetry=False, archived_supporting=None):
    """Check every exported field, membership and count at the snapshot's review date."""
    audit = list(read_csv(data / "metadata/series_freshness.csv"))
    dates = {r["as_of"] for r in audit}
    if len(dates) != 1:
        raise ValueError("Missing or inconsistent sustainability review date")
    reports_not_due = any(r["update_result"] == "NOT_DUE" and r["last_poll_result"] != "NOT_DUE" for r in audit)
    if archived_supporting is None:
        # Older immutable snapshots predate the archive-only publication policy.
        archived_supporting = any(r["evidence"].endswith(ARCHIVE_EVIDENCE) for r in audit)
    reviewed, partitions = classification(data, date.fromisoformat(dates.pop()), reports_not_due, runtime=runtime,
                                          archived_supporting=archived_supporting)
    indexed = {r["code"]: r for r in reviewed}
    if len(audit) != len(reviewed) or {r["code"] for r in audit} != set(indexed):
        raise ValueError("Incomplete sustainability review")
    fields = MONITOR_FIELDS if verify_telemetry else (
        "sustainability_status", "first_period", "latest_reference_period", "observation_count", "dataset")
    for row in audit:
        for key in fields:
            expected = indexed[row["code"]][key]
            if row[key] != ("" if expected is None else str(expected)):
                raise ValueError(f"Review mismatch for {row['code']} {key}")
    for tier, expected in partitions.items():
        actual = list(read_csv(data / f"processed/{tier}_observations.csv"))
        if actual != [{k: r.get(k, "") for k in OUTPUT_FIELDS} for r in expected]:
            raise ValueError(f"{tier} partition differs from validated inputs")
    return {k: len(v) for k, v in partitions.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=DATA)
    publish(parser.parse_args().data_dir)
