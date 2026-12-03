import csv
import unittest
from decimal import Decimal
from datetime import datetime, timedelta, timezone
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch

from src.data_collection import indicator_inventory, macro_collector as macro, report_archive, report_parser, wdi


class ProductionTest(unittest.TestCase):
    def test_norges_scheduler_preserves_evening_poll_after_early_manual_check(self):
        series = macro.norges_fx.SPEC
        # Friday in Vietnam. A manual update at 08:00 finds the previous fixing.
        early = "2026-11-27T01:00:00+00:00"
        def due(utc_time, previous=early):
            return macro.scheduled_api_due(series, datetime.fromisoformat(utc_time), previous)

        self.assertFalse(due("2026-11-27T15:14:59+00:00"))
        self.assertTrue(due("2026-11-27T15:15:00+00:00"))
        self.assertFalse(due("2026-11-27T16:15:00+00:00", "2026-11-27T15:15:00+00:00"))
        self.assertFalse(due("2026-11-28T15:15:00+00:00", None))
        self.assertFalse(due("2026-12-24T15:15:00+00:00", None))
        self.assertFalse(due("2026-12-25T15:15:00+00:00", None))
        self.assertFalse(due("2027-03-26T15:15:00+00:00", None))
        self.assertTrue(due("2026-11-30T15:15:00+00:00"))

    def test_month_quarter_and_year_polls_follow_their_own_intervals(self):
        previous = datetime.fromisoformat("2026-11-01T15:15:00+00:00")
        for frequency, days in (("M", 7), ("Q", 14), ("A", 28)):
            series = {"frequency": frequency, "code": "test"}
            with self.subTest(frequency=frequency):
                self.assertFalse(macro.scheduled_api_due(
                    series, previous + timedelta(days=days-1), previous.isoformat()))
                self.assertTrue(macro.scheduled_api_due(
                    series, previous + timedelta(days=days), previous.isoformat()))

    def test_recent_report_scan_skips_only_scheduled_pdf_poll(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            today = datetime.now(timezone(timedelta(hours=7))).date()
            macro.write_json(root / "raw/reports/last_scheduled_scan.json", {"date": today.isoformat()})
            with patch("sys.argv", ["collector", "daily", "--reports", "--data-dir", str(root)]), \
                 patch("subprocess.run") as child, patch("time.sleep", side_effect=KeyboardInterrupt):
                child.return_value.returncode = 0
                self.assertEqual(macro.main(), 0)
                cmd = child.call_args.args[0]
                self.assertIn("update", cmd)
                self.assertNotIn("--reports", cmd)

    def test_discovery_requires_a_vietnam_report_in_the_recurring_series(self):
        def matches(title, kind="Report", country="Vietnam", series=""):
            fields = {"dc.title": title, "dc.type": kind, "okr.region.country": country,
                      "dc.relation.ispartofseries": series}
            return report_archive.is_target_edition({"metadata": {k:[{"value":v}] for k,v in fields.items()}})
        self.assertTrue(matches("Taking Stock, March 2025"))
        self.assertTrue(matches("A thematic title", series="Taking Stock;"))
        self.assertFalse(matches("Taking stock of aquaculture in Vietnam"))
        self.assertFalse(matches("Taking Stock, March 2025", kind="Journal Article"))
        self.assertFalse(matches("Taking Stock, March 2025", country="Thailand"))

    def test_calendar_growth_requires_exact_reference_period(self):
        s = next(iter(wdi.derived_series()))
        with patch.object(wdi, "fetch", return_value=[("2023-12", 100), ("2024-01", 102),
                                                      ("2024-03", 106), ("2024-04", None)]):
            self.assertEqual(dict(wdi.fetch_growth(s, 2024, 2024, None)),
                             {"2024-01": Decimal("2"), "2024-03": None, "2024-04": None})
        self.assertEqual(wdi.previous_period("2015-Q1", "Q", 4), "2014-Q1")

    def test_current_dataset_cannot_be_read_from_legacy_headers(self):
        with TemporaryDirectory() as temp:
            data = Path(temp)
            path = data / "processed/macro_observations.csv"
            path.parent.mkdir()
            path.write_text(",".join(macro.LEGACY_FIELDS) + "\n", encoding="utf8")
            with self.assertRaisesRegex(ValueError, "Unexpected data contract"):
                list(macro.read_observations(data))
            with self.assertRaisesRegex(ValueError, "Historical dataset"):
                macro.run("update", data)

    def test_parser_rejects_targets_sector_values_and_wrong_period(self):
        row = dict(document_id="fixture", version="1", sha256="fixture", source_url="fixture",
                   publication_date="2020-03", rights_url="fixture", retrieved_at="fixture")
        def read(phrase):
            return report_parser.resolve(report_parser.page_candidates(phrase, 4, row))
        for sentence in ("The target for credit growth was 4% (y/y) in March 2020.",
                         "Retail credit grew by 4% (y/y) in March 2020.",
                         "Credit grew by 4% (y/y) in March 2020 for household borrowers.",
                         "Credit grew by 4% (y/y) in March 2030.",
                         "Credit grew by 4 percentage points, compared with 3 percent last year.",
                         "Credit grew by −101% (y/y) in March 2020."):
            facts, held = read(sentence)
            self.assertFalse(facts)
            self.assertTrue(held)
        facts, _ = read("Credit grew by −4% (y/y) in March 2020.")
        self.assertEqual((facts[0]["value"], facts[0]["page"]), ("-4", 4))
        facts, held = read("Credit grew by 3% (y/y) in March 2020. Credit grew by 4% (y/y) in March 2020.")
        self.assertFalse(facts)
        self.assertEqual({r["reason"] for r in held}, {"conflicting_reported_values"})

    def test_inventory_keeps_legacy_codes_and_target_denominator(self):
        rows = indicator_inventory.build()
        codes = {r["Indicator Code"] for r in rows}
        with (macro.DATA / "legacy/phase2/processed/macro_coverage.csv").open(encoding="utf8") as stream:
            self.assertTrue({r["code"] for r in csv.DictReader(stream)}.issubset(codes))
        targets = {r["Target family"] for r in rows if r["Indicator Code"].startswith("target_")
                   or r["At target cadence"] == "Yes"}
        self.assertEqual(targets, set(indicator_inventory.TARGETS))
        for r in rows:
            if r["Manual Transcription"] == "Legacy only":
                self.assertEqual(r["Production Eligible"], "No")

    def test_later_report_editions_against_preexisting_independent_reference(self):
        # Historical regression set, separate from the production grammar and archive.
        # The later cohort has one supported sentence and one unhandled phrasing.
        path = macro.DATA / "legacy/phase2/processed/report_extracted_facts.csv"
        with path.open(encoding="utf8") as stream:
            later = [r for r in csv.DictReader(stream) if r["period"][:4] in {"2018", "2019"}]
        self.assertEqual(len(later), 2)
        with (macro.DATA / "processed/report_extracted_facts.csv").open(encoding="utf8") as stream:
            actual = {(r["code"], r["period"]): r for r in csv.DictReader(stream)}
        matches = 0
        for expected in later:
            key = expected["code"], expected["period"]
            if key in actual:
                for field in ("value", "unit", "sha256", "document_id"):
                    self.assertEqual(actual[key][field], expected[field])
                matches += 1
        self.assertGreaterEqual(matches, 1)
