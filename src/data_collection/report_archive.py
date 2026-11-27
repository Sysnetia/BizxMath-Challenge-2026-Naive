"""Build the Vietnam macro/banking report catalog and keep licensed original PDFs."""

import argparse
import csv
import hashlib
import io
import json
import logging
import re
from collections import defaultdict
from datetime import date
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from .macro_http import Archive, atomic_write, writer_lock


DATA = Path(__file__).resolve().parents[2] / "data"
MAX_PDF = 64 * 1024 * 1024
FIELDS = (
    "document_id", "title", "publisher", "report_type", "topic", "reference_period",
    "publication_date", "source_url", "download_url", "storage_reference", "file_size",
    "sha256", "version", "rights_status", "download_status", "extraction_status",
    "rights_url", "rights_evidence", "reason", "source_checksum", "attribution",
)


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def metadata_row(**fields):
    row = dict.fromkeys(FIELDS, "")
    row.update(version="1", rights_status="metadata_only", download_status="metadata_only",
               extraction_status="ineligible")
    row.update(fields)
    return row


def local_documents(metadata, sources):
    def entry(publisher, **fields):
        policy = sources["other_sources"].get(publisher, sources["other_sources"]["VN reviewed releases"])
        return metadata_row(publisher=publisher, rights_url=policy["terms"],
                            reason=policy["use"], **fields)

    for static in sources["references"]:
        yield entry(**static)
    known_urls = set()
    annual = load_json(metadata / "sbv_assets.json")["observations"]
    for item in annual:
        known_urls.update([item["source_url"], item["report_pdf"]])
    for key, item in load_json(metadata / "nso_releases.json")["releases"].items():
        known_urls.add(item["source_url"])
        yield entry("NSO", document_id=f"nso-economic-{key}", title=item["title"],
                    report_type="industrial_production" if item["title"].startswith("Chỉ số sản xuất") else "socioeconomic_release",
                    topic="Viet Nam economic indicators", reference_period=item["reference_period"],
                    publication_date=item["published_at"], source_url=item["source_url"])
    for year, item in load_json(metadata / "nso_series.json")["editions"].items():
        yield entry("NSO", document_id=f"nso-yearbook-{year}", title=f"Niên giám thống kê {year}",
                    report_type="statistical_yearbook", topic="Macroeconomy and banking",
                    reference_period=year, publication_date=item["published_at"],
                    source_url=item["url"], download_url=item["url"])
    # Some NSO publications appear in both ledgers. Their source URL joins the
    # indicator observations to a single stable catalog entry.
    for item in load_json(metadata / "banking_releases.json")["releases"]:
        url = item["url"]
        if url in known_urls:
            continue
        known_urls.add(url)
        period = item["period"]
        host = urlsplit(url).hostname.removeprefix("www.")
        publisher = {"nso.gov.vn": "NSO", "sbv.gov.vn": "SBV",
                     "tapchinganhang.gov.vn": "Tạp chí Ngân hàng", "div.gov.vn": "Bảo hiểm tiền gửi Việt Nam",
                     "baochinhphu.vn": "Cổng Thông tin điện tử Chính phủ"}.get(host, host)
        if "central" in item["facts"]:
            topic = "Tỷ giá trung tâm"
        elif any(key.startswith("deposit_") for key in item["facts"]):
            topic = "Diễn biến lãi suất tiền gửi"
        elif "household_deposits" in item["facts"]:
            topic = "Số dư tiền gửi"
        elif "npl_on_books" in item["facts"]:
            topic = "Tỷ lệ nợ xấu nội bảng"
        elif any(key.startswith("assets_") for key in item["facts"]):
            topic = "Tổng tài sản hệ thống tổ chức tín dụng"
        else:
            topic = "Tín dụng và hoạt động ngân hàng"
        # The ledger records cutoffs and source links. Use a descriptive title
        # when it does not carry the publisher's original headline.
        title = item.get("title") or f"{topic}, {period}"
        document_id = "vn-banking-" + hashlib.sha256(url.encode()).hexdigest()[:20]
        yield entry(publisher, document_id=document_id,
                    title=title, report_type="official_banking_release",
                    topic=topic, reference_period=period,
                    publication_date=item.get("published_at", ""), source_url=url,
                    download_url=url if item.get("page") else "")
    for item in annual:
        year = item["as_of"][:4]
        yield entry("SBV", document_id=f"sbv-annual-{year}", title=item["report"],
                    report_type="central_bank_annual_report", topic="Banking system",
                    reference_period=year, publication_date=item["published_at"],
                    source_url=item["source_url"], download_url=item["report_pdf"])
    for item in load_json(metadata / "official_sources.json")["ledger"]["decisions"]:
        yield entry("SBV", document_id=f"sbv-policy-{item['effective']}",
                    title=f"Quyết định {item['decision']}", report_type="monetary_policy_decision",
                    topic="Policy rates", reference_period=item["effective"],
                    publication_date=item["published_at"], source_url=item["url"],
                    download_url=item["url"] if item["url"].lower().endswith(".pdf") else "")


