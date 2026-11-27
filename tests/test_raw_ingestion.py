"""Unit tests for BIZMATH Dual Input Raw Data Ingestion."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from pypdf import PdfWriter

from src.ingestion.app import create_app
from src.ingestion.hf_ingestor import HfRemoteFile, ingest_from_huggingface
from src.ingestion.mineru_ingestor import ingest_pdf_with_mineru, validate_pdf_bytes
from src.ingestion.storage import RawFinancialsStorage, load_banks


def _make_blank_pdf_bytes() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


class RawIngestionTests(unittest.TestCase):
    def test_load_27_banks_from_metadata(self) -> None:
        banks = load_banks()
        self.assertEqual(len(banks), 27)
        self.assertIn("VCB", banks)
        self.assertIn("SGB", banks)

    def test_storage_hf_preserves_original_and_avoids_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            storage = RawFinancialsStorage(data_dir=data_dir)

            src1 = Path(tmp) / "VCB_2024.txt"
            src1.write_text("Original OCR text v1", encoding="utf-8")
            rec1 = storage.save_huggingface_file(
                bank="VCB",
                year="2024",
                repo_id="tinixai/ocr_annual_financials",
                repo_file_path="ocr_results/VCB/2024/a/VCB_2024.txt",
                source_file_path=src1,
            )

            src2 = Path(tmp) / "VCB_2024_other.txt"
            src2.write_text("Different OCR text v2", encoding="utf-8")
            rec2 = storage.save_huggingface_file(
                bank="VCB",
                year="2024",
                repo_id="tinixai/ocr_annual_financials",
                repo_file_path="ocr_results/VCB/2024/b/VCB_2024.txt",
                source_file_path=src2,
            )

            self.assertNotEqual(rec1["raw_path"], rec2["raw_path"])
            self.assertEqual(Path(rec1["preview_path"]).read_text(encoding="utf-8"), "Original OCR text v1")
            self.assertEqual(Path(rec2["preview_path"]).read_text(encoding="utf-8"), "Different OCR text v2")

            listing = storage.list_documents()
            self.assertEqual(listing["stats"]["total"], 2)
            self.assertEqual(listing["stats"]["stored_raw"], 2)
            self.assertEqual(listing["stats"]["failed"], 0)

            storage.delete_document(rec1["document_id"])
            self.assertFalse(Path(rec1["preview_path"]).exists())
            self.assertEqual(storage.list_documents()["stats"]["total"], 1)

    def test_hf_ingest_requires_license_confirmation_and_saves_raw(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            storage = RawFinancialsStorage(data_dir=Path(tmp) / "data")
            with self.assertRaises(ValueError):
                ingest_from_huggingface(
                    storage=storage,
                    bank="VCB",
                    year="2024",
                    license_confirmed=False,
                )

            sample_txt = Path(tmp) / "VCB_Baocaotaichinh_2024_extracted.txt"
            sample_txt.write_text("BÁO CÁO TÀI CHÍNH HỢP NHẤT 2024", encoding="utf-8")

            with (
                patch("src.ingestion.hf_ingestor.get_dataset_license_info", return_value={"repo_id": "tinixai/ocr_annual_financials", "license": "cc-by-nc-4.0", "research_only": True}),
                patch("src.ingestion.hf_ingestor.find_matching_files", return_value=[
                    HfRemoteFile(
                        repo_path="ocr_results/VCB/2024/doc/VCB_Baocaotaichinh_2024_extracted.txt",
                        file_name="VCB_Baocaotaichinh_2024_extracted.txt",
                        bank="VCB",
                        year="2024",
                        size=sample_txt.stat().st_size,
                    )
                ]),
                patch("src.ingestion.hf_ingestor.hf_hub_download", return_value=str(sample_txt)),
            ):
                res = ingest_from_huggingface(
                    storage=storage,
                    bank="VCB",
                    year="2024",
                    license_confirmed=True,
                )

            self.assertEqual(len(res["downloaded"]), 1)
            self.assertEqual(len(res["failed"]), 0)
            preview = storage.read_preview(res["downloaded"][0]["document_id"])
            self.assertIn("BÁO CÁO TÀI CHÍNH HỢP NHẤT 2024", preview["content"])

    def test_pdf_validation_and_mineru_storage(self) -> None:
        with self.assertRaises(ValueError):
            validate_pdf_bytes("notes.txt", b"hello")
        with self.assertRaises(ValueError):
            validate_pdf_bytes("bad.pdf", b"not a pdf")

        pdf_bytes = _make_blank_pdf_bytes()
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

            def fake_mineru(pdf_path: Path, ocr_dir: Path, table_recognition: bool) -> str:
                (ocr_dir / "markdown.md").write_text("# VCB 2024\n\n| Item | Value |\n", encoding="utf-8")
                (ocr_dir / "middle_json.json").write_text(json.dumps({"pages": []}), encoding="utf-8")
                return "mineru 4.2.3 (tier=standard)"

            with patch("src.ingestion.mineru_ingestor._run_mineru_parse", side_effect=fake_mineru):
                rec = ingest_pdf_with_mineru(
                    storage=storage,
                    file_name="vcb_2024.pdf",
                    pdf_bytes=pdf_bytes,
                    bank="VCB",
                    year="2024",
                    table_recognition=True,
                    rights_confirmed=True,
                    save_original_pdf=False,
                )

            self.assertEqual(rec["ocr_status"], "completed")
            self.assertEqual(rec["storage_status"], "stored")
            self.assertFalse(rec["original_pdf_saved"])
            doc_dir = Path(rec["ocr_dir"]).parent
            self.assertFalse((doc_dir / "original.pdf").exists())
            self.assertTrue((Path(rec["ocr_dir"]) / "markdown.md").exists())
            self.assertTrue((doc_dir / "metadata.json").exists())

    def test_fastapi_endpoints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app = create_app(data_dir=Path(tmp) / "data")
            client = TestClient(app)

            r_home = client.get("/")
            self.assertEqual(r_home.status_code, 200)
            self.assertIn("BIZMATH", r_home.text)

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
            self.assertEqual(r_hf_reject.status_code, 400)


if __name__ == "__main__":
    unittest.main()
