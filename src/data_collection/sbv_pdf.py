"""Replay named open-portal research PDFs. Only SBV rate paragraphs and tables are mapped."""
import argparse
import hashlib
import json
import re
import time
from tempfile import TemporaryDirectory
from datetime import date, datetime, timezone
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from urllib.request import HTTPRedirectHandler, build_opener

from pypdf import PdfReader

from .macro_collector import DATA
from .macro_http import atomic_write, write_json, writer_lock
from .sbv_export import SourceDenied, require_local_grants

VERSION = "sbv-pdf-rates-3"
NUMBER = r"\d+(?:[,.]\d+)?"
RANGE = rf"({NUMBER})\s*[-–]\s*({NUMBER})\s*%\s*/\s*năm"
DEPOSIT = (
    ("demand_lt_1m", r"không kỳ hạn và có kỳ hạn dưới 1 tháng"),
    ("1m_lt_6m", r"từ 1 tháng đến dưới 6 tháng"),
    ("6m_12m", r"từ 6 tháng đến 12 tháng"),
    ("over_12m_24m", r"từ trên 12 tháng đến 24 tháng"),
    ("over_24m", r"(?:kỳ hạn )?trên 24 tháng"),
)


def rate(value):
    return str(Decimal(value.replace(",", ".")))


def monthly(text):
    header = re.search(r"KHÁCH HÀNG\s+THÁNG\s+(\d{1,2})/(\d{4})", text, re.I)
    if not header:
        raise ValueError("Unrecognized monthly report period")
    month = date(int(header[2]), int(header[1]), 1).isoformat()[:7]
    output = []
    # Limit scope to the domestic commercial-bank VND paragraph and its explicit endpoints.
    banks = r"(?:các )?(?:NHTM trong nước|nhóm NHTM nhà nước và nhóm NHTM cổ phần)"
    deposit = re.search(r"Lãi suất tiền gửi bằng VND bình quân của (" + banks + r")(.+?)(?:Lãi suất USD|2\. Lãi suất cho vay)", text, re.I)
    if deposit:
        for tenor, label in DEPOSIT:
            matches = list(re.finditer(RANGE + r"\s+đối với (?:tiền gửi (?:có )?)?(?:kỳ hạn )?" + label, deposit[2], re.I))
            if len(matches) == 1:
                m = matches[0]
                output.extend(bounds("deposit", tenor, m, deposit[1]))
            elif not matches:
                point = re.search(r"(?:ở mức|;|và)\s*(" + NUMBER +
                    r")\s*%\s*/\s*năm\s+đối với (?:tiền gửi (?:có )?)?(?:kỳ hạn )?" + label, deposit[2], re.I)
                if point:
                    population = "state_jointstock" if "cổ phần" in deposit[1].casefold() else "domestic"
                    output.append(dict(code=f"sbv_pdf_deposit_{population}_{tenor}_point_m",
                        frequency="M", currency="VND", scope=deposit[1], tenor=tenor, bound="point",
                        value=rate(point[1]), unit="% per year", locator=point[0]))
    loans = list(re.finditer(r"Lãi suất VND:\s*Lãi suất cho vay bình quân của (" + banks + r") đối với các khoản cho vay mới và cũ còn dư nợ ở mức\s+" + RANGE, text, re.I))
    if len(loans) == 1:
        output.extend(bounds("lending", "new_and_outstanding", loans[0], loans[0][1]))
    if not output:
        raise ValueError("Reviewed rate scope and labels absent")
    return month, output


def bounds(family, tenor, match, scope):
    lo, hi = (rate(x) for x in match.groups()[-2:])
    if Decimal(lo) > Decimal(hi):
        raise ValueError("Inverted source interval")
    population = "state_jointstock" if "cổ phần" in scope.casefold() else "domestic"
    return [dict(code=f"sbv_pdf_{family}_{population}_{tenor}_{side}_m", frequency="M", currency="VND",
                 scope=scope, tenor=tenor, bound=side, value=value,
                 unit="% per year", locator=match[0]) for side, value in (("low", lo), ("high", hi))]


