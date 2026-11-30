"""Bounded research downloads through the SBV portal's public JSON export form."""
import argparse
import calendar
import hashlib
import json
import math
import re
import tempfile
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from .macro_collector import DATA
from .macro_http import atomic_write, write_json, writer_lock

URL = "https://data.sbv.gov.vn/category/detail/1"
VERSION = "sbv-export-2"
ACCESS_STATES = {"ALLOWED", "RESEARCH_ONLY", "UNVERIFIED", "PROHIBITED", "BLOCKED_BY_SOURCE"}
CORE = {"BAS_DAY", "VND_CTRL_FX_AMT", "STMT_APPL_STRT_DT", "STMT_APPL_END_DT",
        "STMT_STS_NUM", "STMT_VER_NUM", "DATA_LST_MOD_TM"}
MAX_DAYS = 31  # Local PoC batch limit
MAX_BYTES = 8 * 1024 * 1024
# The project owner approved this exact public UI workflow for private local research.
# This is an execution decision and does not change any publisher grant.
LOCAL_HISTORY_DATASETS = {1, 404, 403, 382, 354, 353, 363, 23}
HISTORY_WINDOW_DAYS = 366


class SourceDenied(PermissionError):
    """Only an observed restriction from the publisher should suspend future requests."""


class NoDataInRange(Exception):
    """The download action displayed an explicit no-data notice, without a file."""


def rights():
    return json.loads((DATA / "metadata/source_review.json").read_text("utf8"))["sbv_public_export"]


def require_local_grants(grants, dataset_id, purpose, *, research, project_authorized=False):
    if purpose not in {"small_scale_research", "historical_backfill", "periodic_automated_download"}:
        raise ValueError("Unknown download purpose")
    accepted = {"ALLOWED", "RESEARCH_ONLY"} if research else {"ALLOWED"}
    if research and grants.get("small_scale_research", {}).get("status") in {"PROHIBITED", "BLOCKED_BY_SOURCE"}:
        raise PermissionError(f"LOCAL_GATE_BLOCKED: dataset {dataset_id}, local research restricted")
    for action in (purpose, "local_storage"):
        grant = grants.get(action, {})
        if (project_authorized and research and dataset_id in LOCAL_HISTORY_DATASETS
                and action == purpose == "historical_backfill" and grant.get("status") == "UNVERIFIED"
                and grant.get("evidence")):
            continue
        if grant.get("status") not in accepted or not grant.get("evidence"):
            raise PermissionError(f"LOCAL_GATE_BLOCKED: dataset {dataset_id}, {action}={grant.get('status','UNVERIFIED')}")


def require_access(review, dataset_id=1, *, research=False, purpose=None):
    url = f"https://data.sbv.gov.vn/category/detail/{dataset_id}"
    access = review.get("automated_ui_access", "UNVERIFIED")
    if review.get("datasets", {}).get(str(dataset_id)) != url or access not in ACCESS_STATES:
        raise PermissionError(f"LOCAL_GATE_BLOCKED: dataset {dataset_id}, unreviewed download channel")
    if access in {"PROHIBITED", "BLOCKED_BY_SOURCE"}:
        raise PermissionError(f"LOCAL_GATE_BLOCKED: dataset {dataset_id}, channel={access}")
    per_id = review.get("dataset_reviews", {})
    if purpose is not None and not per_id:
        raise PermissionError("LOCAL_GATE_BLOCKED: purpose-specific dataset review unavailable")
    purpose = purpose or ("small_scale_research" if research else "periodic_automated_download")
    if per_id:
        grants = per_id.get(str(dataset_id), {}).get("purposes", {})
        require_local_grants(grants, dataset_id, purpose, research=research,
                             project_authorized=research and purpose == "historical_backfill")
        return url
    if (access not in ("ALLOWED", "RESEARCH_ONLY") or not review.get("automated_ui_evidence")
            or (not research and (access != "ALLOWED" or review.get("production_ui_access") != "ALLOWED"))):
        raise PermissionError(f"LOCAL_GATE_BLOCKED: dataset {dataset_id}, access={access}, research={research}")
    return url


def check_range(start, end, max_days=MAX_DAYS):
    if not 0 <= (end - start).days < max_days:
        raise ValueError(f"Specify an inclusive window of 1 to {max_days} days")


