import csv
import hashlib
import io
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from src.data_collection import macro_collector as macro, wdi
from src.data_collection.macro_http import Archive, writer_lock


def spec(code, frequency="A"):
    return dict(code=code, frequency=frequency, unit="VND", scope="macro",
                source="fixture", series_id=code, rights_status="commercial_with_attribution")


class PipelineTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name)
        self.now = datetime(2025, 1, 2, tzinfo=timezone.utc)
        self.values = {"2015": 50, "2023": 55, "2024": 64}
        self.windows = []
        self.fixture = spec("series")

    def fetch(self, series, first, last, get):
        self.windows.append((first, last))
        return [(p, v, "", "https://example.test/report", 2) for p, v in self.values.items()
                if first <= int(p[:4]) <= last]

    def collect(self, mode, *others, days=0):
        return macro.run(mode, self.path, adapters=[(self.fixture, self.fetch), *others],
                         now=self.now + timedelta(days=days))

    def values_on_disk(self):
        return {r["period"]: r["value"] for r in macro.read_observations(self.path, code="series")}

    def test_incremental_new_revised_withdrawn_and_historical_refresh(self):
        self.assertFalse(self.collect("backfill"))
        file = self.path / "processed/macro_observations.csv"
        original = file.read_bytes()
        self.assertFalse(self.collect("update", days=1))
        self.assertEqual(file.read_bytes(), original)
        self.assertEqual(self.windows, [(2015, 2025), (2023, 2025)])
        self.values.update({"2015": 48, "2023": None, "2024": 65, "2025": 0})
        self.assertFalse(self.collect("update", days=2))
        self.assertEqual(self.values_on_disk(), {"2015": "50", "2024": "65", "2025": "0"})
        self.assertFalse(self.collect("update", days=30))
        self.assertEqual(self.values_on_disk()["2015"], "48")
        self.assertEqual(self.windows[-1], (2015, 2025))
        # An upstream response omitting a period is not an explicit withdrawal.
        del self.values["2015"]
        self.assertFalse(self.collect("backfill"))
        self.assertEqual(self.values_on_disk()["2015"], "48")

    def test_validation_rolls_back_only_failing_series(self):
        self.collect("backfill")
        self.values["2023"] = "NaN"
        def other(*args):
            return [("2024", 17, "2025-01-01", "https://example.test/new", 3)]
        with self.assertLogs(level="ERROR"):
            errors = self.collect("update", (spec("other"), other))
        self.assertEqual(set(errors), {"series"})
        rows = list(macro.read_observations(self.path, code="other", scope="macro"))
        self.assertEqual((rows[0]["value"], rows[0]["page"]), ("17", "3"))
        self.assertEqual(self.values_on_disk()["2023"], "55")

    def test_selected_parent_retries_its_dependents_and_preserves_unrelated_checkpoints(self):
        calls = []
        def read(series, first, last, get):
            calls.append(series["code"])
            return self.fetch(series, first, last, get)
        child = {**spec("dependent"), "parent_code": self.fixture["code"]}
        adapters = [(s, read) for s in (self.fixture, child, spec("unrelated"))]
        self.assertFalse(macro.run("backfill", self.path, now=self.now, adapters=adapters))
        state_path = self.path / "raw/macro/series_state.json"
        snapshot = self.path / "processed/macro_observations.csv"
        before = snapshot.read_bytes()
        unrelated = json.loads(state_path.read_bytes())["unrelated"]
        calls.clear()
        def timeout(*args):
            raise TimeoutError("Injected upstream outage")
        selected = [self.fixture["code"]]
        with self.assertLogs(level="ERROR"):
            failure = macro.run("update", self.path, now=self.now, selected_codes=selected,
                                adapters=[(self.fixture, timeout), *adapters[1:]])
        self.assertEqual(set(failure), {"series", "dependent"})
        self.assertEqual(calls, [])
        self.assertEqual(snapshot.read_bytes(), before)
        self.values["2024"] = 65
        self.assertFalse(macro.run("update", self.path, now=self.now, adapters=adapters, selected_codes=selected))
        self.assertEqual(calls, ["series", "dependent"])
        state = json.loads(state_path.read_bytes())
        self.assertEqual(state["unrelated"], unrelated)
        self.assertEqual(state["series"]["consecutive_failed_updates"], 0)
        old = list(macro.read_observations(self.path, code="unrelated"))
        self.assertEqual(next(r["value"] for r in old if r["period"] == "2024"), "64")
        self.assertEqual(self.values_on_disk()["2024"], "65")

    def test_period_domain_duplicates_and_gaps(self):
        for freq, period in [("A", "2021-01"), ("Q", "2021-Q5"), ("M", "2021-13"),
                             ("D", "2021-02-29"), ("event", "2021-1-1")]:
            with self.subTest(freq=freq), self.assertRaises(ValueError):
                macro.period_date(period, freq)
        with self.assertRaisesRegex(ValueError, "NPL"):
            macro.validate_value(spec("banking_npl_gross_pct_a"), 101)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            macro.normalize(self.fixture, [("2023", None), ("2023", None)], {}, 2015,
                            self.now.date(), self.now.isoformat())
        with self.assertRaisesRegex(ValueError, "applicable years"):
            macro.normalize({**self.fixture, "last_applicable_year": 2017}, [("2018", 10)], {},
                            2015, self.now.date(), self.now.isoformat())
        report = macro.coverage({**self.fixture, "first_applicable_year": 2022}, {"2023"}, self.now.date())
        self.assertEqual(report["unobserved_closed_periods"], "2022 2024")

    def test_manual_sources_cannot_make_network_calls(self):
        self.fixture["rights_status"] = "permitted_manual_facts"
        def web_fetch(series, start, end, get):
            return get("https://example.test/blocked")
        with self.assertLogs(level="ERROR"):
            result = macro.run("update", self.path, adapters=[(self.fixture, web_fetch)])
        self.assertIn("Unapproved production source", result["series"])

    def test_revoked_source_is_withheld_even_with_existing_rows(self):
        self.collect("backfill")
        self.fixture["rights_status"] = "permitted_manual_facts"
        with self.assertLogs(level="ERROR"):
            self.assertIn("series", self.collect("update"))
        self.assertFalse(self.values_on_disk())

    def test_daily_scheduler_invokes_update_and_waits(self):
        with patch("sys.argv", ["macro_collector", "daily", "--data-dir", str(self.path)]), \
             patch("subprocess.run") as child, patch("time.sleep", side_effect=KeyboardInterrupt) as sleep:
            child.return_value.returncode = 0
            self.assertEqual(macro.main(), 0)
        self.assertIn("update", child.call_args.args[0])
        self.assertGreater(sleep.call_args.args[0], 0)
        self.assertLessEqual(sleep.call_args.args[0], 86400)

    def test_concurrent_writers(self):
        with writer_lock(self.path / "test.lock"):
            with self.assertRaises(OSError), writer_lock(self.path / "test.lock"):
                self.fail("Second writer acquired the lock")


