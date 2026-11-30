"""Raw Data Storage management for BIZMATH financial documents.

Stores original Hugging Face OCR artifacts and MinerU PDF OCR outputs under
``data/raw/financials/`` without modifying ``data/raw/macro/`` or ``data/raw/reports/``.
Stops strictly at Raw Data Storage.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = ROOT_DIR / "data"
BANKS_JSON_PATH = DEFAULT_DATA_DIR / "metadata" / "banks.json"

FALLBACK_BANKS = (
    "VCB", "CTG", "BID", "TCB", "VPB", "MBB", "ACB", "HDB", "SHB",
    "STB", "VIB", "TPB", "MSB", "LPB", "SSB", "OCB", "NAB", "EIB",
    "NVB", "ABB", "BAB", "VBB", "VAB", "KLB", "PGB", "BVB", "SGB",
)


def load_banks(banks_path: Path | None = None) -> list[str]:
    """Load the 27 target BIZMATH bank tickers from metadata/banks.json."""
    path = banks_path or BANKS_JSON_PATH
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        banks = data.get("banks")
        if isinstance(banks, list) and banks:
            return [str(b).strip().upper() for b in banks if str(b).strip()]
    return list(FALLBACK_BANKS)


def compute_sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def compute_sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def format_bytes(size: int | None) -> str:
    if size is None or size < 0:
        return "—"
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    if size < 1024 * 1024 * 1024:
        return f"{size / (1024 * 1024):.2f} MB"
    return f"{size / (1024 * 1024 * 1024):.2f} GB"


def sanitize_segment(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", str(value).strip())
    return cleaned.strip("._") or "unknown"


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    with NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
        tmp.write(text)
        tmp_path = Path(tmp.name)
    os.replace(tmp_path, path)


class RawFinancialsStorage:
    """Manages local Raw Data Storage under ``data/raw/financials/``."""

    def __init__(self, data_dir: Path | None = None) -> None:
        self.data_dir = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
        self.financials_dir = self.data_dir / "raw" / "financials"
        self.hf_dir = self.financials_dir / "huggingface"
        self.pdf_dir = self.financials_dir / "pdf"
        self.manifest_path = self.financials_dir / "manifest.json"
        self.financials_dir.mkdir(parents=True, exist_ok=True)
        self.hf_dir.mkdir(parents=True, exist_ok=True)
        self.pdf_dir.mkdir(parents=True, exist_ok=True)

    def _load_manifest(self) -> dict[str, dict[str, Any]]:
        if not self.manifest_path.exists():
            return {}
        try:
            data = json.loads(self.manifest_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("documents"), dict):
                return data["documents"]
        except (json.JSONDecodeError, OSError):
            pass
        return {}

    def _save_manifest(self, docs: dict[str, dict[str, Any]]) -> None:
        _atomic_write_json(
            self.manifest_path,
            {
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "documents": docs,
            },
        )

    def upsert_record(self, record: dict[str, Any]) -> dict[str, Any]:
        docs = self._load_manifest()
        docs[record["document_id"]] = record
        self._save_manifest(docs)
        return record

    def save_huggingface_file(
        self,
        *,
        bank: str,
        year: str,
        repo_id: str,
        repo_file_path: str,
        source_file_path: Path,
        license_label: str = "CC BY-NC 4.0 (research-only)",
    ) -> dict[str, Any]:
        """Store an untouched Hugging Face OCR file into Raw Storage."""
        bank_seg = sanitize_segment(bank.upper())
        year_seg = sanitize_segment(str(year))
        file_name = Path(repo_file_path).name
        target_dir = self.hf_dir / bank_seg / year_seg
        target_dir.mkdir(parents=True, exist_ok=True)

        # Avoid accidental overwrite of distinct repo paths sharing a basename
        target_path = target_dir / file_name
        sha256 = compute_sha256_file(source_file_path)
        if target_path.exists():
            existing_sha = compute_sha256_file(target_path)
            if existing_sha != sha256:
                stem = target_path.stem
                suffix = target_path.suffix
                target_path = target_dir / f"{stem}_{sha256[:8]}{suffix}"

        shutil.copy2(source_file_path, target_path)
        file_size = target_path.stat().st_size
        rel_raw_path = target_path.relative_to(self.data_dir.parent).as_posix()
        doc_id = f"hf-{bank_seg}-{year_seg}-{sha256[:12]}"
        ext = target_path.suffix.lstrip(".").upper() or "TXT"

        record: dict[str, Any] = {
            "document_id": doc_id,
            "file_name": target_path.name,
            "bank": bank_seg,
            "year": year_seg,
            "source": "huggingface",
            "source_label": "Hugging Face",
            "source_path": f"{repo_id}/{repo_file_path}",
            "ingested_at": datetime.now(timezone.utc).isoformat(),
            "ocr_engine": "tinixai/ocr_annual_financials (pre-OCR)",
            "ocr_status": "completed",
            "storage_status": "stored",
            "license": license_label,
            "sha256": sha256,
            "file_size": file_size,
            "file_size_human": format_bytes(file_size),
            "file_format": ext,
            "raw_path": rel_raw_path,
            "preview_path": str(target_path),
            "ocr_dir": str(target_dir),
            "error": None,
        }
        sidecar = target_dir / f"{target_path.name}.metadata.json"
        _atomic_write_json(sidecar, record)
        return self.upsert_record(record)

    def prepare_pdf_document_dir(self, bank: str, year: str, file_name: str, pdf_bytes: bytes) -> tuple[str, Path, Path, str]:
        """Create a collision-free document directory for a PDF MinerU ingestion."""
        bank_seg = sanitize_segment(bank.upper())
        year_seg = sanitize_segment(str(year))
        sha256 = compute_sha256_bytes(pdf_bytes)
        stem = sanitize_segment(Path(file_name).stem)[:40]
        doc_id = f"pdf-{bank_seg}-{year_seg}-{stem}-{sha256[:10]}"
        doc_dir = self.pdf_dir / bank_seg / year_seg / doc_id
        ocr_dir = doc_dir / "ocr"
        ocr_dir.mkdir(parents=True, exist_ok=True)
        return doc_id, doc_dir, ocr_dir, sha256

    def save_pdf_ocr_result(
        self,
        *,
        doc_id: str,
        doc_dir: Path,
        ocr_dir: Path,
        bank: str,
        year: str,
        original_file_name: str,
        pdf_sha256: str,
        pdf_size: int,
        save_original_pdf: bool,
        pdf_bytes: bytes | None,
        license_label: str,
        ocr_engine: str,
        table_recognition: bool,
    ) -> dict[str, Any]:
        """Finalize metadata and manifest after MinerU writes native OCR outputs."""
        if save_original_pdf and pdf_bytes is not None:
            (doc_dir / "original.pdf").write_bytes(pdf_bytes)

        output_files = sorted(
            [p for p in ocr_dir.rglob("*") if p.is_file()],
            key=lambda p: p.name,
        )
        total_ocr_size = sum(p.stat().st_size for p in output_files)
        formats = sorted({p.suffix.lstrip(".").upper() for p in output_files if p.suffix})
        md_file = ocr_dir / "markdown.md"
        preview_file = md_file if md_file.exists() else (output_files[0] if output_files else None)
        rel_ocr_path = ocr_dir.relative_to(self.data_dir.parent).as_posix()

        record: dict[str, Any] = {
            "document_id": doc_id,
            "file_name": original_file_name,
            "bank": sanitize_segment(bank.upper()),
            "year": sanitize_segment(str(year)),
            "source": "pdf_mineru",
            "source_label": "Upload PDF (MinerU)",
            "source_path": original_file_name,
            "ingested_at": datetime.now(timezone.utc).isoformat(),
            "ocr_engine": ocr_engine,
            "table_recognition": table_recognition,
            "ocr_status": "completed",
            "storage_status": "stored",
            "license": license_label,
            "original_pdf_saved": bool(save_original_pdf and pdf_bytes is not None),
            "sha256": pdf_sha256,
            "file_size": total_ocr_size or pdf_size,
            "file_size_human": format_bytes(total_ocr_size or pdf_size),
            "pdf_size": pdf_size,
            "file_format": " + ".join(formats) if formats else "OCR",
            "raw_path": rel_ocr_path,
            "preview_path": str(preview_file) if preview_file else "",
            "ocr_dir": str(ocr_dir),
            "ocr_files": [p.relative_to(ocr_dir).as_posix() for p in output_files],
            "error": None,
        }
        _atomic_write_json(doc_dir / "metadata.json", record)
        return self.upsert_record(record)

    def record_failure(
        self,
        *,
        document_id: str,
        file_name: str,
        bank: str,
        year: str,
        source: str,
        source_path: str,
        ocr_engine: str,
        license_label: str,
        error_message: str,
        file_size: int | None = None,
        file_format: str = "PDF",
        ocr_status: str = "failed",
        storage_status: str = "failed",
    ) -> dict[str, Any]:
        """Record a real failed ingestion task so the UI displays accurate counts and errors."""
        record: dict[str, Any] = {
            "document_id": document_id,
            "file_name": file_name,
            "bank": sanitize_segment(bank.upper()),
            "year": sanitize_segment(str(year)),
            "source": source,
            "source_label": "Hugging Face" if source == "huggingface" else "Upload PDF (MinerU)",
            "source_path": source_path,
            "ingested_at": datetime.now(timezone.utc).isoformat(),
            "ocr_engine": ocr_engine,
            "ocr_status": ocr_status,
            "storage_status": storage_status,
            "license": license_label,
            "sha256": None,
            "file_size": file_size,
            "file_size_human": format_bytes(file_size),
            "file_format": file_format,
            "raw_path": "",
            "preview_path": "",
            "ocr_dir": "",
            "error": error_message,
        }
        return self.upsert_record(record)

    def list_documents(self, bank: str | None = None, source: str | None = None) -> dict[str, Any]:
        docs = list(self._load_manifest().values())
        docs.sort(key=lambda d: d.get("ingested_at", ""), reverse=True)

        if bank and bank != "ALL":
            docs = [d for d in docs if d.get("bank") == bank]
        if source and source != "ALL":
            docs = [d for d in docs if d.get("source") == source]

        total = len(docs)
        ocr_completed = sum(1 for d in docs if d.get("ocr_status") == "completed")
        stored_raw = sum(1 for d in docs if d.get("storage_status") == "stored")
        failed = sum(
            1 for d in docs
            if d.get("ocr_status") == "failed" or d.get("storage_status") == "failed"
        )
        return {
            "stats": {
                "total": total,
                "ocr_completed": ocr_completed,
                "stored_raw": stored_raw,
                "failed": failed,
            },
            "documents": docs,
        }

    def get_document(self, document_id: str) -> dict[str, Any] | None:
        return self._load_manifest().get(document_id)

    def delete_document(self, document_id: str) -> dict[str, Any]:
        """Remove a document record and its stored files under data/raw/financials/."""
        docs = self._load_manifest()
        record = docs.get(document_id)
        if not record:
            raise FileNotFoundError(f"Document not found: {document_id}")

        if record.get("source") == "huggingface":
            preview_str = record.get("preview_path") or ""
            if preview_str:
                p = Path(preview_str).resolve()
                hf_root = self.hf_dir.resolve()
                if p.is_relative_to(hf_root) and p.is_file():
                    p.unlink(missing_ok=True)
                    sidecar = p.parent / f"{p.name}.metadata.json"
                    sidecar.unlink(missing_ok=True)
        elif record.get("source") == "pdf_mineru":
            ocr_str = record.get("ocr_dir") or ""
            if ocr_str:
                doc_dir = Path(ocr_str).resolve().parent
                pdf_root = self.pdf_dir.resolve()
                if doc_dir.is_relative_to(pdf_root) and doc_dir.exists() and doc_dir != pdf_root:
                    shutil.rmtree(doc_dir, ignore_errors=True)

        docs.pop(document_id, None)
        self._save_manifest(docs)
        return record

    def read_preview(self, document_id: str, max_chars: int = 80_000) -> dict[str, Any]:
        record = self.get_document(document_id)
        if not record:
            raise FileNotFoundError(f"Document not found: {document_id}")
        preview_path_str = record.get("preview_path") or ""
        if not preview_path_str:
            raise FileNotFoundError(f"No OCR preview file available for {document_id}")
        preview_path = Path(preview_path_str)
        if not preview_path.exists():
            raise FileNotFoundError(f"OCR file missing on disk: {preview_path}")
        raw_text = preview_path.read_text(encoding="utf-8", errors="replace")
        truncated = len(raw_text) > max_chars
        return {
            "document": record,
            "content": raw_text[:max_chars],
            "truncated": truncated,
            "total_chars": len(raw_text),
            "preview_file": preview_path.name,
        }
