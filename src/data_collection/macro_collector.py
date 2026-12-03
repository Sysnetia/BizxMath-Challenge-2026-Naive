"""Collect, validate and publish Vietnam macro and banking-system observations."""

import argparse
import csv
import io
import json
import logging
import re
import subprocess
import sys
import time
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from . import api_history, norges_fx, wdi
from .macro_http import Archive, atomic_write, write_json, writer_lock


DATA = Path(__file__).resolve().parents[2] / "data"
START = 2015
LEGACY_FIELDS = (
    "code", "period", "value", "unit", "frequency", "scope", "source", "series_id",
    "published_at", "updated_at", "validation_status", "source_url", "page", "raw_sha256", "source_status",
)
FIELDS = (*LEGACY_FIELDS, "retrieved_at", "field_reference", "extraction_method", "parser_version")


def sources():
    return [(s, fetch) for specs, fetch in ((wdi.SERIES, wdi.fetch),
                                             (wdi.derived_series(), wdi.fetch_growth),
                                             ([norges_fx.SPEC], norges_fx.fetch))
            for s in specs if s["rights_status"] == "commercial_with_attribution"
            and s["permissions"].get("api_collection") is True]


def indicator_catalog():
    """Public definitions, attribution and usage terms, keyed by observation code."""
    return {series["code"]: dict(series) for series, _ in sources()}


def read_observations(data_dir=DATA, *, code=None, scope=None):
    """Read a published CSV, optionally filtering by indicator or population."""
    path = Path(data_dir) / "processed/macro_observations.csv"
    with path.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        headers = tuple(reader.fieldnames or ())
        legacy = Path(data_dir).resolve().parent == (DATA / "legacy").resolve()
        if headers != FIELDS and not (legacy and headers in (LEGACY_FIELDS, LEGACY_FIELDS[:-1])):
            raise ValueError(f"Unexpected data contract in {path}")
        for row in reader:
            row.setdefault("source_status", "")
            if (code is None or row["code"] == code) and (scope is None or row["scope"] == scope):
                yield row


def save_csv(path, fields, rows):
    out = io.StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    data = out.getvalue().encode("utf-8")
    if not path.is_file() or path.stat().st_size != len(data) or path.read_bytes() != data:
        atomic_write(path, data)


def period_date(period, frequency):
    if frequency == "A" and re.fullmatch(r"[0-9]{4}", period):
        return date(int(period), 1, 1)
    if frequency == "Q" and re.fullmatch(r"[0-9]{4}-Q[1-4]", period):
        return date(int(period[:4]), 3 * int(period[-1]) - 2, 1)
    if frequency == "M" and re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", period):
        return date.fromisoformat(period + "-01")
    if frequency in ("D", "event") and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", period):
        return date.fromisoformat(period)
    raise ValueError(f"Invalid {frequency} period {period!r}")


def validate_value(series, value):
    number = Decimal(str(value))
    if not number.is_finite():
        raise ValueError("Expected finite numeric observation")
    if (series["unit"] == "VND/USD" or series["unit"].startswith("index")) and number <= 0:
        raise ValueError("Nonpositive index or exchange rate")
    if (series.get("observation_type", "").startswith(("period_flow", "monetary_stock"))
            and number < 0):
        raise ValueError("Negative stock or gross flow")
    if series.get("observation_type") == "year_end_stock" and number < 0:
        raise ValueError("Negative year-end assets")
    if ("growth" in series.get("observation_type", "") and number < -100):
        raise ValueError("Growth of a positive balance or index below -100%")
    if series["code"] in {"banking_npl_gross_pct_a", "sbv_system_npl_on_balance_eom_m"} and not 0 <= number <= 100:
        raise ValueError("NPL ratio outside 0–100%")
    return format(number, "f")