def pending_history_windows(folder, state, start, end):
    """Download each unattempted window once. Receipt coverage is distinct from validated economic coverage."""
    from .sbv_ledger import merged_windows
    clipped = {(date.fromisoformat(r["start"]), date.fromisoformat(r["end"]))
               for r in state["receipts"] if r["status"] == "POSSIBLE_EXPORT_LIMIT"}
    notices = folder / "public_no_data.json"
    seen = [(date.fromisoformat(r["start"]), date.fromisoformat(r["end"])) for r in state["receipts"]
            if r["status"] != "POSSIBLE_EXPORT_LIMIT"]
    today = datetime.now(timezone(timedelta(hours=7))).date()
    for r in json.loads(notices.read_bytes()) if notices.exists() else []:
        if r["status"] == "PORTAL_NO_DATA" and (date.fromisoformat(r["end"]) < today - timedelta(days=60)
                                                or r["checked_at"][:10] == today.isoformat()):
            seen.append((date.fromisoformat(r["start"]), date.fromisoformat(r["end"])))
    remaining = []

    def append_available_window(lo, hi):
        if (lo, hi) not in clipped:
            remaining.append((lo, hi))
        elif lo < hi:
            # A shorter range is offered by the same public date filter.
            middle = lo + (hi - lo) // 2
            append_available_window(lo, middle)
            append_available_window(middle + timedelta(days=1), hi)
        # A capped single day stays unresolved for the checkpoint.

    cursor = start
    for lo, hi in merged_windows(seen) + [(end + timedelta(days=1), end)]:
        if cursor > end:
            break
        last = min(end, lo - timedelta(days=1))
        while cursor <= last:
            if folder.name == "404":
                stop = min(last, date(cursor.year, cursor.month, calendar.monthrange(cursor.year, cursor.month)[1]))
            else:
                stop = min(last, date(cursor.year, 12, 31))
            append_available_window(cursor, stop)
            cursor = stop + timedelta(days=1)
        cursor = max(cursor, hi + timedelta(days=1))
    # The latest substantial window first, then short edges (including holidays).
    return sorted(remaining, key=lambda w: ((w[1]-w[0]).days >= 7, w[1]), reverse=True)


def choose_day(dialog, day):
    pattern = re.compile(rf"^0?{day.day} tháng 0?{day.month}, {day.year}$", re.I)
    target = dialog.get_by_role("button", name=pattern)
    first = dialog.get_by_role("gridcell").get_by_role("button").first
    first.wait_for()
    label = first.get_attribute("aria-label") or ""
    current = re.fullmatch(r"\d{1,2} tháng (\d{1,2}), (\d{4})", label, re.I)
    if not current:
        raise ValueError(f"Unrecognized calendar label: {label!r}")
    offset = 12 * (day.year - int(current[2])) + day.month - int(current[1])
    toggle = dialog.locator("button.mat-calendar-period-button")
    if abs(offset) > 5 and toggle.count():
        toggle.click()
        years = dialog.locator("mat-multi-year-view")
        years.wait_for()
        year = years.get_by_role("button", name=str(day.year), exact=True)
        for _ in range(2):
            if year.count():
                break
            direction = "previous" if day.year < int(current[2]) else "next"
            dialog.locator(f"button.mat-calendar-{direction}-button").click()
        year.click()
        months = dialog.locator("mat-year-view").get_by_role("gridcell").get_by_role("button")
        months.first.wait_for()
        if months.count() != 12:
            raise ValueError("Unexpected public month selector")
        months.nth(day.month - 1).click()
        target.click()
        return
    direction = "previous" if offset < 0 else "next"
    for _ in range(abs(offset)):
        old = first.get_attribute("aria-label")
        dialog.locator(f"button.mat-calendar-{direction}-button").click()
        dialog.get_by_role("button", name=old, exact=True).wait_for(state="detached")
    target.click()