class ArchiveTest(unittest.TestCase):
    def test_retry_conditional_get_and_revised_original(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            url = "https://example.test/series"
            def reply(body, etag):
                stream = io.BytesIO(body)
                stream.headers = {"ETag": etag}
                return stream
            same = HTTPError(url, 304, "Not Modified", {}, None)
            replies = [URLError("timeout"), reply(b"one", "1"), same, reply(b"two", "2")]
            with patch("src.data_collection.macro_http.urlopen", side_effect=replies) as http, \
                 patch("src.data_collection.macro_http.time.sleep"):
                with self.assertLogs(level="WARNING"):
                    self.assertEqual(Archive(path).get(url), b"one")
                self.assertEqual(Archive(path).get(url), b"one")
                self.assertEqual(http.call_args.args[0].get_header("If-none-match"), "1")
                updated = Archive(path)
                self.assertEqual(updated.get(url), b"two")
                self.assertEqual(updated.get(url), b"two")
                self.assertEqual(http.call_count, 4)
            prior = updated.index[url]["history"][0]["sha256"]
            self.assertEqual((path / "objects" / prior).read_bytes(), b"one")


class PublishedDatasetTest(unittest.TestCase):
    @unittest.skipUnless((macro.DATA / "legacy/phase2/processed/macro_observations.csv").is_file(),
                         "Requires the private Phase 2 observations")
    def test_credit_growth_within_published_rounding_on_comparable_years(self):
        for prefix in ("system_credit", "system_credit_legacy"):
            levels = {int(r["period"]): Decimal(r["value"])
                      for r in macro.read_observations(macro.DATA / "legacy/phase2", code=prefix + "_stock_a")}
            for r in macro.read_observations(macro.DATA / "legacy/phase2", code=prefix + "_yoy_a"):
                year = int(r["period"])
                if year in levels and year - 1 in levels:
                    implied = 100 * (levels[year] / levels[year - 1] - 1)
                    self.assertLessEqual(abs(implied - Decimal(r["value"])), Decimal("0.06"),
                                         f"Check scope, revision or rounding for {prefix} {year}")

    def test_api_rejects_wrong_geography_frequency_series_or_incomplete_page(self):
        series = wdi.SERIES[0]
        meta = {"page": 1, "pages": 1, "total": 1,
                "sourceid": series["database_id"], "lastupdated": "2025-01-01"}
        record = {"indicator": {"id": series["series_id"]}, "country": {"id": "VN"},
                  "countryiso3code": "VNM", "date": "2023", "value": 15}
        for wrong in ({"countryiso3code": "CAN"}, {"date": "2023Q1"}, {"indicator": {"id": "OTHER"}}):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                wdi.fetch(series, 2023, 2024, lambda url: json.dumps([meta, [{**record, **wrong}]]))
        for total, rows in [(2, [record]), (2, [record, record])]:
            with self.assertRaises(ValueError):
                wdi.fetch(series, 2023, 2024, lambda url: json.dumps([{**meta, "total": total}, rows]))

    def test_consumer_contract_and_coverage(self):
        specs = {s["code"]: s for s, _ in macro.sources()}
        rows = list(macro.read_observations())
        self.assertTrue(rows)
        self.assertEqual(len({(r["code"], r["period"]) for r in rows}), len(rows))
        for r in rows:
            s = specs[r["code"]]
            self.assertEqual([r[k] for k in ("frequency", "scope", "source", "unit", "series_id")],
                             [s[k] for k in ("frequency", "scope", "source", "unit", "series_id")])
            self.assertEqual(r["validation_status"], "validated")
            macro.period_date(r["period"], r["frequency"])
            macro.validate_value(s, r["value"])
            self.assertTrue(r["source_url"].startswith("https://"))
        with (macro.DATA / "processed/macro_coverage.csv").open(encoding="utf-8", newline="") as f:
            stats = {r["code"]: int(r["observations"]) for r in csv.DictReader(f)}
        self.assertEqual(set(specs), set(stats))
        self.assertEqual(sum(stats.values()), len(rows))
        self.assertTrue(list(macro.read_observations(scope="banking_system")))

    def test_published_world_bank_values_match_raw_observations(self):
        objects = macro.DATA / "raw/macro/objects"
        if not objects.exists():
            self.skipTest("Run backfill to obtain the local source archive")
        raw = {}
        for row in macro.read_observations():
            if row["source"] not in ("WDI", "GEM"):
                continue
            periods = {}
            for digest in row["raw_sha256"].split():
                if digest not in raw:
                    body = (objects / digest).read_bytes()
                    self.assertEqual(hashlib.sha256(body).hexdigest(), digest)
                    _, records = json.loads(body, parse_float=Decimal)
                    raw[digest] = {
                        (r["indicator"]["id"], r["date"].replace("Q", "-Q").replace("M", "-")): r["value"]
                        for r in records if r["country"]["id"] in ("VN", "VNM")
                    }
                periods.update(raw[digest])
            source_value = periods[row["series_id"], row["period"]]
            self.assertEqual(Decimal(source_value), Decimal(row["value"]))

    @unittest.skipUnless((macro.DATA / "legacy/phase2/processed/macro_observations.csv").is_file(),
                         "Requires the private Phase 2 observations")
    def test_manual_facts_match_ledger(self):
        from src.data_collection import banking_releases, nso, nso_releases, official, sbv_assets
        adapters = [(s, m.fetch) for m in (banking_releases, nso, nso_releases, official, sbv_assets) for s in m.SERIES]
        self.assertTrue(adapters)
        for spec, fetch in adapters:
            if spec["rights_status"] != "permitted_manual_facts":
                continue
            entries = list(macro.read_observations(macro.DATA / "legacy/phase2", code=spec["code"]))
            year = datetime.now(timezone(timedelta(hours=7))).year
            original = {item[0]: (item[1], item[3], str(item[4] or "")) for item in
                        fetch(spec, 2015, year, None) if item[1] is not None}
            self.assertEqual(len(original), len(entries))
            for row in entries:
                v, url, page = original[row["period"]]
                self.assertEqual(Decimal(row["value"]), Decimal(str(v)))
                self.assertEqual((row["source_url"], row["page"]), (url, page))
