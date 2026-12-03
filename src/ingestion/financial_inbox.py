"""Index locally delivered financial documents and reuse existing extraction evidence."""
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import unicodedata

from src.data_collection.macro_http import atomic_write, write_json, writer_lock
from .storage import DEFAULT_DATA_DIR, LOCAL_PDF_OUTPUTS, compute_sha256_file, load_banks


VERSION = 1
LABELS = {
    "toi": ("tong thu nhap hoat dong",), "ppop": ("loi nhuan thuan tu hoat dong kinh doanh truoc",),
    "debt_3": ("no duoi tieu chuan", "no nhom 3"), "debt_4": ("no nghi ngo", "no nhom 4"),
    "debt_5": ("no co kha nang mat von", "no nhom 5"), "npl": ("tong no xau",),
    "opex": ("chi phi hoat dong", "tong chi phi hoat dong"), "nii": ("thu nhap lai thuan",),
}
EXTENSIONS = {".md", ".txt", ".json", ".pdf"}


def _bytes(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf8")


def _sha(payload):
    return hashlib.sha256(payload).hexdigest()


def _fields(text):
    text = unicodedata.normalize("NFD", text.casefold().replace("đ", "d"))
    text = " ".join("".join(c for c in text if not unicodedata.combining(c)).split())
    return [field for field, aliases in LABELS.items()
            if any(re.search(r"(?<!\w)" + alias + r"(?!\w)", text) for alias in aliases)]


class TableRows(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows = []
        self.table = self.row = 0
        self.cells = self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.table += 1
            self.row = 0
        elif tag == "tr":
            self.row += 1
            self.cells = []
        elif tag in {"td", "th"} and self.cells is not None:
            self.cell = []

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in {"td", "th"} and self.cell is not None:
            self.cells.append(" ".join("".join(self.cell).split()))
            self.cell = None
        elif tag == "tr" and self.cells:
            self.rows.append((self.table, self.row, self.cells))
            self.cells = self.cell = None


def _locators(content, page=None):
    parser = TableRows()
    parser.feed(content)
    parser.close()
    if parser.rows:
        rows = parser.rows
    else:
        rows = [(None, i, line.split("|") if "|" in line else [line])
                for i, line in enumerate(content.splitlines(), 1)]
    for table, line, cells in rows:
        for field in _fields(" ".join(cells)):
            yield {"field": field, "page": page, "table": table, "line": line,
                   "candidate_cells": [c.strip()[:180] for c in cells if c.strip()][:20],
                   "rule": "VERIFY_PERIOD_SCOPE_UNIT_AND_ORIGINAL"}


def _read_candidates(path, suffix=None):
    suffix = (suffix or path.suffix).lower()
    if suffix == ".pdf":
        from pypdf import PdfReader
        return [item for page, p in enumerate(PdfReader(path).pages, 1)
                for item in _locators(p.extract_text() or "", page)]
    if suffix in {".md", ".txt"}:
        return list(_locators(path.read_text(encoding="utf-8-sig")))
    parsed = json.loads(path.read_bytes())
    # MinerU content lists carry zero-based page indexes. Keep unknown pages null.
    candidates = []
    stack = [parsed]
    while stack:
        item = stack.pop()
        if isinstance(item, list):
            stack.extend(reversed(item))
        elif isinstance(item, dict):
            idx = item.get("page_idx")
            page = idx + 1 if type(idx) is int and idx >= 0 else None
            for key in ("table_body", "html", "text"):
                if isinstance(item.get(key), str):
                    candidates.extend(_locators(item[key], page))
                    break
            else:
                stack.extend(v for v in item.values() if isinstance(v, (list, dict)))
    return candidates


def _drive_inputs(data, store, banks, documents, issues, files):
    """Join downloaded binaries to the team's version-specific processing receipts."""
    receipts_path = data / "raw/financials/drive_receipts.json"
    receipts = json.loads(receipts_path.read_bytes()) if receipts_path.is_file() else {}
    for manifest in sorted((data / "raw/team_drive").glob("*/manifest.json")):
        payload = manifest.read_bytes()
        immutable = manifest.parent / "manifests" / (_sha(payload) + ".json")
        if not immutable.is_file() or immutable.read_bytes() != payload:
            issues.append({"store": store, "rule": "DRIVE_MANIFEST_CHECKSUM"})
            continue
        listing = json.loads(payload)
        from src.data_collection.drive_sync import approved_root
        folder = listing.get("folder_id")
        if not approved_root(folder) or manifest.parent.name != _sha(folder.encode()):
            issues.append({"store": store, "rule": "OUT_OF_SCOPE_DRIVE_FOLDER"})
            continue
        for file_id, item in listing["files"].items():
            name = item["name"]
            suffix = Path(name).suffix.lower()
            sha = item.get("local_sha256")
            if not sha or suffix not in EXTENSIONS:
                continue
            ref = {"store": store, "document_id": file_id, "version": item.get("version")}
            rec = receipts.get(file_id, {})
            if (rec.get("sha256") != sha or str(rec.get("version", "")) != str(item.get("version"))
                    or not re.fullmatch("[0-9a-f]{64}", sha)
                    or rec.get("bank") not in banks or not re.fullmatch(r"(19|20)\d{2}", str(rec.get("year", "")))
                    or rec.get("allow_local_processing") is not True or not rec.get("rights_evidence")
                    or not str(rec.get("original_source_url", "")).startswith("https://")):
                issues.append({**ref, "rule": "AWAITING_SOURCE_AND_RIGHTS_RECEIPT"})
                continue
            path = manifest.parent / "objects" / sha
            if not path.is_file() or path.resolve() != path or compute_sha256_file(path) != sha:
                issues.append({**ref, "rule": "SOURCE_CHECKSUM_MISMATCH"})
                continue
            files[path] = sha
            version = dict(bank=rec["bank"], year=str(rec["year"]), source="google_drive",
                           origin=rec["original_source_url"], document_id=file_id, delivery_version=item["version"],
                           original_sha256=sha, rights=rec["rights_evidence"], assets=[{"path": name, "sha256": sha}])
            identity = _sha(_bytes(["google_drive", file_id]))
            entry = documents.setdefault(_sha(_bytes(version)), {**version, "identity": identity, "stores": []})
            entry["stores"].append(store)


def _inputs(data_dirs):
    documents, issues, files = {}, [], {}
    banks = set(load_banks())
    for store, data in enumerate(data_dirs):
        _drive_inputs(data, store, banks, documents, issues, files)
        root = data / "raw/financials"
        if not root.is_dir():
            continue
        paths = sorted(p for p in root.rglob("*") if p.is_file() and p.resolve().is_relative_to(root.resolve()))
        records = {}
        for path in paths:
            if path.name == "manifest.json" and path.parent == root:
                records.update(json.loads(path.read_bytes())["documents"])
        for path in paths:
            if path.name == "metadata.json" or path.name.endswith(".metadata.json"):
                rec = json.loads(path.read_bytes())
                if "document_id" in rec and "bank" in rec:
                    records.setdefault(rec["document_id"], rec)
        seen = set()
        for document_id, rec in sorted(records.items()):
            origin = rec.get("source", "")
            raw_path = Path(rec.get("raw_path", ""))
            location = (data.parent / raw_path).resolve()
            expected = rec.get("sha256") or ""
            version = dict(bank=rec.get("bank"), year=str(rec.get("year", "")), source=origin,
                           document_id=document_id, original_sha256=expected, rights=rec.get("license", ""),
                           origin=rec.get("source_path", ""), assets=[])
            ref = {"store": store, "document_id": document_id}
            if (not location.is_relative_to(root.resolve()) or location == root.resolve()
                    or rec.get("storage_status") != "stored" or rec.get("ocr_status") != "completed"
                    or version["bank"] not in banks or not re.fullmatch(r"(19|20)\d{2}", version["year"])
                    or not re.fullmatch("[0-9a-f]{64}", expected)):
                issues.append({**ref, "rule": "UNVERIFIED_DELIVERY_RECEIPT"})
                continue
            if origin == "huggingface" or "tinixai" in version["origin"].lower():
                issues.append({**ref, "rule": "RETIRED_SOURCE_QUARANTINE"})
                continue
            if origin == "pdf_local" and (not location.is_dir()
                    or location != root / "pdf" / version["bank"] / version["year"] / document_id / "ocr"):
                issues.append({**ref, "rule": "UNVERIFIED_DELIVERY_RECEIPT"})
                continue
            if origin in {"pdf_local", "pdf_mineru"} and location.name == "ocr":
                permitted = bool(version["rights"])
                if origin == "pdf_local":
                    output_hashes = rec.get("output_sha256") or {}
                    if not isinstance(output_hashes, dict) or set(output_hashes) != set(LOCAL_PDF_OUTPUTS):
                        issues.append({**ref, "rule": "UNVERIFIED_DELIVERY_RECEIPT"})
                        continue
                    assets = [location / name for name in sorted(output_hashes)]
                else:
                    assets = [p for p in paths if p.is_relative_to(location) and p.suffix.lower() in EXTENSIONS]
                original = location.parent / "original.pdf"
                if original.exists() or rec.get("original_pdf_saved"):
                    assets.append(original)
                else:
                    issues.append({**ref, "rule": "ORIGINAL_PDF_NOT_RETAINED", "source_sha256": expected})
            else:
                issues.append({**ref, "rule": "UNSUPPORTED_DELIVERY_SOURCE"})
                continue
            for path in assets:
                if not path.is_file() or not path.resolve().is_relative_to(root.resolve()):
                    issues.append({**ref, "rule": "MISSING_RECEIPTED_FILE"})
                    permitted = False
                    continue
                if path not in files:
                    files[path] = compute_sha256_file(path)
                sha = files[path]
                seen.add(path)
                if path == original and sha != expected:
                    issues.append({**ref, "rule": "SOURCE_CHECKSUM_MISMATCH"})
                    permitted = False
                elif origin == "pdf_local" and path != original and sha != output_hashes[path.name]:
                    issues.append({**ref, "rule": "OCR_OUTPUT_CHECKSUM_MISMATCH"})
                    permitted = False
                version["assets"].append({"path": path.relative_to(root).as_posix(), "sha256": sha})
            if not permitted:
                issues.append({**ref, "rule": "HELD_DOCUMENT", "source_sha256": expected})
                continue
            identity = _sha(_bytes([version[k] for k in ("source", "origin", "bank", "year")]))
            fingerprint = _sha(_bytes(version))
            entry = documents.setdefault(fingerprint, {**version, "identity": identity, "stores": []})
            entry["stores"].append(store)
        for path in paths:
            if (path not in seen and path.suffix.lower() in EXTENSIONS and path.name not in {"manifest.json", "drive_receipts.json"}
                    and path.name != "metadata.json" and not path.name.endswith(".metadata.json")):
                issues.append({"store": store, "path": path.relative_to(root).as_posix(),
                               "rule": "AWAITING_SOURCE_AND_RIGHTS_RECEIPT"})
    return documents, issues, files


def sync(data_dir, *, extra_data_dirs=()):
    """Review private local originals and OCR. All amounts remain unvalidated candidates."""
    data = Path(data_dir).resolve()
    stores = list(dict.fromkeys([data, DEFAULT_DATA_DIR.resolve(), *(Path(p).resolve() for p in extra_data_dirs)]))
    state = data / "raw/pipeline/statement_inbox"
    current = state / "current.json"
    with writer_lock(state / "writer.lock"):
        prev = json.loads(current.read_bytes()) if current.exists() else {}
        docs, issues, files = _inputs(stores)
        if not docs and not issues:
            return {"status": "BLOCKED", "reason": "Local financial RAW/OCR stores contain no receipted documents.",
                    "last_good": prev.get("manifest_sha256"), "documents": 0,
                    "stores_checked": len(stores), "requests": 0}
        report = {"version": VERSION, "documents": docs, "review_queue": issues, "usage": "PRIVATE_RESEARCH"}
        input_sig = _sha(_bytes(report))
        if prev.get("inputs") == input_sig:
            return {**prev["summary"], "status": "NO_CHANGE", "reparsed": 0}
        by_digest = {sha: path for path, sha in files.items()}
        parsed = 0
        candidates = 0
        for doc in docs.values():
            def priority(asset):
                path = Path(asset["path"])
                # Prefer structured page-bearing OCR, then Markdown, then native PDF text.
                return (0 if path.name in {"structured_content.json", "content_list.json"}
                        or path.name.endswith("_content_list.json") else
                        1 if path.suffix.lower() in {".md", ".txt"} else
                        2 if path.suffix.lower() == ".pdf" else 3, path.name)
            for asset in sorted(doc["assets"], key=priority):
                source_sha = asset["sha256"]
                cache = state / "locators" / f"v{VERSION}" / (source_sha + ".json")
                if cache.exists():
                    rows = json.loads(cache.read_bytes())
                else:
                    try:
                        rows = _read_candidates(by_digest[source_sha], Path(asset["path"]).suffix)
                    except (ValueError, OSError, RecursionError) as exc:
                        issues.append({"document_id": doc["document_id"], "source_sha256": source_sha,
                                       "rule": "UNREADABLE_EXTRACTION", "error_type": type(exc).__name__})
                        continue
                    write_json(cache, rows)
                    parsed += 1
                if rows:
                    doc["extraction_sha256"] = source_sha
                    doc["locator_cache"] = cache.relative_to(state).as_posix()
                    candidates += len(rows)
                    issues.append({"document_id": doc["document_id"], "source_sha256": source_sha,
                                   "rule": "REVIEW_FIELD_LOCATORS", "reference": doc["locator_cache"]})
                    break
            else:
                issues.append({"document_id": doc["document_id"], "rule": "NO_VERIFIABLE_FIELD_LOCATOR"})
        payload = _bytes(report)
        sha = _sha(payload)
        target = state / "manifests" / (sha + ".json")
        if not target.exists():
            atomic_write(target, payload)
        stats = {"status": "REVIEW_REQUIRED", "documents": len(docs), "distinct_assets": len(by_digest),
                 "versions": len(docs) - len({doc["identity"] for doc in docs.values()}),
                 "stores_checked": len(stores), "reparsed": parsed, "candidate_rows": candidates,
                 "review_queue": str(target.relative_to(data)), "last_good": sha, "requests": 0}
        write_json(current, {"inputs": input_sig, "manifest_sha256": sha, "summary": stats})
        return stats
