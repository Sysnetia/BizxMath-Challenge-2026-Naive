"""Build the Vietnam macro/banking report catalog and keep licensed original PDFs."""

import argparse
import csv
import hashlib
import io
import json
import logging
import re
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from pypdf import PdfReader

from .macro_http import Archive, atomic_write, write_json, writer_lock
from . import nso_yearbook, report_parser


DATA = Path(__file__).resolve().parents[2] / "data"
MAX_PDF = 64 * 1024 * 1024
FIELDS = (
    "document_id", "title", "publisher", "report_type", "topic", "reference_period",
    "publication_date", "source_url", "download_url", "storage_reference", "file_size",
    "sha256", "version", "rights_status", "download_status", "extraction_status",
    "rights_url", "rights_evidence", "reason", "source_checksum", "attribution",
    "series", "publication_frequency", "retrieved_at", "azure_reference",
    "conversion_status", "converted_reference", "converted_sha256", "parser_version",
    "publisher_document_date", "publisher_version_label",
)


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def metadata_row(**fields):
    row = dict.fromkeys(FIELDS, "")
    row.update(version="1", rights_status="metadata_only", download_status="metadata_only",
               extraction_status="ineligible", conversion_status="ineligible")
    row.update(fields)
    return row


def local_documents(sources):
    """Bibliographic references only. Unclear file/access rights disable collection."""
    for entry in sources["references"]:
        policy = sources["other_sources"][entry["publisher"]]
        yield metadata_row(**entry, rights_url=policy["terms"], reason=policy["use"])


def monitoring_documents(config, archive):
    """Return a complete, validated bibliographic scan. PDF URLs are catalog links only."""
    params = dict(format="json", countrycode="VN", lang_exact="English", display_title="Macro Monitoring",
                  fl="display_title,lang,docdt,pdfurl,versiontyp,docty,disclosure_date,disclstat,colti",
                  rows=100)
    offset = 0
    seen = set()
    public_ids = set()
    expected = None
    records = []
    while True:
        url = config["api"] + "?" + urlencode({**params, "os": offset})
        result = json.loads(archive.get(url, max_bytes=4_000_000))
        total = int(result["total"])
        page = [(k, v) for k, v in result["documents"].items() if k != "facets"]
        if (int(result["os"]) != offset or not page or offset + len(page) > total
                or expected is not None and expected != total):
            raise ValueError("Incomplete or inconsistent WDS metadata page")
        expected = total
        for key, item in page:
            number = item["id"]
            if not re.fullmatch(r"\d+", number) or key != "D" + number or number in seen:
                raise ValueError("Repeated or invalid WDS document identifier")
            seen.add(number)
            title = item["display_title"].strip()
            if (not re.fullmatch(r"Viet\s*Nam Macro Monitoring", title, re.I)
                    or item.get("lang") != "English" or item.get("docty") not in ("Brief", "Report")
                    or item.get("disclstat") != "Disclosed" or item.get("versiontyp") not in ("Final", "Revised")):
                continue
            doc_date = date.fromisoformat(item["docdt"].split("T")[0])
            if doc_date.year < 2015 or doc_date > date.today():
                continue
            guid = item["guid"]
            if not re.fullmatch(r"\d+", guid) or guid in public_ids:
                raise ValueError("Invalid or repeated WDS public document identifier")
            public_ids.add(guid)
            source = "https://documents.worldbank.org/en/publication/documents-reports/documentdetail/" + guid
            pdf_url = item.get("pdfurl", "").replace("http://", "https://", 1)
            if pdf_url and not re.fullmatch(
                    rf"https://documents1?\.worldbank\.org/curated/en/{guid}/pdf/[A-Za-z0-9_.%-]+\.pdf", pdf_url):
                raise ValueError("Unexpected WDS PDF link")
            disclosure = item.get("disclosure_date", "")
            published = date.fromisoformat(disclosure.split("T")[0]).isoformat() if disclosure else ""
            records.append(metadata_row(
                document_id="wb-wds-" + number, title=title, publisher="World Bank", report_type="macro_monitoring",
                series=config["series"], publication_frequency="monthly series; publication gaps",
                topic="Viet Nam macroeconomy and banking", publication_date=published,
                publisher_document_date=doc_date.isoformat(), publisher_version_label=item["versiontyp"],
                source_url=source, download_url=pdf_url, rights_url=config["terms"], rights_evidence=source,
                retrieved_at=archive.index[url]["retrieved_at"], reason=config["file_use"],
                attribution=f"World Bank. {title}. {doc_date.isoformat()}. {source}"))
        offset += len(page)
        if offset == expected:
            if not records:
                raise ValueError("No matching WDS monitoring editions")
            return records


