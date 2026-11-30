import csv
import hashlib
import json
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from src.data_collection import macro_collector as macro
from src.data_collection import sustainability as audit
from src.data_collection import replay_updates


class SustainabilityTests(unittest.TestCase):
    def test_platform_query_uses_document_edition_and_inclusive_period_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "metadata").mkdir()
            (path / "processed").mkdir()
            editions = [{"document_id": "fixture", "version": v, "publisher": p}
                        for v, p in (("1", "A"), ("2", "B"))]
            macro.save_csv(path / "metadata/document_catalog.csv", editions[0].keys(), editions)
            base = dict(code="fixture", frequency="Q", unit="%", validation_status="validated",
                        scope="banking_system", document_id="fixture", document_version="1")
            rows = [dict(base, period="2024-Q1"), dict(base, period="2024-Q2", document_version="2")]
            macro.save_csv(path / "processed/supporting_observations.csv", audit.OUTPUT_FIELDS, rows)
            options = dict(layer="supporting", source="B", start="2024-06-30", end="2024-06-30",
                           code="fixture", scope="banking_system", frequency="Q", unit="%", validation_status="validated")
            self.assertEqual([r["period"] for r in audit.read_published_observations(path, **options)], ["2024-Q2"])
            for mismatch in ({"source":"A"}, {"start":"2024-06-29","end":"2024-06-29"}, {"frequency":"M"}):
                self.assertEqual(list(audit.read_published_observations(path, **(options | mismatch))), [])
            with self.assertRaises(ValueError):
                list(audit.read_published_observations(path, layer="research"))

    def test_vintage_query_requires_complete_country_series_edition_grid(self):
        versions = ["202412", "202611"]
        records = []
        for v in versions:
            for year in range(2019, 2027):
                dims = {"Country": "VNM", "Series": "fixture", "Version": v, "Time": f"YR{year}"}
                records.append({"variable": [{"concept": k, "id": val} for k, val in dims.items()],
                                "value": 0 if year <= int(v[:4]) - 1 else None})
        class Archive:
            def get(self, url):
                self.index = {url: {"sha256": "fixture"}}
                return json.dumps({"source": {"id": "57", "data": records}, "pages": 1})
        with patch.object(replay_updates.wdi, "SERIES", [{"series_id": "fixture", "source": "WDI"}]):
            latest, _, _ = replay_updates.vintage_periods(Archive(), versions)
            self.assertEqual(latest["fixture"], {"202412": "2023", "202611": "2025"})
            records.pop()
            with self.assertRaisesRegex(ValueError, "Missing WDI archive dimensions"):
                replay_updates.vintage_periods(Archive(), versions)

    def test_period_age_and_country_continuity(self):
        spec = macro.indicator_catalog()["cpi_index_nsa_m"]
        periods = [{"period": f"2025-{month:02}", "frequency": "M"} for month in range(1, 13)]
        def status(as_of, missing=""):
            return audit.summarize("test", periods, spec, {"unobserved_closed_periods": missing},
                                   {"update_result": "NO_NEW_DATA"}, as_of)
        self.assertEqual(audit.period_end("2024-Q1", "Q"), date(2024, 3, 31))
        self.assertEqual(audit.period_end("2024-02", "M"), date(2024, 2, 29))
        self.assertEqual(status(date(2026, 2, 1))["sustainability_status"], "ACTIVE")
        delayed = status(date(2026, 5, 1))
        self.assertEqual((delayed["dataset"], delayed["last_poll_result"], delayed["update_result"]),
                         ("mvp", "NO_NEW_DATA", "DELAYED"))
        self.assertEqual(delayed["expected_next_release"], "")
        self.assertEqual(status(date(2026, 8, 1))["dataset"], "supporting")
        del periods[4]
        self.assertEqual(status(date(2026, 2, 1), "2025-05")["sustainability_status"], "UNVERIFIED")

    def test_report_holds_and_scheduler_skip(self):
        rows = [{"period": "2025-01", "frequency": "M", "document_id": "fixture", "source_url": "fixture"}]
        summary = audit.summarize("credit", rows, {}, {}, {"update_result": "NO_NEW_DATA"}, date(2026, 1, 1), True)
        self.assertEqual((summary["sustainability_status"], summary["dataset"], summary["update_result"]),
                         ("IRREGULAR", "supporting", "NOT_DUE"))

    def test_delayed_npl_requires_recent_progress_in_publisher_editions(self):
        code = "banking_npl_gross_pct_a"
        spec = macro.indicator_catalog()[code]
        rows = [{"period": str(y), "frequency": "A"} for y in range(2015, 2025)]
        releases = [{"edition": v, "latest_reference_period": p, "as_of": "2026-11-28", "source_url": "fixture"}
                    for v, p in (("202512", "2022"), ("202607", "2024"))]
        def status(editions, today=date(2026, 11, 28)):
            return audit.summarize(code, rows, spec, {}, {}, today, editions=editions)["sustainability_status"]
        self.assertEqual(status(releases), "DELAYED")
        self.assertEqual(status([]), "STALE")
        self.assertEqual(status([{**r, "latest_reference_period": "2024"} for r in releases]), "STALE")
        self.assertEqual(status(releases, date(2027, 4, 1)), "STALE")

    def test_update_telemetry_revisions_and_recovery(self):
        clock = datetime(2025, 1, 1, tzinfo=timezone.utc)
        spec = dict(macro.indicator_catalog()["gdp_nominal_vnd_a"])
        outcome = {"2015": 4}
        def fetch(*_):
            if isinstance(outcome, Exception):
                raise outcome
            return [(k, v, "", "https://example.test/fixture", 1) for k, v in outcome.items()]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            def run(day):
                macro.run("backfill", path, adapters=[(spec, fetch)], now=clock + timedelta(days=day))
                return json.loads((path / "raw/macro/series_state.json").read_text("utf8"))[spec["code"]]
            first = run(0)
            self.assertEqual((first["update_result"], first["new_keys"]), ("UPDATED", 1))
            self.assertEqual(run(1)["update_result"], "NO_NEW_DATA")
            outcome["2015"] = 5
            revised = run(2)
            self.assertEqual((revised["update_result"], revised["new_keys"]), ("UPDATED", 0))
            self.assertEqual(revised["last_new_observation"], first["last_new_observation"])
            outcome = ConnectionError("fixture offline")
            with self.assertLogs(level="ERROR"):
                self.assertEqual(run(3)["update_result"], "FAILED")
                outcome = ValueError("fixture schema")
                failed = run(4)
            self.assertEqual((failed["update_result"], failed["consecutive_failed_updates"]), ("SCHEMA_CHANGED", 2))
            self.assertEqual(failed["last_successful_extraction"], revised["last_successful_extraction"])
            self.assertEqual(next(macro.read_observations(path))["value"], "5")
            outcome = {"2015": 5, "2024": 9}
            self.assertEqual(run(5)["consecutive_failed_updates"], 0)

    def test_publication_keeps_all_validated_rows_and_rejects_tampering(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            spec = macro.indicator_catalog()["gdp_nominal_vnd_a"]
            url = "https://example.test/fixture"
            class FixtureArchive:
                index = {url: {"sha256": hashlib.sha256(b"fixture").hexdigest(), "retrieved_at": "2025-03-01"}}
                def get(self, _):
                    return b"fixture"
            def fetch(s, first, last, get):
                get(url)
                return [(str(y), y) for y in range(2022, 2025)]
            macro.run("backfill", path, adapters=[(spec, fetch)], archive=FixtureArchive(),
                      now=datetime(2025, 3, 1, tzinfo=timezone.utc))
            audit.publish(path, today=date(2025, 6, 1))
            self.assertEqual(len(list(audit.read_mvp_observations(path, scope=spec["scope"]))), 3)
            self.assertEqual(audit.verify_partition(path), {"mvp": 3, "supporting": 0})
            audit.publish(path, today=date(2026, 11, 28))
            self.assertEqual(audit.verify_partition(path), {"mvp": 0, "supporting": 3})
            target = path / "processed/supporting_observations.csv"
            with target.open(encoding="utf8", newline="") as stream:
                changed = list(csv.DictReader(stream))
            changed[0]["value"] = "-1"
            macro.save_csv(target, audit.OUTPUT_FIELDS, changed)
            with self.assertRaisesRegex(ValueError, "differs"):
                audit.verify_partition(path)