def weekly(text):
    header = re.search(r"Tuần từ\s*(\d{1,2})(?:[./](\d{1,2}))?\s*[-–]\s*(\d{1,2})[./](\d{1,2})[./](\d{4})", text, re.I)
    if not header:
        raise ValueError("Unrecognized weekly reference period")
    end = date(int(header[5]), int(header[4]), int(header[3]))
    start = date(end.year, int(header[2] or header[4]), int(header[1]))
    if not 0 <= (end-start).days < 7:
        raise ValueError("Unverified weekly range")
    columns = ("overnight", "1w", "2w", "1m", "3m", "6m", "9m")
    token = rf"(?:{NUMBER}|-)"
    row = rf"((?:{token}\s+){{6}}{token})"
    m = re.search(r"Qua đêm 1 tuần 2 tuần 1 tháng 3 tháng 6 tháng 9 tháng VND " + row + r" USD " + row + r"(?![\d,.]|\s+\d)", text, re.I)
    if not m or "%/năm" not in text:
        raise ValueError("Unrecognized rate table, unit or tenors")
    result = []
    for currency, cells in zip(("VND", "USD"), m.groups()):
        for tenor, cell in zip(columns, cells.split(), strict=True):
            if cell != "-":
                result.append(dict(code=f"sbv_pdf_interbank_{currency.lower()}_{tenor}_w",
                    frequency="W", scope="weekly interbank transactions", currency=currency,
                    tenor=tenor, value=rate(cell), unit="% per year", start=start.isoformat(),
                    locator=f"Weekly average interest rate table; {currency}/{tenor}"))
    return end.isoformat(), result


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def monthly_access(purpose):
    """Check the intended download and local storage before touching the public portal."""
    policy = json.loads((DATA / "metadata/source_review.json").read_bytes())["sbv_periodic_pdf"]
    review = policy["dataset_reviews"]["23"]
    if review.get("source_url") != "https://data.sbv.gov.vn/category/detail/23" or (
            policy.get("automated_ui_access") in {"PROHIBITED", "BLOCKED_BY_SOURCE"}):
        raise PermissionError("LOCAL_GATE_BLOCKED: PDF download channel restricted or changed")
    require_local_grants(review["purposes"], 23, purpose, research=True,
                         project_authorized=purpose == "historical_backfill")
    return review["source_url"]


