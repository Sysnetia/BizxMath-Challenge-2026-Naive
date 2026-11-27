import unittest
from decimal import Decimal

from src.data_collection import banking_releases, nso, official, wdi


def records(provider, code):
    spec = next(row for row in provider.SERIES if row["code"] == code)
    return {row[0]: row for row in provider.fetch(spec, 2015, 2026, None)}


class BankingReleaseTests(unittest.TestCase):
    def test_credit_cutoff_and_comparison_base(self):
        ytd = records(banking_releases, "system_credit_ytd_as_of_d")
        yoy = records(banking_releases, "system_credit_yoy_as_of_d")
        self.assertEqual(ytd["2026-09-28"][1:3], (10.89, "2026-10-03"))
        self.assertEqual(ytd["2026-09-30"][1], 11.59)
        self.assertEqual(yoy["2026-09-30"][1], 16.69)

    def test_reported_deposit_bands_keep_both_limits(self):
        for tenor in ("1m_lt6m", "6m_12m"):
            lower = records(banking_releases, f"sbv_deposit_vnd_{tenor}_low_m")
            upper = records(banking_releases, f"sbv_deposit_vnd_{tenor}_high_m")
            self.assertEqual(lower.keys(), upper.keys())
            for period, row in lower.items():
                self.assertLessEqual(row[1], upper[period][1])
                self.assertEqual(row[3:5], upper[period][3:5])
        self.assertEqual(Decimal(records(nso, "deposit_rate_vnd_3m_avg_a")["2015"][1]),
                         Decimal("5.04"))

    def test_market_tenors_and_central_exchange(self):
        overnight = records(official, "sbv_interbank_overnight_d")
        one_week = records(official, "sbv_interbank_1w_d")
        self.assertEqual(overnight["2026-11-25"][1], 4.84)
        self.assertEqual(one_week["2026-11-25"][1], 5.30)
        self.assertNotIn("2022-01-27", one_week)
        self.assertEqual(records(banking_releases, "usd_vnd_central_d")["2026-11-26"][1], 25676)

    def test_world_bank_series_have_audited_permissions(self):
        for spec in wdi.SERIES:
            with self.subTest(code=spec["code"]):
                self.assertTrue(spec["third_party_review"])
                self.assertTrue(spec["permissions"]["store_api_responses"])
                self.assertTrue(spec["permissions"]["redistribute_published_values"])
                self.assertIn(spec["series_id"], spec["indicator_metadata_url"])
                self.assertIn("worldbank.org", spec["license_evidence"])