def okr_json(get, url):
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.netloc != "openknowledge.worldbank.org":
        raise ValueError(f"Unexpected OKR resource: {url}")
    return json.loads(get(url))


def values(item, key):
    return [v["value"].strip() for v in item["metadata"].get(key, [])]


def discover(config, get):
    """Read the paginated public search; an incomplete scan never removes existing items."""
    page = 0
    seen = set()
    while True:
        params = urlencode(dict(query=config["query"], size=100, page=page))
        payload = okr_json(get, config["api"] + "/discover/search/objects?" + params)
        search = payload["_embedded"]["searchResult"]
        info = search["page"]
        if info["number"] != page:
            raise ValueError("Unexpected OKR search page")
        for hit in search.get("_embedded", {}).get("objects", []):
            item = hit["_embedded"]["indexableObject"]
            if item["uuid"] in seen:
                raise ValueError("Repeated OKR search item")
            seen.add(item["uuid"])
            issued = next(iter(values(item, "dc.date.issued")), "")
            if not re.fullmatch(r"\d{4}(-\d\d(-\d\d)?)?", issued):
                raise ValueError(f"Invalid publication date on {item['uuid']}")
            if not "2015" <= issued[:4] <= str(date.today().year):
                continue
            title = " ".join(values(item, "dc.title") + values(item, "dc.title.subtitle"))
            country = " ".join(values(item, "okr.region.country")) + " " + title
            series = title + " " + " ".join(values(item, "dc.relation.ispartofseries"))
            if re.search(r"viet\s*nam", country, re.I) and re.search(r"taking stock|viet\s*nam economic update", series, re.I):
                yield item
        page += 1
        if page >= info["totalPages"]:
            if len(seen) != info["totalElements"] or not seen:
                raise ValueError("Incomplete or empty OKR discovery")
            break


def okr_record(item, config):
    issued = values(item, "dc.date.issued")[0]
    title = ": ".join(values(item, "dc.title") + values(item, "dc.title.subtitle"))
    license_names = values(item, "dc.rights")
    uris = values(item, "dc.rights.uri")
    rights_url = uris[0] if len(uris) == 1 else ""
    permitted = (not item.get("withdrawn") and len(license_names) == 1 and license_names[0] in config["licenses"]
                 and config["licenses"][license_names[0]].rstrip("/") ==
                 rights_url.replace("http://", "https://", 1).rstrip("/"))
    source = "https://openknowledge.worldbank.org/entities/publication/" + item["uuid"]
    authors = "; ".join(values(item, "dc.contributor.author")) or "World Bank"
    handle = "https://hdl.handle.net/" + item["handle"] if item.get("handle") else source
    credit = f"{authors}. {issued[:4]}. {title}. © World Bank. {handle}"
    if license_names:
        credit += f" License: {', '.join(license_names)}. {rights_url}"
    return metadata_row(document_id="wb-okr-" + item["uuid"], title=title,
                        publisher="World Bank", report_type="country_economic_update",
                        topic="Viet Nam macroeconomy", reference_period=issued[:7],
                        publication_date=issued, source_url=source, rights_url=rights_url,
                        rights_evidence=config["api"] + "/core/items/" + item["uuid"],
                        rights_status="commercial_cc_by" if permitted else "metadata_only",
                        reason=("Withdrawn by repository" if item.get("withdrawn") else
                                "" if permitted else "Per-item rights: " + (", ".join(license_names) or "unspecified")),
                        attribution=credit)


def collection(get, url, key):
    payload = okr_json(get, url)
    entries = payload["_embedded"][key]
    if len(entries) != payload["page"]["totalElements"]:
        raise ValueError(f"Incomplete OKR {key} list")
    return entries


def primary_pdf(item, get):
    bundles = collection(get, item["_links"]["bundles"]["href"], "bundles")
    original, = [b for b in bundles if b["name"] == "ORIGINAL"]
    files = collection(get, original["_links"]["bitstreams"]["href"], "bitstreams")
    pdfs = []
    for f in files:
        lang = values(f, "bitstream.language")
        description = " ".join(values(f, "dc.description")).lower()
        if f["name"].lower().endswith(".pdf") and ("en" in lang or "english pdf" in description):
            pdfs.append(f)
    if len(pdfs) != 1:
        raise ValueError(f"Expected one identifiable English PDF, found {len(pdfs)}")
    f = pdfs[0]
    url = f["_links"]["content"]["href"]
    if not re.fullmatch(r"https://openknowledge\.worldbank\.org/server/api/core/bitstreams/[a-f0-9-]+/content", url):
        raise ValueError("Unexpected PDF URL")
    size = int(f["sizeBytes"])
    if not 0 < size <= MAX_PDF:
        raise ValueError("Original file size outside permitted range")
    return url, size, f["checkSum"]