def public_pdfs(data, start, end, *, single=False):
    """Walk the public monthly list once. A verified file receipt is a resumable local checkpoint."""
    if start > end or (not single and start < date(2015, 1, 1)):
        raise ValueError("Invalid monthly research window")
    purpose = "small_scale_research" if single else "historical_backfill"
    url = monthly_access(purpose)
    from playwright.sync_api import Error, sync_playwright
    home = data / "raw/sbv_pdf_research"
    listing_path = home / "public_downloads.json"
    saved = json.loads(listing_path.read_bytes()) if listing_path.exists() else {}
    by_label = {}
    for path in sorted((home / "receipts").glob("*.json")):
        item = json.loads(path.read_bytes())
        if item.get("listing"):
            by_label[item["listing"]] = item["sha256"]
    visible = downloaded = reused = 0
    unclassified = []
    with sync_playwright() as p, TemporaryDirectory() as temp:
        browser = p.chromium.launch()
        page = browser.new_page(locale="vi-VN", accept_downloads=True)
        page.set_default_timeout(15000)
        denied = []
        page.on("response", lambda r: denied.append(r.status) if r.status in (401,403,429) else None)
        def check_access():
            if denied:
                raise SourceDenied(f"BLOCKED_BY_SOURCE: HTTP {denied[0]}")
            if (page.locator('input[type=password]:visible, iframe[title*="captcha" i]:visible').count()
                    or re.search(r"/(?:login|sign-in|dang-nhap)(?:/|$)", page.url, re.I)
                    or page.get_by_text(re.compile(r"^(?:captcha|verify you are human|xác minh bạn là con người)$", re.I)).first.is_visible()):
                raise SourceDenied("BLOCKED_BY_SOURCE: login or challenge")
        try:
            response = page.goto(url, wait_until="domcontentloaded", timeout=30000)
            check_access()
            if not response or not response.ok or page.url != url:
                raise RuntimeError(f"Unexpected public portal response: {response.status if response else 'no response'}")
            page.get_by_role("link", name="Dữ liệu mở", exact=True).wait_for()
            page.get_by_role("tab", name="Tải xuống dữ liệu").click()
            items = page.get_by_role("article")
            items.first.wait_for()
            check_access()
            labels = items.all_inner_texts()
            visible = len(labels)
            selected = []
            for index, label in enumerate(labels):
                dates = re.search(r"\.pdf\s*Kỳ:\s*(\d{1,2}/\d{1,2}/\d{4})\s*[-–]\s*(\d{1,2}/\d{1,2}/\d{4})", label, re.I)
                if not dates:
                    unclassified.append(label)
                    continue
                lo, hi = (datetime.strptime(value, "%d/%m/%Y").date() for value in dates.groups())
                if hi < start or lo > end:
                    continue
                if hi < lo or (lo.year, lo.month) != (hi.year, hi.month):
                    unclassified.append(label)
                    continue
                selected.append((index, label, lo.isoformat()[:7]))
            if single and len(selected) != 1:
                raise ValueError(f"Expected one displayed monthly PDF; found {len(selected)}")
            for index, label, period in selected:
                # Distinguish visually identical listings by occurrence, including multiple versions for a month.
                key = hashlib.sha256(label.encode("utf8")).hexdigest() + "-" + str(labels[:index].count(label))
                sha = saved.get(key, {}).get("sha256") or (by_label.get(label) if labels.count(label) == 1 else None)
                if sha:
                    path = home / "objects" / (sha + ".pdf")
                    if path.exists() and hashlib.sha256(path.read_bytes()).hexdigest() == sha:
                        reused += 1
                        continue
                card = items.nth(index)
                if card.inner_text() != label:
                    raise RuntimeError("Public PDF listing changed during download")
                check_access()
                with page.expect_download(timeout=30000) as pending:
                    card.get_by_role("button", name="Tải xuống", exact=True).click()
                dest = Path(temp) / "source.pdf"
                pending.value.save_as(dest)
                check_access()
                if not 0 < dest.stat().st_size <= 8_000_000:
                    raise ValueError("Unexpected PDF download size")
                payload = dest.read_bytes()
                if not payload.startswith(b"%PDF-"):
                    raise ValueError("Invalid PDF download")
                sha = hashlib.sha256(payload).hexdigest()
                receipt = dict(dataset_id=23, period=period, sha256=sha, source_url=url,
                               listing=label, original_filename=pending.value.suggested_filename,
                               downloaded_at=datetime.now(timezone.utc).isoformat(), channel="public_download_button",
                               purpose=purpose, requested_start=start.isoformat(), requested_end=end.isoformat())
                if not single:
                    receipt["execution_basis"] = "project_owner_public_ui_local_research"
                path = home / "objects" / (sha + ".pdf")
                if not path.exists():
                    atomic_write(path, payload)
                elif hashlib.sha256(path.read_bytes()).hexdigest() != sha:
                    raise ValueError("Existing PDF checksum differs")
                receipt_path = home / "receipts" / (sha + ".json")
                if not receipt_path.exists():
                    write_json(receipt_path, receipt)
                saved[key] = receipt
                write_json(listing_path, saved)
                downloaded += 1
                print(period, sha, flush=True)
                if not single:
                    time.sleep(2)
        except Error:
            check_access()
            raise
    summary = {"dataset_id":23, "source_url":url, "requested_start":start.isoformat(),
               "requested_end":end.isoformat(), "checked_at":datetime.now(timezone.utc).isoformat(),
               "visible_cards":visible, "matching_cards":len(selected), "downloads":downloaded,
               "reused_cards":reused, "matching_months":sorted({item[2] for item in selected}),
               "unclassified_labels":unclassified}
    if not single:
        write_json(home / "listing_23.json", summary)
    return {k:v for k,v in summary.items() if k!="unclassified_labels"} | {"unclassified_cards":len(unclassified)}


def capture_month(data, period):
    day = date.fromisoformat(period + "-01")
    return public_pdfs(data, day, day, single=True)


