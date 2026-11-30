"""Regression checks for gap planning, revisions and purpose isolation."""
import hashlib
import json
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch

from src.data_collection import sbv_export, sbv_ledger, sbv_pdf
from src.data_collection.macro_http import write_json


class ReadinessTests(unittest.TestCase):
    def test_local_history_uses_its_own_grant_and_cannot_start_production(self):
        local = {"status": "RESEARCH_ONLY", "evidence": "fixture for local historical export"}
        grants = {"small_scale_research": local, "local_storage": local}
        review = {"datasets": {"1": sbv_export.URL}, "dataset_reviews": {"1": {"purposes": grants}}}
        with self.assertRaisesRegex(PermissionError, "historical_backfill=UNVERIFIED"):
            sbv_export.require_access(review, 1, purpose="historical_backfill", research=True)
        grants["historical_backfill"] = local
        self.assertEqual(sbv_export.require_access(review, 1, purpose="historical_backfill", research=True),
                         sbv_export.URL)
        with self.assertRaises(PermissionError):
            sbv_export.require_access(review, 1, purpose="historical_backfill")
        with self.assertRaises(PermissionError):
            sbv_export.require_access({**review, "automated_ui_access":"PROHIBITED"}, 1,
                                      purpose="historical_backfill", research=True)

    def test_cursor_does_not_cover_internal_gap(self):
        state = {"windows":[["2026-06-01","2026-06-03"],["2026-06-08","2026-06-10"]]}
        a, b = date(2026,6,1), date(2026,6,10)
        self.assertEqual(sbv_ledger.plan_window(state,a,b,overlap_days=0),
                         (date(2026,6,4),date(2026,6,7)))
        self.assertEqual(sbv_ledger.plan_window(state,a,b,overlap_days=2),
                         (date(2026,6,2),date(2026,6,7)))

    def test_yoy_from_exact_month_and_cross_receipt_conflict(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)/"research/382"
            (folder/"objects").mkdir(parents=True)
            def save(period, balance, start=None, malformed=False):
                end = period+"-28"
                record = {"Tiêu đề bản ghi":"Tháng "+period[-2:]+"/"+period[:4],
                          "Ngày ghi dữ liệu":end,"Số dư tổng cộng":balance,"Tốc độ tăng giảm tổng cộng":"0,8"}
                payload = json.dumps([record] if balance else {} if malformed else []).encode()
                sha = hashlib.sha256(payload).hexdigest()
                (folder/"objects"/(sha+".json")).write_bytes(payload)
                start = start or period+"-24"
                receipt = dict(dataset_id=382,usage="local_research",source_format="JSON",
                               source_url="https://data.sbv.gov.vn/category/detail/382",start=start,end=end,
                               sha256=sha,bytes=len(payload),collector_version="fixture",
                               downloaded_at="2026-11-28T00:00:00+00:00")
                write_json(folder/"receipts"/f"{start}_{end}_{sha}.json",receipt)
            save("2025-06","100")
            save("2026-06","125")
            state = sbv_ledger.build(folder)
            yoy, = [r for r in state["observations"] if r["code"]=="sbv_credit_growth_yoy_m"]
            self.assertEqual(float(yoy["value"]),25)
            self.assertEqual(len(yoy["evidence"]),2)
            save("2025-06","110","2025-06-25")
            save("2026-07",None)
            save("2026-08",None,malformed=True)
            state = sbv_ledger.build(folder)
            self.assertEqual({r["status"] for r in state["receipts"]},{"CAPTURED","EMPTY_EXPORT","SCHEMA_CHANGED"})
            self.assertNotIn("sbv_credit_growth_yoy_m",{r["code"] for r in state["observations"]})
            self.assertTrue(any(r["reason"]=="CONFLICT" for r in state["review_queue"]))
            self.assertEqual(sbv_ledger._regime(353,"2025-09"),sbv_ledger._regime(353,"2025-08"))
            self.assertNotEqual(sbv_ledger._regime(354,"2025-09"),sbv_ledger._regime(354,"2025-10"))

    def test_research_grant_does_not_start_jobs(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(sbv_export,"fetch") as browser:
            statuses = sbv_export.scheduled_updates(Path(tmp),datetime(2026,11,27,tzinfo=timezone.utc))
            self.assertEqual(statuses,dict.fromkeys(sbv_ledger.CODES,"BLOCKED"))
            browser.assert_not_called()

    def test_pdf_singleton_and_currency_scope(self):
        example = (
            "KHÁCH HÀNG THÁNG 12/2025 Lãi suất tiền gửi bằng VND bình quân của NHTM trong nước "
            "ở mức 3,1-3,4%/năm đối với kỳ hạn từ 1 tháng đến dưới 6 tháng "
            "và 6,8%/năm đối với kỳ hạn trên 24 tháng. 2. Lãi suất cho vay: "
            "Lãi suất USD: Lãi suất cho vay bình quân của NHTM trong nước đối với các khoản "
            "cho vay mới và cũ còn dư nợ ở mức 2,0-3,0%/năm."
        )
        period, facts = sbv_pdf.monthly(example)
        self.assertEqual(period, "2025-12")
        self.assertEqual([(r["tenor"], r["bound"], r["value"]) for r in facts], [
            ("1m_lt_6m", "low", "3.1"), ("1m_lt_6m", "high", "3.4"), ("over_24m", "point", "6.8")])
