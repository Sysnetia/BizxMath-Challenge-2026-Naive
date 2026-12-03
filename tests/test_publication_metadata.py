import unittest
from tempfile import TemporaryDirectory
from pathlib import Path

from fastapi.testclient import TestClient
from src.platform_data.api import create_app
from src.platform_data.etl import sync
from src.platform_data.presentation_metadata import publication_metadata


class FreshnessTests(unittest.TestCase):
    def classify(self, latest="2026-07", source="2026-07", **overrides):
        row = {"latest_reference_period":latest,"code":"test"}
        inv = {"Full Historical Backfill":"VERIFIED","Source Latest Available Period":source,
               "Coverage Basis":"Published native period axis","Source Earliest Available Period":"2020-01",
               "Last Successful Fetch":"2026-11-29T02:50:44+00:00"}
        monitor = {"as_of":"2026-11-29","last_poll_result":"NO_NEW_DATA",**overrides}
        return publication_metadata(row, {"test":inv}, {"test":monitor})

    def test_unknown_calendar_and_unpublished_tail(self):
        self.assertEqual(self.classify(missing_periods="2026-08 2026-09")["publication_status"], "UP_TO_DATE")
        observed = self.classify(missing_periods="2026-03 2026-08")
        self.assertEqual((observed["publication_status"],observed["historical_gap_periods"]),("HISTORICAL_GAP",["2026-03"]))
        self.assertEqual(self.classify(source="",expected_next_release="2026-12-15")["publication_status"],"NOT_DUE")
        self.assertEqual(self.classify(source="",expected_next_release="2026-11-15")["publication_status"],"SOURCE_DELAYED")
        self.assertEqual(self.classify(source="")["publication_status"],"UNVERIFIED")

    def test_failed_fetch_is_not_proof_of_missed_publication(self):
        self.assertEqual(self.classify(last_poll_result="FAILED")["publication_status"], "UP_TO_DATE")
        self.assertEqual(self.classify(source="2026-08",last_poll_result="FAILED")["publication_status"], "PUBLISHED_PENDING")
        self.assertEqual(self.classify(source="2026-08",last_poll_result="FAILED",
                         update_due_at="2026-11-28T07:00:00+07:00")["publication_status"], "UPDATE_FAILED")

    def test_released_coverage_and_vietnamese_search(self):
        data = Path(__file__).resolve().parents[1] / "data"
        with TemporaryDirectory() as tmp:
            db = Path(tmp)/"release.sqlite"
            sync(data, db)
            with TestClient(create_app(db,data_dir=data)) as client:
                def rows(path, **params):
                    result=client.get("/api/v1/"+path,params=params)
                    result.raise_for_status()
                    return result.json()["items"]
                indicators=rows("indicators",limit=500)
                codes={r["code"] for r in indicators if r["scope"]=="banking_system"}
                self.assertEqual(codes, {r["code"] for r in rows("industry",limit=500)})
                fx=rows("freshness",code="usd_vnd_norges_cross_mid_d")[0]
                self.assertEqual(fx["latest_reference_period"], fx["source_latest_period"])
                self.assertEqual(fx["publication_status"], "UP_TO_DATE")
                from src.platform_data.db import connection
                with connection(db,readonly=True) as local:
                    folded=local.execute("SELECT vi_fold(?)",("ĐIỀU HÀNH",)).fetchone()[0]
                    self.assertEqual(folded,"dieu hanh")
                reports=rows("reports",search="Niên giám")
                self.assertTrue(reports)
                self.assertEqual(reports,rows("reports",search="NIEN GIAM"))