def okr_json(get, url):
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.netloc != "openknowledge.worldbank.org":
        raise ValueError(f"Unexpected OKR resource: {url}")
    return json.loads(get(url))


def values(item, key):
    return [v["value"].strip() for v in item["metadata"].get(key, [])]


def is_target_edition(item):
    if "report" not in {v.casefold() for v in values(item, "dc.type")}:
        return False
    countries = values(item, "okr.region.country")
    titles = values(item, "dc.title")
    labels = {v.strip(" ;").casefold() for v in values(item, "dc.relation.ispartofseries")}
    edition = re.compile(r"^(?:taking stock|viet\s*nam economic update)"
                         r"(?:$|\s*[:,–-]|\s+(?:january|february|march|april|may|june|july|"
                         r"august|september|october|november|december|20\d{2})\b)", re.I)
    if not (labels & {"taking stock", "viet nam economic update", "vietnam economic update"}
            or any(edition.match(title) for title in titles)):
        return False
    location = countries or titles + values(item, "dc.title.subtitle")
    return any(re.search(r"\bviet\s*nam\b", value, re.I) for value in location)


def discover(config, get, *, matches=is_target_edition):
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
            if matches(item):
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
                        series="Taking Stock / Viet Nam Economic Update",
                        publication_frequency="generally semiannual; varies by edition",
                        topic="Viet Nam macroeconomy", reference_period=issued[:7],
                        publication_date=issued, source_url=source, rights_url=rights_url,
                        rights_evidence=config["api"] + "/core/items/" + item["uuid"],
                        rights_status="commercial_cc_by" if permitted else "metadata_only",
                        reason=("Withdrawn by repository" if item.get("withdrawn") else
                                "" if permitted else "Per-item rights: " + (", ".join(license_names) or "unspecified")),
                        attribution=credit)


def monitoring_rights(wds, config, get):
    """Join two publisher identifiers. A shared title/date never clears a PDF."""
    search = {**config["world_bank_okr"], "query": config["world_bank_monitoring"]["okr_query"]}
    looking_up = {r["document_id"]: r for r in wds}
    result = {}

    def matches(item):
        return (any(re.fullmatch(r"Viet\s*Nam Macro Monitoring(?:, [A-Za-z]+ 20\d\d)?", t, re.I)
                    for t in values(item, "dc.title"))
                and any(re.fullmatch(r"Viet\s*Nam", c, re.I) for c in values(item, "okr.region.country"))
                and bool({"brief", "report"} & {t.casefold() for t in values(item, "dc.type")}))

    for item in discover(search, get, matches=matches):
        numbers = values(item, "okr.identifier.internaldocumentum")
        if len(numbers) != 1:
            continue
        doc = "wb-wds-" + numbers[0]
        if doc not in looking_up or looking_up[doc]["source_url"].rsplit("/", 1)[-1] not in values(item, "okr.guid"):
            continue
        if doc in result:
            raise ValueError("Multiple OKR rights records for the same WDS edition")
        result[doc] = item
    return result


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
               sha256=digest, download_status="archived", extraction_status="not_started",
               retrieved_at=binaries.index.get(url, {}).get("retrieved_at") or previous.get("retrieved_at", ""))


def save_eligible_report(rows, row, item, meta, binaries, mode, errors):
    doc = row["document_id"]
    if row["rights_status"] == "commercial_cc_by":
        old = rows.get(doc, [{}])[-1]
        try:
            collect_pdf(row, item, meta.get, binaries, old, mode)
        except Exception as exc:
            errors[doc] = str(exc)
            logging.error("%s: %s", doc, exc)
            if old.get("sha256"):
                return
            row.update(download_status="failed", reason=str(exc))
    save_row(rows, row)


def save_row(rows, row):
    history = rows.setdefault(row["document_id"], [])
    old = history[-1] if history else {}
    version = int(old.get("version", 1))
    binary_changed = old.get("sha256") and old["sha256"] != row["sha256"]
    rights_changed = old and (old["rights_status"], old["rights_url"]) != (row["rights_status"], row["rights_url"])
    metadata_revision = old and row["document_id"].startswith("wb-wds-") and any(
        row[key] != old[key] for key in ("title", "source_url", "download_url", "publication_date",
                                         "publisher_document_date", "publisher_version_label"))
    if binary_changed or rights_changed or metadata_revision:
        version += 1
    elif old:
        if row["document_id"].startswith("wb-wds-"):
            row["retrieved_at"] = old["retrieved_at"]
        if row["sha256"] and row["sha256"] == old["sha256"]:
            for field in ("extraction_status", "converted_sha256", "azure_reference"):
                row[field] = old.get(field, "")
        history.pop()
    row["version"] = str(version)
    history.append(row)


