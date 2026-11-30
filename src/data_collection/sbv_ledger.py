"""Replay official local SBV export receipts into a research/staging ledger. No network."""
import argparse
import hashlib
import json
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .macro_collector import DATA
from .macro_http import write_json, writer_lock
from .sbv_export import CORE
from .sbv_export_sample import CONTEXT, FIELDS, FREQUENCY, _amount, _day, _period

VERSION = "sbv-ledger-4"
CODES = {
    1: {"VND_CTRL_FX_AMT": "sbv_fx_central_d"},
    404: {"Lãi suất bình quân liên ngân hàng (%/năm)": "sbv_interbank_rate_d",
          "Doanh số giao dịch (tỷ đồng)": "sbv_interbank_turnover_d"},
    403: {"Mức lãi suất (%)": "sbv_policy_rate_event"},
    382: {"Số dư tổng cộng": "sbv_credit_stock_m", "Tốc độ tăng giảm tổng cộng": "sbv_credit_growth_ytd_m"},
    354: {"Số dư tiền gửi của các tổ chức kinh tế (TCKT)": "sbv_deposits_organizations_m",
          "Số dư tiền gửi của dân cư": "sbv_deposits_households_m",
          "Tốc độ tăng/giảm tiền gửi của các TCKT (%)": "sbv_deposit_growth_organizations_m",
          "Tốc độ tăng/giảm tiền gửi của dân cư (%)": "sbv_deposit_growth_households_m"},
    353: {"Số dư tổng phương tiện thanh toán": "sbv_m2_m",
          "Tốc độ tăng/giảm tổng phương tiện thanh toán (%)": "sbv_m2_growth_m"},
    363: {"Tỷ lệ nợ xấu theo quý": "sbv_npl_q"},
}
# Portal date filter and native reference period can differ (notably for credit).
FILTER_DAY = {1: "BAS_DAY", 404: "Ngày áp dụng", 403: "Ngày áp dụng", 382: "Ngày ghi dữ liệu",
              354: "bas_day", 353: "bas_day", 363: "Ngày trong tháng"}
META = {1: ("STMT_STS_NUM", "STMT_VER_NUM", "ISS_DOC_INFO", "ISS_DOC_DT",
            "STMT_APPL_STRT_DT", "STMT_APPL_END_DT", "DATA_LST_MOD_TM"),
        403: ("Văn bản quyết định",), 404: ("Số phiên bản", "Ngày giờ cập nhật gần nhất"),
        382: ("Tiêu đề bản ghi",), 354: ("stmt_sts_num", "stmt_ver_num", "stmt_updt_dt"),
        353: ("stmt_sts_num", "stmt_ver_num", "stmt_updt_dt"), 363: ("Quý nợ xấu",)}
ONE_DAY = timedelta(days=1)


def merged_windows(windows):
    merged = []
    for start, end in sorted(windows):
        if merged and start <= merged[-1][1] + ONE_DAY:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return merged


def plan_window(state, start, end, *, overlap_days=7, max_days=14):
    """Scan actual gaps, including an optional overlap. No cursor implies prior coverage."""
    if start > end or not 0 <= overlap_days < max_days:
        raise ValueError("Invalid date bounds, overlap or window size")
    cursor = start
    for lo, hi in state.get("windows", []):
        lo, hi = date.fromisoformat(lo), date.fromisoformat(hi)
        if lo > cursor:
            break
        cursor = max(cursor, hi + ONE_DAY)
    if cursor > end:
        return (max(start, end - (overlap_days - 1) * ONE_DAY), end) if overlap_days else None
    lo = max(start, cursor - overlap_days * ONE_DAY)
    hi = min(end, lo + (max_days - 1) * ONE_DAY)
    for known_start, _ in state.get("windows", []):
        known_start = date.fromisoformat(known_start)
        if cursor < known_start <= hi:
            hi = known_start - ONE_DAY
            break
    return lo, hi


