"""Report archive tests use generated, non-production PDF fixtures."""

import csv
import copy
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
        # Exercise the archive ingestion contract with explicitly enabled fixture sources.
        # The current project registry retires new editions for these three families.
        registry = reports.load_json(reports.DATA / "metadata/report_sources.json")
        for family in ("world_bank_okr", "world_bank_monitoring", "nso_yearbook"):
            registry[family]["collect_new_editions"] = True
        fixture_registry = self.root / "fixture-registry"
        (fixture_registry / "metadata").mkdir(parents=True)
        (fixture_registry / "metadata/report_sources.json").write_text(json.dumps(registry), encoding="utf8")
        self.enterContext(patch.object(reports, "DATA", fixture_registry))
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
        self.monitoring = self.enterContext(patch.object(reports, "monitoring_documents", return_value=[]))
        self.yearbooks = self.enterContext(patch.object(reports.nso_yearbook, "discover", return_value=[]))
        self.permissions = self.enterContext(patch.object(reports, "monitoring_rights", return_value={}))
        self.enterContext(patch.object(reports, "primary_pdf",
                                      side_effect=lambda *a: (self.url, len(self.pdf), checksum(self.pdf))))

    def rows(self):
        with (self.root / "metadata/document_catalog.csv").open(encoding="utf8", newline="") as stream:
            return list(csv.DictReader(stream))

    def test_yearbook_methodology_break_and_accounting_identity(self):
        doc = dict(document_id="nso-yearbook-2025", reference_period="2025", version=1,
                   source_url="fixture", rights_url="fixture", sha256="0" * 64, publication_date="2026-07-01", retrieved_at="fixture")
        table = ("Total liquidity, deposits in 2025\nOutstanding (Bill.VND)\nTotal liquidity 1000 100,0\n"
                 "Cash circulated outside the banking system 150 15,0\nDeposits 800 80,0\nValuable papers issued 50 5,0")
        facts = list(reports.nso_yearbook.candidates(table, 6, doc))
        self.assertEqual({("nso_yb_m2_revised_eoy_a", "1000"), ("nso_yb_deposits_revised_eoy_a", "800")},
                         {(r["code"], r["value"]) for r in facts})
        self.assertTrue(all(r["unit"] == "billion VND" and r["page"] == 6 for r in facts))
        with self.assertRaisesRegex(ValueError, "reconciliation"):
            list(reports.nso_yearbook.candidates(table.replace("Deposits 800", "Deposits 500"), 6, doc))
        self.assertNotIn("nso_yb_m2_eoy_a", reports.nso_yearbook.required_codes("2025"))

    def test_yearbook_loan_range_is_not_a_ceiling_or_midpoint(self):
        doc = dict(document_id="nso-yearbook-2025", reference_period="2025", version=2,
                   source_url="fixture", rights_url="fixture", sha256="0" * 64, publication_date="2026-07-01", retrieved_at="fixture")
        text = ("In 2025, the average lending interest rate in VND of domestic commercial banks for new and existing "
                "loans was 2.1%–3.2% per annum; maximum short-term lending rate was 4% per annum.")
        facts = list(reports.nso_yearbook.candidates(text, 4, doc))
        self.assertEqual([("nso_yb_loan_rate_low_a", "2.1"), ("nso_yb_loan_rate_high_a", "3.2")],
                         [(r["code"], r["value"]) for r in facts])
        self.assertFalse(list(reports.nso_yearbook.candidates(text.replace("for new", "ceiling for new"), 4, doc)))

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
        self.assertTrue(any(r["publisher"] == "NSO" and r["report_type"] == "statistical_yearbook" for r in local_rows))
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

    def test_failed_reparse_retains_last_verified_facts_only_for_current_licensed_version(self):
        path = self.root / "processed/report_extracted_facts.csv"
        converted = ([{"page": 1, "text": "Credit grew by 4% (y/y) in March 2020."}],
                     self.root / "raw/reports/converted/fixture.json", "b" * 64)
        with patch.object(reports.report_parser, "convert", return_value=converted):
            self.assertEqual({}, reports.run("backfill", self.root))
        original = path.read_bytes()
        self.assertIn(b"2020-03", original)
        with patch.object(reports.report_parser, "convert", side_effect=OSError("fixture read failure")), self.assertLogs(level="ERROR"):
            self.assertTrue(reports.run("update", self.root))
        self.assertEqual(path.read_bytes(), original)
        with self.assertLogs(level="ERROR"):
            self.assertTrue(reports.run("update", self.root))  # Native blank fixture after previously readable layout.
        state = json.loads((self.root / "raw/reports/series_state.json").read_text("utf8"))
        self.assertEqual(state["wb_report_credit_growth_yoy_m"]["update_result"], "SCHEMA_CHANGED")
        self.assertEqual(path.read_bytes(), original)
        self.item["metadata"]["dc.rights"] = [{"value": "All rights reserved"}]
        reports.run("update", self.root)
        self.assertNotIn(b"2020-03", path.read_bytes())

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

    def test_monitoring_license_upgrade_outage_and_downgrade(self):
        metadata = reports.metadata_row(document_id="wb-wds-123", title="Viet Nam Macro Monitoring",
                                       report_type="macro_monitoring", rights_url="https://example.test/policy",
                                       download_url="https://example.test/original.pdf", retrieved_at="fixture")
        self.monitoring.side_effect = lambda *unused: [dict(metadata)]
        self.assertEqual({}, reports.run("update", self.root))
        item = copy.deepcopy(self.item)
        item["metadata"]["dc.title"] = [{"value":"Viet Nam Macro Monitoring, October 2022"}]
        self.permissions.return_value = {"wb-wds-123":item}
        self.assertEqual({}, reports.run("update", self.root))
        def latest():
            return [r for r in self.rows() if r["document_id"] == "wb-wds-123"][-1]
        original = latest()
        self.assertEqual((original["version"], original["reference_period"], original["download_status"]),
                         ("2", "2022-10", "archived"))
        self.permissions.side_effect = OSError("fixture rights metadata outage")
        with self.assertLogs(level="ERROR"):
            self.assertIn("world_bank_monitoring_rights", reports.run("update", self.root))
        self.assertEqual(latest(), original)
        self.permissions.side_effect = None
        item["metadata"]["dc.rights"] = [{"value":"CC BY-NC 3.0 IGO"}]
        item["metadata"]["dc.rights.uri"] = [{"value":"https://creativecommons.org/licenses/by-nc/3.0/igo/"}]
        self.assertEqual({}, reports.run("update", self.root))
        self.assertEqual((latest()["version"], latest()["storage_reference"], latest()["rights_status"]),
                         ("3", "", "metadata_only"))
        self.assertTrue((self.root / Path(original["storage_reference"]).relative_to("data")).is_file())

    def test_metadata_discovery_outage_keeps_existing_wds_records_and_okr_processing(self):
        row = reports.metadata_row(document_id="wb-wds-123", title="Viet Nam Macro Monitoring",
                                   download_url="https://example.test/fixture.pdf",
                                   rights_url="https://example.test/metadata-policy", retrieved_at="first")
        self.monitoring.return_value = [row]
        self.assertEqual({}, reports.run("update", self.root))
        self.monitoring.side_effect = OSError("test metadata outage")
        with self.assertLogs(level="ERROR"):
            self.assertIn("world_bank_monitoring", reports.run("update", self.root))
        self.assertIn("wb-wds-123", {r["document_id"] for r in self.rows()})
        self.assertEqual(self.versions()[0]["download_status"], "archived")
        self.assertEqual(len(self.calls), 1)
        self.monitoring.side_effect = None
        self.monitoring.return_value = []
        self.assertEqual({}, reports.run("update", self.root))
        old, missing = [r for r in self.rows() if r["document_id"] == "wb-wds-123"]
        self.assertEqual(old["download_url"], row["download_url"])
        self.assertEqual((missing["download_url"], missing["version"]), ("", "2"))


