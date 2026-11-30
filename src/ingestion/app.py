"""FastAPI web server for BIZMATH MVP — Dual Input Raw Data Ingestion Interface.

Connects the two-column BIZMATH UI to real Hugging Face dataset downloads
and local MinerU PDF OCR, stopping strictly at Raw Data Storage.
"""

from __future__ import annotations

import argparse
import io
import threading
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .hf_ingestor import (
    DEFAULT_HF_REPO,
    find_matching_files,
    ingest_from_huggingface,
    list_bank_years,
)
from .mineru_ingestor import ingest_pdf_with_mineru
from .storage import RawFinancialsStorage, load_banks

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
STATIC_DIR = Path(__file__).resolve().parent / "static"
DEFAULT_YEARS = [str(y) for y in range(2026, 2014, -1)]


class PipelineLogStore:
    """Thread-safe in-memory ring buffer for real pipeline events."""

    def __init__(self, max_entries: int = 300) -> None:
        self._lock = threading.Lock()
        self._entries: list[dict[str, Any]] = []
        self._max = max_entries
        self._status = "IDLE"
        self.append("SYSTEM", "Raw ingestion initialized.")
        self.append("SYSTEM", "Waiting for input source (Hugging Face API or Upload PDF).")

    def set_status(self, status: str) -> None:
        with self._lock:
            self._status = status

    def append(self, level: str, message: str, detail: str | None = None) -> None:
        ts = datetime.now(timezone.utc).astimezone().strftime("%H:%M:%S")
        entry = {
            "ts": ts,
            "level": level,
            "message": message,
            "detail": detail,
        }
        with self._lock:
            self._entries.append(entry)
            if len(self._entries) > self._max:
                self._entries = self._entries[-self._max :]

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "status": self._status,
                "entries": list(self._entries),
            }