def extract_reports(data_dir, rows, previous_facts=()):
    """Regenerate accepted and held observations exclusively from the latest licensed PDFs."""
    from .macro_collector import save_csv
    errors = {}
    candidates = []
    previous_docs = {(r["document_id"], str(r["document_version"]), r["sha256"], r["parser_version"])
                     for r in previous_facts}
    for doc, history in sorted(rows.items()):
        row = history[-1]
        yearbook = nso_yearbook.cleared_document(row)
        if (not yearbook and row["rights_status"] != "commercial_cc_by") or row["download_status"] != "archived":
            continue
        try:
            pages, path, sha = report_parser.convert(data_dir, row)
            native = any(page["text"].strip() for page in pages)
            monitoring = row["report_type"] == "macro_monitoring"
            row.update(converted_reference="data/" + path.relative_to(data_dir).as_posix(),
                       converted_sha256=sha, parser_version=(nso_yearbook.VERSION if yearbook else report_parser.MONITORING_SCREEN
                                                            if monitoring else report_parser.PARSER_VERSION),
                       conversion_status="native_page_json" if native else "no_native_text",
                       extraction_status="no_validated_match" if native else "ocr_review_required")
            if monitoring and native:
                row["extraction_status"] = "financial_data_rights_review"
            if not row.get("retrieved_at"):
                raise ValueError("Missing original PDF retrieval timestamp")
            edition_candidates = [candidate for page in pages
                                  for candidate in report_parser.page_candidates(page["text"], page["page"], row)]
            if yearbook and not nso_yearbook.required_codes(row["reference_period"]).issubset({r["code"] for r in edition_candidates}):
                raise ValueError("SCHEMA_CHANGED: missing national monetary table rows")
            if (not edition_candidates and
                    (doc, str(row["version"]), row["sha256"], row["parser_version"]) in previous_docs):
                raise ValueError("SCHEMA_CHANGED: previously verified original now yields no recognizable observations")
            candidates.extend(edition_candidates)
        except Exception as exc:
            errors[doc] = str(exc)
            row.update(conversion_status="failed", extraction_status="verification_failed")
            logging.error("PDF conversion %s: %s", doc, exc)
    facts, review = report_parser.resolve(candidates)
    failed_types = {rows[doc][-1]["report_type"] for doc in errors} & {"country_economic_update", "statistical_yearbook"}
    if failed_types:
        # An incomplete run cannot resolve cross-edition conflicts. Keep the last
        # validated release only where the same licensed edition is still current.
        allowed = {(doc, str(r["version"]), r["sha256"]) for doc, versions in rows.items()
                   for r in versions[-1:] if (r["rights_status"] == "commercial_cc_by" or nso_yearbook.cleared_document(r))
                   and r["download_status"] == "archived" and r["report_type"] in failed_types}
        facts = [r for r in facts if rows[r["document_id"]][-1]["report_type"] not in failed_types]
        facts.extend(r for r in previous_facts if r["validation_status"] == "validated"
                     and (r["document_id"], str(r["document_version"]), r["sha256"]) in allowed)
        facts.sort(key=lambda r: (r["code"], r["period"]))
    for record in facts:
        rows[record["document_id"]][-1]["extraction_status"] = "selected_facts_verified"
    save_csv(data_dir / "processed/report_extracted_facts.csv", report_parser.FIELDS, facts)
    save_csv(data_dir / "metadata/report_review_queue.csv", (*report_parser.FIELDS, "reason"), review)
    return facts, errors


def fact_values(facts, code):
    return {r["period"]: (r["value"], r["source_status"], r["document_id"], str(r["document_version"]),
                          str(r["page"]), r["sha256"]) for r in facts if r["code"] == code}


