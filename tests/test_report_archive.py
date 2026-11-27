"""Report archive tests use generated, non-production PDF fixtures."""

import csv
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pypdf import PdfWriter

from src.data_collection import macro_http, report_archive as reports


def fixture_pdf(width):
    stream = io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width, 100)
    writer.write(stream)
    return stream.getvalue()


def checksum(data):
    return {"checkSumAlgorithm": "MD5", "value": hashlib.md5(data, usedforsecurity=False).hexdigest()}


class Reply(io.BytesIO):
    headers = {"ETag": "test-version"}


class ReportArchiveTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.url = "https://openknowledge.worldbank.org/server/api/core/bitstreams/abcd/content"
        self.item = {
            "uuid": "fixture",
            "metadata": {
                "dc.title": [{"value": "Taking Stock, Viet Nam"}],
                "dc.date.issued": [{"value": "2021-08"}],
                "dc.rights": [{"value": "CC BY 3.0 IGO"}],
                "dc.rights.uri": [{"value": "http://creativecommons.org/licenses/by/3.0/igo"}],
            },
        }
        self.pdf = fixture_pdf(100)
        self.serve = self.pdf
        self.calls = []

        def request(req, timeout):
            self.calls.append((req.full_url, dict(req.header_items())))
            return Reply(self.serve)

        self.enterContext(patch.object(macro_http, "urlopen", request))
        self.enterContext(patch.object(reports, "discover", side_effect=lambda *a: iter([self.item])))
        self.enterContext(patch.object(reports, "primary_pdf",
                                      side_effect=lambda *a: (self.url, len(self.pdf), checksum(self.pdf))))

    def rows(self):
        with (self.root / "metadata/document_catalog.csv").open(encoding="utf8", newline="") as stream:
            return list(csv.DictReader(stream))

    def versions(self):
        return [r for r in self.rows() if r["document_id"] == "wb-okr-fixture"]

    def test_revisions_idempotence_integrity_and_citations(self):
        self.assertEqual({}, reports.run("backfill", self.root))
        catalog = self.root / "metadata/document_catalog.csv"
        original = catalog.read_bytes()
        first, = self.versions()
        self.assertEqual("archived", first["download_status"])
        self.assertEqual("2021-08", first["publication_date"])
        self.assertEqual({}, reports.run("update", self.root))
        self.assertEqual(original, catalog.read_bytes())
        self.assertEqual(len(self.calls), 1)

        # Recover a damaged local original even if the remote sends validators.
        local = self.root / Path(first["storage_reference"]).relative_to("data")
        local.write_bytes(b"corruption")
        self.assertEqual({}, reports.run("update", self.root))
        self.assertEqual(self.pdf, local.read_bytes())
        self.assertNotIn("If-none-match", self.calls[-1][1])
        self.pdf = self.serve = fixture_pdf(125)
        self.assertEqual({}, reports.run("update", self.root))
        a, b = self.versions()
        self.assertEqual(("1", "2"), (a["version"], b["version"]))
        self.assertNotEqual(a["sha256"], b["sha256"])
        for r in (a, b):
            raw = (self.root / Path(r["storage_reference"]).relative_to("data")).read_bytes()
            self.assertEqual(r["sha256"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(2, len(list((self.root / "raw/reports/objects").glob("*.pdf"))))

    def test_rights_gate_missing_and_downgraded(self):
        self.assertEqual({}, reports.run("backfill", self.root))
        self.item["metadata"]["dc.rights.uri"] = [{"value": "https://creativecommons.org/licenses/by-nc/3.0/igo/"}]
        self.assertEqual({}, reports.run("update", self.root))
        _, downgraded = self.versions()
        self.assertEqual("2", downgraded["version"])
        self.assertEqual("metadata_only", downgraded["rights_status"])
        self.assertEqual("", downgraded["storage_reference"])
        self.assertEqual("", downgraded["sha256"])
        self.assertEqual(len(self.calls), 1)
        del self.item["metadata"]["dc.rights"]
        self.assertEqual({}, reports.run("update", self.root))
        self.assertEqual(len(self.calls), 1)
        local_rows = [r for r in self.rows() if not r["document_id"].startswith("wb-okr-")]
        self.assertTrue(any(r["document_id"] == "nso-economic-2026-03-iip" for r in local_rows))
        self.assertTrue(all(not r["storage_reference"] and not r["sha256"] for r in local_rows))

    def test_invalid_binary_isolated_and_retriable(self):
        self.serve = b"<!DOCTYPE html>"
        with self.assertLogs(level="ERROR"):
            errors = reports.run("backfill", self.root)
        self.assertIn("wb-okr-fixture", errors)
        self.assertEqual("failed", self.versions()[0]["download_status"])
        self.assertFalse(list((self.root / "raw/reports/objects").glob("*.pdf")))
        self.assertGreater(len(self.rows()), 1)
        self.serve = self.pdf
        self.assertEqual({}, reports.run("update", self.root))
        self.assertEqual("1", self.versions()[0]["version"])
        self.assertEqual("archived", self.versions()[0]["download_status"])
        with self.assertRaisesRegex(ValueError, "checksum"):
            reports.inspect_pdf(self.pdf, len(self.pdf), checksum(b"not the PDF"))

    def test_catalog_without_local_original_recovers_after_offline_run(self):
        self.assertEqual({}, reports.run("backfill", self.root))
        original, = self.versions()
        path = self.root / Path(original["storage_reference"]).relative_to("data")
        path.unlink()
        with patch.object(reports, "discover", side_effect=OSError("fixture offline")), self.assertLogs(level="ERROR"):
            self.assertIn("world_bank_okr", reports.run("update", self.root))
        self.assertEqual(self.versions()[0]["download_status"], "unavailable_local")
        self.assertEqual({}, reports.run("update", self.root))
        restored, = self.versions()
        self.assertEqual(restored["download_status"], "archived")
        self.assertEqual(path.read_bytes(), self.pdf)

    def test_wb_partial_discovery_detected(self):
        original = self.item
        payload = {"_embedded": {"searchResult": {
            "_embedded": {"objects": [{"_embedded": {"indexableObject": original}}]},
            "page": {"number": 0, "totalPages": 1, "totalElements": 2},
        }}}
        config = reports.load_json(reports.DATA / "metadata/report_sources.json")["world_bank_okr"]
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            list(self.original_discover(config, lambda url: json.dumps(payload)))

    def test_absent_from_complete_scan_retains_original_and_suspends_current_export(self):
        self.assertEqual({}, reports.run("backfill", self.root))
        with patch.object(reports, "discover", return_value=iter(())):
            self.assertEqual({}, reports.run("update", self.root))
        original, held = self.versions()
        self.assertTrue((self.root / Path(original["storage_reference"]).relative_to("data")).exists())
        self.assertEqual(held["rights_status"], "review_required")
        self.assertEqual(held["storage_reference"], "")

    original_discover = staticmethod(reports.discover)
