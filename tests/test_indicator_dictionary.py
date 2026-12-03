"""Contract checks for the methodology shipped to the public and team frontends."""
import csv
from copy import deepcopy
from pathlib import Path
import unittest

from fastapi.testclient import TestClient
from src.platform_data.api import create_app
from src.platform_data.indicator_dictionary import load_catalog, validate_catalog


ROOT = Path(__file__).resolve().parents[1]


class IndicatorDictionaryTests(unittest.TestCase):
    def test_published_series_match_their_released_units_and_frequencies(self):
        released = set()
        for name in ("mvp_observations.csv", "supporting_observations.csv"):
            with (ROOT / "data/processed" / name).open(encoding="utf-8-sig", newline="") as f:
                released.update((r["code"], r["unit"], r["frequency"]) for r in csv.DictReader(f))
        described = {(r["indicator_code"], r["unit"], r["frequency"])
                     for r in load_catalog() if r["resource"] == "indicators"}
        self.assertEqual(described, released)

    def test_schema_fails_closed_on_duplicates_unreviewed_payload_and_fake_formulas(self):
        direct = next(row for row in load_catalog() if row["indicator_type"] == "published")
        derived = next(row for row in load_catalog() if row["indicator_type"] == "calculated")
        for rows in ([direct, direct], [{**direct, "value": 123}],
                     [{**direct, "formula_text": "X/Y"}], [{**derived, "formula_inputs": {}}],
                     [{**direct, "definition_vi": ""}]):
            with self.subTest(fields=set(rows[0])), self.assertRaises(ValueError):
                validate_catalog(deepcopy(rows))

    def test_exact_lookup_aggregation_and_accent_insensitive_search(self):
        # The new endpoint serves metadata without reading a financial dataset.
        with TestClient(create_app(ROOT / "unused-by-this-endpoint.sqlite3")) as client:
            path = "/api/v1/indicator-dictionary"
            def query(**params):
                res = client.get(path, params=params)
                self.assertEqual(res.status_code, 200)
                return res.json()
            ca = query(resource="benchmarks", indicator_code="casa", definition_id="team_annual_v3")
            self.assertEqual(ca["total"], 3)
            methods = {row["method"]:row for row in ca["items"]}
            self.assertEqual(set(methods), {"mean", "median", "denominator_weighted_mean"})
            weighted = methods["denominator_weighted_mean"]
            self.assertIn("wᵢ", weighted["formula_text"])
            self.assertIn("tiền gửi", weighted["formula_inputs"]["wᵢ"])
            self.assertEqual(query(indicator_id=weighted["indicator_id"])["items"], [weighted])
            for original, folded in (("Tỷ lệ nợ xấu", "ty le no xau"), ("đóng cửa", "dong cua")):
                self.assertGreater(query(search=original)["total"], 0)
                self.assertEqual(query(search=original), query(search=folded))
            first, second = query(limit=1), query(limit=1, offset=1)
            self.assertNotEqual(first["items"][0]["indicator_id"], second["items"][0]["indicator_id"])
            self.assertEqual(first["total"], len(load_catalog()))
            self.assertEqual(query(indicator_id="unknown")["items"], [])
            self.assertEqual(client.get(path, params={"limit":501}).status_code, 422)

    def test_registered_share_proxy_and_observed_close_keep_separate_definitions(self):
        records = {r["indicator_code"]:r for r in load_catalog() if r["resource"]=="prices"}
        actual = records["market_cap"]
        proxy = records["market_cap_registered_proxy"]
        self.assertNotEqual(actual["definition_id"], proxy["definition_id"])
        self.assertIn("đang lưu hành", actual["definition_vi"])
        self.assertIn("đăng ký", proxy["definition_vi"])
        self.assertNotEqual(records["close"]["definition_id"], records["source_close"]["definition_id"])
        self.assertIsNone(records["close"]["formula_text"])
