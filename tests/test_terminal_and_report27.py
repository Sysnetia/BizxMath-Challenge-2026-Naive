"""Unit & API integration tests for financial_report_27, news_proxy, and NAÏVE Terminal routes."""
from __future__ import annotations

import csv
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from src.platform_data.api import create_app
from src.platform_data.news_proxy import _parse_feed_xml, get_news
from src.preprocessing.financial_report_27 import (
    load_financial_report_27,
    sync_corporate_sqlite,
)

ROOT = Path(__file__).resolve().parents[1]


class FinancialReport27Tests(unittest.TestCase):
    def test_real_csv_loads_all_27_banks_and_syncs_sqlite(self):
        ds = load_financial_report_27()
        self.assertEqual(ds.summary["row_count"], 297)
        self.assertEqual(ds.summary["bank_count"], 27)
        self.assertEqual(ds.summary["year_min"], 2015)
        self.assertEqual(ds.summary["year_max"], 2025)
        self.assertGreaterEqual(ds.summary["metric_count"], 14)

        vcb_2025 = next(r for r in ds.rows if r["symbol"] == "VCB" and r["fiscal_year"] == 2025)
        self.assertEqual(vcb_2025["assets"], 2442279166)
        self.assertEqual(vcb_2025["pat"], 35197940)

        with TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "corp.sqlite3"
            sync_corporate_sqlite(ds, db_path=db_path)
            conn = sqlite3.connect(str(db_path))
            try:
                stmt_count = conn.execute("SELECT COUNT(*) FROM financial_statements_27").fetchone()[0]
                ratio_count = conn.execute("SELECT COUNT(*) FROM financial_ratios_27").fetchone()[0]
                self.assertEqual(stmt_count, 297)
                self.assertEqual(ratio_count, 297)
            finally:
                conn.close()

    def test_unit_scale_1e6_repair_and_debt345_preservation(self):
        with TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "raw19.csv"
            ref_path = Path(tmp) / "clean.csv"
            with csv_path.open("w", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                w.writerow([
                    "Mã", "Năm", "Tổng tài sản", "Tiền gửi khách hàng", "Cho vay khách hàng gộp",
                    "Tổng vốn chủ sở hữu", "Thu nhập lãi thuần", "Chi phí hoạt động", "Lợi nhuận sau thuế",
                    "Tổng thu nhập hoạt động", "LN trước dự phòng tín dụng", "Lợi nhuận trước thuế",
                    "Lãi thuần dịch vụ", "Dự phòng cho vay khách hàng", "Tiền gửi không kỳ hạn",
                    "Nợ nhóm 3", "Nợ nhóm 4", "Nợ nhóm 5", "Tổng nợ xấu khách hàng (nhóm 3–5)",
                ])
                # Normal 2019 row in million VND, followed by 2020 row erroneously in trillion VND
                w.writerow(["BID", "2019", "1489957000", "1114200000", "1116800000", "77600000", "35900000", "15800000", "8500000", "48000000", "32200000", "10700000", "4200000", "16500000", "200000000", "3000000", "4000000", "12500000", "19500000"])
                w.writerow(["BID", "2020", "1516.686", "1226.7", "1214.0", "79.6", "35.8", "15.9", "7.2", "49.9", "34.0", "9.0", "5.2", "19.0", "221.0", "3.1", "4.2", "14.0", "21.3"])
            with ref_path.open("w", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                w.writerow(["symbol", "fiscal_year", "assets", "deposits", "loans", "equity", "nii", "opex", "pat", "toi", "ppop", "pbt", "fees", "provision", "casa", "npl"])
                w.writerow(["BID", "2019", "1489957000", "1114200000", "1116800000", "77600000", "35900000", "15800000", "8500000", "48000000", "32200000", "10700000", "4200000", "16500000", "200000000", "19500000"])
                w.writerow(["BID", "2020", "1516686000", "1226700000", "1214000000", "79600000", "35800000", "15900000", "7200000", "49900000", "34000000", "9000000", "5200000", "19000000", "221000000", "21300000"])

            ds = load_financial_report_27(source_path=csv_path, clean_ref_path=ref_path)
            self.assertEqual(ds.summary["metric_count"], 17)
            self.assertEqual(ds.summary["repairs_unit_scale_1e6"], 17)
            bid_2020 = next(r for r in ds.rows if r["fiscal_year"] == 2020)
            self.assertEqual(bid_2020["assets"], 1516686000.0)
            self.assertEqual(bid_2020["debt_3"], 3100000.0)
            self.assertEqual(bid_2020["debt_4"], 4200000.0)
            self.assertEqual(bid_2020["debt_5"], 14000000.0)


class NewsProxyTests(unittest.TestCase):
    def test_xml_sanitization_and_offline_fallback(self):
        from datetime import datetime, timezone
        xml = """<?xml version="1.0" encoding="utf-8"?>
        <rss version="2.0"><channel>
          <item>
            <title>&lt;b&gt;VN-Index&lt;/b&gt; tăng điểm</title>
            <link>https://cafef.vn/tin-1.chn</link>
            <description>&lt;p&gt;Thanh khoản cải thiện.&lt;/p&gt;</description>
            <pubDate>Thu, 03 Dec 2026 08:00:00 GMT</pubDate>
          </item>
          <item>
            <title>Bad link</title>
            <link>javascript:alert(1)</link>
          </item>
        </channel></rss>"""
        cfg = {"sourceId": "cafef", "source": "CafeF", "category": "Chứng khoán"}
        items = _parse_feed_xml(xml, cfg, datetime(2026, 12, 3, 9, 0, tzinfo=timezone.utc))
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["title"], "VN-Index tăng điểm")
        self.assertEqual(items[0]["summary"], "Thanh khoản cải thiện.")
        self.assertEqual(items[0]["relativeTime"], "1 giờ trước")
        self.assertEqual(items[0]["dataStatus"], "LIVE")

        with patch("src.platform_data.news_proxy.httpx.get", side_effect=OSError("offline")):
            res = get_news(refresh=True)
            self.assertEqual(res["dataStatus"], "UNAVAILABLE")
            self.assertEqual(res["total"], 0)


class MarketIndicesTests(unittest.TestCase):
    def test_vndirect_parsing_and_offline_graceful_fallback(self):
        from src.platform_data.market_indices import _CACHE, get_market_indices

        sample_vni = {
            "data": [
                {
                    "code": "VNINDEX",
                    "date": "2026-12-03",
                    "open": 1660.89,
                    "high": 1661.18,
                    "low": 1634.41,
                    "close": 1649.74,
                    "change": -20.0,
                    "pctChange": -1.2,
                    "accumulatedVol": 561056704,
                    "accumulatedVal": 12874928373777,
                    "nmValue": 9753884119150,
                    "ptValue": 3126916854627,
                    "advances": 70,
                    "declines": 227,
                    "noChange": 53,
                    "ceilingStocks": 4,
                    "floorStocks": 7,
                },
                {
                    "code": "VN30",
                    "date": "2026-12-03",
                    "close": 1753.24,
                    "change": -19.24,
                    "pctChange": -1.09,
                    "accumulatedVol": 235105684,
                    "accumulatedVal": 7461170338367,
                    "advances": 4,
                    "declines": 23,
                    "noChange": 3,
                },
            ]
        }
        sample_hnx = {
            "data": [
                {
                    "code": "HNX",
                    "date": "2026-12-03",
                    "close": 224.84,
                    "change": -0.52,
                    "pctChange": -0.23,
                    "accumulatedVol": 33822009,
                    "accumulatedVal": 457572531600,
                    "advances": 39,
                    "declines": 76,
                    "noChange": 47,
                },
                {
                    "code": "UPCOM",
                    "date": "2026-12-03",
                    "close": 120.34,
                    "change": 0.59,
                    "pctChange": 0.49,
                    "accumulatedVol": 19615394,
                    "accumulatedVal": 340528499000,
                    "advances": 80,
                    "declines": 90,
                    "noChange": 68,
                },
            ]
        }

        class FakeResp:
            def __init__(self, payload):
                self._payload = payload

            def raise_for_status(self):
                return None

            def json(self):
                return self._payload

        class FakeClient:
            def __init__(self, *args, **kwargs):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def get(self, url, params=None):
                q = (params or {}).get("q", "")
                return FakeResp(sample_vni if "VNINDEX" in q else sample_hnx)

        _CACHE.clear()
        with patch("src.platform_data.market_indices._detect_vnstock_source", return_value=None), \
             patch("src.platform_data.market_indices.httpx.Client", FakeClient):
            res = get_market_indices(refresh=True)
            self.assertEqual(res["dataStatus"], "LIVE")
            self.assertEqual(res["latest"]["VNINDEX"]["close"], 1649.74)
            self.assertEqual(res["latest"]["HNX"]["close"], 224.84)
            self.assertEqual(res["latest"]["UPCOM"]["close"], 120.34)
            self.assertEqual(res["latest"]["VNINDEX"]["advances"], 70)

        _CACHE.clear()
        with patch("src.platform_data.market_indices._detect_vnstock_source", return_value=None), \
             patch("src.platform_data.market_indices.httpx.Client", side_effect=OSError("offline")):
            res_off = get_market_indices(refresh=True)
            self.assertEqual(res_off["dataStatus"], "UNAVAILABLE")
            self.assertEqual(res_off["latest"], {})
        _CACHE.clear()


class TerminalApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db_path = ROOT / "data/raw/platform/bizmath.sqlite3"
        cls.client = TestClient(create_app(db_path))

    @classmethod
    def tearDownClass(cls):
        cls.client.close()

    def test_terminal_routes_and_legacy_reports(self):
        r_html = self.client.get("/")
        self.assertEqual(r_html.status_code, 200)
        self.assertIn("NaiveLab - MARKET &amp; MACRO TERMINAL", r_html.text)
        for logo in ("school_logo.png", "micro_fund_logo.png", "cmc_global_logo.jpg", "team_logo.png"):
            self.assertIn(f"/assets/brand/{logo}", r_html.text)
            self.assertEqual(self.client.get(f"/assets/brand/{logo}").status_code, 200)

        mock_live = {
            "series": {
                "VNINDEX": [{"code": "VNINDEX", "date": "2026-12-03", "close": 1649.74, "change": -20.0, "pctChange": -1.2, "volume": 561056704.0, "value": 12874928373777.0, "nmValue": 9753884119150.0, "ptValue": 3126916854627.0, "advances": 70, "declines": 227, "noChange": 53, "ceilingStocks": 4, "floorStocks": 7}],
                "VN30": [{"code": "VN30", "date": "2026-12-03", "close": 1753.24, "change": -19.24, "pctChange": -1.09, "volume": 235105684.0, "value": 7461170338367.0, "advances": 4, "declines": 23, "noChange": 3}],
                "HNX": [{"code": "HNX", "date": "2026-12-03", "close": 224.84, "change": -0.52, "pctChange": -0.23, "volume": 33822009.0, "value": 457572531600.0, "advances": 39, "declines": 76, "noChange": 47}],
                "UPCOM": [{"code": "UPCOM", "date": "2026-12-03", "close": 120.34, "change": 0.59, "pctChange": 0.49, "volume": 19615394.0, "value": 340528499000.0, "advances": 80, "declines": 90, "noChange": 68}],
            },
            "latest": {
                "VNINDEX": {"code": "VNINDEX", "date": "2026-12-03", "close": 1649.74, "change": -20.0, "pctChange": -1.2, "volume": 561056704.0, "value": 12874928373777.0, "nmValue": 9753884119150.0, "ptValue": 3126916854627.0, "advances": 70, "declines": 227, "noChange": 53, "ceilingStocks": 4, "floorStocks": 7},
                "VN30": {"code": "VN30", "date": "2026-12-03", "close": 1753.24, "change": -19.24, "pctChange": -1.09, "volume": 235105684.0, "value": 7461170338367.0, "advances": 4, "declines": 23, "noChange": 3},
                "HNX": {"code": "HNX", "date": "2026-12-03", "close": 224.84, "change": -0.52, "pctChange": -0.23, "volume": 33822009.0, "value": 457572531600.0, "advances": 39, "declines": 76, "noChange": 47},
                "UPCOM": {"code": "UPCOM", "date": "2026-12-03", "close": 120.34, "change": 0.59, "pctChange": 0.49, "volume": 19615394.0, "value": 340528499000.0, "advances": 80, "declines": 90, "noChange": 68},
            },
            "sjcGold": None,
            "dataStatus": "LIVE",
            "provider": "vnstock 6.0.2 + VNDirect Public API",
        }
        with patch("src.platform_data.terminal_service.get_market_indices", return_value=mock_live):
            boot = self.client.get("/api/v1/terminal/bootstrap")
            self.assertEqual(boot.status_code, 200)
            b = boot.json()
            self.assertEqual(b["brand"]["title"], "NaiveLab - MARKET & MACRO TERMINAL")
            self.assertEqual(len(b["tickerStrip"]), 6)
            self.assertEqual(b["telemetry"]["financialReport27"]["row_count"], 297)
            vni = next(x for x in b["tickerStrip"] if x["id"] == "vnindex")
            self.assertEqual(vni["dataStatus"], "LIVE")
            self.assertEqual(vni["value"], 1649.74)
            usd = next(x for x in b["tickerStrip"] if x["id"] == "usd_vnd")
            self.assertEqual(usd["dataStatus"], "HISTORICAL")

            ov = self.client.get("/api/v1/terminal/overview?timeframe=1Y")
            self.assertEqual(ov.status_code, 200)
            ov_data = ov.json()
            self.assertEqual(len(ov_data["summaryCards"]), 6)
            self.assertEqual(ov_data["breadth"]["total"], 27)
            self.assertEqual(ov_data["marketBreadth"]["hose"]["advancing"], 70)
            self.assertEqual(ov_data["tradingActivity"]["dataStatus"], "LIVE")
            self.assertGreater(len(ov_data["performanceChart"]["points"]), 100)

        mac = self.client.get("/api/v1/terminal/macro")
        self.assertEqual(mac.status_code, 200)
        mac_data = mac.json()
        self.assertEqual(len(mac_data["kpis"]), 8)
        self.assertEqual(len(mac_data["relationships"]["correlationMatrix"]), 5)

        ind = self.client.get("/api/v1/terminal/industries?fiscal_year=2025")
        self.assertEqual(ind.status_code, 200)
        ind_data = ind.json()
        self.assertEqual(len(ind_data["sectors"]), 14)
        self.assertEqual(len(ind_data["bankingConstituents"]), 27)
        self.assertEqual(len(ind_data["sectorHistory"]), 11)

        vcb = self.client.get("/api/v1/terminal/bank/VCB?years=5")
        self.assertEqual(vcb.status_code, 200)
        vcb_data = vcb.json()
        self.assertEqual(vcb_data["symbol"], "VCB")
        self.assertEqual(len(vcb_data["statements"]), 11)

        self.assertEqual(self.client.get("/api/v1/terminal/bank/NOPE").status_code, 404)

        rep = self.client.get("/api/v1/reports?limit=5")
        self.assertEqual(rep.status_code, 200)
        self.assertEqual(rep.json()["total"], 118)
