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

from . import banking_releases, nso, nso_releases, official, sbv_assets, wdi
from .macro_http import Archive, atomic_write, write_json, writer_lock


DATA = Path(__file__).resolve().parents[2] / "data"
START = 2015
FIELDS = (
    "code", "period", "value", "unit", "frequency", "scope", "source", "series_id",
    "published_at", "updated_at", "validation_status", "source_url", "page", "raw_sha256", "source_status",
)


def sources():
    adapters = []
    for module in (wdi, official, nso, sbv_assets, banking_releases, nso_releases):
        for series in module.SERIES:
            status = series["rights_status"]
            if status in {"commercial_with_attribution", "permitted_manual_facts"}:
                adapters.append((series, module.fetch))
    return adapters


def indicator_catalog():
    """Public definitions, attribution and usage terms, keyed by observation code."""
    return {series["code"]: dict(series) for series, _ in sources()}


def read_observations(data_dir=DATA, *, code=None, scope=None):
    """Read a published CSV, optionally filtering by indicator or population."""
    path = Path(data_dir) / "processed/macro_observations.csv"
    with path.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        if tuple(reader.fieldnames or ()) not in (FIELDS, FIELDS[:-1]):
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
    if not path.exists() or path.read_bytes() != data:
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


def normalize(series, items, urls, start, today, stamp):
    """Fully validate a source window before replacing any observation in it."""
    changes = {}
    for item in items:
        if len(item) not in (2, 3, 5, 6):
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
            series.get("first_applicable_year", START) <= observed.year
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
                   source_status=item[5] if len(item) == 6 else "")
        changes[period] = row
    return changes


def expected_periods(frequency, today):
    """Calendar-based series only. The incomplete current period is not overdue."""
    for year in range(START, today.year + 1):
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
    first_year = series.get("first_applicable_year", START)
    last_year = series.get("last_applicable_year", today.year)
    missing = [p for p in expected_periods(series["frequency"], today)
               if first_year <= int(p[:4]) <= last_year
               and p >= series.get("first_applicable_period", "") and p not in periods]
    calendar = {"D": "trading_calendar_unverified", "event": "decision_dates_only"}
    if series.get("observation_type", "").endswith("_as_of"):
        calendar["D"] = "irregular_reporting_dates"
    return {"code": series["code"], "frequency": series["frequency"],
            "first_period": ordered[0] if ordered else "", "last_period": ordered[-1] if ordered else "",
            "observations": len(ordered), "calendar": calendar.get(series["frequency"], "closed_periods"),
            "unobserved_closed_periods": " ".join(missing)}


