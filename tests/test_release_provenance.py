import csv
from decimal import Decimal
from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from src.data_collection import banking_releases, macro_collector, nso_releases, official, review_deposit_pdf


ARCHIVE = macro_collector.DATA / "legacy/phase2"


class ReleaseEvidenceTest(unittest.TestCase):
    def test_cloud_failure_after_local_success_is_retryable(self):
        with TemporaryDirectory() as directory, \
             patch.object(macro_collector, "DATA", Path(directory).resolve()), \
             patch("sys.argv", ["macro_collector", "update", "--reports", "--azure", "plan"]), \
             patch.object(macro_collector, "run", return_value={}) as local, \
             patch("subprocess.run") as child:
            child.side_effect = [CompletedProcess([], 0), CompletedProcess([], 1)]
            self.assertEqual(macro_collector.main(), 1)
            local.assert_called_once()
            self.assertIn("src.data_collection.report_archive", child.call_args_list[0].args[0])
            self.assertIn("plan", child.call_args_list[1].args[0])

    def test_supplied_deposit_pdf_rejects_month_and_band_mismatch(self):
        fixture = ("NGÂN HÀNG NHÀ NƯỚC THÁNG 03/2025 Lãi suất tiền gửi bằng VND bình quân "
                   "của NHTM trong nước 3,1-4,0%/năm đối với tiền gửi có kỳ hạn từ 1 tháng "
                   "đến dưới 6 tháng; 4,5-5,4%/năm đối với tiền gửi có kỳ hạn từ 6 tháng đến 12 tháng")
        self.assertEqual(review_deposit_pdf.review(fixture, "2025-03")["deposit_6m_12m_high"], "5.4")
        for text, period in ((fixture, "2025-04"), (fixture.replace("3,1", "5,0"), "2025-03"),
                             (fixture.replace("đến dưới", "đến"), "2025-03")):
            with self.assertRaises(ValueError):
                review_deposit_pdf.review(text, period)

    @unittest.skipUnless((ARCHIVE / "processed/policy_rate_intervals.csv").is_file(), "Requires the private policy archive")
    def test_policy_boundaries_use_decisions(self):
        rows = [r for r in official.policy_intervals() if r["code"] == "sbv_refinancing_rate_event"]
        with (ARCHIVE / "processed/policy_rate_intervals.csv").open(encoding="utf-8", newline="") as stream:
            levels = {r["valid_from"]: Decimal(r["value"]) for r in csv.DictReader(stream)
                      if r["code"] == "sbv_refinancing_rate_event"}
        self.assertEqual(("2015-01-01", "2014-03-18"), (rows[0]["valid_from"], rows[0]["decision_effective"]))
        self.assertEqual(Decimal(str(rows[0]["value"])), levels["2015-01-01"])
        for current, following in zip(rows, rows[1:]):
            self.assertEqual(current["valid_until_exclusive"], following["valid_from"])
        by_start = {r["valid_from"]: r for r in rows}
        self.assertEqual(levels["2023-06-19"], Decimal(str(by_start["2023-06-19"]["value"])))
        self.assertEqual("", rows[-1]["valid_until_exclusive"])

    @unittest.skipUnless(nso_releases.SERIES, "Requires the private NSO release archive")
    def test_nso_latest_vintage_and_fdi_cutoff(self):
        gdp = next(s for s in nso_releases.SERIES if s["series_id"] == "gdp")
        releases = nso_releases._REGISTRY["releases"]
        vintage = {k: v for k, v in releases.items() if v["published_at"] <= "2026-10-03"}
        with patch.dict(nso_releases._REGISTRY, releases=vintage):
            values = {r[0]: r for r in nso_releases.fetch(gdp, 2026, 2026, None)}
        september = releases["2026-09"]
        expected = {**september["revisions"]["gdp"], "2026-Q3": september["values"]["gdp"]}
        self.assertEqual(expected, {k: r[1] for k, r in values.items()})
        self.assertEqual(values["2026-Q1"][2], "2026-10-03")
        self.assertEqual(releases["2026-04"]["registered_cutoff"], "2026-04-27")
        self.assertNotEqual(releases["2026-03"]["values"]["gdp"], values["2026-Q1"][1])

    @unittest.skipUnless((ARCHIVE / "processed/macro_observations.csv").is_file(), "Requires the private deposit archive")
    def test_monthly_deposit_units_and_scope(self):
        s = next(s for s in banking_releases.SERIES if s["series_id"] == "household_deposits")
        self.assertEqual(s["unit"], "billion VND")
        values = {r[0]: r[1] for r in banking_releases.fetch(s, 2026, 2026, None)}
        baseline = {r["period"]: Decimal(r["value"]) for r in macro_collector.read_observations(ARCHIVE, code=s["code"])}
        for month in ("2026-06", "2026-07", "2026-08"):
            self.assertEqual(Decimal(str(values[month])), baseline[month])

    def test_extracted_numbers_have_reviewed_document_versions(self):
        root = macro_collector.DATA
        def rows(path):
            with path.open(encoding="utf-8", newline="") as stream:
                return list(csv.DictReader(stream))
        catalog = {(r["document_id"], r["version"]): r for r in rows(root / "metadata/document_catalog.csv")}
        facts = rows(root / "processed/report_extracted_facts.csv")
        self.assertTrue(facts)
        self.assertEqual(len(facts), len({(r["code"], r["period"]) for r in facts}))
        for row in facts:
            edition = catalog[row["document_id"], row["document_version"]]
            self.assertEqual(edition["sha256"], row["sha256"])
            self.assertEqual(edition["extraction_status"], "selected_facts_verified")
            self.assertGreater(int(row["page"]), 0)
            self.assertEqual(row["validation_status"], "validated")
            self.assertTrue(row["retrieved_at"] and row["parser_version"] and row["evidence"])
