import csv
import json
import tempfile
import unittest
from pathlib import Path

from src.preprocessing.bank_benchmarks import (
    DENOMINATORS, REQUIRED, aggregate_benchmarks, write_benchmarks,
)


def sample(bank="VCB", value=2, metric="NPL", **overrides):
    # Fixture records describe contracts, not real bank results.
    return {
        "bank": bank, "indicator_code": metric, "value_pct": value,
        "period": "2024-Q2", "basis": "end", "statement_scope": "consolidated",
        "definition_id": "test-v1", "input_ref": f"fixture/{bank}/v1",
        "usage_status": "commercial_derivatives_cleared", **overrides,
    }


class BankBenchmarksTest(unittest.TestCase):
    def test_methods_counts_and_provenance(self):
        rows = [
            sample("ACB", 5, denominator_type=DENOMINATORS["NPL"], denominator_vnd_bn=300),
            sample("VCB", 1, denominator_type=DENOMINATORS["NPL"], denominator_vnd_bn=100),
            sample("MBB", 9), sample("TCB", None),
        ]
        result = {row["method"]: row for row in aggregate_benchmarks(rows)}
        self.assertEqual(result["mean"]["value"], 5)
        self.assertEqual(result["median"]["value"], 5)
        self.assertEqual(result["median"]["n_valid"], 3)
        weighted = result["denominator_weighted_mean"]
        self.assertEqual(weighted["value"], 4)
        self.assertEqual((weighted["n_valid"], weighted["target_count"]), (2, 27))
        self.assertEqual(weighted["sample_banks"], ["ACB", "VCB"])
        self.assertEqual(weighted["input_refs"], {"ACB": "fixture/ACB/v1", "VCB": "fixture/VCB/v1"})
        self.assertEqual(weighted["dataset_scope"], "bizmath_bank_sample")
        self.assertEqual(weighted["unit"], "%")

    def test_supported_metrics_and_comparison_bases(self):
        bases = {
            "NIM": "ttm", "CASA": "end", "NPL": "end", "ROA": "quarter_annualized",
            "ROE": "ytd_annualized", "CIR": "quarter", "CAR": "end",
            "CREDIT_GROWTH": "yoy", "DEPOSIT_GROWTH": "ytd",
        }
        for metric, basis in bases.items():
            with self.subTest(metric=metric):
                result = aggregate_benchmarks([sample(metric=metric, basis=basis,
                    denominator_type=DENOMINATORS[metric], denominator_vnd_bn=50)])
                self.assertEqual(len(result), 3)
                self.assertEqual(result[-1]["value"], 2)
                self.assertEqual(result[-1]["frequency"], "Q")

    def test_separate_groups_for_scope_basis_frequency_and_definition(self):
        rows = [
            sample(metric="CREDIT_GROWTH", basis="yoy", **overrides)
            for overrides in ({}, {"statement_scope": "standalone"}, {"definition_id": "test-v2"},
                              {"period": "2024"})
        ]
        rows.append(sample(metric="CREDIT_GROWTH", basis="ytd"))
        results = aggregate_benchmarks(rows)
        self.assertEqual(len(results), 2 * len(rows))
        self.assertTrue(all(row["n_valid"] == 1 for row in results))
        self.assertEqual({row["frequency"] for row in results}, {"A", "Q"})

    def test_growth_uses_base_balance_and_negative_values(self):
        rows = [
            sample("BID", -10, metric="CREDIT_GROWTH", basis="yoy",
                   denominator_type="gross_customer_loans_base", denominator_vnd_bn=300),
            sample("VCB", 30, metric="CREDIT_GROWTH", basis="yoy",
                   denominator_type="gross_customer_loans_base", denominator_vnd_bn=100),
        ]
        mean, median, pooled = aggregate_benchmarks(rows)
        self.assertEqual((mean["value"], median["value"], pooled["value"]), (10, 10, 0))
        rows[0]["denominator_type"] = "gross_customer_loans_end"
        with self.assertRaisesRegex(ValueError, "expected denominator_type"):
            aggregate_benchmarks(rows)

    def test_nonpositive_equity_and_missing_inputs(self):
        self.assertEqual(aggregate_benchmarks([sample(value="")]), [])
        results = aggregate_benchmarks([sample(metric="ROE", value=-3, basis="fy",
            period="2024", denominator_type="average_total_equity", denominator_vnd_bn=-20)])
        self.assertEqual([row["method"] for row in results], ["mean", "median"])
        self.assertEqual(results[0]["value"], -3)
        self.assertEqual(aggregate_benchmarks([sample(value=0)])[0]["n_valid"], 1)

    def test_reject_ambiguous_or_invalid_rows(self):
        for overrides in ({"value_pct": "inf"}, {"value_pct": 101}, {"period": "2024-Q8"},
                          {"period": "2024", "basis": "ttm"}, {"basis": "ytd"},
                          {"usage_status": "research_only"}, {"statement_scope": "unclear"},
                          {"input_ref": "  "}, {"bank": "UNKNOWN"}, {"indicator_code": "UNKNOWN"},
                          {"denominator_vnd_bn": 1}, {"denominator_type": "gross_customer_loans_end",
                                                       "denominator_vnd_bn": 0}):
            with self.subTest(overrides=overrides), self.assertRaisesRegex(ValueError, "input row 2"):
                aggregate_benchmarks([sample(**overrides)])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            aggregate_benchmarks([sample(), sample(value=3, input_ref="fixture/VCB/v2")])

    def test_csv_read_write_rerun_and_bad_revision(self):
        with tempfile.TemporaryDirectory() as folder:
            source, target = Path(folder) / "in.csv", Path(folder) / "out.csv"

            def snapshot(row):
                with source.open("w", newline="", encoding="utf-8-sig") as file:
                    writer = csv.DictWriter(file, fieldnames=REQUIRED)
                    writer.writeheader()
                    writer.writerow(row)

            snapshot(sample())
            write_benchmarks(source, target)
            first = target.read_bytes()
            write_benchmarks(source, target)
            self.assertEqual(target.read_bytes(), first)
            snapshot(sample(value=3, input_ref="fixture/VCB/v2"))
            write_benchmarks(source, target)
            with target.open(encoding="utf-8", newline="") as file:
                rows = list(csv.DictReader(file))
            self.assertEqual(len(rows), 2)
            self.assertEqual(float(rows[0]["value"]), 3)
            self.assertEqual(json.loads(rows[0]["input_refs"]), {"VCB": "fixture/VCB/v2"})
            latest = target.read_bytes()
            snapshot(sample(value="NaN"))
            with self.assertRaises(ValueError):
                write_benchmarks(source, target)
            self.assertEqual(target.read_bytes(), latest)


if __name__ == "__main__":
    unittest.main()