def refresh_series_state(state, before, after, acquisition_errors, conversion_errors, stamp, *, families=None):
    series = {
        "wb_report_credit_growth_yoy_m": ("world_bank_okr", "wb-okr-"),
        "wb_report_credit_growth_ytd_m": ("world_bank_okr", "wb-okr-"),
        "wb_monitor_credit_growth_yoy_m": ("world_bank_monitoring", "wb-wds-"),
    }
    series.update(dict.fromkeys(nso_yearbook.SERIES, ("nso_yearbook", "nso-yearbook-")))
    for code, (family, prefix) in series.items():
        previous = state.setdefault(code, {})
        if families is not None and family not in families:
            previous["update_result"] = "NOT_DUE"
            continue
        for key in ("last_successful_fetch", "last_successful_extraction", "last_new_observation"):
            previous.setdefault(key, "")
        previous.update(last_attempt=stamp, error="", new_keys=0, changed_keys=0)
        def related(errors):
            return [f"{k}: {v}" for k, v in sorted(errors.items()) if k.startswith((family, prefix))]
        fetch_failures = related(acquisition_errors)
        if not fetch_failures:
            previous["last_successful_fetch"] = stamp
        old, new = fact_values(before, code), fact_values(after, code)
        if old and new:
            from .macro_collector import note_new_release
            note_new_release(previous, max(old), max(new), stamp)
        added = len(new.keys() - old.keys())
        changed = sum(old.get(k) != new.get(k) for k in old.keys() | new.keys())
        previous.update(new_keys=added, changed_keys=changed)
        if added:
            previous["last_new_observation"] = stamp
        failures = fetch_failures + related(conversion_errors)
        if failures:
            result = "SCHEMA_CHANGED" if any(": SCHEMA_CHANGED:" in msg for msg in failures) else "FAILED"
            previous.update(update_result=result, error="; ".join(failures),
                            consecutive_failed_updates=previous.get("consecutive_failed_updates", 0) + 1)
            continue
        previous["consecutive_failed_updates"] = 0
        if family == "world_bank_monitoring":
            previous["update_result"] = "BLOCKED"  # Check of document rights succeeded; no economic extraction.
            continue
        previous.update(last_successful_extraction=stamp,
                        update_result="UPDATED" if changed else "NO_NEW_DATA")
    return state