def _read_capture(folder, path, ds):
    rec = json.loads(path.read_bytes())
    sha = rec.get("sha256", "")
    scope = {"research": "local_research", "staging": "local_staging"}.get(folder.parent.name)
    expected = f"https://data.sbv.gov.vn/category/detail/{ds}"
    if (not scope or rec.get("usage") != scope or rec.get("dataset_id") != ds
            or rec.get("source_url") != expected or rec.get("source_format") != "JSON"
            or not re.fullmatch(r"[a-f0-9]{64}", sha)):
        raise ValueError(f"Untrusted receipt {path.name}")
    start, end = (date.fromisoformat(rec[k]) for k in ("start", "end"))
    local_history = (scope == "local_research" and rec.get("purpose") == "historical_backfill"
                     and rec.get("execution_basis") == "project_owner_public_ui_local_research")
    max_days = 366 if local_history else 14
    if not 0 <= (end-start).days < max_days or path.name != f"{start}_{end}_{sha}.json" or not rec.get("collector_version"):
        raise ValueError(f"Invalid receipt window or version: {path.name}")
    if not datetime.fromisoformat(rec["downloaded_at"]).tzinfo:
        raise ValueError("Download timestamp must have an offset")
    payload = (folder / "objects" / (sha + ".json")).read_bytes()
    if hashlib.sha256(payload).hexdigest() != sha or len(payload) != rec["bytes"]:
        raise ValueError(f"Original differs from receipt {path.name}")
    return rec, payload, start, end


def _regime(ds, period):
    if ds in (353, 354):
        # Monthly note gives October. The annual Yearbook's December break is
        # separate and does not establish compatibility between the two sources.
        return "sbv_monthly_since_2025_10" if period >= "2025-10" else "sbv_monthly_before_2025_10"
    return f"sbv_dataset_{ds}"


def _row_issue(ds, period, row):
    if ds == 1:
        start, end = (_day(row[k]) if row[k] else None for k in ("STMT_APPL_STRT_DT", "STMT_APPL_END_DT"))
        if not start or period < start or (end and period > end):
            return "Reference day outside documented effective interval"
    if ds == 403 and not row["Văn bản quyết định"]:
        return "Missing policy decision"
    if ds == 404 and _day(row[FILTER_DAY[ds]]) != period:
        return "Base day differs from application day"
    if ds == 404 and any(row[k] for k in ("Ký hiệu chú thích theo kỳ hạn", "Nội dung chú thích theo kỳ hạn", "Ghi chú chung")):
        return "Footnote may change the reference day or scope"
    if ds in (353, 354) and _day(row[FILTER_DAY[ds]])[:7] != period:
        return "Statement base month differs from reference title"
    if ds == 363:
        base = date.fromisoformat(_day(row[FILTER_DAY[ds]]))
        if period != f"{base.year}-Q{(base.month - 1) // 3 + 1}":
            return "Statement date differs from reference quarter"
        quarter = str(row["Quý nợ xấu"]).casefold().strip().removeprefix("quý").strip()
        qnum = {"i": "1", "ii": "2", "iii": "3", "iv": "4"}.get(quarter, quarter)
        if qnum != period[-1]:
            return "Quarter label differs from title or is missing"
    return ""


def _missing(periods, frequency):
    if frequency not in ("M", "Q"):
        return None  # Unverified business-day calendar; policy events are irregular.
    step = 1 if frequency == "M" else 3
    def month_index(p):
        return int(p[:4]) * 12 + ((int(p[-1]) - 1) * 3 if frequency == "Q" else int(p[-2:]) - 1)
    def period_name(i):
        y, m = divmod(i, 12)
        return f"{y}-Q{m // 3 + 1}" if frequency == "Q" else f"{y}-{m + 1:02}"
    return [period_name(i) for i in range(month_index(min(periods)), month_index(max(periods)), step)
            if period_name(i) not in periods]


def _derive_yoy(observations):
    stocks = {o["period"]: o for o in observations if o["code"] == "sbv_credit_stock_m"}
    derived = []
    for period, current in stocks.items():
        prior = stocks.get(f"{int(period[:4]) - 1:04}{period[4:]}")
        if (not prior or current["methodology"] != prior["methodology"] or current["unit"] != prior["unit"]
                or Decimal(prior["value"]) <= 0 or prior["scope_note"] or current["scope_note"]):
            continue
        pct = (Decimal(current["value"]) / Decimal(prior["value"]) - 1) * 100
        derived.append({**current, "code": "sbv_credit_growth_yoy_m", "unit": "% YoY",
                        "field": "100 * (stock[t] / stock[t-12] - 1)", "value": format(pct, "f"),
                        "inputs": [{"code": s["code"], "period": s["period"], "value": s["value"],
                                    "evidence": [{k: ref[k] for k in ("receipt", "sha256", "row")}
                                                 for ref in s["evidence"]]}
                                   for s in (current, prior)], "evidence": current["evidence"] + prior["evidence"]})
    return derived