def normalize(series, items, urls, start, today, stamp, retrieval=None):
    """Fully validate a source window before replacing any observation in it."""
    changes = {}
    for item in items:
        if len(item) not in (2, 3, 5, 6, 7):
            raise ValueError("Unexpected source row")
        period, value = item[:2]
        observed = period_date(period, series["frequency"])
        if not start <= observed.year <= today.year or period in changes:
            raise ValueError(f"Duplicate or out-of-window period {period}")
        if observed > today and value is not None:
            raise ValueError(f"Future observation {period}")
        if value is not None and period < series.get("first_applicable_period", ""):
            raise ValueError(f"Observation predates the series definition: {period}")
        if value is not None and not (
            series.get("first_applicable_year", 1) <= observed.year
            <= series.get("last_applicable_year", today.year)
        ):
            raise ValueError(f"Observation outside the definition's applicable years: {period}")
        published = (item[2] or "") if len(item) >= 3 else ""
        if published:
            datetime.fromisoformat(published)
        url, page = item[3:5] if len(item) >= 5 else ("", "")
        if value is None:
            changes[period] = None
            continue
        if not url and not urls:
            raise ValueError(f"Missing source reference at {period}")
        row = {k: series[k] for k in ("code", "unit", "frequency", "scope", "source", "series_id")}
        row.update(period=period, value=validate_value(series, value), published_at=published,
                   updated_at=stamp, validation_status="validated",
                   source_url=url or " ".join(urls), page=str(page or ""),
                   raw_sha256=" ".join(dict.fromkeys(urls.values())),
                   source_status=item[5] if len(item) >= 6 else "")
        periods = [period]
        if "lag" in series:
            periods.append(wdi.previous_period(period, series["frequency"], series["lag"]))
        original = series.get("input_series_id", series["series_id"])
        row.update(retrieved_at=max((retrieval or {}).values(), default=""),
                   field_reference=f"country=VNM;indicator={original};period={','.join(periods)};field=value",
                   extraction_method="api_growth" if "lag" in series else "api_json",
                   parser_version=wdi.PARSER_VERSION)
        if series.get("extraction_method") == "api_cross_rate":
            if len(item) != 7 or not item[6] or url not in urls:
                raise ValueError("Missing source fixing or archive reference")
            row.update(field_reference=item[6], extraction_method="api_cross_rate",
                       parser_version=norges_fx.PARSER_VERSION)
        changes[period] = row
    return changes