class JobManager:
    """Tracks background ingestion jobs and their real progress."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[str, dict[str, Any]] = {}

    def create(self, kind: str) -> str:
        job_id = uuid.uuid4().hex[:12]
        with self._lock:
            self._jobs[job_id] = {
                "job_id": job_id,
                "kind": kind,
                "status": "running",
                "progress": 0.0,
                "message": "Đang khởi tạo...",
                "result": None,
                "error": None,
            }
        return job_id

    def update(self, job_id: str, *, progress: float | None = None, message: str | None = None) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return
            if progress is not None:
                job["progress"] = max(0.0, min(1.0, float(progress)))
            if message is not None:
                job["message"] = message

    def complete(self, job_id: str, result: Any) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return
            job["status"] = "completed"
            job["progress"] = 1.0
            job["result"] = result

    def fail(self, job_id: str, error: str) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return
            job["status"] = "failed"
            job["error"] = error
            job["message"] = error

    def get(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return dict(job) if job else None


class HfIngestRequest(BaseModel):
    repo_id: str = DEFAULT_HF_REPO
    bank: str
    year: str | None = None
    all_years: bool = False
    license_confirmed: bool = False


def create_app(data_dir: Path | None = None) -> FastAPI:
    app = FastAPI(title="BIZMATH — Raw Data Ingestion", version="0.4.0")
    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    storage = RawFinancialsStorage(data_dir=data_dir)
    logs = PipelineLogStore()
    jobs = JobManager()

    @app.middleware("http")
    async def allow_iframe_embedding(request, call_next):
        response = await call_next(request)
        # Allow embedding in Google Sites or standalone browser
        if "x-frame-options" in response.headers:
            del response.headers["x-frame-options"]
        return response

    @app.get("/", response_class=HTMLResponse)
    def index() -> HTMLResponse:
        html_path = TEMPLATES_DIR / "index.html"
        return HTMLResponse(html_path.read_text(encoding="utf-8"))

    @app.get("/api/config")
    def get_config() -> dict[str, Any]:
        return {
            "banks": load_banks(),
            "default_hf_repo": DEFAULT_HF_REPO,
            "default_years": DEFAULT_YEARS,
            "raw_dir": str(storage.financials_dir),
        }

    @app.get("/api/logs")
    def get_logs() -> dict[str, Any]:
        return logs.snapshot()

    @app.get("/api/hf/years")
    def api_hf_years(
        repo_id: str = Query(DEFAULT_HF_REPO),
        bank: str = Query("VCB"),
    ) -> dict[str, Any]:
        try:
            years = list_bank_years(repo_id, bank)
            return {"bank": bank.upper(), "years": years}
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Không thể lấy danh sách năm từ Hugging Face: {exc}") from exc

    @app.get("/api/hf/files")
    def api_hf_files(
        repo_id: str = Query(DEFAULT_HF_REPO),
        bank: str = Query("VCB"),
        year: str | None = Query(None),
        all_years: bool = Query(False),
    ) -> dict[str, Any]:
        try:
            files = find_matching_files(repo_id, bank, year=year, all_years=all_years)
            total_bytes = sum(f.size or 0 for f in files)
            logs.append(
                "HF",
                f"Tìm thấy {len(files)} file phù hợp cho {bank.upper()} ({'tất cả các năm' if all_years else year}).",
                detail=f"repo={repo_id}",
            )
            return {
                "repo_id": repo_id,
                "bank": bank.upper(),
                "count": len(files),
                "total_bytes": total_bytes,
                "files": [f.to_dict() for f in files],
            }
        except Exception as exc:
            logs.append("ERROR", f"Lỗi tìm file Hugging Face: {exc}")
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.post("/api/hf/ingest")
    def api_hf_ingest(req: HfIngestRequest) -> dict[str, Any]:
        if not req.license_confirmed:
            raise HTTPException(
                status_code=400,
                detail="Vui lòng xác nhận giấy phép CC BY-NC 4.0 (Research only) trước khi tải.",
            )
        job_id = jobs.create("huggingface")
        logs.set_status("RUNNING")

        def _worker() -> None:
            def _cb(level: str, msg: str, progress: float | None) -> None:
                logs.append(level, msg)
                jobs.update(job_id, progress=progress, message=msg)

            try:
                result = ingest_from_huggingface(
                    storage=storage,
                    repo_id=req.repo_id,
                    bank=req.bank,
                    year=req.year,
                    all_years=req.all_years,
                    license_confirmed=req.license_confirmed,
                    log_cb=_cb,
                )
                jobs.complete(job_id, result)
                logs.set_status("IDLE" if not result.get("failed") else "ERROR")
            except Exception as exc:
                jobs.fail(job_id, str(exc))
                logs.set_status("ERROR")

        threading.Thread(target=_worker, daemon=True).start()
        return {"job_id": job_id}

    @app.post("/api/pdf/ingest")
    async def api_pdf_ingest(
        file: UploadFile = File(...),
        bank: str = Form(...),
        year: str = Form(...),
        table_recognition: bool = Form(True),
        rights_confirmed: bool = Form(False),
        save_original_pdf: bool = Form(False),
        license_label: str = Form("User-provided · Research only (chưa xác minh thương mại)"),
    ) -> dict[str, Any]:
        if not rights_confirmed:
            raise HTTPException(
                status_code=400,
                detail="Vui lòng xác nhận quyền xử lý tài liệu PDF trước khi chạy MinerU.",
            )
        file_name = file.filename or "uploaded.pdf"
        pdf_bytes = await file.read()
        job_id = jobs.create("pdf_mineru")
        logs.set_status("RUNNING")

        def _worker() -> None:
            def _cb(level: str, msg: str, progress: float | None) -> None:
                logs.append(level, msg)
                jobs.update(job_id, progress=progress, message=msg)

            try:
                record = ingest_pdf_with_mineru(
                    storage=storage,
                    file_name=file_name,
                    pdf_bytes=pdf_bytes,
                    bank=bank,
                    year=year,
                    table_recognition=table_recognition,
                    rights_confirmed=rights_confirmed,
                    save_original_pdf=save_original_pdf,
                    license_label=license_label,
                    log_cb=_cb,
                )
                jobs.complete(job_id, record)
                logs.set_status("IDLE")
            except Exception as exc:
                jobs.fail(job_id, str(exc))
                logs.set_status("ERROR")

        threading.Thread(target=_worker, daemon=True).start()
        return {"job_id": job_id}

    @app.get("/api/jobs/{job_id}")
    def api_job_status(job_id: str) -> dict[str, Any]:
        job = jobs.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Không tìm thấy tác vụ.")
        return job

    @app.get("/api/raw/documents")
    def api_raw_documents(
        bank: str = Query("ALL"),
        source: str = Query("ALL"),
    ) -> dict[str, Any]:
        return storage.list_documents(bank=bank, source=source)

    @app.get("/api/raw/documents/{document_id}/preview")
    def api_raw_preview(document_id: str) -> dict[str, Any]:
        try:
            return storage.read_preview(document_id)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.delete("/api/raw/documents/{document_id}")
    def api_raw_delete(document_id: str) -> dict[str, Any]:
        try:
            record = storage.delete_document(document_id)
            logs.append("RAW", f"Đã xóa tài liệu khỏi Raw: {record['file_name']}", detail=document_id)
            return {"deleted": document_id, "file_name": record["file_name"]}
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/raw/documents/{document_id}/download")
    def api_raw_download(document_id: str, bundle: bool = Query(False)):
        record = storage.get_document(document_id)
        if not record:
            raise HTTPException(status_code=404, detail="Không tìm thấy tài liệu.")

        if bundle and record.get("source") == "pdf_mineru" and record.get("ocr_dir"):
            ocr_dir = Path(record["ocr_dir"])
            if not ocr_dir.exists():
                raise HTTPException(status_code=404, detail="Thư mục OCR không tồn tại.")
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
                for path in ocr_dir.rglob("*"):
                    if path.is_file():
                        zf.write(path, path.relative_to(ocr_dir).as_posix())
            buf.seek(0)
            zip_name = f"{Path(record['file_name']).stem}_mineru_ocr.zip"
            return StreamingResponse(
                buf,
                media_type="application/zip",
                headers={"Content-Disposition": f'attachment; filename="{zip_name}"'},
            )

        preview_path_str = record.get("preview_path") or ""
        if not preview_path_str or not Path(preview_path_str).exists():
            raise HTTPException(status_code=404, detail="Không tìm thấy file OCR để tải xuống.")
        p = Path(preview_path_str)
        download_name = (
            f"{Path(record['file_name']).stem}_{p.name}"
            if record.get("source") == "pdf_mineru"
            else p.name
        )
        return FileResponse(p, filename=download_name)

    return app


app = create_app()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run BIZMATH Raw Data Ingestion UI")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8501)
    args = parser.parse_args()

    import uvicorn

    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
