"""Synthetic fixtures only. Browser test runs headless against an in-memory page."""
import importlib.util
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from src.data_collection import sbv_export as sbv


def row(day, amount):
    return dict(BAS_DAY=day, VND_CTRL_FX_AMT=amount, STMT_APPL_STRT_DT=day,
                STMT_APPL_END_DT=None, STMT_STS_NUM=0, STMT_VER_NUM=1, DATA_LST_MOD_TM=None)


START, END = date(2026, 11, 16), date(2026, 11, 20)


class ExportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def save(self, rows, start=START, end=END):
        return sbv.record(self.folder, start, end, json.dumps(rows).encode(), "fixture.json",
                          "2026-11-28T00:00:00+00:00")

    def test_unverified_channel_stops_before_browser(self):
        with patch.object(sbv, "rights", return_value={"automated_ui_access": "unverified"}):
            with self.assertRaisesRegex(PermissionError, "BLOCKED"):
                sbv.fetch(START, END)

    def test_research_gate_requires_reviewed_source_and_separate_production_rights(self):
        review = {"datasets": {"1": sbv.URL}, "automated_ui_evidence": "reviewed terms",
                  "production_ui_access": "UNVERIFIED", "automated_ui_access": "RESEARCH_ONLY"}
        self.assertEqual(sbv.require_access(review, research=True), sbv.URL)
        with self.assertRaises(PermissionError):
            sbv.require_access(review)
        with self.assertRaises(PermissionError):
            sbv.require_access(review, 409, research=True)
        for status in ("PROHIBITED", "UNVERIFIED", "BLOCKED_BY_SOURCE"):
            with self.subTest(status=status), self.assertRaises(PermissionError):
                sbv.require_access({**review, "automated_ui_access": status}, research=True)
        with self.assertRaises(PermissionError):
            sbv.require_access({**review, "automated_ui_evidence": ""}, research=True)
        self.assertEqual(sbv.require_access({**review, "automated_ui_access": "ALLOWED",
                                            "production_ui_access": "ALLOWED"}), sbv.URL)

    def test_overlap_repeat_revision_and_raw_replay(self):
        a, b, c = row("20261116", 10), row("20261120", 11), row("20261123", 12)
        first = self.save([a, a, b])
        self.assertEqual((first["rows"], first["new_days"]), (3, 2))
        self.assertEqual(self.save([a, a, b])["result"], "NO_NEW_DATA")
        self.assertEqual(len(sbv.read_checkpoint(self.folder)["receipts"]), 1)
        step = self.save([b, c], END, date(2026, 11, 24))
        self.assertEqual((step["new_days"], step["candidate_days"]), (1, 3))
        conflict = self.save([row("20261120", 15)], END, END)
        self.assertEqual(conflict["result"], "REVIEW_REQUIRED")
        state = sbv.read_checkpoint(self.folder)
        self.assertNotIn("2026-11-20", state["candidates"])
        self.assertEqual({r["value"] for r in state["review"]["2026-11-20"]}, {11, 15})
        self.assertEqual(sbv.rebuild(self.folder, state["receipts"]), (state["candidates"], state["review"]))
        (self.folder / "objects" / (first["sha256"] + ".json")).write_bytes(b"[]")
        with self.assertRaisesRegex(ValueError, "checksum"):
            sbv.rebuild(self.folder, state["receipts"])

    def test_empty_schema_value_and_range_failures_preserve_candidates(self):
        self.save([row("20261116", 10)])
        self.assertEqual(self.save([])["candidate_days"], 1)
        checkpoint = (self.folder / "checkpoint.json").read_bytes()
        for records in ([{}], [row("20261118", 0)], [row("20261121", 20)], {"data": []}):
            with self.subTest(records=records), self.assertRaises(ValueError):
                self.save(records)
        with self.assertRaises(ValueError):
            sbv.record(self.folder, START, END, b"", "empty.json", "2026-11-28T00:00:00+00:00")
        self.assertEqual(checkpoint, (self.folder / "checkpoint.json").read_bytes())

    def test_update_overlap_and_long_gap(self):
        self.save([row("20261116", 10)])
        self.assertEqual(sbv.update_window(sbv.read_checkpoint(self.folder), date(2026, 12, 31)),
                         (date(2026, 11, 14), date(2026, 12, 14)))
        self.save([], date(2026, 11, 14), date(2026, 12, 14))
        self.assertEqual(sbv.update_window(sbv.read_checkpoint(self.folder), date(2026, 12, 31)),
                         (date(2026, 12, 8), date(2026, 12, 31)))

    @unittest.skipUnless(importlib.util.find_spec("playwright"), "Optional SBV browser dependency")
    def test_headless_download_offline(self):
        from playwright.sync_api import sync_playwright
        html = """
        <button role="tab">Tải xuống dữ liệu</button>
        <input readonly aria-label="Ngày bắt đầu"><input readonly aria-label="Ngày kết thúc">
        <button onclick="document.querySelector('dialog').showModal()">Mở lịch</button>
        <dialog><div role="grid">
         <div role="gridcell"><button aria-label="16 tháng 11, 2026"
          onclick="document.querySelectorAll('input')[0].value='16/11/2026'">16</button></div>
         <div role="gridcell"><button aria-label="20 tháng 11, 2026"
          onclick="document.querySelectorAll('input')[1].value='20/11/2026';this.closest('dialog').close()">20</button></div>
        </div></dialog>
        <article>CSV<button>Tải xuống</button></article>
        <article>JSON<button id="export">Tải xuống</button></article>
        <script>document.querySelector('#export').onclick = () => {
          const a = document.createElement('a');
          a.href = URL.createObjectURL(new Blob([JSON.stringify(window.fixture)]));
          a.download = 'fixture.json'; a.click();
        }</script>"""
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(accept_downloads=True, offline=True)
            page.set_content(html)
            page.evaluate("x => window.fixture = x", [row("20261116", 10)])
            payload, name = sbv.download_form(page, START, END)
            self.assertEqual((name, sbv.parse(payload, START, END)[1]),
                             ("fixture.json", [("2026-11-16", 10)]))
            browser.close()