def build(folder):
    folder = Path(folder)
    ds = int(folder.name)
    fields = CODES[ds]
    required = CORE if ds == 1 else CONTEXT[ds] | fields.keys()
    units = {"VND_CTRL_FX_AMT": "VND per USD"} if ds == 1 else FIELDS[ds]
    frequency = "D" if ds == 1 else FREQUENCY[ds]
    groups = defaultdict(dict)
    held, windows, receipts, review = set(), [], [], []
    metadata, scope_notes, fingerprints = {}, set(), set()
    duplicate_count = 0
    captures = defaultdict(list)
    for path in sorted((folder / "receipts").glob("*.json")):
        rec, payload, start, end = _read_capture(folder, path, ds)
        sha = rec["sha256"]
        rec = dict(rec)
        receipts.append(rec)
        try:
            rows = json.loads(payload.decode("utf-8-sig"), parse_float=Decimal)
            if not isinstance(rows, list) or any(not isinstance(r, dict) or not required <= r.keys() for r in rows):
                raise ValueError("Expected exported array with required fields")
        except (UnicodeError, ValueError) as exc:
            rec.update(status="SCHEMA_CHANGED", raw_count=None)
            review.append({"sha256": sha, "reason": str(exc)})
            continue
        rec.update(status="CAPTURED" if rows else "EMPTY_EXPORT", raw_count=len(rows))
        invalid_filter = False
        capture_keys = set()
        for index, row in enumerate(rows, 1):
            ref = {"sha256": sha, "row": index, "receipt": path.name}
            fingerprint = hashlib.sha256(json.dumps(
                row, ensure_ascii=False, sort_keys=True, default=lambda number: {"$decimal": str(number)}
            ).encode()).digest()
            duplicate_count += fingerprint in fingerprints
            fingerprints.add(fingerprint)
            try:
                period = _day(row["BAS_DAY"]) if ds == 1 else _period(ds, row)
            except ValueError as exc:
                invalid_filter = True
                review.append({**ref, "reason": str(exc), "filter_field": FILTER_DAY[ds]})
                continue
            try:
                filter_day = _day(row[FILTER_DAY[ds]])
            except ValueError:
                filter_day = ""
            outside = not start.isoformat() <= filter_day <= end.isoformat()
            if outside:
                invalid_filter = True
            ref.update(filter_day=filter_day, source_metadata={k: str(row[k]) for k in META[ds] if row.get(k) is not None})
            dim = {403: "Loại lãi suất", 404: "Kỳ hạn"}.get(ds)
            dim = " ".join(row[dim].split()) if dim and isinstance(row.get(dim), str) else ""
            if ds in (403, 404) and not dim:
                review.append({**ref, "period": period, "reason": "Missing tenor or policy rate type"})
                continue
            try:
                reason = _row_issue(ds, period, row)
            except ValueError as exc:
                reason = str(exc)
            if outside:
                # Some portal exports include prior revisions of the requested statement.
                # Keep their candidate values in conflict detection; never infer a complete window.
                ref["outside_window"] = True
            for field, code in fields.items():
                key = code, dim, _regime(ds, period), period
                capture_keys.add(key)
                metadata[key] = (field, units[field])
                if ds == 382 and row.get("Ghi chú"):
                    scope_notes.add(key)
                try:
                    value = _amount(ds, row[field])
                    if (ds == 1 and value <= 0) or (units[field] == "billion VND" and value < 0):
                        raise ValueError("Invalid rate, stock or turnover")
                except (ValueError, InvalidOperation) as exc:
                    held.add(key)
                    review.append({**ref, "period": period, "code": code, "reason": str(exc)})
                    continue
                groups[key].setdefault(value, []).append(ref)
                if outside:
                    review.append({**ref, "code":code, "period":period,
                                   "reason":"Source filter day outside requested window"})
                if reason:
                    held.add(key)
                    review.append({**ref, "code": code, "period": period, "reason": reason})
        # The portal repeatedly clipped dataset 404 to the final 1,000 rows of long windows.
        if ds == 404 and rec.get("purpose") == "historical_backfill" and len(rows) == 1000:
            rec["status"] = "POSSIBLE_EXPORT_LIMIT"
            review.append({"level":"window", "reason":"Export returned exactly 1000 rows; completeness unverified",
                           "receipt":path.name, "sha256":sha})
        elif invalid_filter:
            rec["status"] = "FILTER_DAY_UNVERIFIED"
        else:
            windows.append((start, end))
            captures[(start, end)].append((rec["downloaded_at"],sha,capture_keys))
    for versions in captures.values():
        versions.sort()
        for earlier,later in zip(versions, versions[1:]):
            for key in sorted(earlier[2] - later[2]):
                held.add(key)
                review.append(dict(code=key[0],dimension=key[1],methodology=key[2],period=key[3],
                    earlier_sha256=earlier[1],later_sha256=later[1],reason="Key absent in subsequent export of same window"))
    observations = []
    for key, variants in sorted(groups.items()):
        code, dim, method, period = key
        field, unit = metadata[key]
        entry = dict(code=code, period=period, dimension=dim, methodology=method, field=field, unit=unit)
        if len(variants) > 1:
            review.append({**entry, "reason": "CONFLICT", "variants": [
                {"value": format(v, "f"), "evidence": refs} for v, refs in sorted(variants.items())]})
        elif key not in held:
            value, evidence = next(iter(variants.items()))
            evidence = [ref for ref in evidence if not ref.get("outside_window")]
            if not evidence:
                continue
            observations.append({**entry, "value": format(value, "f"), "evidence": evidence,
                                 "scope_note": key in scope_notes})
    observations.extend(_derive_yoy(observations))
    series = defaultdict(list)
    for o in observations:
        series[(o["code"], o["dimension"], o["methodology"])].append(o)
    coverage = []
    for (code, dim, method), obs in sorted(series.items()):
        periods = {o["period"] for o in obs}
        evidence = {e["receipt"] for o in obs for e in o["evidence"]}
        checked = max(r["downloaded_at"] for r in receipts
                      if f"{r['start']}_{r['end']}_{r['sha256']}.json" in evidence)
        coverage.append(dict(code=code, dimension=dim, methodology=method, first_period=min(periods),
                             latest_period=max(periods), observation_count=len(periods), frequency=frequency,
                             missing_periods=_missing(periods, frequency), unit=obs[0]["unit"], field=obs[0]["field"],
                             calendar={"M": "month", "Q": "quarter", "D": "unverified business-day calendar",
                                       "event": "policy events"}[frequency], last_successful_fetch=checked, published_at=None))
    merged = merged_windows(windows)
    gaps = [[(left[1] + ONE_DAY).isoformat(), (right[0] - ONE_DAY).isoformat()] for left, right in zip(merged, merged[1:])]
    # These issues quarantine the series for publication, even when its research values agree.
    semantics = {1:"Statement status and version codes unverified",
                 404:"Version precedence unverified",
                 353:"Statement status and version codes unverified; October 2025 monthly break",
                 354:"Statement status and version codes unverified; October 2025 sector break"}
    if receipts and ds in semantics:
        review.append({"level":"dataset", "reason":semantics[ds],"source":receipts[0]["source_url"],
                       "receipt_hashes":sorted({r["sha256"] for r in receipts})})
    # Keep the reported values for research. A missing rate currency does not invalidate turnover.
    field_issues = {"sbv_interbank_rate_d": "Rate currency absent from the JSON",
                    "sbv_npl_q": "NPL scale and precise denominator unverified in the JSON"}
    for field, code in fields.items():
        if receipts and code in field_issues:
            review.append({"level":"field", "code":code, "field":field, "status":"REVIEW_REQUIRED",
                           "reason":field_issues[code], "source":receipts[0]["source_url"],
                           "receipt_hashes":sorted({r["sha256"] for r in receipts})})
    return dict(dataset_id=ds, version=VERSION, usage=folder.parent.name, filter_field=FILTER_DAY[ds],
                receipts=receipts, windows=[[a.isoformat(), b.isoformat()] for a,b in merged],
                window_gaps=gaps, exact_duplicate_rows=duplicate_count, observations=observations,
                review_queue=review, coverage=coverage)