class MonitoringStreamTest(unittest.TestCase):
    def test_okr_join_requires_both_identifiers(self):
        config = reports.load_json(reports.DATA / "metadata/report_sources.json")
        wds = [dict(document_id="wb-wds-123", source_url="https://example.test/123456")]
        data = {k: [{"value": v}] for k, v in {
            "dc.title":"Viet Nam Macro Monitoring, October 2022", "dc.type":"Brief",
            "okr.region.country":"Viet Nam", "okr.identifier.internaldocumentum":"123",
            "okr.guid":"123456", "dc.date.issued":"2022-10"}.items()}
        item = dict(uuid="fixture", metadata=data)
        page = {"_embedded":{"searchResult":{"page":{"number":0, "totalPages":1, "totalElements":1},
                "_embedded":{"objects":[{"_embedded":{"indexableObject":item}}]}}}}
        def fetch(url):
            self.assertIn("page=0", url)
            return json.dumps(page)
        self.assertEqual(reports.monitoring_rights(wds, config, fetch), {"wb-wds-123":item})
        data["okr.guid"][0]["value"] = "111111"
        self.assertFalse(reports.monitoring_rights(wds, config, fetch))
        data["okr.guid"][0]["value"] = "123456"
        data["okr.identifier.internaldocumentum"][0]["value"] = "124"
        self.assertFalse(reports.monitoring_rights(wds, config, fetch))

    def test_monitoring_pages_cannot_publish_credit_even_if_grammar_matches(self):
        row = reports.metadata_row(document_id="wb-wds-123", report_type="macro_monitoring",
                                   publication_date="2022-11")
        text = ("Credit grew by 7% (y/y) in October 2022. Sources: financial sector data, "
                "including credit information (State Bank of Vietnam).")
        facts, held = reports.report_parser.resolve(reports.report_parser.page_candidates(text, 3, row))
        self.assertFalse(facts)
        note, = held
        self.assertEqual((note["reason"], note["page"], note["value"], note["code"]),
                         ("third_party_financial_data_rights_unverified", 3, "", ""))
        self.assertNotIn("7%", note["evidence"])

    def test_telemetry_add_revision_repeat_and_family_outage(self):
        code = "wb_report_credit_growth_yoy_m"
        fact = dict(code=code, period="2020-05", value="1", document_id="wb-okr-a",
                    source_status="reported", document_version="1", page="1", sha256="a")
        state = reports.refresh_series_state({}, [], [fact], {}, {}, "first")
        self.assertEqual((state[code]["last_new_observation"], state[code]["update_result"]), ("first","UPDATED"))
        revised = {**fact, "value":"2"}
        reports.refresh_series_state(state, [fact], [revised], {}, {}, "second")
        self.assertEqual((state[code]["last_new_observation"], state[code]["changed_keys"]), ("first",1))
        reports.refresh_series_state(state, [revised], [revised], {"world_bank_monitoring_rights":"offline"}, {}, "third")
        self.assertEqual(state[code]["update_result"], "NO_NEW_DATA")
        monitor = state["wb_monitor_credit_growth_yoy_m"]
        self.assertEqual((monitor["consecutive_failed_updates"], monitor["last_successful_fetch"]), (1,"second"))
        self.assertEqual(monitor["last_new_observation"], "")
        reports.refresh_series_state(state, [revised], [], {}, {"wb-okr-a":"conversion failed"}, "fourth")
        self.assertEqual((state[code]["update_result"], state[code]["last_successful_fetch"],
                          state[code]["last_successful_extraction"]), ("FAILED", "fourth","third"))
        self.assertEqual(monitor["update_result"], "BLOCKED")

    def test_metadata_only_scan_deduplication_and_revision(self):
        config = reports.load_json(reports.DATA / "metadata/report_sources.json")["world_bank_monitoring"]
        item = {"id": "12345", "guid": "98765", "display_title": "Vietnam Macro Monitoring",
                "docty": "Brief", "lang": "English", "disclstat": "Disclosed", "versiontyp": "Revised",
                "docdt": "2025-04-30T04:00:00Z", "disclosure_date": "2025-05-20T14:33:02Z",
                "pdfurl": "http://documents.worldbank.org/curated/en/98765/pdf/report.pdf"}
        pages = [{"os": "0", "total": "2", "documents": {"D12345": item}},
                 {"os": "1", "total": "2", "documents": {"D23456": {**item, "id":"23456", "lang":"Vietnamese"}}}]
        archive = unittest.mock.Mock()
        archive.index = {}
        def get(url, **kwargs):
            self.assertTrue(url.startswith(config["api"] + "?"))
            archive.index[url] = {"retrieved_at":"2025-06-01T00:00:00Z"}
            return json.dumps(pages[int(url.split("os=")[-1])])
        archive.get = get
        r, = reports.monitoring_documents(config, archive)
        self.assertEqual(r["reference_period"], "")
        self.assertEqual((r["publication_date"], r["publisher_document_date"], r["publisher_version_label"]),
                         ("2025-05-20", "2025-04-30", "Revised"))
        self.assertEqual((r["rights_status"], r["download_status"], r["sha256"]),
                         ("metadata_only", "metadata_only", ""))
        revisions = {}
        reports.save_row(revisions, r)
        reports.save_row(revisions, {**r, "retrieved_at": "new-fetch"})
        self.assertEqual(revisions[r["document_id"]], [r])
        reports.save_row(revisions, {**r, "publication_date": "2025-05-21"})
        self.assertEqual([v["version"] for v in revisions[r["document_id"]]], ["1", "2"])
        pages[1]["documents"] = {"D12345": item}
        with self.assertRaisesRegex(ValueError, "Repeated"):
            reports.monitoring_documents(config, archive)