def replay(data, *, fetch_missing=False):
    registry = json.loads((DATA / "metadata/source_review.json").read_bytes())["sbv_periodic_pdf"]
    home = data / "raw/sbv_pdf_research"
    rows, catalog, review = [], [], []
    catalog_file = home / "catalog.json"
    previous = {item["sha256"] for item in json.loads(catalog_file.read_bytes())} if catalog_file.is_file() else set()
    items = {item["sha256"]: dict(item) for item in registry["reviewed_items"]}
    for path in sorted((home / "receipts").glob("*.json")):
        item = json.loads(path.read_bytes())
        if (item["dataset_id"] != 23 or item["source_url"] != "https://data.sbv.gov.vn/category/detail/23"
                or item.get("channel") != "public_download_button" or path.stem != item["sha256"]):
            raise ValueError("Unrecognized public PDF receipt")
        identity = items.get(item["sha256"], item)
        if any(identity[k] != item[k] for k in ("dataset_id", "period", "source_url")):
            raise ValueError("PDF receipt and registered identity differ")
        items[item["sha256"]] = {**item, **identity}
    for item in sorted(items.values(), key=lambda r: (r["dataset_id"], r["period"], r["sha256"])):
        ds, sha = item["dataset_id"], item["sha256"]
        grants = registry["dataset_reviews"][str(ds)]["purposes"]
        if not all(grants[k]["status"] in ("ALLOWED","RESEARCH_ONLY") for k in ("local_storage","small_scale_research")):
            raise PermissionError("Dataset or original not cleared for local research")
        if not re.fullmatch("[a-f0-9]{64}", sha):
            raise ValueError("Invalid checksum identity")
        if "download_url" in item and not re.fullmatch(
                rf"https://data\.sbv\.gov\.vn/api-service/api/v1/datasets/{ds}/files/\d+/download\?inline=true", item["download_url"]):
            raise ValueError("Unreviewed PDF identity")
        path = home / "objects" / (sha + ".pdf")
        # Dataset 22 is archived for local replay. Dataset 404 now owns interbank collection.
        if ds == 23 and not path.is_file() and fetch_missing and "download_url" in item:
            monthly_access("small_scale_research")
            with build_opener(NoRedirect).open(item["download_url"], timeout=30) as response:
                payload = response.read(8_000_001)
            if len(payload) > 8_000_000 or hashlib.sha256(payload).hexdigest() != sha:
                raise ValueError("PDF changed. Review the revised item before ingestion.")
            atomic_write(path, payload)
        if not path.exists():
            if sha in previous:
                raise FileNotFoundError(f"Restore the previously verified PDF {sha} before replay")
            review.append({"dataset_id":ds, "period":item["period"], "sha256":sha,
                           "reason":"Original missing locally", "source_url":item["source_url"]})
            continue
        payload = path.read_bytes()
        if hashlib.sha256(payload).hexdigest() != sha:
            raise ValueError("Original PDF checksum mismatch")
        doc = {**item, "document_id":f"sbv_{ds}_{item['period']}", "rights_status":"RESEARCH_ONLY",
               "bytes":len(payload), "parser_version":VERSION}
        catalog.append(doc)
        # Accepted formats currently have reference header and source table on page 1.
        # Monthly PDFs position Vietnamese glyphs individually. Layout mode
        # preserves the words used to identify the currency, bank group and tenor.
        mode = "layout" if ds == 23 else "plain"
        try:
            from pypdf.errors import PdfReadError
            page = " ".join(PdfReader(BytesIO(payload)).pages[0].extract_text(extraction_mode=mode).split())
            period, facts = (monthly if ds == 23 else weekly)(page)
            if period != item["period"]:
                raise ValueError("Catalog and report periods differ")
            rows.extend({**doc, **fact, "page":1} for fact in facts)
            if ds == 23:
                expected = {tenor for tenor, _ in DEPOSIT} | {"new_and_outstanding"}
                missing = sorted(expected - {r["tenor"] for r in facts})
                if missing:
                    review.append({**doc, "reason":"Expected monthly labels absent or ambiguous", "tenors":missing})
        except (ValueError, IndexError, PdfReadError) as exc:
            review.append({**doc, "reason":str(exc)})
    groups = {}
    for row in rows:
        groups.setdefault((row["code"],row["period"]),[]).append(row)
    accepted = []
    for versions in groups.values():
        if len({r["value"] for r in versions}) > 1:
            review.append({"reason":"Conflicting editions", "variants":versions})
        else:
            accepted.append({**versions[0], "edition_hashes":sorted({r["sha256"] for r in versions})})
    if not catalog:
        raise FileNotFoundError("No reviewed originals available in the local PDF archive")
    write_json(catalog_file, catalog)
    write_json(home / "observations.json", accepted)
    write_json(home / "review.json", review)
    return len(catalog), len(accepted), len(review)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch-missing", action="store_true", help="Restore named, reviewed monthly PDFs (dataset 23 only)")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--sample-month", help="One unique displayed research PDF, YYYY-MM")
    action.add_argument("--backfill", action="store_true", help="Collect dataset 23 public PDFs into local research")
    parser.add_argument("--start", type=date.fromisoformat, default=date(2015, 1, 1))
    parser.add_argument("--end", type=date.fromisoformat, default=date.today())
    parser.add_argument("--data-dir", type=Path, default=DATA)
    args = parser.parse_args()
    if args.backfill and args.fetch_missing:
        parser.error("--backfill uses the public download UI only")
    with writer_lock(args.data_dir / "raw/sbv_pdf_research/writer.lock"):
        if args.sample_month:
            capture_month(args.data_dir, args.sample_month)
        if args.backfill:
            print(json.dumps(public_pdfs(args.data_dir, args.start, args.end), ensure_ascii=True), flush=True)
        print("documents, research observations, review:", replay(args.data_dir, fetch_missing=args.fetch_missing))