def publish(folder):
    """Rebuild under the caller's writer lock. An invalid checksum never replaces a valid ledger."""
    folder = Path(folder)
    path = folder / "ledger.json"
    old = json.loads(path.read_bytes()) if path.exists() else {}
    state = build(folder)
    if not state["receipts"]:
        raise ValueError("No local SBV receipts")
    if old == state:
        outcome = "NO_NEW_DATA"
    else:
        def values(s):
            return {(o["code"], o["period"], o["dimension"], o["methodology"]):o["value"] for o in s.get("observations", [])}
        outcome = "UPDATED" if values(state) != values(old) else "NO_NEW_DATA"
        if state["review_queue"] and state["review_queue"] != old.get("review_queue"):
            outcome = "REVIEW_REQUIRED"
        write_json(path, state)
    return dict(result=outcome, observation_count=len(state["observations"]), review_count=len(state["review_queue"]),
                coverage=state["coverage"], window_gaps=state["window_gaps"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=DATA)
    parser.add_argument("--dataset", type=int, choices=sorted(CODES))
    args = parser.parse_args()
    base = args.data_dir / "raw/sbv_exports/research"
    with writer_lock(base / "writer.lock"):
        for ds in [args.dataset] if args.dataset else sorted(CODES):
            result = publish(base / str(ds))
            print(ds, json.dumps({k:v for k,v in result.items() if k != "coverage"}))


if __name__ == "__main__":
    main()
