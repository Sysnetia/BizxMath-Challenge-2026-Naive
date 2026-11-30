"""Hugging Face OCR dataset ingestion for BIZMATH.

Connects to ``tinixai/ocr_annual_financials`` (CC BY-NC 4.0, research-only),
lists matching pre-OCR files for a selected bank and reporting year(s),
and downloads only the requested files into Raw Data Storage without
re-running OCR.
"""

from __future__ import annotations

import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from huggingface_hub import HfApi, hf_hub_download
from huggingface_hub.errors import EntryNotFoundError, RepositoryNotFoundError

from .storage import RawFinancialsStorage, format_bytes

DEFAULT_HF_REPO = "tinixai/ocr_annual_financials"
DEFAULT_HF_LICENSE = "CC BY-NC 4.0 (research-only)"

LogCallback = Callable[[str, str, float | None], None]


@dataclass
class HfRemoteFile:
    repo_path: str
    file_name: str
    bank: str
    year: str
    size: int | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "repo_path": self.repo_path,
            "file_name": self.file_name,
            "bank": self.bank,
            "year": self.year,
            "size": self.size,
            "size_human": format_bytes(self.size),
        }


def _noop_log(level: str, message: str, progress: float | None = None) -> None:
    pass


def get_dataset_license_info(repo_id: str = DEFAULT_HF_REPO) -> dict[str, Any]:
    """Fetch dataset card metadata to verify license before downloading."""
    api = HfApi()
    info = api.dataset_info(repo_id)
    card_license = None
    if info.card_data is not None:
        card_license = getattr(info.card_data, "license", None)
    return {
        "repo_id": info.id,
        "license": card_license or "unknown",
        "research_only": True,
    }


def list_bank_years(repo_id: str, bank: str) -> list[str]:
    """List available reporting years for a bank ticker in the HF dataset."""
    api = HfApi()
    bank_code = bank.strip().upper()
    prefix = f"ocr_results/{bank_code}"
    try:
        entries = list(
            api.list_repo_tree(
                repo_id,
                path_in_repo=prefix,
                repo_type="dataset",
                recursive=False,
            )
        )
    except (EntryNotFoundError, RepositoryNotFoundError):
        return []

    years: list[str] = []
    for entry in entries:
        name = entry.path.split("/")[-1]
        if name.isdigit() and len(name) == 4:
            years.append(name)
    return sorted(years, reverse=True)


def find_matching_files(
    repo_id: str,
    bank: str,
    year: str | None = None,
    all_years: bool = False,
) -> list[HfRemoteFile]:
    """Find matching OCR files in the HF dataset without downloading them."""
    api = HfApi()
    bank_code = bank.strip().upper()
    if all_years or not year or year == "ALL":
        path_in_repo = f"ocr_results/{bank_code}"
    else:
        path_in_repo = f"ocr_results/{bank_code}/{str(year).strip()}"

    try:
        entries = list(
            api.list_repo_tree(
                repo_id,
                path_in_repo=path_in_repo,
                repo_type="dataset",
                recursive=True,
            )
        )
    except (EntryNotFoundError, RepositoryNotFoundError):
        return []

    matches: list[HfRemoteFile] = []
    for entry in entries:
        # RepoFile has 'size', RepoFolder does not
        size = getattr(entry, "size", None)
        if size is None:
            continue
        parts = entry.path.split("/")
        # Expected: ocr_results/<BANK>/<YEAR>/<DOC>/<FILE>
        file_year = parts[2] if len(parts) >= 4 and parts[2].isdigit() else (year or "unknown")
        matches.append(
            HfRemoteFile(
                repo_path=entry.path,
                file_name=parts[-1],
                bank=bank_code,
                year=file_year,
                size=size,
            )
        )
    matches.sort(key=lambda item: (item.year, item.file_name), reverse=True)
    return matches


def ingest_from_huggingface(
    *,
    storage: RawFinancialsStorage,
    repo_id: str = DEFAULT_HF_REPO,
    bank: str,
    year: str | None = None,
    all_years: bool = False,
    license_confirmed: bool = False,
    log_cb: LogCallback | None = None,
) -> dict[str, Any]:
    """Download matching pre-OCR files from Hugging Face into Raw Storage."""
    emit = log_cb or _noop_log
    bank_code = bank.strip().upper()

    if not license_confirmed:
        msg = "Chưa xác nhận quyền sử dụng dữ liệu (CC BY-NC 4.0 · Research only)."
        emit("ERROR", msg, None)
        raise ValueError(msg)

    emit("HF", f"Kết nối Hugging Face dataset: {repo_id}", 0.05)
    try:
        ds_info = get_dataset_license_info(repo_id)
        emit("HF", f"Xác minh dataset license: {ds_info['license']} (research-only)", 0.1)
    except Exception as exc:
        emit("ERROR", f"Không thể kết nối Hugging Face dataset {repo_id}: {exc}", None)
        raise

    scope_desc = "tất cả các năm" if all_years else f"năm {year}"
    emit("HF", f"Tìm kiếm file OCR cho {bank_code} ({scope_desc})...", 0.15)
    files = find_matching_files(repo_id, bank_code, year=year, all_years=all_years)
    if not files:
        msg = f"Không tìm thấy file OCR phù hợp cho {bank_code} ({scope_desc}) trong {repo_id}."
        emit("WARN", msg, 1.0)
        return {"downloaded": [], "failed": [], "total_found": 0}

    total = len(files)
    emit("HF", f"Tìm thấy {total} file phù hợp. Bắt đầu tải vào Raw Storage...", 0.2)

    downloaded: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []

    with tempfile.TemporaryDirectory(prefix="bizmath_hf_") as tmp_dir:
        for idx, item in enumerate(files, start=1):
            progress = 0.2 + 0.75 * (idx / total)
            emit("DOWNLOAD", f"[{idx}/{total}] Đang tải {item.file_name} ({format_bytes(item.size)})...", progress)
            try:
                local_cached = hf_hub_download(
                    repo_id=repo_id,
                    filename=item.repo_path,
                    repo_type="dataset",
                    local_dir=tmp_dir,
                )
                record = storage.save_huggingface_file(
                    bank=item.bank,
                    year=item.year,
                    repo_id=repo_id,
                    repo_file_path=item.repo_path,
                    source_file_path=Path(local_cached),
                    license_label=f"{ds_info['license']} (research-only)",
                )
                downloaded.append(record)
                emit("RAW", f"Đã lưu Raw: {record['raw_path']}", progress)
            except Exception as exc:
                err_msg = f"Lỗi tải {item.repo_path}: {exc}"
                emit("ERROR", err_msg, progress)
                fail_rec = storage.record_failure(
                    document_id=f"hf-fail-{item.bank}-{item.year}-{idx}-{abs(hash(item.repo_path)) % 100000}",
                    file_name=item.file_name,
                    bank=item.bank,
                    year=item.year,
                    source="huggingface",
                    source_path=f"{repo_id}/{item.repo_path}",
                    ocr_engine="tinixai/ocr_annual_financials (pre-OCR)",
                    license_label=f"{ds_info['license']} (research-only)",
                    error_message=str(exc),
                    file_size=item.size,
                    file_format=Path(item.file_name).suffix.lstrip(".").upper() or "TXT",
                    ocr_status="completed",
                    storage_status="failed",
                )
                failed.append(fail_rec)

    emit("DONE", f"Hoàn tất Hugging Face ingestion: {len(downloaded)} thành công, {len(failed)} lỗi.", 1.0)
    return {
        "total_found": total,
        "downloaded": downloaded,
        "failed": failed,
    }
