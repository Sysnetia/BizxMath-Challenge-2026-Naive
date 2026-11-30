"""Synthetic research samples, independent from the production data directory."""
import json
import unittest

from src.data_collection.sbv_export_sample import CONTEXT, FIELDS, inspect_sample


def sample(ds, *rows):
    return inspect_sample(ds, json.dumps(rows, ensure_ascii=False).encode())


def source_row(ds, **values):
    return {**dict.fromkeys(CONTEXT[ds] | FIELDS[ds].keys()), **values}


class SampleInspectionTests(unittest.TestCase):
    def test_credit_revisions_and_vietnamese_decimals(self):
        row = source_row(382, **{"Tiêu đề bản ghi": "Tín dụng tháng 02/2025", "Ngày ghi dữ liệu": "20260105",
                                 "Số dư tổng cộng": "1.234.567,89", "Tốc độ tăng giảm tổng cộng": "-0,93"})
        result = sample(382, row, row, {**row, "Số dư tổng cộng": "1.234.568,31"})
        self.assertEqual((result["raw_count"], result["exact_duplicate_rows"], result["unique_candidate_keys"]),
                         (3, 1, 2))
        self.assertEqual(result["latest_period"], "2025-02")
        self.assertEqual(result["observations"][0]["value"], "-0.93")
        self.assertEqual(result["conflicts"][0]["variants"][0], {"value": "1234567.89", "rows": [1, 2]})

    def test_monetary_versions_do_not_select_highest(self):
        for ds in (353, 354):
            with self.subTest(ds=ds):
                field = next(iter(FIELDS[ds]))
                row = source_row(ds, stmt_nm="Tháng 8 năm 2026", bas_day=None, stmt_sts_num=0,
                                 stmt_ver_num=1, **{field: 100.25})
                newer = {**row, "stmt_ver_num": 1.1, "stmt_sts_num": 2, field: 101.75}
                result = sample(ds, row, newer)
                self.assertEqual((result["conflicting_keys"], result["unambiguous_observations"]), (1, 0))
                self.assertEqual(result["earliest_period"], "2026-08")

    def test_quarterly_ratio_not_rescaled_or_filled_from_month(self):
        row = source_row(363, **{"Tiêu đề bản ghi": "Tỷ lệ nợ xấu quý II/2026", "Quý nợ xấu": "2",
                                 "Tỷ lệ nợ xấu theo quý": 0.0185, "Tỷ lệ nợ xấu theo tháng": 6.25})
        result = sample(363, row, {**row, "Tỷ lệ nợ xấu theo quý": None})
        self.assertEqual(result["unambiguous_observations"], 1)
        self.assertEqual(result["observations"][0]["value"], "0.0185")
        self.assertEqual(result["latest_period"], "2026-Q2")
        self.assertEqual(result["review"][0]["row"], 2)

    def test_interbank_footnote_and_policy_type(self):
        fields = dict.fromkeys(FIELDS[404], 10)
        row = source_row(404, **fields, **{"Ngày cơ sở (ngày áp dụng)": "20261118", "Ngày áp dụng": "20261118",
                                          "Kỳ hạn": "Qua đêm"})
        result = sample(404, row, {**row, "Nội dung chú thích theo kỳ hạn": "Tham chiếu ngày khác"})
        self.assertEqual(result["unambiguous_observations"], 0)
        self.assertEqual(result["unique_candidate_keys"], 2)
        event = source_row(403, **{"Ngày áp dụng": "19/06/2023", "Loại lãi suất": "Tái cấp vốn",
                                   "Mức lãi suất (%)": 5.0, "Văn bản quyết định": "fixture"})
        self.assertEqual(sample(403, event)["earliest_period"], "2023-06-19")
        with self.assertRaises(ValueError):
            sample(403, {})