def inspect_pdf(data, size, checksum):
    if len(data) != size or not data.startswith(b"%PDF-") or b"%%EOF" not in data[-2048:]:
        raise ValueError("Truncated or invalid PDF")
    alg = checksum["checkSumAlgorithm"].lower().replace("-", "")
    if alg not in ("md5", "sha1", "sha256", "sha512"):
        raise ValueError("Unknown repository checksum")
    if hashlib.new(alg, data, usedforsecurity=False).hexdigest() != checksum["value"].lower():
        raise ValueError("Repository checksum mismatch")
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted or len(reader.pages) == 0:
        raise ValueError("Inaccessible PDF pages")
    # Resolve both page dictionaries, catching unreadable cross-reference/page tables.
    for p in (reader.pages[0], reader.pages[-1]):
        if float(p.mediabox.width) <= 0 or float(p.mediabox.height) <= 0:
            raise ValueError("Invalid PDF page box")


def collect_pdf(row, item, meta_get, binaries, previous, mode):
    url, size, checksum = primary_pdf(item, meta_get)
    fingerprint = checksum["checkSumAlgorithm"] + ":" + checksum["value"]
    row.update(download_url=url, source_checksum=fingerprint)
    def validate(data):
        inspect_pdf(data, size, checksum)
    old_sha = previous.get("sha256", "")
    obj = binaries.path / "objects" / (old_sha + ".pdf")
    data = None
    if (mode == "update" and previous.get("source_checksum") == fingerprint
            and re.fullmatch(r"[0-9a-f]{64}", old_sha) and obj.is_file()):
        local = obj.read_bytes()
        if hashlib.sha256(local).hexdigest() == old_sha:
            data = local
    if data is None:
        data = binaries.get(url, suffix=".pdf", validate=validate, max_bytes=MAX_PDF)
    validate(data)
    digest = hashlib.sha256(data).hexdigest()
    row.update(storage_reference=f"data/raw/reports/objects/{digest}.pdf", file_size=str(size),
               sha256=digest, download_status="archived", extraction_status="not_started")


def save_row(rows, row):
    history = rows.setdefault(row["document_id"], [])
    old = history[-1] if history else {}
    version = int(old.get("version", 1))
    binary_changed = old.get("sha256") and old["sha256"] != row["sha256"]
    rights_changed = old and (old["rights_status"], old["rights_url"]) != (row["rights_status"], row["rights_url"])
    if binary_changed or rights_changed:
        version += 1
    elif old:
        if row["sha256"] and row["sha256"] == old["sha256"]:
            row["extraction_status"] = old["extraction_status"]
        history.pop()
    row["version"] = str(version)
    history.append(row)


def extract_reviewed_pages(data_dir, rows, rules):
    """Publish only individual numbers matched on a reviewed, immutable PDF page."""
    output = data_dir / "processed/report_extracted_facts.csv"
    fields = ("code", "period", "value", "unit", "frequency", "scope", "source_status",
              "document_id", "document_version", "page", "source_locator", "extraction_method",
              "sha256", "source_url", "publication_date", "rights_url")
    by_document = defaultdict(list)
    for rule in rules:
        by_document[rule["document_id"]].append(rule)
    facts = {}
    errors = {}
    prior = defaultdict(list)
    if output.is_file():
        with output.open(encoding="utf-8", newline="") as stream:
            for record in csv.DictReader(stream):
                prior[record["document_id"]].append(record)
    for doc, selections in by_document.items():
        if doc not in rows:
            continue
        latest = rows[doc][-1]
        if latest["rights_status"] != "commercial_cc_by" or not latest.get("sha256"):
            continue
        digest = latest["sha256"]
        if not all(r["sha256"] == digest for r in selections):
            latest["extraction_status"] = "revision_needs_review"
            continue
        try:
            file = data_dir / "raw/reports/objects" / (digest + ".pdf")
            raw = file.read_bytes()
            if hashlib.sha256(raw).hexdigest() != digest:
                raise ValueError("Archived PDF hash mismatch")
            document = PdfReader(io.BytesIO(raw))
            selected = {}
            for r in selections:
                page = r["page"]
                if not 1 <= page <= len(document.pages) or r["change"] not in ("ytd", "yoy"):
                    raise ValueError("Invalid page or comparison period")
                source = " ".join(document.pages[page - 1].extract_text().split())
                before, after = r["anchor"].split("{value}")
                matches = re.findall(re.escape(before) + r"(-?\d+(?:\.\d+)?)" + re.escape(after), source)
                if len(matches) != 1:
                    raise ValueError(f"Expected one reviewed value on PDF page {page}")
                code = "wb_report_credit_growth_" + r["change"] + "_m"
                key = (code, r["period"])
                if key in selected or key in facts:
                    raise ValueError(f"Duplicate extraction {key}")
                selected[key] = dict(code=code, period=r["period"], value=matches[0], unit="%",
                                     frequency="M", scope="banking_system", source_status=r["qualifier"],
                                     document_id=doc, document_version=latest["version"], page=page,
                                     source_locator="report narrative", extraction_method="native_pdf_text",
                                     sha256=digest, source_url=latest["source_url"],
                                     publication_date=latest["publication_date"], rights_url=latest["rights_url"])
            facts.update(selected)
            latest["extraction_status"] = "selected_facts_verified"
        except (OSError, ValueError, IndexError, KeyError, TypeError, PdfReadError) as exc:
            errors[doc] = str(exc)
            latest["extraction_status"] = "verification_failed"
            logging.error("Extraction %s: %s", doc, exc)
            for record in prior[doc]:
                if record["sha256"] == digest and record["document_version"] == latest["version"]:
                    facts[record["code"], record["period"]] = record
    from .macro_collector import save_csv
    save_csv(output, fields, [facts[k] for k in sorted(facts)])
    return errors


