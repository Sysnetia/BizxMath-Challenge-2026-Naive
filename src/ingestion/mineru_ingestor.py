"""PDF upload and MinerU OCR ingestion for BIZMATH.

Validates uploaded PDFs, runs MinerU 4.2.3 locally to extract Markdown, JSON,
images, and table structures, and persists native MinerU artifacts into
Raw Data Storage without downstream financial parsing.
"""

from __future__ import annotations

import io
import tempfile
from pathlib import Path
from typing import Any, Callable

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from .storage import RawFinancialsStorage, compute_sha256_bytes, format_bytes

LogCallback = Callable[[str, str, float | None], None]


def _noop_log(level: str, message: str, progress: float | None = None) -> None:
    pass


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


def _run_mineru_parse(pdf_path: Path, ocr_dir: Path, table_recognition: bool) -> str:
    """Execute MinerU 4.2.3 local parse and save native outputs to ocr_dir."""
    import mineru
    from mineru.parser.writer import FileBasedDataWriter

    tier = "standard" if table_recognition else "flash"
    result = mineru.parse(
        pdf_path,
        tier=tier,
        ocr_mode="auto",
        image_analysis=table_recognition,
    )
    writer = FileBasedDataWriter(str(ocr_dir))
    result.save(writer)
    return f"mineru {getattr(mineru, '__version__', '4.2.3')} (tier={tier})"


def ingest_pdf_with_mineru(
    *,
    storage: RawFinancialsStorage,
    file_name: str,
    pdf_bytes: bytes,
    bank: str,
    year: str,
    table_recognition: bool = True,
    rights_confirmed: bool = False,
    save_original_pdf: bool = False,
    license_label: str = "User-provided · Research only (chưa xác minh thương mại)",
    log_cb: LogCallback | None = None,
) -> dict[str, Any]:
    """Validate an uploaded PDF, run MinerU OCR, and store native outputs in Raw Storage."""
    emit = log_cb or _noop_log
    bank_code = bank.strip().upper()
    year_str = str(year).strip()

    emit("PDF", f"Tiếp nhận file: {file_name} ({format_bytes(len(pdf_bytes))})", 0.05)

    if not rights_confirmed:
        msg = "Chưa xác nhận quyền sử dụng/xử lý tài liệu PDF."
        emit("ERROR", msg, None)
        raise ValueError(msg)

    try:
        page_count = validate_pdf_bytes(file_name, pdf_bytes)
        emit("PDF", f"Kiểm tra PDF hợp lệ ({page_count} trang).", 0.15)
    except Exception as exc:
        emit("ERROR", f"PDF không hợp lệ: {exc}", None)
        storage.record_failure(
            document_id=f"pdf-fail-{bank_code}-{year_str}-{compute_sha256_bytes(pdf_bytes)[:10]}",
            file_name=file_name,
            bank=bank_code,
            year=year_str,
            source="pdf_mineru",
            source_path=file_name,
            ocr_engine="mineru",
            license_label=license_label,
            error_message=str(exc),
            file_size=len(pdf_bytes),
            file_format="PDF",
            ocr_status="failed",
            storage_status="failed",
        )
        raise

    doc_id, doc_dir, ocr_dir, pdf_sha256 = storage.prepare_pdf_document_dir(
        bank_code, year_str, file_name, pdf_bytes
    )

    mode_desc = "có nhận diện bảng biểu (tier=standard)" if table_recognition else "nhanh (tier=flash)"
    emit("MINERU", f"Khởi chạy MinerU OCR ({mode_desc}) cho {page_count} trang...", 0.3)

    try:
        with tempfile.TemporaryDirectory(prefix="bizmath_pdf_") as tmp_dir:
            tmp_pdf = Path(tmp_dir) / "input.pdf"
            tmp_pdf.write_bytes(pdf_bytes)
            ocr_engine = _run_mineru_parse(tmp_pdf, ocr_dir, table_recognition=table_recognition)
        emit("MINERU", f"OCR hoàn thành ({ocr_engine}). Đang lưu kết quả nguyên bản...", 0.85)
    except Exception as exc:
        err_msg = f"MinerU OCR thất bại: {exc}"
        emit("ERROR", err_msg, None)
        storage.record_failure(
            document_id=doc_id,
            file_name=file_name,
            bank=bank_code,
            year=year_str,
            source="pdf_mineru",
            source_path=file_name,
            ocr_engine="mineru",
            license_label=license_label,
            error_message=str(exc),
            file_size=len(pdf_bytes),
            file_format="PDF",
            ocr_status="failed",
            storage_status="failed",
        )
        raise

    record = storage.save_pdf_ocr_result(
        doc_id=doc_id,
        doc_dir=doc_dir,
        ocr_dir=ocr_dir,
        bank=bank_code,
        year=year_str,
        original_file_name=file_name,
        pdf_sha256=pdf_sha256,
        pdf_size=len(pdf_bytes),
        save_original_pdf=save_original_pdf and rights_confirmed,
        pdf_bytes=pdf_bytes if (save_original_pdf and rights_confirmed) else None,
        license_label=license_label,
        ocr_engine=ocr_engine,
        table_recognition=table_recognition,
    )
    emit(
        "RAW",
        f"Đã lưu kết quả OCR vào Raw: {record['raw_path']} ({len(record.get('ocr_files', []))} files)",
        1.0,
    )
    return record