def run(mode, data_dir=DATA, *, adapters=None, archive=None, now=None):
    """Return a mapping of failed indicators. Successful series remain available."""
    data_dir = Path(data_dir)
    raw = data_dir / "raw/macro"
    processed = data_dir / "processed"
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(timezone(timedelta(hours=7))).date()
    stamp = now.astimezone(timezone.utc).isoformat(timespec="seconds")
    if mode not in ("backfill", "update"):
        raise ValueError(mode)
    adapters = sources() if adapters is None else adapters
    codes = {spec["code"] for spec, _ in adapters}
    if not codes or len(codes) != len(adapters):
        raise ValueError("Source registry is empty or contains duplicate indicator codes")
    with writer_lock(raw / "writer.lock"):
        archive = archive or Archive(raw)
        output = processed / "macro_observations.csv"
        state_file = raw / "series_state.json"
        state = json.loads(state_file.read_text("utf-8")) if state_file.exists() else {}
        rows = {code: {} for code in codes}
        if output.exists():
            for row in read_observations(data_dir):
                code, period = row["code"], row["period"]
                if code in codes:
                    if period in rows[code]:
                        raise ValueError(f"Duplicate key in published dataset: {code}, {period}")
                    rows[code][period] = row
        errors = {}
        archived = {p.name for p in (raw / "objects").glob("*")}
        for series, fetch in adapters:
            code = series["code"]
            last = state.get(code, {}).get("last_full")
            manual = series["rights_status"] == "permitted_manual_facts"
            full = (manual or mode == "backfill" or not last or not rows[code]
                    or today - date.fromisoformat(last) >= timedelta(days=30))
            start = START if full else max(START, today.year - 2)
            urls = {}

            def get(url):
                if manual:
                    raise ValueError("Manual-source rights do not cover automated retrieval")
                data = archive.get(url)
                urls[url] = archive.index[url]["sha256"]
                archived.add(urls[url])
                return data

            try:
                items = fetch(series, start, today.year, get)
                changes = normalize(series, items, urls, start, today, stamp)
                if not changes and (manual or series["frequency"] != "event"):
                    raise ValueError("Source returned no periods")
            except Exception as error:
                errors[code] = f"{type(error).__name__}: {error}"
                logging.error("%s retained previous observations: %s", code, errors[code])
                continue
            revised = 0
            if manual:
                # The reviewed register is a full local snapshot, including date corrections.
                for period in rows[code].keys() - changes.keys():
                    del rows[code][period]
                    revised += 1
            for period, new in changes.items():
                old = rows[code].get(period)
                if new is None:
                    if old:
                        del rows[code][period]
                        revised += 1
                elif old is None or any(
                    old[k] != new[k] for k in FIELDS if k not in ("raw_sha256", "updated_at", "source_url")
                ) or (manual and old["source_url"] != new["source_url"]):
                    rows[code][period] = new
                    revised += 1
                elif urls and not set(old["raw_sha256"].split()).issubset(archived):
                    # A checkout can include the public CSV without its local raw archive.
                    rows[code][period] = {**new, "updated_at": old["updated_at"]}
            state[code] = {"last_full": today.isoformat() if full else last, "last_check": stamp}
            logging.info("%s %s–%s: %s changed, %s available", code, start, today.year,
                         revised, len(rows[code]))
        save_csv(output, FIELDS, (rows[c][p] for c in sorted(rows) for p in sorted(rows[c])))
        summary = [coverage(s, rows[s["code"]], today) for s, _ in adapters]
        save_csv(processed / "macro_coverage.csv", summary[0].keys(), sorted(summary, key=lambda r: r["code"]))
        if any(s["code"] == "sbv_refinancing_rate_event" for s, _ in adapters):
            intervals = list(official.policy_intervals())
            save_csv(processed / "policy_rate_intervals.csv", intervals[0].keys(), intervals)
        write_json(state_file, state)
        return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("backfill", "update", "daily"))
    parser.add_argument("--data-dir", type=Path, default=DATA)
    parser.add_argument("--reports", action="store_true", help="Also update the report archive")
    parser.add_argument("--azure", choices=("plan", "push"), help="Plan or sync after local collection")
    parser.add_argument("--cost-reviewed", action="store_true", help="Confirm Azure budget before push")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if args.azure and args.data_dir.resolve() != DATA:
        parser.error("Azure sync reads the repository dataset. Omit --azure for an alternate data directory.")
    if args.azure == "push" and not args.cost_reviewed:
        parser.error("Azure push requires --cost-reviewed after reviewing the budget and plan")
    options = ["--data-dir", str(args.data_dir.resolve())]
    if args.reports:
        options.append("--reports")
    if args.azure:
        options.extend(["--azure", args.azure])
    if args.cost_reviewed:
        options.append("--cost-reviewed")
    if args.mode != "daily":
        failed = bool(run(args.mode, args.data_dir))
        if args.reports:
            result = subprocess.run([sys.executable, "-m", "src.data_collection.report_archive",
                                     args.mode, "--data-dir", str(args.data_dir.resolve())], cwd=DATA.parent)
            failed |= bool(result.returncode)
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
            result = subprocess.run(
                [sys.executable, "-m", "src.data_collection.macro_collector", "update",
                 *options],
                cwd=DATA.parent, check=False,
            )
            if result.returncode:
                logging.warning("Daily update returned exit code %d", result.returncode)
            now = datetime.now(timezone(timedelta(hours=7)))
            next_run = now.replace(hour=8, minute=0, second=0, microsecond=0)
            if next_run <= now:
                next_run += timedelta(days=1)
            logging.info("Next local update: %s", next_run.isoformat())
            time.sleep((next_run - now).total_seconds())
        except KeyboardInterrupt:
            return 0


if __name__ == "__main__":
    raise SystemExit(main())
