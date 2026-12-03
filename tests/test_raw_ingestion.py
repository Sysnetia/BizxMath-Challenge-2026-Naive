"""Exercise the local PDF upload and archived OCR browser with synthetic fixtures."""

from __future__ import annotations

import io
import json
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from src.ingestion import financial_inbox
from src.ingestion.app import create_app
from src.ingestion.mineru_ingestor import ingest_pdf_with_mineru, validate_pdf_bytes
from src.ingestion.pdf_ingestor import ingest_pdf
from src.ingestion.storage import RawFinancialsStorage, load_banks


def _make_blank_pdf_bytes() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _make_text_pdf_bytes() -> bytes:
    writer = PdfWriter()
    page = writer.add_blank_page(width=200, height=200)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                             NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})})
    content = DecodedStreamObject()
    content.set_data(b"BT /F1 12 Tf 20 100 Td (Native extraction fixture) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(content)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


class RawIngestionTests(unittest.TestCase):
    def test_load_27_banks_from_metadata(self) -> None:
        banks = load_banks()
        self.assertEqual(len(banks), 27)
        self.assertIn("VCB", banks)
        self.assertIn("SGB", banks)

    def test_pdf_validation_and_local_extraction(self) -> None:
        with self.assertRaises(ValueError):
            validate_pdf_bytes("notes.txt", b"hello")
        with self.assertRaises(ValueError):
            validate_pdf_bytes("bad.pdf", b"not a pdf")

        pdf_bytes = _make_text_pdf_bytes()
        self.assertEqual(validate_pdf_bytes("valid.pdf", pdf_bytes), 1)

        with tempfile.TemporaryDirectory() as tmp:
            storage = RawFinancialsStorage(data_dir=Path(tmp) / "data")

            with self.assertRaises(ValueError):
                ingest_pdf_with_mineru(
                    storage=storage,
                    file_name="vcb_2024.pdf",
                    pdf_bytes=pdf_bytes,
                    bank="VCB",
                    year="2024",
                    rights_confirmed=False,
                )

            args = dict(storage=storage, file_name="vcb_2024.pdf", pdf_bytes=pdf_bytes,
                        bank="VCB", year="2024", table_recognition=True, rights_confirmed=True)
            rec = ingest_pdf_with_mineru(**args)
            with patch("src.ingestion.pdf_ingestor.extract", side_effect=AssertionError("Repeated extraction")):
                self.assertEqual(ingest_pdf_with_mineru(**args), rec)
            page = json.loads((Path(rec["ocr_dir"]) / "structured_content.json").read_bytes())[0]
            self.assertEqual((page["text"], page["page_idx"]), ("Native extraction fixture", 0))
            with patch("src.ingestion.pdf_ingestor.scan_text", side_effect=RuntimeError("OCR unavailable")):
                pending = ingest_pdf_with_mineru(**{**args, "pdf_bytes": _make_blank_pdf_bytes()})
            self.assertEqual((pending["ocr_status"], pending["review_pages"]), ("review_required", [1]))
            self.assertEqual(rec["ocr_status"], "completed")
            self.assertEqual(rec["storage_status"], "stored")
            self.assertFalse(rec["original_pdf_saved"])
            doc_dir = Path(rec["ocr_dir"]).parent
            self.assertFalse((doc_dir / "original.pdf").exists())
            self.assertTrue((Path(rec["ocr_dir"]) / "markdown.md").exists())
            self.assertTrue((doc_dir / "metadata.json").exists())

    def test_cached_original_matches_disk_and_current_retention_request(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "data"
            pdf_bytes = _make_text_pdf_bytes()
            args = dict(storage=RawFinancialsStorage(data), file_name="fixture.pdf", pdf_bytes=pdf_bytes,
                        bank="VCB", year="2024", rights_confirmed=True)
            record = ingest_pdf(**args)
            original = Path(record["ocr_dir"]).parent / "original.pdf"
            with patch("src.ingestion.pdf_ingestor.extract", side_effect=AssertionError("Repeated extraction")):
                self.assertTrue(ingest_pdf(**args, save_original_pdf=True)["original_pdf_saved"])
                self.assertEqual(original.read_bytes(), pdf_bytes)
                self.assertTrue(ingest_pdf(**args)["original_pdf_saved"])
                original.unlink()
                self.assertFalse(ingest_pdf(**args)["original_pdf_saved"])
                self.assertFalse(original.exists())
                ingest_pdf(**args, save_original_pdf=True)
                original.unlink()
                self.assertTrue(ingest_pdf(**args, save_original_pdf=True)["original_pdf_saved"])
                self.assertEqual(original.read_bytes(), pdf_bytes)
                original.write_bytes(b"altered fixture")
                with self.assertRaisesRegex(ValueError, "Stored original differs"):
                    ingest_pdf(**args, save_original_pdf=True)
                self.assertEqual(original.read_bytes(), b"altered fixture")

    def test_altered_ocr_is_held_until_repaired_from_the_pdf(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data = (Path(tmp) / "data").resolve()
            args = dict(storage=RawFinancialsStorage(data), file_name="fixture.pdf", pdf_bytes=_make_text_pdf_bytes(),
                        bank="VCB", year="2024", rights_confirmed=True, save_original_pdf=True)
            record = ingest_pdf(**args)
            output = Path(record["ocr_dir"]) / "structured_content.json"
            documents, issues, _ = financial_inbox._inputs([data])
            self.assertEqual((len(documents), issues), (1, []))
            output.write_bytes(b"[]")
            documents, issues, _ = financial_inbox._inputs([data])
            self.assertFalse(documents)
            self.assertIn("OCR_OUTPUT_CHECKSUM_MISMATCH", {i["rule"] for i in issues})
            repaired = ingest_pdf(**args)
            self.assertEqual(repaired["output_sha256"], record["output_sha256"])
            documents, issues, _ = financial_inbox._inputs([data])
            self.assertEqual((len(documents), issues), (1, []))
            args["storage"].upsert_record({**repaired, "raw_path": str(output.relative_to(data.parent))})
            documents, issues, _ = financial_inbox._inputs([data])
            self.assertFalse(documents)
            self.assertIn("UNVERIFIED_DELIVERY_RECEIPT", {i["rule"] for i in issues})

    def test_upload_job_preview_bundle_and_legacy_archive(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "data"
            storage = RawFinancialsStorage(data)
            legacy_dir = storage.pdf_dir / "VCB/2024/legacy/ocr"
            legacy_dir.mkdir(parents=True)
            preview = legacy_dir / "archived.md"
            preview.write_text("Archived fixture", encoding="utf-8")
            original = legacy_dir.parent / "original.pdf"
            pdf_bytes = _make_text_pdf_bytes()
            original.write_bytes(pdf_bytes)
            legacy = {"document_id": "legacy", "file_name": "Báo cáo.pdf", "source": "pdf_mineru",
                      "ocr_dir": str(legacy_dir), "preview_path": str(preview)}
            storage.upsert_record(legacy)
            with TestClient(create_app(data)) as client:
                upload = {"file": ("Báo cáo.pdf", pdf_bytes, "application/pdf")}
                form = {"bank": "VCB", "year": "2024", "save_original_pdf": "true"}
                self.assertEqual(client.post("/api/pdf/ingest", data=form, files=upload).status_code, 400)
                form["rights_confirmed"] = "true"

                def run_job(files):
                    posted = client.post("/api/pdf/ingest", data=form, files=files)
                    posted.raise_for_status()
                    job_path = "/api/jobs/" + posted.json()["job_id"]
                    deadline = time.monotonic() + 10
                    while time.monotonic() < deadline:
                        job = client.get(job_path).json()
                        if job["status"] != "running":
                            return job
                        time.sleep(0.02)
                    self.fail("Upload job did not finish")

                job = run_job(upload)
                self.assertEqual(job["status"], "completed", job.get("error"))
                record = job["result"]
                self.assertEqual((record["source"], record["ocr_status"]), ("pdf_local", "completed"))
                self.assertEqual((Path(record["ocr_dir"]).parent / "original.pdf").read_bytes(), pdf_bytes)
                for doc_id, expected, members in (
                    (record["document_id"], "Native extraction fixture", {"markdown.md", "structured_content.json"}),
                    ("legacy", "Archived fixture", {"archived.md"}),
                ):
                    url = "/api/raw/documents/" + doc_id
                    self.assertIn(expected, client.get(url + "/preview").json()["content"])
                    bundle = client.get(url + "/download?bundle=true")
                    bundle.raise_for_status()
                    with zipfile.ZipFile(io.BytesIO(bundle.content)) as archive:
                        self.assertEqual(set(archive.namelist()), members)
                self.assertEqual(storage.get_document("legacy"), legacy)
                self.assertEqual(original.read_bytes(), pdf_bytes)
                bad = run_job({"file": ("invalid.pdf", b"invalid fixture", "application/pdf")})
                self.assertEqual(bad["status"], "failed")
                self.assertEqual(client.get("/api/raw/documents").json()["stats"]["failed"], 1)

    def test_fastapi_endpoints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app = create_app(data_dir=Path(tmp) / "data")
            client = TestClient(app)

            r_home = client.get("/")
            self.assertEqual(r_home.status_code, 200)
            self.assertIn("BIZMATH", r_home.text)
            self.assertNotIn("/api/hf/", r_home.text)
            self.assertFalse((Path(tmp) / "data/raw/financials/huggingface").exists())

            r_cfg = client.get("/api/config")
            self.assertEqual(r_cfg.status_code, 200)
            self.assertEqual(len(r_cfg.json()["banks"]), 27)

            r_docs = client.get("/api/raw/documents")
            self.assertEqual(r_docs.status_code, 200)
            self.assertEqual(r_docs.json()["stats"]["total"], 0)

            r_hf_reject = client.post(
                "/api/hf/ingest",
                json={"bank": "VCB", "year": "2024", "license_confirmed": False},
            )
            self.assertEqual(r_hf_reject.status_code, 404)


if __name__ == "__main__":
    unittest.main()