def expected_periods(frequency, today, start_year):
    """Calendar-based series only. The incomplete current period is not overdue."""
    for year in range(start_year, today.year + 1):
        if frequency == "A" and year < today.year:
            yield str(year)
        elif frequency == "Q":
            for q in range(1, 5):
                if (year, q) < (today.year, (today.month - 1) // 3 + 1):
                    yield f"{year}-Q{q}"
        elif frequency == "M":
            for month in range(1, 13):
                if (year, month) < (today.year, today.month):
                    yield f"{year}-{month:02}"


def coverage(series, periods, today):
    ordered = sorted(periods)
    first_year = series.get("first_applicable_year", int(ordered[0][:4]) if ordered else today.year)
    last_year = series.get("last_applicable_year", today.year)
    lower = series.get("first_applicable_period") or (
        str(first_year) if "first_applicable_year" in series else ordered[0] if ordered else "")
    missing = [p for p in expected_periods(series["frequency"], today, first_year)
               if first_year <= int(p[:4]) <= last_year
               and (lower and p >= lower) and p not in periods]
    calendar = {"D": "trading_calendar_unverified", "event": "decision_dates_only"}
    if series.get("observation_type", "").endswith("_as_of"):
        calendar["D"] = "irregular_reporting_dates"
    return {"code": series["code"], "frequency": series["frequency"],
            "first_period": ordered[0] if ordered else "", "last_period": ordered[-1] if ordered else "",
            "observations": len(ordered), "calendar": calendar.get(series["frequency"], "closed_periods"),
            "unobserved_closed_periods": " ".join(missing)}


POLL_DAYS = {"D": 1, "M": 7, "Q": 14, "A": 28}
VIETNAM_TZ = timezone(timedelta(hours=7))


def evening_check(local):
    # 15 minutes after the 16:00 CET publication, also after the summer fixing.
    return local.replace(hour=22, minute=15, second=0, microsecond=0)


def scheduled_api_due(series, now, last_check):
    local = now.astimezone(VIETNAM_TZ)
    previous = datetime.fromisoformat(last_check).astimezone(VIETNAM_TZ) if last_check else None
    if series["code"] == norges_fx.SPEC["code"]:
        fixed_closures = {(1, 1), (5, 1), (5, 17), (12, 24), (12, 25), (12, 26)}
        if (local.weekday() >= 5 or (local.month, local.day) in fixed_closures
                or local.date().isoformat() in series.get("exceptional_market_closures", ())):
            return False
        slot = evening_check(local)
        return local >= slot and (previous is None or previous < slot)
    return previous is None or (local.date() - previous.date()).days >= POLL_DAYS[series["frequency"]]


def note_new_release(state, previous_period, latest_period, stamp):
    """Count distinct UTC detection days with a newly published reference period."""
    if not previous_period or latest_period <= previous_period:
        return
    day = stamp[:10]
    stats = state.setdefault("release_detections", {"days":0, "first":day, "last":""})
    if day > stats["last"]:
        stats.update(last=day, days=stats["days"] + 1)


def observation_change(old, new):
    """Classify a normalized key while keeping equivalent source vintages stable."""
    if new is None:
        return "WITHDRAWN" if old is not None else None
    if old is None:
        return "ADDED"
    if Decimal(old["value"]) != Decimal(new["value"]) or any(old[k] != new[k] for k in FIELDS if k not in
            ("value", "raw_sha256", "updated_at", "source_url", "retrieved_at")):
        return "REVISED"
    return None


def run(mode, data_dir=DATA, *, adapters=None, archive=None, now=None, scheduled=False, selected_codes=None,
        history=None):
    """Return a mapping of failed indicators. Successful series remain available."""
    data_dir = Path(data_dir)
    raw = data_dir / "raw/macro"
    processed = data_dir / "processed"
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(VIETNAM_TZ).date()
    stamp = now.astimezone(timezone.utc).isoformat(timespec="seconds")
    if mode not in ("backfill", "update"):
        raise ValueError(mode)
    production_adapters = adapters is None
    adapters = sources() if production_adapters else adapters
    versions = {spec["code"]: (norges_fx.PARSER_VERSION if spec.get("extraction_method") == "api_cross_rate"
                               else wdi.PARSER_VERSION) for spec, _ in adapters}
    codes = set(versions)
    if not codes or len(codes) != len(adapters):
        raise ValueError("Source registry is empty or contains duplicate indicator codes")
    selected = codes if selected_codes is None else set(selected_codes)
    if not selected or selected - codes:
        raise ValueError(f"Unknown or empty API series selection: {sorted(selected - codes)}")
    selected = selected | {s["code"] for s, _ in adapters if s.get("parent_code") in selected}
    with writer_lock(raw / "writer.lock"):
        archive = archive or Archive(raw)
        if history is None and production_adapters:
            history = api_history.History(archive, today, start_year=START)
        output = processed / "macro_observations.csv"
        state_file = raw / "series_state.json"
        state = json.loads(state_file.read_text("utf-8")) if state_file.exists() else {}
        rows = {code: {} for code in codes}
        old_parser = set()
        if output.exists():
            # Migrate a historical checkout by rebuilding from upstream. Its observations
            # are preserved in data/legacy and cannot seed the production cache.
            with output.open(encoding="utf8", newline="") as f:
                previous_header = tuple(next(csv.reader(f), ()))
            if previous_header in (LEGACY_FIELDS, LEGACY_FIELDS[:-1]):
                if mode != "backfill":
                    raise ValueError("Historical dataset detected. Run backfill to initialize production.")
                output_is_current = False
            else:
                output_is_current = True
        else:
            output_is_current = False
        if output_is_current:
            for row in read_observations(data_dir):
                code, period = row["code"], row["period"]
                if code in codes:
                    if row.get("parser_version") != versions[code]:
                        old_parser.add(code)
                    if period in rows[code]:
                        raise ValueError(f"Duplicate key in published dataset: {code}, {period}")
                    rows[code][period] = row
        errors = {}
        changed_parents = set()
        archived = {p.name for p in (raw / "objects").glob("*")}
        for series, fetch in adapters:
            code = series["code"]
            if code not in selected:
                continue
            checked = state.setdefault(code, {})
            if history:
                checked["poll_interval_days"] = POLL_DAYS[series["frequency"]]
            last = checked.get("last_full")
            if series["rights_status"] != "commercial_with_attribution":
                errors[code] = "Unapproved production source"
                checked.update(update_result="BLOCKED", error=errors[code])
                logging.error("%s: %s", code, errors[code])
                rows[code].clear()
                continue
            if history and mode == "update" and (not checked.get("history_extent") or code in old_parser):
                errors[code] = "Explicit backfill is required to initialize or migrate this series"
                checked.update(update_result="REVIEW_REQUIRED", error=errors[code], last_attempt=stamp)
                continue
            parent = series.get("parent_code")
            if parent in errors:
                errors[code] = f"Pending successful acquisition and validation of parent {parent}"
                checked.update(update_result="FAILED", error=errors[code], last_attempt=stamp)
                continue
            if history and mode == "update" and scheduled and parent not in changed_parents and not scheduled_api_due(
                    series, now, checked.get("last_check")):
                checked["update_result"] = "NOT_DUE"
                continue
            checked["last_attempt"] = stamp
            full = (mode == "backfill" or not last or not rows[code]
                    or (series.get("extraction_method") == "api_cross_rate"
                        and "missing_pair_dates" not in state.get(code, {}))
                    or today - date.fromisoformat(last) >= timedelta(days=30))
            if history:
                full = mode == "backfill"
            start = START if full else max(START, today.year - 2)
            urls = {}

            def get(url):
                data = archive.get(url)
                checked["last_successful_fetch"] = stamp
                urls[url] = archive.index[url]["sha256"]
                archived.add(urls[url])
                return data

            try:
                if history:
                    batches, proof = history.collect(series, full)
                    prior_edition = checked.get("history_extent", {}).get("source_edition")
                    old_axis = checked.get("last_incremental", checked.get("history_extent", {})).get("axis_last")
                    gap = old_axis and min(window[0] for window in proof["windows"]) > old_axis
                    different_vintage = (prior_edition and proof.get("source_edition") != prior_edition
                                         and last and today - date.fromisoformat(last) >= timedelta(days=30))
                    if not full and (gap or different_vintage):
                        # A new database edition is not evidence that every past
                        # value changed. Keep the overlap and queue deep replay.
                        checked["pending_reconciliation"] = {
                            "reason": "gap_before_overlap" if gap else "publisher_vintage_changed",
                            "previous_axis": old_axis, "latest_axis": proof["axis_last"],
                            "source_edition": proof.get("source_edition"), "detected_at": stamp,
                        }
                    changes = {}
                    if not batches:
                        raise ValueError("Source returned no periods")
                    start = min(int(r[0][:4]) for records in batches.values() for r in records)
                    for refs, records in batches.items():
                        receipts = {url:archive.index[url]["sha256"] for url in refs}
                        retrieval = {url:archive.index[url]["retrieved_at"] for url in refs}
                        normalized = normalize(series, records, receipts, start, today, stamp, retrieval)
                        if changes.keys() & normalized.keys():
                            raise ValueError("Overlapping observations after reconciling source windows")
                        changes.update(normalized)
                        urls.update(receipts)
                    archived.update(urls.values())
                else:
                    items = list(fetch(series, start, today.year, get))
                    retrieval = {url: archive.index[url]["retrieved_at"] for url in urls}
                    changes = normalize(series, items, urls, start, today, stamp, retrieval)
                checked["last_successful_fetch"] = stamp
                if not changes and series["frequency"] != "event":
                    raise ValueError("Source returned no periods")
            except Exception as error:
                errors[code] = f"{type(error).__name__}: {error}"
                checked.update(update_result="SCHEMA_CHANGED" if isinstance(error, (ValueError, KeyError,
                               TypeError, ArithmeticError)) else "FAILED", error=errors[code],
                               consecutive_failed_updates=checked.get("consecutive_failed_updates", 0) + 1)
                logging.error("%s retained previous observations: %s", code, errors[code])
                continue
            revised = 0
            added = 0
            withdrawn = 0
            prior_latest = max(rows[code], default="")
            for period, new in changes.items():
                old = rows[code].get(period)
                change = observation_change(old, new)
                if change == "WITHDRAWN":
                    del rows[code][period]
                    revised += 1
                    withdrawn += 1
                elif change:
                    rows[code][period] = new
                    revised += 1
                    added += change == "ADDED"
                elif old and urls and not set(old["raw_sha256"].split()).issubset(archived):
                    # A checkout can include the public CSV without its local raw archive.
                    rows[code][period] = {**new, "updated_at": old["updated_at"]}
            if revised:
                changed_parents.add(code)
            checked.update(last_full=today.isoformat() if full else last, last_check=stamp,
                           last_successful_extraction=stamp, consecutive_failed_updates=0, error="",
                           update_result="UPDATED" if revised else "NO_NEW_DATA",
                           new_keys=added, changed_keys=revised)
            if history:
                if not full:
                    note_new_release(checked, prior_latest, max(rows[code], default=""), stamp)
                checked["revision_count"] = checked.get("revision_count", 0) + revised - added - withdrawn
                checked["withdrawal_count"] = checked.get("withdrawal_count", 0) + withdrawn
                checked["update_result"] = "REVISED" if revised and not added else checked["update_result"]
                if revised:
                    checked["last_changed_at"] = stamp
                if full:
                    checked["history_extent"] = proof
                    checked.pop("pending_reconciliation", None)
                elif "history_extent" in checked:
                    checked["last_incremental"] = proof
                if rows[code]:
                    checked["history_extent"].update(first_period=min(rows[code]),last_period=max(rows[code]))
            if added:
                checked["last_new_observation"] = stamp
            if series.get("extraction_method") == "api_cross_rate" and rows[code]:
                first_pair = min(rows[code])
                previous_gaps = state.get(code, {}).get("missing_pair_dates", [])
                if history:
                    prior_gaps = {p for p in previous_gaps if first_pair <= p
                                  and not any(lo <= p <= hi for lo, hi in proof["windows"])}
                else:
                    prior_gaps = {p for p in previous_gaps if first_pair <= p and int(p[:4]) < start}
                checked["missing_pair_dates"] = sorted(prior_gaps | {
                    p for p, observation in changes.items() if observation is None and p >= first_pair
                })
            state[code] = checked
            logging.info("%s %s–%s: %s changed, %s available", code, start, today.year,
                         revised, len(rows[code]))
        save_csv(output, FIELDS, (rows[c][p] for c in sorted(rows) for p in sorted(rows[c])))
        summary = [coverage(s, rows[s["code"]], today) for s, _ in adapters]
        for entry in summary:
            checked = state.get(entry["code"], {})
            if "missing_pair_dates" in checked:
                entry.update(calendar="dates_with_either_source_leg_since_first_pair",
                             unobserved_closed_periods=" ".join(checked["missing_pair_dates"]))
        save_csv(processed / "macro_coverage.csv", summary[0].keys(), sorted(summary, key=lambda r: r["code"]))
        write_json(state_file, state)
        return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("backfill", "update", "daily"))
    parser.add_argument("--data-dir", type=Path, default=DATA)
    parser.add_argument("--code", action="append", help="Collect only this API series and its derived children (repeatable)")
    parser.add_argument("--reports", action="store_true", help="Also update the report archive")
    parser.add_argument("--sbv", action="store_true", help="Poll only authorized and initialized SBV staging datasets")
    parser.add_argument("--reports-not-due", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--scheduled", action="store_true", help="Apply native-frequency check intervals")
    parser.add_argument("--report-days", type=int, default=7,
                        help="Days between successful report scans in daily mode (default 7)")
    parser.add_argument("--azure", choices=("plan", "push"), help="Plan or sync after local collection")
    parser.add_argument("--cost-reviewed", action="store_true", help="Confirm Azure budget before push")
    args = parser.parse_args()
    if args.report_days < 1:
        parser.error("--report-days must be positive")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if args.azure and args.data_dir.resolve() != DATA.resolve():
        parser.error("Azure sync reads the repository dataset. Omit --azure for an alternate data directory.")
    if args.azure == "push" and not args.cost_reviewed:
        parser.error("Azure push requires --cost-reviewed after reviewing the budget and plan")
    options = ["--data-dir", str(args.data_dir.resolve())]
    for code in args.code or []:
        options.extend(["--code", code])
    if args.sbv:
        if args.mode == "backfill":
            parser.error("SBV backfill needs explicit date bounds via sbv_export")
        options.append("--sbv")
    if args.reports:
        options.append("--reports")
    if args.azure:
        options.extend(["--azure", args.azure])
    if args.cost_reviewed:
        options.append("--cost-reviewed")
    if args.mode != "daily":
        failed = bool(run(args.mode, args.data_dir, scheduled=args.scheduled, selected_codes=args.code))
        if args.sbv:
            from .sbv_export import scheduled_updates
            try:
                sbv_results = scheduled_updates(args.data_dir, datetime.now(timezone(timedelta(hours=7))))
                logging.info("SBV staging: %s", sbv_results)
                failed |= any(v in ("FAILED", "SCHEMA_CHANGED", "BLOCKED_BY_SOURCE") for v in sbv_results.values())
            except (OSError, ValueError, RuntimeError) as exc:
                failed = True
                logging.error("SBV staging unavailable: %s", exc)
        reports_not_due = args.reports_not_due or not args.reports
        if args.reports:
            # A successful archive pass leaves its fetch state untouched when all
            # report families are retired or no family is due in this cycle.
            report_state = args.data_dir / "raw/reports/series_state.json"
            before = report_state.stat().st_mtime_ns if report_state.exists() else None
            result = subprocess.run([sys.executable, "-m", "src.data_collection.report_archive",
                                     args.mode, "--data-dir", str(args.data_dir.resolve()),
                                     *(["--scheduled"] if args.scheduled else [])], cwd=DATA.parent)
            failed |= bool(result.returncode)
            after = report_state.stat().st_mtime_ns if report_state.exists() else None
            reports_not_due |= result.returncode == 0 and before == after
        from .sustainability import publish
        if (args.data_dir / "processed/macro_observations.csv").exists():
            from .replay_updates import refresh_vintages
            try:
                refresh_vintages(args.data_dir, datetime.now(timezone(timedelta(hours=7))).date())
            except (OSError, RuntimeError, ValueError, KeyError, IndexError, TypeError) as exc:
                logging.warning("WDI edition audit unavailable. Retaining dated evidence: %s", exc)
            publish(args.data_dir, report_not_due=reports_not_due)
            from .indicator_inventory import publish_inventory
            publish_inventory(args.data_dir)
        if args.azure:
            command = [sys.executable, "-m", "src.data_collection.azure_sync", args.azure]
            if args.cost_reviewed:
                command.append("--cost-reviewed")
            if failed and args.azure == "push":
                logging.error("Local run incomplete; retaining last cloud snapshot")
            else:
                failed |= bool(subprocess.run(command, cwd=DATA.parent).returncode)
        return int(failed)
    # Standalone local scheduler. Task Scheduler can also call 'update' directly.
    while True:
        try:
            scheduled_options = list(options)
            stamp_file = args.data_dir / "raw/reports/last_scheduled_scan.json"
            previous_scan = None
            if args.reports and stamp_file.exists():
                try:
                    previous_scan = date.fromisoformat(json.loads(stamp_file.read_text("utf8"))["date"])
                except (ValueError, KeyError, TypeError):
                    logging.warning("Invalid report scheduler timestamp, rescanning now")
            started = datetime.now(VIETNAM_TZ)
            local_day = started.date()
            if previous_scan and 0 <= (local_day - previous_scan).days < args.report_days:
                scheduled_options.remove("--reports")
                scheduled_options.append("--reports-not-due")
            result = subprocess.run(
                [sys.executable, "-m", "src.data_collection.macro_collector", "update",
                 *scheduled_options, "--scheduled"],
                cwd=DATA.parent, check=False,
            )
            if result.returncode:
                logging.warning("Daily update returned exit code %d", result.returncode)
            elif "--reports" in scheduled_options:
                write_json(stamp_file, {"date": local_day.isoformat()})
            next_run = evening_check(started)
            if next_run <= started:
                next_run += timedelta(days=1)
            logging.info("Next local update: %s", next_run.isoformat())
            time.sleep(max(0, (next_run - datetime.now(VIETNAM_TZ)).total_seconds()))
        except KeyboardInterrupt:
            return 0


if __name__ == "__main__":
    raise SystemExit(main())