def download_form(page, start, end, check_access=None):
    """Use only visible controls. Caller has opened and checked the dataset page."""
    page.get_by_role("tab", name="Tải xuống dữ liệu", exact=True).click()
    page.get_by_role("button", name="Mở lịch", exact=True).click()
    dialog = page.get_by_role("dialog")
    choose_day(dialog, start)
    choose_day(dialog, end)
    for name, expected in (("Ngày bắt đầu", start), ("Ngày kết thúc", end)):
        chosen = page.get_by_role("textbox", name=name, exact=True).input_value()
        if datetime.strptime(chosen, "%d/%m/%Y").date() != expected:
            raise ValueError("Portal did not select the requested date range")
    article = page.get_by_role("article").filter(has_text=re.compile("JSON", re.I))
    if check_access:
        check_access()
    from playwright.sync_api import TimeoutError as BrowserTimeout
    notices = page.locator('[role="alert"], [role="status"], mat-snack-bar-container, .p-toast-message, .toast-message, [class*="snackbar"], [class*="toast"]')
    before = set(notices.all_inner_texts())
    no_data = re.compile(r"(?:không (?:có|tìm thấy) (?:bản ghi|dữ liệu)|no (?:data|records) (?:found|available))", re.I)
    empty_message = page.get_by_text(no_data).filter(visible=True)
    prior_text = set(empty_message.all_inner_texts())
    messages = []
    ready = []
    def on_download(download):
        ready.append(download)
    page.on("download", on_download)
    try:
        article.get_by_role("button", name="Tải xuống", exact=True).click()
        deadline = time.monotonic() + 30
        while not ready and time.monotonic() < deadline:
            if check_access:
                check_access()
            messages = list(dict.fromkeys(t.strip() for t in notices.all_inner_texts() if t.strip() and t not in before))
            explicit = [t.strip() for t in empty_message.all_inner_texts() if t not in prior_text]
            for notice in messages + explicit:
                if no_data.search(notice):
                    raise NoDataInRange(notice[:512])
            page.wait_for_timeout(350)
    finally:
        page.remove_listener("download", on_download)
    if not ready:
        raise BrowserTimeout("Public export returned no file in 30s. Visible notices: " + repr(messages[:3]))
    download = ready[0]
    filename = download.suggested_filename
    if not filename.lower().endswith(".json") or "/" in filename or "\\" in filename:
        raise ValueError("Unexpected export filename")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "download.json"
        download.save_as(path)
        if not 0 < path.stat().st_size <= MAX_BYTES:
            raise ValueError("Empty file or export exceeds the local size limit")
        return path.read_bytes(), filename


@contextmanager
def public_download_session(dataset_id, research, purpose):
    review = rights()
    purpose = purpose or ("small_scale_research" if research else "periodic_automated_download")
    url = require_access(review, dataset_id, research=research, purpose=purpose)
    from playwright.sync_api import Error, sync_playwright
    with sync_playwright() as browser_api:
        browser = browser_api.chromium.launch(headless=True)
        page = browser.new_page(locale="vi-VN", accept_downloads=True)
        page.set_default_timeout(15000)
        denied = []
        page.on("response", lambda r: denied.append(r.status) if
                urlsplit(r.url).hostname == "data.sbv.gov.vn" and r.status in (401, 403, 429) else None)
        def check_access():
            if denied:
                raise SourceDenied(f"BLOCKED_BY_SOURCE: HTTP {denied[0]}")
            challenge = re.compile(r"^(xác minh bạn là con người|verify you are human|captcha)$", re.I)
            if (page.locator('input[type=password]:visible, iframe[title*="captcha" i]:visible').count()
                    or page.get_by_text(challenge).first.is_visible()
                    or re.search(r"/(?:login|sign-in|dang-nhap)(?:/|$)", urlsplit(page.url).path, re.I)):
                raise SourceDenied("BLOCKED_BY_SOURCE: login or challenge")

        try:
            response = page.goto(url, wait_until="domcontentloaded", timeout=30000)
            check_access()
            if not response or not response.ok or page.url != url:
                raise RuntimeError(f"Dataset page unavailable or redirected: HTTP {response.status if response else 'unknown'}")
            if dataset_id == 1:
                page.get_by_role("heading", name="Tỷ giá trung tâm", exact=True).wait_for()
            page.get_by_role("link", name="Dữ liệu mở", exact=True).wait_for()
            page.get_by_text(review["portal_licence_field"], exact=True).first.wait_for()
            check_access()
            def download(start, end):
                check_access()
                try:
                    result = download_form(page, start, end, check_access)
                except NoDataInRange:
                    # A sticky no-data toast can conceal the next identical message.
                    page.reload(wait_until="domcontentloaded", timeout=30000)
                    check_access()
                    raise
                check_access()
                return result
            yield download
        except Error as exc:
            check_access()
            raise RuntimeError(f"UI_OR_DOWNLOAD_FAILED: {exc}") from exc


