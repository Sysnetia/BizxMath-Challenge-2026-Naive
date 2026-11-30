import unittest
from decimal import Decimal
from unittest.mock import Mock

from src.data_collection import api_history, wdi
from src.data_collection.azure_sync import cleared_fx_window
from src.data_collection.historical_coverage import periods


class HistoricalCoverageTests(unittest.TestCase):
    def test_native_calendar_crosses_year(self):
        self.assertEqual(periods("1999-12", "2000-02", "M"), ["1999-12","2000-01","2000-02"])
        self.assertEqual(periods("1999-Q4", "2000-Q2", "Q"), ["1999-Q4","2000-Q1","2000-Q2"])

    def test_derived_source_and_extent_are_independent(self):
        parent_proof = {"status":"COMPLETE"}
        history = Mock()
        history.levels.return_value = ({"1998-12":(Decimal(100),("before",)),
                                        "1999-01":(Decimal(103),("after",))}, parent_proof)
        spec = next(s for s in wdi.derived_series() if s["lag"] == 1)
        batches, proof = api_history.History.collect(history,spec,True)
        self.assertEqual(history.levels.call_args.args[0]["code"],spec["parent_code"])
        self.assertEqual(batches["after","before"],[("1999-01",Decimal(3))])
        proof["first_period"] = "1999-01"
        self.assertNotIn("first_period", parent_proof)

    def test_fx_cloud_checks_exact_incremental_date_range(self):
        endpoint = "https://fixture.invalid/EXR/B.USD+VND.NOK.SP?format=csv"
        for start,end,allowed in [("2026-10-27","2026-11-12",True),
                                  ("2026-02-30","2026-11-12",False),
                                  ("2026-11-12","2026-10-27",False)]:
            self.assertEqual(cleared_fx_window(endpoint+f"&startPeriod={start}&endPeriod={end}",{endpoint}),allowed)