def run(mode="update", data_dir=DATA, *, scheduled=False):
    if mode not in ("backfill", "update"):
        raise ValueError("Choose backfill or update")
    data_dir = Path(data_dir)
    metadata = data_dir / "metadata"
    registry = DATA / "metadata"
    config = load_json(registry / "report_sources.json")
    families = {name for name in ("nso_yearbook", "world_bank_monitoring", "world_bank_okr")
                if config[name].get("collect_new_editions") is True}
    if not families:
        logging.info("ARCHIVED: new report discovery and downloads are disabled by the source registry")
        return {}
    raw = data_dir / "raw" / "reports"
    catalog = metadata / "document_catalog.csv"
    errors = {}
    with writer_lock(raw / ".lock"):
        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        state_file = raw / "series_state.json"
        state = load_json(state_file) if state_file.exists() else {}
        intervals = {"nso_yearbook": 7 if 6 <= date.today().month <= 9 else 28,
                     "world_bank_monitoring": 90, "world_bank_okr": 90}
        representatives = {"nso_yearbook":"nso_yb_credit_stock_eoy_a",
                           "world_bank_monitoring":"wb_monitor_credit_growth_yoy_m",
                           "world_bank_okr":"wb_report_credit_growth_yoy_m"}
        due = set()
        for family, interval in intervals.items():
            if family not in families:
                continue
            last = state.get(representatives[family], {}).get("last_successful_fetch")
            if not scheduled or not last or (datetime.fromisoformat(stamp) - datetime.fromisoformat(last)).days >= interval:
                due.add(family)
        if not due:
            logging.info("Report families NOT_DUE")
            return {}
        facts_path = data_dir / "processed/report_extracted_facts.csv"
        before = []
        if facts_path.exists():
            with facts_path.open(encoding="utf-8", newline="") as stream:
                before = list(csv.DictReader(stream))
        meta = Archive(raw / "discovery")
        binaries = Archive(raw)
        rows = {}
        if catalog.exists():
            with catalog.open(encoding="utf-8", newline="") as stream:
                for row in csv.DictReader(stream):
                    if row["document_id"].startswith(("wb-okr-", "wb-wds-", "nso-yearbook-")):
                        rows.setdefault(row["document_id"], []).append(metadata_row(**row))
        for row in local_documents(config):
            if row["document_id"] not in rows or not row["document_id"].startswith("nso-yearbook-"):
                save_row(rows, row)
        try:
            for row in (nso_yearbook.discover(meta, config["nso_yearbook"]) if "nso_yearbook" in due else ()):
                doc = row["document_id"]
                try:
                    nso_yearbook.collect(row, binaries)
                    save_row(rows, row)
                except Exception as exc:
                    errors[doc] = str(exc)
                    logging.error("Yearbook PDF %s: %s", doc, exc)
        except Exception as exc:
            errors["nso_yearbook"] = str(exc)
            logging.error("Yearbook discovery: %s", exc)
        try:
            monitoring = monitoring_documents(config["world_bank_monitoring"], meta) if "world_bank_monitoring" in due else []
            monitoring_ids = {r["document_id"] for r in monitoring}
            if scheduled:
                monitoring = [r for r in monitoring if any(v["sha256"] for v in rows.get(r["document_id"], []))]
            try:
                permissions = monitoring_rights(monitoring, config, meta.get) if monitoring else {}
            except Exception as exc:
                errors["world_bank_monitoring_rights"] = str(exc)
                logging.error("Monitoring OKR rights: %s", exc)
                permissions = None
            for row in monitoring:
                doc = row["document_id"]
                if permissions is None and doc in rows:
                    continue  # Preserve the last complete rights-checked edition during an outage.
                item = (permissions or {}).get(doc)
                if item:
                    evidence = okr_record(item, config["world_bank_okr"])
                    for key in ("rights_status", "rights_evidence", "rights_url", "reason", "attribution"):
                        row[key] = evidence[key]
                    # Only an explicit edition label establishes the issue's reference month.
                    title = " ".join(values(item, "dc.title") + values(item, "dc.title.subtitle"))
                    edition = re.search(r"\b([A-Za-z]+) (20\d\d)\b", title)
                    if edition and edition[1].lower() in report_parser.MONTHS:
                        row["reference_period"] = f"{edition[2]}-{report_parser.MONTHS[edition[1].lower()]:02d}"
                    if evidence["rights_status"] == "commercial_cc_by":
                        row["reason"] = "Licensed original. Financial data credited separately require review."
                save_eligible_report(rows, row, item, meta, binaries, mode, errors)
            for doc, history in rows.items():
                latest = history[-1]
                if "world_bank_monitoring" in due and doc.startswith("wb-wds-") and doc not in monitoring_ids and latest["download_url"]:
                    save_row(rows, metadata_row(document_id=doc, title=latest["title"], publisher="World Bank",
                             series=latest["series"], source_url=latest["source_url"],
                             rights_url=config["world_bank_monitoring"]["terms"],
                             reason="Absent from complete WDS edition search; historical metadata only"))
        except Exception as exc:
            errors["world_bank_monitoring"] = str(exc)
            logging.error("WDS monitoring metadata: %s", exc)
        discovered = set()
        try:
            for item in (discover(config["world_bank_okr"], meta.get) if "world_bank_okr" in due else ()):
                row = okr_record(item, config["world_bank_okr"])
                document_id = row["document_id"]
                discovered.add(document_id)
                if scheduled and not any(v["sha256"] for v in rows.get(document_id, [])):
                    continue
                save_eligible_report(rows, row, item, meta, binaries, mode, errors)
        except Exception as exc:
            errors["world_bank_okr"] = str(exc)
            logging.error("Discovery: %s", exc)
        else:
            for doc, history in rows.items():
                old = history[-1]
                if "world_bank_okr" in due and doc.startswith("wb-okr-") and doc not in discovered and old["rights_status"] == "commercial_cc_by":
                    save_row(rows, {**old, "rights_status": "review_required", "download_status": "metadata_only",
                                    "extraction_status": "ineligible", "sha256": "", "file_size": "",
                                    "storage_reference": "", "source_checksum": "",
                                    "converted_reference": "", "converted_sha256": "", "parser_version": "",
                                    "conversion_status": "ineligible", "azure_reference": "",
                                    "reason": "Absent from complete discovery; verify current edition"})
        # A fresh checkout may carry the shared catalog without its ignored originals.
        for history in rows.values():
            latest = history[-1]
            if latest["download_status"] == "archived":
                original = raw / "objects" / (latest["sha256"] + ".pdf")
                if not original.is_file() or hashlib.sha256(original.read_bytes()).hexdigest() != latest["sha256"]:
                    latest.update(download_status="unavailable_local", extraction_status="awaiting_original",
                                  conversion_status="awaiting_original", converted_reference="", converted_sha256="")
                    errors[latest["document_id"]] = "Archived version unavailable in this local store"
        after, conversion_errors = extract_reports(data_dir, rows, before)
        out = io.StringIO(newline="")
        writer = csv.DictWriter(out, FIELDS, lineterminator="\n")
        writer.writeheader()
        for key in sorted(rows):
            writer.writerows(rows[key])
        atomic_write(catalog, out.getvalue().encode("utf-8"))
        write_json(state_file, refresh_series_state(state, before, after, errors, conversion_errors, stamp, families=due))
        errors.update(conversion_errors)
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("backfill", "update"))
    parser.add_argument("--data-dir", type=Path, default=DATA)
    parser.add_argument("--scheduled", action="store_true", help="Respect source-specific collection intervals")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    return int(bool(run(args.mode, args.data_dir, scheduled=args.scheduled)))


if __name__ == "__main__":
    raise SystemExit(main())
