"""Normalize an authorized PDF upload into page-referenced local research evidence."""
from __future__ import annotations

import html
import io
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Callable

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from src.data_collection.macro_http import atomic_write, writer_lock
from .storage import LOCAL_PDF_OUTPUTS, RawFinancialsStorage, compute_sha256_bytes, compute_sha256_file


def validate_pdf_bytes(file_name: str, pdf_bytes: bytes) -> int:
    """Validate that uploaded bytes represent a readable, non-empty PDF."""
    if not file_name.lower().endswith(".pdf"):
        raise ValueError(f"File '{file_name}' không phải định dạng PDF.")
    if not pdf_bytes:
        raise ValueError("File PDF rỗng (0 bytes).")
    if not pdf_bytes.lstrip().startswith(b"%PDF-"):
        raise ValueError("Nội dung file không có header %PDF- hợp lệ.")
    try:
        reader = PdfReader(io.BytesIO(pdf_bytes))
        page_count = len(reader.pages)
    except PdfReadError as exc:
        raise ValueError(f"File PDF bị lỗi cấu trúc: {exc}") from exc
    if page_count <= 0:
        raise ValueError("File PDF không có trang nào.")
    return page_count


def scan_text(pdf, indexes, temp, pages):
    """Return text and the local OCR engine for pages without usable native text."""
    if not indexes:
        return {}
    if os.name == "nt":
        script = Path(__file__).resolve().parents[1] / "preprocessing/windows_statement_ocr.ps1"
        # Keep each command below the Windows argument-length limit.
        for start in range(0, len(indexes), 100):
            batch = indexes[start:start + 100]
            subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "RemoteSigned",
                            "-File", str(script),
                            "-Source", str(pdf), "-Pages", ",".join(str(i + 1) for i in batch),
                            "-Destination", str(temp)], check=True, capture_output=True, timeout=300)
        result = {}
        for i in indexes:
            item = json.loads((temp / f"{i + 1}.json").read_bytes())
            if item["page"] != i + 1:
                raise ValueError("Unexpected OCR page number")
            result[i] = ("\n".join(line["text"] for line in item["lines"]), item["engine"])
        return result
    executable = shutil.which("tesseract")
    if not executable:
        raise RuntimeError("Scanned pages require local Tesseract and its language data")
    results = {}
    for i in indexes:
        image = io.BytesIO()
        pages[i].to_image(resolution=180).original.save(image, format="PNG")
        command = [executable, "stdin", "stdout", "-l", os.getenv("BIZMATH_OCR_LANG", "vie+eng")]
        # Tesseract reads the rendered page from stdin and returns UTF-8 text.
        output = subprocess.run(command, input=image.getvalue(), capture_output=True, check=True, timeout=45)
        results[i] = (output.stdout.decode("utf-8").strip(), "tesseract")
    return results


def extract(pdf, output, tables):
    import pdfplumber

    records, preview, review = [], [], []
    methods = set()
    with pdfplumber.open(pdf) as document:
        texts = [(page.extract_text() or "").strip() for page in document.pages]
        missing = [i for i, value in enumerate(texts) if not value]
        with tempfile.TemporaryDirectory() as work:
            try:
                scanned = scan_text(pdf, missing, Path(work), document.pages)
            except (OSError, RuntimeError, subprocess.SubprocessError):
                scanned = {}
        for i, page in enumerate(document.pages):
            text, method = (texts[i], "pdfplumber") if texts[i] else scanned.get(i, ("", "unread"))
            methods.add(method)
            if not text.strip():
                review.append(i + 1)
            records.append({"page_idx": i, "method": method, "text": text})
            preview.append(f"## Page {i + 1}\n\n{text}")
            if tables and texts[i]:
                for table in page.extract_tables():
                    rows = ["<tr>" + "".join(f"<td>{html.escape(cell or '')}</td>" for cell in row)
                            + "</tr>" for row in table]
                    body = "<table>" + "".join(rows) + "</table>"
                    records.append({"page_idx": i, "method": "pdfplumber", "table_body": body})
                    preview.append(body)
    atomic_write(output / "structured_content.json", json.dumps(records, ensure_ascii=False).encode())
    atomic_write(output / "markdown.md", ("\n\n".join(preview) + "\n").encode())
    return ", ".join(sorted(methods)), review


def ingest_pdf(*, storage: RawFinancialsStorage, file_name: str, pdf_bytes: bytes, bank: str, year: str,
               table_recognition: bool = True, rights_confirmed: bool = False, save_original_pdf: bool = False,
               license_label: str = "User-provided · Research only (chưa xác minh thương mại)",
               log_cb: Callable[[str, str, float], None] | None = None):
    if not rights_confirmed:
        raise ValueError("Chưa xác nhận quyền xử lý tài liệu PDF")
    try:
        page_count = validate_pdf_bytes(file_name, pdf_bytes)
    except ValueError as exc:
        storage.record_failure(
            document_id=f"pdf-fail-{bank.strip().upper()}-{year}-{compute_sha256_bytes(pdf_bytes)[:10]}",
            file_name=file_name, bank=bank, year=year, source="pdf_local", source_path=file_name,
            ocr_engine="pdfplumber", license_label=license_label, error_message=str(exc), file_size=len(pdf_bytes),
        )
        raise
    if log_cb:
        log_cb("PDF", f"Đọc {page_count} trang PDF bằng công cụ cục bộ", 0.2)
    profile = "local-v1-tables" if table_recognition else "local-v1-text"
    doc_id, directory, output, digest = storage.prepare_pdf_document_dir(bank, year, file_name, pdf_bytes, profile)
    with writer_lock(directory / ".extract.lock"):
        old = storage.get_document(doc_id)
        if old and old.get("sha256") not in (None, digest):
            raise ValueError("The document identifier refers to different bytes")
        original = directory / "original.pdf"
        retained = original.is_file()
        if retained and compute_sha256_file(original) != digest:
            raise ValueError("Stored original differs from the requested document")
        hashes = (old or {}).get("output_sha256", {})
        cached = (old and old.get("ocr_status") == "completed" and
                  set(hashes) == set(LOCAL_PDF_OUTPUTS) and
                  all((output / n).is_file() and compute_sha256_file(output / n) == h for n, h in hashes.items()))
        if cached:
            method, review = old["ocr_engine"], []
            if (old.get("original_pdf_saved") == retained and (retained or not save_original_pdf)
                    and old["license"] == license_label):
                return old
        else:
            with tempfile.TemporaryDirectory() as temp:
                pdf = Path(temp) / "input.pdf"
                pdf.write_bytes(pdf_bytes)
                try:
                    method, review = extract(pdf, output, table_recognition)
                except Exception as exc:
                    if not old or old.get("storage_status") == "failed":
                        storage.record_failure(
                            document_id=doc_id, file_name=file_name, bank=bank, year=year, source="pdf_local",
                            source_path=file_name, ocr_engine="pdfplumber", license_label=license_label,
                            error_message=str(exc), file_size=len(pdf_bytes),
                        )
                    raise
        return storage.save_pdf_ocr_result(
            doc_id=doc_id, doc_dir=directory, ocr_dir=output, bank=bank, year=year,
            original_file_name=file_name, pdf_sha256=digest, pdf_size=len(pdf_bytes),
            save_original_pdf=save_original_pdf or retained,
            pdf_bytes=pdf_bytes if save_original_pdf and not retained else None,
            license_label=license_label, ocr_engine=method, table_recognition=table_recognition,
            review_pages=review)