def run(mode="update", data_dir=DATA):
    if mode not in ("backfill", "update"):
        raise ValueError("Choose backfill or update")
    data_dir = Path(data_dir)
    metadata = data_dir / "metadata"
    registry = DATA / "metadata"
    config = load_json(registry / "report_sources.json")
    raw = data_dir / "raw" / "reports"
    catalog = metadata / "document_catalog.csv"
    errors = {}
    with writer_lock(raw / ".lock"):
        meta = Archive(raw / "discovery")
        binaries = Archive(raw)
        rows = {}
        if catalog.exists():
            with catalog.open(encoding="utf-8", newline="") as stream:
                for row in csv.DictReader(stream):
                    # Earlier local catalogs keyed releases by month; two separate
                    # publications can share a month. Rebuild their link-only rows.
                    if (re.fullmatch(r"vn-banking-\d{4}(?:-\d{2}){0,2}", row["document_id"])
                            and row["download_status"] == "metadata_only"):
                        continue
                    rows.setdefault(row["document_id"], []).append(row)
        for row in local_documents(registry, config):
            save_row(rows, row)
        discovered = set()
        try:
            for item in discover(config["world_bank_okr"], meta.get):
                row = okr_record(item, config["world_bank_okr"])
                document_id = row["document_id"]
                discovered.add(document_id)
                old = rows.get(document_id, [{}])[-1]
                if row["rights_status"] == "commercial_cc_by":
                    try:
                        collect_pdf(row, item, meta.get, binaries, old, mode)
                    except Exception as exc:
                        errors[document_id] = str(exc)
                        logging.error("%s: %s", document_id, exc)
                        if old.get("sha256"):
                            continue
                        row.update(download_status="failed", reason=str(exc))
                save_row(rows, row)
        except Exception as exc:
            errors["world_bank_okr"] = str(exc)
            logging.error("Discovery: %s", exc)
        else:
            for doc, history in rows.items():
                old = history[-1]
                if doc.startswith("wb-okr-") and doc not in discovered and old["rights_status"] == "commercial_cc_by":
                    save_row(rows, {**old, "rights_status": "review_required", "download_status": "metadata_only",
                                    "extraction_status": "ineligible", "sha256": "", "file_size": "",
                                    "storage_reference": "", "source_checksum": "",
                                    "reason": "Absent from complete discovery; verify current edition"})
        # A fresh checkout may carry the shared catalog without its ignored originals.
        for history in rows.values():
            latest = history[-1]
            if latest["download_status"] == "archived":
                original = raw / "objects" / (latest["sha256"] + ".pdf")
                if not original.is_file() or hashlib.sha256(original.read_bytes()).hexdigest() != latest["sha256"]:
                    latest.update(download_status="unavailable_local", extraction_status="awaiting_original")
                    errors[latest["document_id"]] = "Archived version unavailable in this local store"
        rules = load_json(registry / "report_extraction.json")["rules"]
        errors.update(extract_reviewed_pages(data_dir, rows, rules))
        out = io.StringIO(newline="")
        writer = csv.DictWriter(out, FIELDS, lineterminator="\n")
        writer.writeheader()
        for key in sorted(rows):
            writer.writerows(rows[key])
        atomic_write(catalog, out.getvalue().encode("utf-8"))
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("backfill", "update"))
    parser.add_argument("--data-dir", type=Path, default=DATA)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    return int(bool(run(args.mode, args.data_dir)))


if __name__ == "__main__":
    raise SystemExit(main())
