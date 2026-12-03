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
