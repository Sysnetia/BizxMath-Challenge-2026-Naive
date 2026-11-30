"""Synthetic SDMX records for the indicative USD/VND cross."""

import tempfile
import unittest
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from src.data_collection import macro_collector as macro, norges_fx
from src.data_collection.macro_http import Archive
from unittest.mock import patch
from io import BytesIO


HEADER = "BASE_CUR;QUOTE_CUR;FREQ;TENOR;COLLECTION;UNIT_MULT;TIME_PERIOD;OBS_VALUE"
USD = "USD;NOK;B;SP;C;0;2025-01-02;10.2500"
VND = "VND;NOK;B;SP;C;2;2025-01-02;0.0400"


def csv_data(*rows):
    return ("\n".join((HEADER, *rows)) + "\n").encode("utf8")


class NorgesFxTest(unittest.TestCase):
    def test_uses_two_same_day_midpoints_and_source_units(self):
        raw = csv_data(USD, VND, USD.replace("01-02", "01-03"), VND.replace("01-02", "01-06"))
        result = {row[0]: row for row in norges_fx.fetch(norges_fx.SPEC, 2025, 2025, lambda _: raw)}
        self.assertEqual(result["2025-01-02"][1], Decimal("25625"))
        self.assertIn("B.VND.NOK.SP:OBS_VALUE=0.0400,UNIT_MULT=2", result["2025-01-02"][6])
        self.assertIsNone(result["2025-01-03"][1])
        self.assertIsNone(result["2025-01-06"][1])

    def test_rejects_dimension_drift_and_invalid_quotes(self):
        for records in ((USD, VND.replace(";2;", ";0;")), (USD, VND.replace(";C;", ";X;")),
                        (USD, VND, VND), (USD, VND.replace("0.0400", "0")),
                        (USD, VND.replace(";NOK;", ";EUR;")), (USD,), (USD, VND.replace("2025-01-02", "20250102"))):
            with self.subTest(records=records), self.assertRaises(ValueError):
                norges_fx.quotes(csv_data(*records))

    def test_update_revises_withdraws_and_tracks_raw_field_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            now = datetime(2025, 1, 10, tzinfo=timezone.utc)
            adapter = [(norges_fx.SPEC, norges_fx.fetch)]

            def run(mode, payload):
                class Reply(BytesIO):
                    headers = {}
                with patch("src.data_collection.macro_http.urlopen", return_value=Reply(payload)):
                    self.assertFalse(macro.run(mode, root, adapters=adapter,
                                               archive=Archive(root / "raw/macro"), now=now))
                return {r["period"]: r for r in macro.read_observations(root)}

            next_usd, next_vnd = USD.replace("01-02", "01-03"), VND.replace("01-02", "01-03")
            old = run("backfill", csv_data(USD, VND, next_usd, next_vnd))
            revised = run("update", csv_data(USD.replace("10.2500", "10.2501"), VND, next_usd))
            self.assertEqual(set(revised), {"2025-01-02"})
            self.assertEqual(revised["2025-01-02"]["value"], old["2025-01-02"]["value"])
            self.assertNotEqual(revised["2025-01-02"]["raw_sha256"], old["2025-01-02"]["raw_sha256"])
            coverage = (root / "processed/macro_coverage.csv").read_text("utf8")
            self.assertIn("dates_with_either_source_leg_since_first_pair,2025-01-03", coverage)
