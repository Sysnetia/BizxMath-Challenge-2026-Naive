"""Synthetic FX inputs and an in-memory Azure double; no requests to providers."""
from datetime import datetime, timezone
import unittest
from unittest.mock import Mock, patch

from src.data_collection import cloud_jobs as jobs
from test_azure_sync import MemoryService, ResourceExistsError


@unittest.skipIf(ResourceExistsError is None, "Optional Azure SDK")
class FxCheckpointTests(unittest.TestCase):
    now = datetime(2026, 12, 3, 15, 20, tzinfo=timezone.utc)
    fixture = (b"FREQ;BASE_CUR;QUOTE_CUR;TENOR;UNIT_MULT;COLLECTION;TIME_PERIOD;OBS_VALUE\n"
               b"B;USD;NOK;SP;0;C;2026-12-02;10\nB;VND;NOK;SP;2;C;2026-12-02;0.04\n")

    def setUp(self):
        self.cloud = MemoryService()
        self.fetch = Mock(return_value=("https://example.invalid/synthetic", self.fixture))

    def stage(self, **kwargs):
        return jobs.stage_fx(self.cloud, self.now, limit=kwargs.get("limit", 4096), fetch=self.fetch)

    def test_original_verified_before_receipt_and_duplicate_skips_source(self):
        read = jobs.blob.verified_read
        with patch.object(jobs.blob, "verified_read", side_effect=ValueError("interrupted")):
            with self.assertRaisesRegex(ValueError, "interrupted"):
                self.stage()
        self.assertEqual([key[0] for key in self.cloud.store], ["raw-data"])
        with patch.object(jobs.blob, "verified_read", wraps=read):
            self.assertEqual(self.stage()["status"], "STAGED")
        self.assertEqual(self.stage()["status"], "ALREADY_STAGED")
        self.assertEqual(self.fetch.call_count, 2)
        self.assertEqual(len(self.cloud.store), 2)

    def test_budget_and_rights_failure_leave_no_objects(self):
        with self.assertRaisesRegex(ValueError, "budget"):
            self.stage(limit=1)
        with patch.dict(jobs.norges_fx.SPEC["permissions"], {"cloud_storage": False}):
            with self.assertRaisesRegex(ValueError, "permissions"):
                self.stage()
        self.assertEqual(self.fetch.call_count, 1)
        self.assertFalse(self.cloud.store)

    def test_interruption_cannot_spend_the_daily_source_budget_twice(self):
        self.fetch.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            jobs.stage_fx(self.cloud, self.now, limit=135168, fetch=self.fetch, daily_budget=True)
        result = jobs.stage_fx(self.cloud, self.now, limit=135168, fetch=self.fetch, daily_budget=True)
        self.assertEqual(result["status"], "REQUEST_BUDGET_USED")
        self.assertEqual(self.fetch.call_count, 1)

    def test_wrong_period_and_weekend(self):
        self.fetch.return_value = ("fixture", self.fixture.replace(b"2026-12-02", b"2026-12-10"))
        with self.assertRaisesRegex(ValueError, "requested period"):
            self.stage()
        saturday = self.now.replace(day=5)
        self.assertEqual(jobs.stage_fx(self.cloud, saturday, limit=4096, fetch=self.fetch)["status"], "NOT_DUE")
        self.assertEqual(self.fetch.call_count, 1)
        self.assertFalse(self.cloud.store)