def fetch(start, end, dataset_id=1, *, research=False, purpose=None):
    check_range(start, end, HISTORY_WINDOW_DAYS if research and purpose == "historical_backfill" else MAX_DAYS)
    with public_download_session(dataset_id, research, purpose) as download:
        return download(start, end)


def day_field(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{8}", value):
        raise ValueError("Unexpected source date")
    return datetime.strptime(value, "%Y%m%d").date()


def parse(payload, start, end):
    records = json.loads(payload.decode("utf-8-sig"))
    if not isinstance(records, list):
        raise ValueError("Expected exported JSON array")
    keys = set()
    values = []
    for row in records:
        if not isinstance(row, dict) or not CORE <= row.keys():
            raise ValueError("Required dataset 1 fields absent")
        keys.update(row)
        day = day_field(row["BAS_DAY"])
        value = row["VND_CTRL_FX_AMT"]
        if (type(value) not in (int, float) or not math.isfinite(value) or value <= 0
                or not start <= day <= end):
            raise ValueError("Invalid rate or reference day outside download window")
        effective = [day_field(row[k]) if row[k] else None
                     for k in ("STMT_APPL_STRT_DT", "STMT_APPL_END_DT")]
        if all(effective) and effective[0] > effective[1]:
            raise ValueError("Effective dates out of order")
        values.append((day.isoformat(), value))
    return sorted(keys), values


def read_checkpoint(folder):
    path = folder / "checkpoint.json"
    return json.loads(path.read_text("utf8")) if path.exists() else {
        "dataset_id": 1, "source_url": URL, "receipts": [], "candidates": {}, "review": {}}


def update_window(state, end):
    if not state["receipts"]:
        raise ValueError("Run a dated backfill first")
    # Continue scanning even across long publication gaps. Recheck the last seven
    # days of a successful export; a failed request never advances this cursor.
    through = max(date.fromisoformat(r["end"]) for r in state["receipts"])
    if end < through:
        raise ValueError("Use backfill to revisit a historical window")
    start = through - timedelta(days=6)
    return start, min(end, start + timedelta(days=MAX_DAYS - 1))


def rebuild(folder, receipts):
    """Replay original bytes, retaining every conflicting version and its row locator."""
    by_day = {}
    for receipt in receipts:
        if (receipt["dataset_id"], receipt["source_url"], receipt["source_format"]) != (1, URL, "JSON"):
            raise ValueError("Receipt is not an official dataset 1 JSON export")
        sha = receipt["sha256"]
        if not re.fullmatch(r"[a-f0-9]{64}", sha):
            raise ValueError("Invalid object hash")
        payload = (folder / "objects" / f"{sha}.json").read_bytes()
        if hashlib.sha256(payload).hexdigest() != sha:
            raise ValueError("Raw checksum mismatch")
        start, end = (date.fromisoformat(receipt[k]) for k in ("start", "end"))
        check_range(start, end)
        keys, values = parse(payload, start, end)
        if (receipt["schema"], receipt["raw_count"], receipt["structurally_valid_rows"]) != (
                keys, len(values), len(values)):
            raise ValueError("Receipt schema or count differs from raw")
        for i, (day, value) in enumerate(values, 1):
            refs = by_day.setdefault(day, {})
            refs[(sha, i)] = {"value": value, "sha256": sha, "row": i}
    candidates, review = {}, {}
    for day, refs in sorted(by_day.items()):
        rows = list(refs.values())
        if len({r["value"] for r in rows}) == 1:
            candidates[day] = {"vnd_per_usd": rows[0]["value"], "evidence": rows}
        else:
            review[day] = rows
    return candidates, review


def record(folder, start, end, payload, filename, stamp, *, replay=False, version=VERSION):
    """Called under writer lock. Atomically commit the receipt and replayed candidate index."""
    check_range(start, end)
    schema, values = parse(payload, start, end)
    sha = hashlib.sha256(payload).hexdigest()
    object_path = folder / "objects" / f"{sha}.json"
    if not object_path.exists():
        atomic_write(object_path, payload)
    state = read_checkpoint(folder)
    receipt = dict(dataset_id=1, source_url=URL, source_format="JSON", sha256=sha,
                   start=start.isoformat(), end=end.isoformat(), downloaded_at=stamp,
                   original_filename=filename, schema=schema, raw_count=len(values),
                   structurally_valid_rows=len(values), collector_version=version)
    # An empty export is evidence of the response, never a replacement for past observations.
    known = any(all(r[k] == receipt[k] for k in ("start", "end", "sha256")) for r in state["receipts"])
    if not known:
        state["receipts"].append(receipt)
    candidates, review = rebuild(folder, state["receipts"])
    new = len(candidates.keys() - state["candidates"].keys())
    outcome = ("REVIEW_REQUIRED" if review != state["review"] else "UPDATED" if new else "NO_NEW_DATA")
    if replay and known and (state["candidates"], state["review"]) != (candidates, review):
        raise ValueError("Stored research index differs from replay of original exports")
    state.update(candidates=candidates, review=review)
    if not (replay and known):
        state.update(last_fetch=stamp, last_result=outcome)
    for r in state["receipts"]:
        r["validated_candidate_days"] = sum(1 for entry in candidates.values()
            if any(item["sha256"] == r["sha256"] for item in entry["evidence"]))
    write_json(folder / "checkpoint.json", state)
    return {"result": outcome, "new_days": new, "candidate_days": len(candidates),
            "conflicting_days": len(review), "rows": len(values), "sha256": sha}


def assess_capture(folder, receipt, *, replay=False):
    dataset_id = receipt["dataset_id"]
    sha = receipt["sha256"]
    if (not re.fullmatch("[0-9a-f]{64}", sha) or receipt["source_url"] !=
            f"https://data.sbv.gov.vn/category/detail/{dataset_id}" or str(dataset_id) != folder.name
            or receipt["usage"] != "local_research" or receipt["source_format"] != "JSON"):
        raise ValueError("Research receipt identity mismatch")
    start, end = (date.fromisoformat(receipt[key]) for key in ("start", "end"))
    if not 0 <= (end - start).days < 14:
        raise ValueError("Invalid research window")
    payload = (folder / "objects" / f"{sha}.json").read_bytes()
    if hashlib.sha256(payload).hexdigest() != sha or len(payload) != receipt["bytes"]:
        raise ValueError("Research object checksum/size mismatch")
    if dataset_id == 1:
        return record(folder, start, end, payload, receipt["original_filename"], receipt["downloaded_at"],
                      replay=replay, version=receipt["collector_version"])
    from .sbv_export_sample import inspect_sample
    summary = inspect_sample(dataset_id, payload)
    write_json(folder / "assessments" / f"{sha}.json", summary)
    return {k: v for k, v in summary.items() if k not in ("schema", "fields", "observations", "conflicts", "review", "notes")}


def capture(folder, dataset_id, start, end, purpose):
    from .sbv_ledger import publish
    research = folder.parent.name == "research"
    is_local_history = research and purpose == "historical_backfill"
    check_range(start, end, HISTORY_WINDOW_DAYS if is_local_history else 14)
    payload, name = fetch(start, end, dataset_id, research=research, purpose=purpose)
    receipt, object_path = store_download(folder, dataset_id, start, end, payload, name, purpose)
    sha = receipt["sha256"]
    ledger = publish(folder)
    receipt_status = next(r["status"] for r in json.loads((folder / "ledger.json").read_bytes())["receipts"]
                          if (r["sha256"],r["start"],r["end"]) == (sha,str(start),str(end)))
    inspectable = receipt_status in ("CAPTURED", "EMPTY_EXPORT") or (
        dataset_id != 1 and receipt_status == "FILTER_DAY_UNVERIFIED")
    result = assess_capture(folder, receipt) if purpose == "small_scale_research" and inspectable else {}
    return {**result, "receipt_status":receipt_status,"ledger_result": ledger["result"], "observation_count": ledger["observation_count"],
            "review_count": ledger["review_count"], "sha256": sha, "raw_path": str(object_path)}


def store_download(folder, dataset_id, start, end, payload, name, purpose):
    research = folder.parent.name == "research"
    is_local_history = research and purpose == "historical_backfill"
    sha = hashlib.sha256(payload).hexdigest()
    object_path = folder / "objects" / f"{sha}.json"
    if not object_path.exists():
        atomic_write(object_path, payload)
    elif hashlib.sha256(object_path.read_bytes()).hexdigest() != sha:
        raise ValueError("Existing SBV original differs from its checksum")
    receipt = dict(dataset_id=dataset_id, source_url=f"https://data.sbv.gov.vn/category/detail/{dataset_id}",
                   start=start.isoformat(), end=end.isoformat(), source_format="JSON", bytes=len(payload),
                   original_filename=name, downloaded_at=datetime.now(timezone.utc).isoformat(), purpose=purpose,
                   sha256=sha, collector_version=VERSION, usage="local_research" if research else "local_staging")
    if is_local_history:
        receipt["execution_basis"] = "project_owner_public_ui_local_research"
    # Retain a completed download even if the publisher changes the schema.
    path = folder / "receipts" / f"{start}_{end}_{sha}.json"
    if path.exists():
        receipt = json.loads(path.read_text("utf8"))
    else:
        write_json(path, receipt)
    return receipt, object_path


def save_no_data(folder, dataset_id, window, message):
    path = folder / "public_no_data.json"
    notices = json.loads(path.read_bytes()) if path.exists() else []
    notices.append(dict(dataset_id=dataset_id, source_url=f"https://data.sbv.gov.vn/category/detail/{dataset_id}",
                        start=str(window[0]), end=str(window[1]), message=str(message),
                        status="PORTAL_NO_DATA", checked_at=datetime.now(timezone(timedelta(hours=7))).isoformat()))
    write_json(path, notices)


def interbank_history(folder, state, start, end):
    """One public session, one download at a time. Each receipt survives interruption."""
    from .sbv_ledger import CODES, CONTEXT, FILTER_DAY, publish
    from .sbv_export_sample import _day
    status_path = folder / "backfill_status.json"
    prior = json.loads(status_path.read_bytes()) if status_path.exists() else {}
    if prior.get("state") == "BLOCKED_BY_SOURCE":
        raise SourceDenied("BLOCKED_BY_SOURCE: previous denial requires review")
    scope = {"scope":[str(start),str(end)]}
    def checkpoint(status, **details):
        write_json(status_path, {**scope, "state":status, "updated_at":datetime.now(timezone.utc).isoformat(), **details})
    def pending():
        return pending_history_windows(folder, state, start, end)
    windows = pending()
    if windows:
        try:
            with public_download_session(404, True, "historical_backfill") as download:
                while windows:
                    lo,hi = windows[0]
                    checkpoint("RUNNING", current_window=[str(lo),str(hi)], pending_windows=len(windows))
                    print(f"404 {lo}..{hi}", flush=True)
                    try:
                        payload, name = download(lo, hi)
                    except NoDataInRange as exc:
                        save_no_data(folder,404,(lo,hi),exc)
                        print("PORTAL_NO_DATA",flush=True)
                    else:
                        rec,_ = store_download(folder, 404, lo, hi, payload, name, "historical_backfill")
                        rows = json.loads(payload.decode("utf-8-sig"))
                        required = CONTEXT[404] | CODES[404].keys()
                        if not isinstance(rows,list) or any(not isinstance(r,dict) or not required <= r.keys() for r in rows):
                            raise ValueError("SCHEMA_CHANGED: original and receipt retained")
                        days = [_day(r[FILTER_DAY[404]]) for r in rows]
                        outside = any(not str(lo)<=day<=str(hi) for day in days)
                        status = ("POSSIBLE_EXPORT_LIMIT" if len(rows)==1000 else
                                  "FILTER_DAY_UNVERIFIED" if outside else "CAPTURED" if rows else "EMPTY_EXPORT")
                        state["receipts"].append({**rec, "raw_count":len(rows), "status":status})
                        print(status, len(rows), min(days,default=''), max(days,default=''), rec["sha256"],flush=True)
                    windows = pending()
                    if windows:
                        time.sleep(3)
        except SourceDenied as exc:
            checkpoint("BLOCKED_BY_SOURCE", message=str(exc))
            raise
        except (ValueError, RuntimeError, OSError) as exc:
            checkpoint("INTERRUPTED", message=str(exc))
            raise
    singles = sorted({r["start"] for r in state["receipts"] if r["status"]=="POSSIBLE_EXPORT_LIMIT"
                      and r["start"]==r["end"] and str(start)<=r["start"]<=str(end)})
    summary = publish(folder)
    checkpoint("SOURCE_LIMIT_ON_SINGLE_DAY" if singles else "QUERY_WINDOWS_COMPLETED",
               unresolved_capped_dates=singles, observations=summary["observation_count"],
               review_items=summary["review_count"])
    print("Research query windows processed", summary["observation_count"], "observations;", len(singles), "capped days")


def scheduled_updates(data, now):
    """One sequential pass for a running local scheduler. Never initializes historical coverage."""
    from . import sbv_ledger
    purpose = "periodic_automated_download"
    policy = rights()
    results = {}
    base = data / "raw/sbv_exports/staging"
    for ds in sorted(sbv_ledger.CODES):
        try:
            require_access(policy, ds, purpose=purpose)
        except PermissionError:
            results[ds] = "BLOCKED"
            continue
        folder = base / str(ds)
        if not (folder / "ledger.json").exists():
            results[ds] = "BACKFILL_REQUIRED"
            continue
        with writer_lock(base / "writer.lock"):
            path = folder / "poll.json"
            prior = json.loads(path.read_bytes()) if path.is_file() else {}
            if prior.get("source_denied"):
                results[ds] = "BLOCKED_BY_SOURCE"
                break
            if prior.get("next_check") and now < datetime.fromisoformat(prior["next_check"]):
                results[ds] = "NOT_DUE"
                continue
            # For monthly/quarterly releases, check more often near +45 days.
            reference = now.date().replace(day=1) - timedelta(days=1)
            base_month = reference.replace(day=1) - timedelta(days=1)
            near_release = abs((now.date() - base_month).days - 45) <= 5
            if ds == 363:
                near_release = near_release and base_month.month in (3, 6, 9, 12)
            delay = timedelta(days=1 if near_release or ds in (1,403,404) else 7)
            if ds in (1,404) and now.weekday() >= 5:
                results[ds] = "NOT_DUE"
                continue
            try:
                state = sbv_ledger.build(folder)
                if not state["windows"]:
                    results[ds] = "BACKFILL_REQUIRED"
                    continue
                start = date.fromisoformat(state["windows"][0][0])
                window = sbv_ledger.plan_window(state, start, now.date())
                result = capture(folder, ds, *window, purpose)
                status = result["ledger_result"]
                if result["receipt_status"] not in ("CAPTURED","EMPTY_EXPORT"):
                    status = result["receipt_status"]
                prior["last_successful_fetch"] = now.isoformat()
                if result["receipt_status"] in ("CAPTURED", "EMPTY_EXPORT"):
                    prior.update(last_successful_validation=now.isoformat(), failures=0)
                if status == "UPDATED":
                    prior["last_change"] = now.isoformat()
            except SourceDenied:
                prior["source_denied"] = True
                status = "BLOCKED_BY_SOURCE"
            except (ValueError, OSError, RuntimeError):
                status = "FAILED"
            if status in ("FAILED", "SCHEMA_CHANGED", "FILTER_DAY_UNVERIFIED"):
                prior["failures"] = prior.get("failures", 0) + 1
                delay = max(delay, timedelta(days=2 ** min(prior["failures"] - 1, 3)))
            # No immediate retries. A refusal suspends polling pending review.
            results[ds] = status
            write_json(path, {**prior, "last_attempt":now.isoformat(), "result":status,
                              "next_check":(now + delay).isoformat()})
            if prior.get("source_denied"):
                break
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("status", "poc", "replay", "backfill", "update", "verify"))
    parser.add_argument("--dataset", type=int, default=1)
    parser.add_argument("--start", type=date.fromisoformat)
    parser.add_argument("--end", type=date.fromisoformat)
    parser.add_argument("--data-dir", type=Path, default=DATA)
    parser.add_argument("--local-research", action="store_true",
                        help="Use the approved public download UI for local historical research; keep originals in the research archive")
    args = parser.parse_args()
    if args.local_research and args.mode != "backfill":
        parser.error("--local-research is available for backfill")
    base = args.data_dir / "raw/sbv_exports"
    folder = base / "research" / str(args.dataset)
    if args.mode == "status":
        policy = rights()
        access = policy["automated_ui_access"] if str(args.dataset) in policy["datasets"] else "UNVERIFIED"
        grants = policy.get("dataset_reviews", {}).get(str(args.dataset), {}).get("purposes", {})
        print(json.dumps({"dataset": args.dataset, "automated_ui_access": access,
                          "production_access": grants.get("periodic_automated_download",{}).get("status","UNVERIFIED"),
                          "purposes":{k:v["status"] for k,v in grants.items()},
                          "research_receipts": len(list((folder / "receipts").glob("*.json")))}, ensure_ascii=False))
        return
    if args.mode in ("poc", "replay"):
        try:
            with writer_lock(base / "research/writer.lock"):
                if args.mode == "poc":
                    if not args.start or not args.end:
                        parser.error("poc requires --start and --end")
                    print(json.dumps(capture(folder, args.dataset, args.start, args.end, "small_scale_research"), ensure_ascii=True))
                else:
                    receipts = sorted((folder / "receipts").glob("*.json"))
                    if not receipts:
                        raise ValueError("No research receipts to replay")
                    from .sbv_ledger import publish
                    summary = publish(folder)
                    for receipt in json.loads((folder / "ledger.json").read_bytes())["receipts"]:
                        if receipt.get("purpose") == "historical_backfill":
                            # The ledger above verifies historical exports, including long windows.
                            continue
                        if receipt["status"] == "SCHEMA_CHANGED" or (
                                args.dataset == 1 and receipt["status"] == "FILTER_DAY_UNVERIFIED"):
                            continue
                        result = assess_capture(folder, receipt, replay=True)
                        print(json.dumps(result, ensure_ascii=True))
                    print(json.dumps({k:v for k,v in summary.items() if k != "coverage"}))
            return
        except (ValueError, OSError, RuntimeError) as exc:
            parser.exit(1, str(exc) + "\n")
    from . import sbv_ledger
    if args.dataset not in sbv_ledger.CODES:
        parser.error("Unsupported dataset")
    folder = base / ("research" if args.local_research else "staging") / str(args.dataset)
    if args.mode == "verify":
        if not (folder / "ledger.json").is_file():
            parser.exit(1, "No original exports to verify\n")
        if sbv_ledger.build(folder) != json.loads((folder / "ledger.json").read_bytes()):
            parser.exit(1, "Checkpoint differs from replay\n")
        print("Verified staging ledger")
        return
    try:
        purpose = "historical_backfill" if args.mode == "backfill" else "periodic_automated_download"
        require_access(rights(), args.dataset, research=args.local_research, purpose=purpose)
        with writer_lock(folder.parent / "writer.lock"):
            end = args.end or datetime.now(timezone(timedelta(hours=7))).date()
            state = sbv_ledger.build(folder)
            history_start = date(2015, 1, 1)
            if args.start is not None and args.start < history_start:
                parser.error("New historical collection starts on 2015-01-01")
            if args.mode == "update" and not args.start and not state["windows"]:
                parser.error("Set --start to define the coverage objective")
            start = args.start or (history_start if args.mode == "backfill" else
                                   max(history_start, date.fromisoformat(state["windows"][0][0])))
            if start > end:
                parser.error("Invalid date bounds")
            if args.local_research and args.dataset == 404:
                interbank_history(folder, state, start, end)
                return
            if args.local_research:
                windows = pending_history_windows(folder, state, start, end)
            else:
                window = sbv_ledger.plan_window(state, start, end, overlap_days=0 if args.mode == "backfill" else 7)
                windows = [window] if window else []
            if not windows:
                print("NO_PENDING_RESEARCH_WINDOWS" if args.local_research else "ALREADY_COVERED")
            for index, window in enumerate(windows):
                if index:
                    time.sleep(3)
                print(f"Dataset {args.dataset}: {window[0]} to {window[1]}", flush=True)
                try:
                    result = capture(folder, args.dataset, *window, purpose)
                except NoDataInRange as exc:
                    if not args.local_research:
                        raise RuntimeError(str(exc)) from exc
                    save_no_data(folder, args.dataset, window, exc)
                    print("PORTAL_NO_DATA", str(exc), flush=True)
                    continue
                print(json.dumps(result, ensure_ascii=True), flush=True)
                if result["receipt_status"] in {"SCHEMA_CHANGED", "POSSIBLE_EXPORT_LIMIT"}:
                    parser.exit(1, f'{result["receipt_status"]}: original retained; historical collection suspended\n')
    except (ValueError, OSError, RuntimeError) as exc:
        parser.exit(1, str(exc) + "\n")


if __name__ == "__main__":
    main()
