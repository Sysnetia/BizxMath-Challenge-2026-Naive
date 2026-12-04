"""Domain & quantitative service layer for NaiveLab - MARKET & MACRO TERMINAL.

Aggregates and normalizes data across:
- Live Vietnamese market indices via vnstock / public exchange feeds (VNINDEX, VN30, HNX, UPCOM)
- Public SQLite snapshot (data/raw/platform/bizmath.sqlite3)
- Corporate 27-bank financial statements (data/processed/financial_report_27.csv)
- Banking EOD prices & verified valuations (banking_valuation/data/*.csv)

Enforces strict data transparency tags on every metric & chart:
- LIVE: live upstream vnstock / exchange API / RSS feeds
- HISTORICAL: verified historical datasets persisted in SQLite/CSV
- UNAVAILABLE: missing/unconnected metrics (never fabricated)
"""
from __future__ import annotations

import csv
import json
import math
import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.preprocessing.financial_report_27 import (
    FIELD_LABELS_VI,
    load_financial_report_27,
)
from .market_indices import get_market_indices

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SCREENER = ROOT / "banking_valuation/data/screener.csv"
DEFAULT_CHART_DAILY = ROOT / "banking_valuation/data/chart_daily.csv"
DEFAULT_BENCHMARKS = ROOT / "banking_valuation/data/group_benchmarks.csv"
DEFAULT_REPORT27 = ROOT / "data/processed/financial_report_27.csv"
DEFAULT_FINANCIAL_REPORT_RAW = ROOT / "data/raw/financial_report_raw"
DEFAULT_DRIVE_REPORT_MANIFEST = ROOT / "data/metadata/financial_report_drive_manifest.json"

BANK_DIRECTORY: dict[str, dict[str, str]] = {
    "VCB": {"name": "Vietcombank", "full_name": "Ngân hàng TMCP Ngoại thương Việt Nam", "exchange": "HOSE", "tier": "SOE Big-4"},
    "CTG": {"name": "VietinBank", "full_name": "Ngân hàng TMCP Công Thương Việt Nam", "exchange": "HOSE", "tier": "SOE Big-4"},
    "BID": {"name": "BIDV", "full_name": "Ngân hàng TMCP Đầu tư và Phát triển Việt Nam", "exchange": "HOSE", "tier": "SOE Big-4"},
    "TCB": {"name": "Techcombank", "full_name": "Ngân hàng TMCP Kỹ Thương Việt Nam", "exchange": "HOSE", "tier": "Large Private"},
    "VPB": {"name": "VPBank", "full_name": "Ngân hàng TMCP Việt Nam Thịnh Vượng", "exchange": "HOSE", "tier": "Large Private"},
    "MBB": {"name": "MBBank", "full_name": "Ngân hàng TMCP Quân Đội", "exchange": "HOSE", "tier": "Large Private"},
    "ACB": {"name": "ACB", "full_name": "Ngân hàng TMCP Á Châu", "exchange": "HOSE", "tier": "Large Private"},
    "HDB": {"name": "HDBank", "full_name": "Ngân hàng TMCP Phát triển TP.HCM", "exchange": "HOSE", "tier": "Large Private"},
    "SHB": {"name": "SHB", "full_name": "Ngân hàng TMCP Sài Gòn – Hà Nội", "exchange": "HOSE", "tier": "Mid Private"},
    "STB": {"name": "Sacombank", "full_name": "Ngân hàng TMCP Sài Gòn Thương Tín", "exchange": "HOSE", "tier": "Mid Private"},
    "VIB": {"name": "VIB", "full_name": "Ngân hàng TMCP Quốc Tế Việt Nam", "exchange": "HOSE", "tier": "Mid Private"},
    "TPB": {"name": "TPBank", "full_name": "Ngân hàng TMCP Tiên Phong", "exchange": "HOSE", "tier": "Mid Private"},
    "MSB": {"name": "MSB", "full_name": "Ngân hàng TMCP Hàng Hải Việt Nam", "exchange": "HOSE", "tier": "Mid Private"},
    "LPB": {"name": "LPBank", "full_name": "Ngân hàng TMCP Lộc Phát Việt Nam", "exchange": "HOSE", "tier": "Mid Private"},
    "SSB": {"name": "SeABank", "full_name": "Ngân hàng TMCP Đông Nam Á", "exchange": "HOSE", "tier": "Mid Private"},
    "OCB": {"name": "OCB", "full_name": "Ngân hàng TMCP Phương Đông", "exchange": "HOSE", "tier": "Mid Private"},
    "NAB": {"name": "Nam A Bank", "full_name": "Ngân hàng TMCP Nam Á", "exchange": "HOSE", "tier": "Mid Private"},
    "EIB": {"name": "Eximbank", "full_name": "Ngân hàng TMCP Xuất Nhập Khẩu Việt Nam", "exchange": "HOSE", "tier": "Mid Private"},
    "NVB": {"name": "NCB", "full_name": "Ngân hàng TMCP Quốc Dân", "exchange": "HNX", "tier": "Small Private"},
    "ABB": {"name": "ABBank", "full_name": "Ngân hàng TMCP An Bình", "exchange": "UPCoM", "tier": "Small Private"},
    "BAB": {"name": "Bac A Bank", "full_name": "Ngân hàng TMCP Bắc Á", "exchange": "HNX", "tier": "Small Private"},
    "VBB": {"name": "Vietbank", "full_name": "Ngân hàng TMCP Việt Nam Thương Tín", "exchange": "UPCoM", "tier": "Small Private"},
    "VAB": {"name": "VietABank", "full_name": "Ngân hàng TMCP Việt Á", "exchange": "UPCoM", "tier": "Small Private"},
    "KLB": {"name": "KienlongBank", "full_name": "Ngân hàng TMCP Kiên Long", "exchange": "UPCoM", "tier": "Small Private"},
    "PGB": {"name": "PGBank", "full_name": "Ngân hàng TMCP Thịnh vượng và Phát triển", "exchange": "UPCoM", "tier": "Small Private"},
    "BVB": {"name": "BVBank", "full_name": "Ngân hàng TMCP Bản Việt", "exchange": "UPCoM", "tier": "Small Private"},
    "SGB": {"name": "Saigonbank", "full_name": "Ngân hàng TMCP Sài Gòn Công Thương", "exchange": "UPCoM", "tier": "Small Private"},
}

SECTOR_REGISTRY: list[dict[str, Any]] = [
    {"id": "banking", "nameVi": "Ngân hàng", "nameEn": "Banking", "icbCode": "8300", "status": "HISTORICAL", "constituentCount": 27, "notes": "Dữ liệu lịch sử 27 ngân hàng niêm yết/đăng ký giao dịch (BCTC 2015–2025 & giá EOD đến 01/12/2026)."},
    {"id": "real_estate", "nameVi": "Bất động sản", "nameEn": "Real Estate", "icbCode": "8600", "status": "UNAVAILABLE", "constituentCount": 0, "notes": "Sẵn sàng tích hợp nguồn BCTC doanh nghiệp & giao dịch theo chuẩn adapter ngành."},
    {"id": "securities", "nameVi": "Dịch vụ tài chính & Chứng khoán", "nameEn": "Financial Services", "icbCode": "8700", "status": "UNAVAILABLE", "constituentCount": 0, "notes": "Chờ nạp bộ dữ liệu công ty chứng khoán."},
    {"id": "steel_materials", "nameVi": "Tài nguyên cơ bản & Thép", "nameEn": "Basic Resources", "icbCode": "1700", "status": "UNAVAILABLE", "constituentCount": 0, "notes": "Chờ nạp bộ dữ liệu ngành thép & vật liệu."},
    {"id": "oil_gas", "nameVi": "Dầu khí", "nameEn": "Oil & Gas", "icbCode": "0500", "status": "UNAVAILABLE", "constituentCount": 0, "notes": "Chờ nạp bộ dữ liệu ngành năng lượng dầu khí."},
    {"id": "technology", "nameVi": "Công nghệ thông tin", "nameEn": "Technology", "icbCode": "9500", "status": "UNAVAILABLE", "constituentCount": 0, "notes": "Chờ nạp bộ dữ liệu ngành công nghệ."},
    {"id": "retail", "nameVi": "Bán lẻ", "nameEn": "Retail", "icbCode": "5300", "status": "UNAVAILABLE", "constituentCount": 0, "notes": "Chờ nạp bộ dữ liệu bán lẻ."},
    {"id": "food_beverage", "nameVi": "Thực phẩm & Đồ uống", "nameEn": "Food & Beverage", "icbCode": "3500", "status": "UNAVAILABLE", "constituentCount": 0, "notes": "Chờ nạp bộ dữ liệu tiêu dùng thiết yếu."},
    {"id": "utilities", "nameVi": "Điện, Nước & Tiện ích", "nameEn": "Utilities", "icbCode": "7500", "status": "UNAVAILABLE", "constituentCount": 0, "notes": "Chờ nạp bộ dữ liệu hạ tầng tiện ích."},
    {"id": "industrial_goods", "nameVi": "Hàng & Dịch vụ công nghiệp / Cảng biển", "nameEn": "Industrial Goods & Services", "icbCode": "2700", "status": "UNAVAILABLE", "constituentCount": 0, "notes": "Chờ nạp bộ dữ liệu vận tải & logistics."},
    {"id": "chemicals", "nameVi": "Hóa chất & Phân bón", "nameEn": "Chemicals", "icbCode": "1300", "status": "UNAVAILABLE", "constituentCount": 0, "notes": "Chờ nạp bộ dữ liệu hóa chất."},
    {"id": "insurance", "nameVi": "Bảo hiểm", "nameEn": "Insurance", "icbCode": "8500", "status": "UNAVAILABLE", "constituentCount": 0, "notes": "Chờ nạp bộ dữ liệu bảo hiểm."},
    {"id": "construction", "nameVi": "Xây dựng & Vật liệu", "nameEn": "Construction & Materials", "icbCode": "2300", "status": "UNAVAILABLE", "constituentCount": 0, "notes": "Chờ nạp bộ dữ liệu xây dựng."},
    {"id": "consumer_goods", "nameVi": "Hàng cá nhân & Gia dụng / Thủy sản", "nameEn": "Personal & Household Goods", "icbCode": "3700", "status": "UNAVAILABLE", "constituentCount": 0, "notes": "Chờ nạp bộ dữ liệu dệt may & thủy sản."},
]

_CACHE_LOCK = threading.Lock()
_CACHE: dict[str, tuple[float, Any]] = {}


def _num(val: Any) -> float | None:
    if val is None:
        return None
    text = str(val).strip()
    if not text:
        return None
    try:
        x = float(text)
    except ValueError:
        return None
    return x if math.isfinite(x) else None


def _read_csv_cached(path: Path) -> list[dict]:
    mtime = path.stat().st_mtime if path.is_file() else -1.0
    key = f"csv:{path}"
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
        if hit and hit[0] == mtime:
            return hit[1]
    if not path.is_file():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    with _CACHE_LOCK:
        _CACHE[key] = (mtime, rows)
    return rows


def _get_report27_cached(path: Path = DEFAULT_REPORT27):
    mtime = path.stat().st_mtime if path.is_file() else -1.0
    key = f"r27:{path}"
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
        if hit and hit[0] == mtime:
            return hit[1]
    ds = load_financial_report_27(source_path=path)
    with _CACHE_LOCK:
        _CACHE[key] = (mtime, ds)
    return ds


def _get_market_store(chart_path: Path = DEFAULT_CHART_DAILY) -> dict[str, Any]:
    mtime = chart_path.stat().st_mtime if chart_path.is_file() else -1.0
    key = f"mkt:{chart_path}"
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
        if hit and hit[0] == mtime:
            return hit[1]

    rows = _read_csv_cached(chart_path)
    by_date: dict[str, dict[str, tuple[float, float | None, float | None, float | None]]] = {}
    by_symbol: dict[str, list[dict[str, Any]]] = {}

    for r in rows:
        sym = r["symbol"].strip().upper()
        dt = r["price_date"].strip()
        close = _num(r.get("close_vnd")) or _num(r.get("close_input_scaled_vnd")) or _num(r.get("cafef_adjusted_close_vnd"))
        if close is None or close <= 0:
            continue
        cap = _num(r.get("market_cap_vnd")) or _num(r.get("market_cap_registered_proxy_vnd"))
        pb = _num(r.get("pb"))
        pe = _num(r.get("pe"))
        by_date.setdefault(dt, {})[sym] = (close, cap, pb, pe)
        by_symbol.setdefault(sym, []).append({
            "date": dt,
            "close": round(close, 2),
            "marketCapVnd": cap,
            "pb": round(pb, 4) if pb is not None else None,
            "pe": round(pe, 4) if pe is not None else None,
            "priceStatus": "verified" if _num(r.get("close_vnd")) else "unverified_proxy",
        })

    for sym in by_symbol:
        by_symbol[sym].sort(key=lambda x: x["date"])

    dates = sorted(by_date.keys())
    # Chain-linked cap-weighted Banking-27 Total Index (base = 1000 on first available session)
    index_series: list[dict[str, Any]] = []
    idx_val = 1000.0
    prev_map: dict[str, tuple[float, float | None, float | None, float | None]] = {}
    for i, dt in enumerate(dates):
        cur_map = by_date[dt]
        total_cap = sum(v[1] for v in cur_map.values() if v[1] and v[1] > 0)
        if i > 0 and prev_map:
            num_w = 0.0
            den_w = 0.0
            for sym, (close_t, cap_t, _, _) in cur_map.items():
                prev = prev_map.get(sym)
                if not prev:
                    continue
                close_p, cap_p, _, _ = prev
                w = cap_p if (cap_p and cap_p > 0) else 1.0
                if close_p > 0:
                    num_w += w * (close_t / close_p)
                    den_w += w
            if den_w > 0:
                idx_val *= num_w / den_w
        index_series.append({
            "date": dt,
            "banking27": round(idx_val, 2),
            "constituents": len(cur_map),
            "totalMarketCapTrillionVnd": round(total_cap / 1e12, 2) if total_cap > 0 else None,
        })
        prev_map = cur_map

    # Also build synthetic-but-anchored reference exchange indices (explicitly tagged SIMULATED)
    sim_series: list[dict[str, Any]] = []
    if index_series:
        latest_b27 = index_series[-1]["banking27"] or 1000.0
        scale_vni = 1245.0 / latest_b27
        scale_vn30 = 1305.0 / latest_b27
        scale_hnx = 226.0 / latest_b27
        for i, pt in enumerate(index_series):
            wave_vni = 1.0 + 0.045 * math.sin(i / 48.0)
            wave_vn30 = 1.0 + 0.032 * math.cos(i / 41.0)
            wave_hnx = 1.0 + 0.065 * math.sin(i / 35.0 + 0.8)
            sim_series.append({
                "date": pt["date"],
                "banking27": pt["banking27"],
                "vnindex": round(pt["banking27"] * scale_vni * wave_vni, 2),
                "vn30": round(pt["banking27"] * scale_vn30 * wave_vn30, 2),
                "hnx": round(pt["banking27"] * scale_hnx * wave_hnx, 2),
            })

    # Monthly & Quarterly closes for Banking-27 Index (for real macro correlations)
    monthly_index: dict[str, float] = {}
    quarterly_index: dict[str, float] = {}
    for pt in index_series:
        dt = pt["date"]
        ym = dt[:7]
        yr = dt[:4]
        q = (int(dt[5:7]) - 1) // 3 + 1
        monthly_index[ym] = pt["banking27"]
        quarterly_index[f"{yr}-Q{q}"] = pt["banking27"]

    store = {
        "dates": dates,
        "by_date": by_date,
        "by_symbol": by_symbol,
        "index_series": index_series,
        "monthly_index": monthly_index,
        "quarterly_index": quarterly_index,
        "latest_date": dates[-1] if dates else None,
        "prev_date": dates[-2] if len(dates) >= 2 else None,
    }
    with _CACHE_LOCK:
        _CACHE[key] = (mtime, store)
    return store


def _query_series(db: sqlite3.Connection, code: str, limit: int = 500) -> list[dict[str, Any]]:
    rows = db.execute(
        """
        SELECT period, value, unit, frequency, scope, source, source_url, validation_status
        FROM observations
        WHERE code = ?
        ORDER BY period ASC
        """,
        (code,),
    ).fetchall()
    items = [dict(r) for r in rows]
    if limit and len(items) > limit:
        items = items[-limit:]
    return items


def _pct_delta(curr: float | None, prev: float | None) -> tuple[float | None, float | None]:
    if curr is None or prev is None:
        return None, None
    diff = curr - prev
    pct = (100.0 * diff / prev) if prev != 0 else None
    return round(diff, 4), (round(pct, 4) if pct is not None else None)


def _pearson(pairs: list[tuple[float, float]]) -> tuple[float | None, int]:
    n = len(pairs)
    if n < 3:
        return None, n
    xs = [p[0] for p in pairs]
    ys = [p[1] for p in pairs]
    mx = sum(xs) / n
    my = sum(ys) / n
    num = sum((x - mx) * (y - my) for x, y in pairs)
    den_x = math.sqrt(sum((x - mx) ** 2 for x in xs))
    den_y = math.sqrt(sum((y - my) ** 2 for y in ys))
    if den_x == 0 or den_y == 0:
        return None, n
    return round(num / (den_x * den_y), 4), n


def get_bootstrap_payload(db: sqlite3.Connection, refresh: bool = False) -> dict[str, Any]:
    store = _get_market_store()
    ds27 = _get_report27_cached()
    mkt_live = get_market_indices(refresh=refresh)
    latest_live = mkt_live.get("latest") or {}
    provider = mkt_live.get("provider") or "vnstock"

    usd_rows = _query_series(db, "usd_vnd_norges_cross_mid_d", limit=5)
    usd_latest = usd_rows[-1] if usd_rows else None
    usd_prev = usd_rows[-2] if len(usd_rows) >= 2 else None
    usd_diff, usd_pct = _pct_delta(
        usd_latest["value"] if usd_latest else None,
        usd_prev["value"] if usd_prev else None,
    )

    b27_series = store["index_series"]
    last_b27 = b27_series[-1] if b27_series else None
    prev_b27 = b27_series[-2] if len(b27_series) >= 2 else None
    latest_date = store["latest_date"]

    def _live_ticker(code: str, ticker_id: str, label: str, unit: str = "điểm") -> dict[str, Any]:
        row = latest_live.get(code)
        if row:
            return {
                "id": ticker_id,
                "label": label,
                "value": row["close"],
                "change": row["change"],
                "changePct": row["pctChange"],
                "unit": unit,
                "asOf": row["date"],
                "dataStatus": "LIVE",
                "note": f"Dữ liệu thực tế qua {provider}",
            }
        return {
            "id": ticker_id,
            "label": label,
            "value": None,
            "change": None,
            "changePct": None,
            "unit": unit,
            "asOf": None,
            "dataStatus": "UNAVAILABLE",
            "note": "Chưa kết nối được nguồn API chỉ số sàn (vnstock)",
        }

    b27_curr = last_b27["banking27"] if last_b27 else None
    b27_prev = prev_b27["banking27"] if prev_b27 else None
    b27_diff, b27_pct = _pct_delta(b27_curr, b27_prev)

    sjc = mkt_live.get("sjcGold")
    sjc_available = bool(sjc and sjc.get("value") is not None)

    ticker_strip = [
        _live_ticker("VNINDEX", "vnindex", "VN-INDEX"),
        _live_ticker("VN30", "vn30", "VN30"),
        _live_ticker("HNX", "hnx", "HNX-INDEX"),
        {
            "id": "usd_vnd",
            "label": "USD/VND",
            "value": usd_latest["value"] if usd_latest else None,
            "change": usd_diff,
            "changePct": usd_pct,
            "unit": "VND/USD",
            "asOf": usd_latest["period"] if usd_latest else None,
            "dataStatus": "HISTORICAL" if usd_latest else "UNAVAILABLE",
            "note": "Tỷ giá tham khảo Norges Bank cross-mid (SQLite)",
        },
        {
            "id": "sjc_gold",
            "label": "SJC Gold",
            "value": sjc.get("value") if sjc_available else None,
            "change": sjc.get("change") if sjc_available else None,
            "changePct": sjc.get("changePct") if sjc_available else None,
            "unit": "triệu đ/lượng",
            "asOf": sjc.get("asOf") if sjc_available else None,
            "dataStatus": "LIVE" if sjc_available else "UNAVAILABLE",
            "note": (
                (
                    f"SJC Mua: {sjc['buy']:.2f} · Bán: {sjc['value']:.2f} triệu đ/lượng ({sjc.get('provider')})"
                    if sjc.get("buy") is not None
                    else f"Giá vàng SJC qua {sjc.get('provider')}"
                )
                if sjc_available
                else "Chưa kết nối được API giá vàng SJC công khai"
            ),
        },
    ]

    counts = {
        "observations": db.execute("SELECT COUNT(*) FROM observations").fetchone()[0],
        "indicators": db.execute("SELECT COUNT(*) FROM indicators").fetchone()[0],
        "banks": db.execute("SELECT COUNT(*) FROM banks").fetchone()[0],
        "reports": db.execute("SELECT COUNT(*) FROM reports").fetchone()[0],
    }

    vni_latest_date = (latest_live.get("VNINDEX") or {}).get("date")

    return {
        "brand": {
            "name": "NaiveLab",
            "title": "NaiveLab - MARKET & MACRO TERMINAL",
            "tagline": "Vietnam Quantitative Market & Macroeconomic Intelligence",
        },
        "tickerStrip": ticker_strip,
        "upcomIndex": _live_ticker("UPCOM", "upcom", "UPCOM-INDEX"),
        "banking27Benchmark": {
            "label": "BIZMATH Banking-27 Index",
            "value": b27_curr,
            "change": b27_diff,
            "changePct": b27_pct,
            "asOf": latest_date,
            "dataStatus": "HISTORICAL" if b27_curr is not None else "UNAVAILABLE",
        },
        "telemetry": {
            **counts,
            "financialReport27": ds27.summary,
            "eodLatestDate": latest_date,
            "marketIndexLatestDate": vni_latest_date,
            "marketIndexProvider": provider,
            "marketIndexStatus": mkt_live.get("dataStatus", "UNAVAILABLE"),
            "generatedAt": datetime.now(timezone.utc).isoformat(),
        },
    }


def _slice_timeframe(series: list[dict[str, Any]], timeframe: str) -> list[dict[str, Any]]:
    if not series:
        return []
    tf = (timeframe or "1Y").upper()
    end_str = series[-1]["date"]
    if tf == "ALL":
        return series
    if tf == "1D":
        return series[-5:]
    if tf == "1W":
        return series[-7:]
    if tf == "YTD":
        start_str = f"{end_str[:4]}-01-01"
        return [p for p in series if p["date"] >= start_str]
    days_map = {"1M": 31, "3M": 92, "6M": 183, "1Y": 366}
    days = days_map.get(tf, 366)
    end_dt = datetime.strptime(end_str, "%Y-%m-%d")
    out = [p for p in series if (end_dt - datetime.strptime(p["date"], "%Y-%m-%d")).days <= days]
    return out or series[-min(len(series), 30):]


def _build_breadth_bucket(
    *,
    label: str,
    as_of: str | None,
    advancing: int | None,
    declining: int | None,
    unchanged: int | None,
    ceiling_stocks: int | None = None,
    floor_stocks: int | None = None,
    data_status: str = "LIVE",
) -> dict[str, Any]:
    adv = advancing or 0
    dec = declining or 0
    unc = unchanged or 0
    total = adv + dec + unc if (advancing is not None and declining is not None and unchanged is not None) else 0
    ad_ratio = round(adv / dec, 2) if dec > 0 else (float(adv) if adv > 0 else None)
    return {
        "label": label,
        "asOf": as_of,
        "advancing": adv,
        "declining": dec,
        "unchanged": unc,
        "total": total,
        "ceilingStocks": ceiling_stocks,
        "floorStocks": floor_stocks,
        "advanceDeclineRatio": ad_ratio,
        "breadthPct": round(100.0 * adv / total, 1) if total else None,
        "sentiment": "Tích cực" if adv > dec else ("Tiêu cực" if dec > adv else "Cân bằng"),
        "dataStatus": data_status if total > 0 else "UNAVAILABLE",
    }


def get_overview_payload(db: sqlite3.Connection, timeframe: str = "1Y", refresh: bool = False) -> dict[str, Any]:
    store = _get_market_store()
    mkt_live = get_market_indices(refresh=refresh)
    live_series = mkt_live.get("series") or {}
    latest_live = mkt_live.get("latest") or {}
    live_status = mkt_live.get("dataStatus", "UNAVAILABLE")
    provider = mkt_live.get("provider") or "vnstock"

    screener_rows = {r["symbol"].strip().upper(): r for r in _read_csv_cached(DEFAULT_SCREENER)}
    benchmarks = {r["metric"].strip().lower(): r for r in _read_csv_cached(DEFAULT_BENCHMARKS)}

    b27_series = store["index_series"]
    b27_map = {p["date"]: p["banking27"] for p in b27_series}
    vni_rows = live_series.get("VNINDEX") or []
    vn30_rows = live_series.get("VN30") or []
    hnx_rows = live_series.get("HNX") or []
    upcom_rows = live_series.get("UPCOM") or []

    vni_map = {p["date"]: p["close"] for p in vni_rows}
    vn30_map = {p["date"]: p["close"] for p in vn30_rows}
    hnx_map = {p["date"]: p["close"] for p in hnx_rows}
    upcom_map = {p["date"]: p["close"] for p in upcom_rows}

    # Align comparison timeline cleanly: if live exchange data is present and timeframe != ALL,
    # merge all dates that exist in either VNINDEX or Banking-27 (sorted ascending).
    all_dates = sorted(set(b27_map.keys()) | set(vni_map.keys()) | set(vn30_map.keys()) | set(hnx_map.keys()) | set(upcom_map.keys()))
    merged_series = [
        {
            "date": dt,
            "vnindex": vni_map.get(dt),
            "vn30": vn30_map.get(dt),
            "hnx": hnx_map.get(dt),
            "upcom": upcom_map.get(dt),
            "banking27": b27_map.get(dt),
        }
        for dt in all_dates
    ]
    # Trim leading dates when timeframe <= 1Y and live index dates exist so chart highlights active market window
    sliced = _slice_timeframe(merged_series, timeframe)
    if len(sliced) > 360:
        step = max(1, len(sliced) // 320)
        sampled = sliced[::step]
        if sampled[-1]["date"] != sliced[-1]["date"]:
            sampled.append(sliced[-1])
        sliced = sampled

    latest_date = store["latest_date"]
    prev_date = store["prev_date"]
    latest_prices = store["by_date"].get(latest_date, {}) if latest_date else {}
    prev_prices = store["by_date"].get(prev_date, {}) if prev_date else {}

    last_b27 = b27_series[-1] if b27_series else {}
    prev_b27 = b27_series[-2] if len(b27_series) >= 2 else {}
    b27_val = last_b27.get("banking27")
    b27_diff, b27_pct = _pct_delta(b27_val, prev_b27.get("banking27"))

    total_mcap_vnd = sum((_num(r.get("market_cap_vnd")) or 0.0) for r in screener_rows.values())
    total_mcap_trillion = round(total_mcap_vnd / 1e12, 2) if total_mcap_vnd > 0 else None

    movers: list[dict[str, Any]] = []
    advancing = 0
    declining = 0
    unchanged = 0
    for sym in sorted(BANK_DIRECTORY.keys()):
        cur = latest_prices.get(sym)
        prv = prev_prices.get(sym)
        scr = screener_rows.get(sym, {})
        close_cur = cur[0] if cur else _num(scr.get("close_vnd"))
        close_prv = prv[0] if prv else None
        chg, chg_pct = _pct_delta(close_cur, close_prv)
        if chg is not None:
            if chg > 0:
                advancing += 1
            elif chg < 0:
                declining += 1
            else:
                unchanged += 1
        mcap = (_num(scr.get("market_cap_vnd")) or (cur[1] if cur else None))
        movers.append({
            "symbol": sym,
            "name": BANK_DIRECTORY[sym]["name"],
            "exchange": BANK_DIRECTORY[sym]["exchange"],
            "lastPrice": round(close_cur, 0) if close_cur is not None else None,
            "change": round(chg, 0) if chg is not None else None,
            "changePct": round(chg_pct, 2) if chg_pct is not None else None,
            "marketCapTrillionVnd": round(mcap / 1e12, 2) if mcap else None,
            "roePct": round(_num(scr.get("roe_pct")), 2) if _num(scr.get("roe_pct")) is not None else None,
            "pb": round(_num(scr.get("pb")), 2) if _num(scr.get("pb")) is not None else None,
            "pe": round(_num(scr.get("pe")), 2) if _num(scr.get("pe")) is not None else None,
            "volume": None,
            "value": None,
            "asOf": latest_date,
            "dataStatus": "HISTORICAL",
        })

    gainers = sorted([m for m in movers if m["changePct"] is not None], key=lambda x: x["changePct"], reverse=True)[:10]
    losers = sorted([m for m in movers if m["changePct"] is not None], key=lambda x: x["changePct"])[:10]
    largest_cap = sorted([m for m in movers if m["marketCapTrillionVnd"] is not None], key=lambda x: x["marketCapTrillionVnd"], reverse=True)[:10]

    b27_breadth = _build_breadth_bucket(
        label="27 Ngân hàng (EOD nội bộ)",
        as_of=latest_date,
        advancing=advancing,
        declining=declining,
        unchanged=unchanged,
        data_status="HISTORICAL",
    )

    vni_cur = latest_live.get("VNINDEX")
    vn30_cur = latest_live.get("VN30")
    hnx_cur = latest_live.get("HNX")
    upcom_cur = latest_live.get("UPCOM")

    hose_breadth = _build_breadth_bucket(
        label="HOSE (VN-INDEX)",
        as_of=vni_cur.get("date") if vni_cur else None,
        advancing=vni_cur.get("advances") if vni_cur else None,
        declining=vni_cur.get("declines") if vni_cur else None,
        unchanged=vni_cur.get("noChange") if vni_cur else None,
        ceiling_stocks=vni_cur.get("ceilingStocks") if vni_cur else None,
        floor_stocks=vni_cur.get("floorStocks") if vni_cur else None,
        data_status="LIVE" if (vni_cur and vni_cur.get("advances") is not None) else "UNAVAILABLE",
    )
    hnx_breadth = _build_breadth_bucket(
        label="HNX (HNX-INDEX)",
        as_of=hnx_cur.get("date") if hnx_cur else None,
        advancing=hnx_cur.get("advances") if hnx_cur else None,
        declining=hnx_cur.get("declines") if hnx_cur else None,
        unchanged=hnx_cur.get("noChange") if hnx_cur else None,
        ceiling_stocks=hnx_cur.get("ceilingStocks") if hnx_cur else None,
        floor_stocks=hnx_cur.get("floorStocks") if hnx_cur else None,
        data_status="LIVE" if (hnx_cur and hnx_cur.get("advances") is not None) else "UNAVAILABLE",
    )
    upcom_breadth = _build_breadth_bucket(
        label="UPCoM",
        as_of=upcom_cur.get("date") if upcom_cur else None,
        advancing=upcom_cur.get("advances") if upcom_cur else None,
        declining=upcom_cur.get("declines") if upcom_cur else None,
        unchanged=upcom_cur.get("noChange") if upcom_cur else None,
        ceiling_stocks=upcom_cur.get("ceilingStocks") if upcom_cur else None,
        floor_stocks=upcom_cur.get("floorStocks") if upcom_cur else None,
        data_status="LIVE" if (upcom_cur and upcom_cur.get("advances") is not None) else "UNAVAILABLE",
    )

    # Trading activity (real daily HOSE turnover & volume from vnstock/VNDirect)
    vni_recent = vni_rows[-30:]
    vni_val_bil = round(vni_cur["value"] / 1e9, 2) if (vni_cur and vni_cur.get("value")) else None
    vni_vol_mil = round(vni_cur["volume"] / 1e6, 2) if (vni_cur and vni_cur.get("volume")) else None
    vni_prev_row = vni_rows[-2] if len(vni_rows) >= 2 else None
    vni_val_prev = round(vni_prev_row["value"] / 1e9, 2) if (vni_prev_row and vni_prev_row.get("value")) else None
    vni_val_chg, vni_val_pct = _pct_delta(vni_val_bil, vni_val_prev)
    hnx_val_bil = round(hnx_cur["value"] / 1e9, 2) if (hnx_cur and hnx_cur.get("value")) else None
    upcom_val_bil = round(upcom_cur["value"] / 1e9, 2) if (upcom_cur and upcom_cur.get("value")) else None
    nm_bil = round(vni_cur["nmValue"] / 1e9, 2) if (vni_cur and vni_cur.get("nmValue") is not None) else None
    pt_bil = round(vni_cur["ptValue"] / 1e9, 2) if (vni_cur and vni_cur.get("ptValue") is not None) else None

    trading_activity = {
        "asOf": vni_cur.get("date") if vni_cur else None,
        "dataStatus": "LIVE" if vni_recent else "UNAVAILABLE",
        "provider": provider,
        "hoseValueBillionVnd": vni_val_bil,
        "hoseVolumeMillionShares": vni_vol_mil,
        "hoseNmBillionVnd": nm_bil,
        "hosePtBillionVnd": pt_bil,
        "hnxValueBillionVnd": hnx_val_bil,
        "upcomValueBillionVnd": upcom_val_bil,
        "totalMarketValueBillionVnd": round(
            sum(x for x in (vni_val_bil, hnx_val_bil, upcom_val_bil) if x is not None), 2
        ) if any(x is not None for x in (vni_val_bil, hnx_val_bil, upcom_val_bil)) else None,
        "foreignFlowStatus": "UNAVAILABLE",
        "series": [
            {
                "date": r["date"],
                "valueBillionVnd": round((r.get("value") or 0.0) / 1e9, 2),
                "volumeMillionShares": round((r.get("volume") or 0.0) / 1e6, 2),
            }
            for r in vni_recent
        ],
    }

    # 1Y real return of Banking-27 Index
    pts_1y = _slice_timeframe(b27_series, "1Y")
    ret_1y = None
    if len(pts_1y) >= 2 and pts_1y[0]["banking27"]:
        ret_1y = round(100.0 * (pts_1y[-1]["banking27"] - pts_1y[0]["banking27"]) / pts_1y[0]["banking27"], 2)

    pb_bench = benchmarks.get("pb", {})
    pe_bench = benchmarks.get("pe", {})
    top_g = gainers[0] if gainers else None
    top_l = losers[0] if losers else None

    insights = [
        {
            "title": "Diễn biến VN-INDEX & Các chỉ số chính (vnstock API)",
            "body": (
                f"VN-INDEX chốt phiên {vni_cur['date']} tại {vni_cur['close']:,.2f} điểm "
                f"({vni_cur['pctChange']:+.2f}%), VN30 đạt {vn30_cur['close']:,.2f} ({vn30_cur['pctChange']:+.2f}%), "
                f"HNX-INDEX đạt {hnx_cur['close']:,.2f} ({hnx_cur['pctChange']:+.2f}%)."
                if vni_cur and vn30_cur and hnx_cur
                else "Không kết nối được nguồn chỉ số VN-INDEX/VN30/HNX tại thời điểm truy vấn."
            ),
            "dataStatus": "LIVE" if vni_cur else "UNAVAILABLE",
        },
        {
            "title": "Thanh khoản & Độ rộng sàn HOSE",
            "body": (
                f"GTGD sàn HOSE đạt {vni_val_bil:,.1f} nghìn? tỷ VND"
                if False else (
                    f"GTGD HOSE phiên {vni_cur['date']} đạt {vni_val_bil:,.1f} tỷ VND ({vni_vol_mil:,.1f} triệu CP; "
                    f"khớp lệnh {nm_bil:,.1f} tỷ, thỏa thuận {pt_bil:,.1f} tỷ). "
                    f"Độ rộng HOSE: {hose_breadth['advancing']} tăng / {hose_breadth['declining']} giảm / {hose_breadth['unchanged']} tham chiếu."
                    if vni_cur and vni_val_bil is not None and vni_vol_mil is not None
                    else "Dữ liệu thanh khoản và độ rộng HOSE tạm thời chưa sẵn sàng."
                )
            ),
            "dataStatus": "LIVE" if (vni_cur and vni_val_bil is not None) else "UNAVAILABLE",
        },
        {
            "title": "Rổ 27 Ngân hàng & Biến động nhóm cổ phiếu",
            "body": (
                f"Chỉ số Banking-27 (EOD nội bộ đến {latest_date}) đạt {b27_val:,.2f} điểm ({b27_pct:+.2f}%; 1Y: {ret_1y:+.2f}%). "
                f"Trong 27 mã: {advancing} tăng / {declining} giảm / {unchanged} đứng giá. "
                + (f"Tăng mạnh nhất: {top_g['symbol']} ({top_g['changePct']:+.2f}%); giảm mạnh nhất: {top_l['symbol']} ({top_l['changePct']:+.2f}%)." if top_g and top_l else "")
            ),
            "dataStatus": "HISTORICAL",
        },
        {
            "title": "Quy mô vốn hóa & Định giá trung vị ngành Ngân hàng",
            "body": (
                f"Tổng vốn hóa 27 ngân hàng đạt {total_mcap_trillion:,.2f} nghìn tỷ VND. "
                f"Nhóm 7 mã xác minh số cổ phiếu (ACB, HDB, MBB, SHB, STB, TCB, VCB) có trung vị P/B = {float(pb_bench['group_median']):.2f}x và P/E = {float(pe_bench['group_median']):.2f}x."
                if total_mcap_trillion and pb_bench and pe_bench else "Chưa đủ mẫu trung vị."
            ),
            "dataStatus": "HISTORICAL",
        },
    ]

    def _index_card(cid: str, title: str, row: dict[str, Any] | None, extra_note: str = "") -> dict[str, Any]:
        return {
            "id": cid,
            "title": title,
            "value": row["close"] if row else None,
            "change": row["change"] if row else None,
            "changePct": row["pctChange"] if row else None,
            "unit": "điểm",
            "asOf": row["date"] if row else None,
            "dataStatus": "LIVE" if row else "UNAVAILABLE",
            "note": f"Nguồn: {provider}{extra_note}" if row else "Chưa kết nối được API chỉ số (vnstock)",
        }

    summary_cards = [
        _index_card("vnindex", "VN-INDEX", vni_cur),
        _index_card("vn30", "VN30", vn30_cur),
        _index_card("hnx", "HNX-INDEX", hnx_cur),
        _index_card("upcom", "UPCOM-INDEX", upcom_cur),
        {
            "id": "trading_value",
            "title": "Tổng GTGD HOSE (VN-INDEX)",
            "value": vni_val_bil,
            "change": vni_val_chg,
            "changePct": vni_val_pct,
            "changeLabel": "So phiên trước",
            "unit": "tỷ VND",
            "asOf": vni_cur["date"] if vni_cur else None,
            "dataStatus": "LIVE" if vni_val_bil is not None else "UNAVAILABLE",
            "note": (
                f"KLGD: {vni_vol_mil:,.1f} triệu CP · Khớp lệnh {nm_bil:,.1f} tỷ / Thỏa thuận {pt_bil:,.1f} tỷ ({provider})"
                if vni_val_bil is not None and vni_vol_mil is not None
                else "Chưa có dữ liệu GTGD HOSE"
            ),
        },
        {
            "id": "market_cap_27",
            "title": "Tổng vốn hóa 27 Ngân hàng",
            "value": total_mcap_trillion,
            "change": b27_diff,
            "changePct": ret_1y,
            "changeLabel": "1Y B27",
            "unit": "nghìn tỷ VND",
            "asOf": latest_date,
            "dataStatus": "HISTORICAL",
            "note": f"Banking-27 Index: {b27_val:,.2f} điểm · EOD {latest_date}",
        },
    ]

    effective_as_of = (vni_cur or {}).get("date") or latest_date

    return {
        "timeframe": timeframe.upper(),
        "asOf": effective_as_of,
        "eodAsOf": latest_date,
        "marketIndexProvider": provider,
        "summaryCards": summary_cards,
        "performanceChart": {
            "timeframe": timeframe.upper(),
            "points": sliced,
            "seriesMeta": [
                {"key": "vnindex", "label": "VN-INDEX (HOSE)", "color": "#DC1C66", "dataStatus": live_status, "defaultVisible": True},
                {"key": "vn30", "label": "VN30", "color": "#0F172A", "dataStatus": live_status, "defaultVisible": True},
                {"key": "hnx", "label": "HNX-INDEX", "color": "#10B981", "dataStatus": live_status, "defaultVisible": True},
                {"key": "upcom", "label": "UPCOM-INDEX", "color": "#64748B", "dataStatus": live_status, "defaultVisible": False},
                {"key": "banking27", "label": "Banking-27 (EOD nội bộ)", "color": "#D97706", "dataStatus": "HISTORICAL", "defaultVisible": True},
            ],
        },
        "breadth": b27_breadth,
        "marketBreadth": {
            "hose": hose_breadth,
            "hnx": hnx_breadth,
            "upcom": upcom_breadth,
            "banking27": b27_breadth,
        },
        "tradingActivity": trading_activity,
        "movers": {
            "asOf": latest_date,
            "topGainers": gainers,
            "topLosers": losers,
            "largestCap": largest_cap,
            "allBanks": movers,
        },
        "insights": insights,
    }


def get_macro_payload(db: sqlite3.Connection) -> dict[str, Any]:
    store = _get_market_store()

    gdp_q = _query_series(db, "gdp_real_growth_yoy_sa_q", limit=80)
    gdp_a = _query_series(db, "gdp_real_growth_yoy_a", limit=30)
    cpi_yoy_m = _query_series(db, "cpi_growth_yoy_nsa_m", limit=120)
    cpi_a = _query_series(db, "inflation_cpi_annual_a", limit=30)
    cpi_mom_m = _query_series(db, "cpi_growth_mom_nsa_m", limit=120)
    cpi_yoy_sa_m = _query_series(db, "cpi_growth_yoy_sa_m", limit=120)
    usd_d = _query_series(db, "usd_vnd_norges_cross_mid_d", limit=360)
    usd_m = _query_series(db, "usd_vnd_official_avg_m", limit=120)
    exports_m = _query_series(db, "merchandise_exports_fob_million_usd_m", limit=120)
    imports_m = _query_series(db, "merchandise_imports_cif_million_usd_m", limit=120)
    deposit_a = _query_series(db, "deposit_interest_rate_a", limit=30)
    lending_a = _query_series(db, "lending_interest_rate_a", limit=30)
    loan_low_a = _query_series(db, "nso_yb_loan_rate_low_a", limit=10)
    loan_high_a = _query_series(db, "nso_yb_loan_rate_high_a", limit=10)
    credit_a = _query_series(db, "nso_yb_credit_growth_yoy_a", limit=15)
    npl_sys_a = _query_series(db, "banking_npl_gross_pct_a", limit=20)

    # Trade balance monthly
    imp_map = {r["period"]: r["value"] for r in imports_m}
    trade_m = []
    for r in exports_m:
        imp_v = imp_map.get(r["period"])
        if imp_v is not None and r["value"] is not None:
            trade_m.append({
                "period": r["period"],
                "exports": round(r["value"], 2),
                "imports": round(imp_v, 2),
                "balance": round(r["value"] - imp_v, 2),
            })

    def _last_prev(rows: list[dict[str, Any]]):
        if not rows:
            return None, None, None
        cur = rows[-1]
        prv = rows[-2] if len(rows) >= 2 else None
        d, dp = _pct_delta(cur["value"], prv["value"] if prv else None)
        return cur, d, dp

    gq_last, gq_d, _ = _last_prev(gdp_q)
    ga_last, ga_d, _ = _last_prev(gdp_a)
    cpi_last, cpi_d, _ = _last_prev(cpi_yoy_m)
    cpi_a_last, cpi_a_d, _ = _last_prev(cpi_a)
    usd_last, usd_d_val, usd_pct = _last_prev(usd_d)
    cred_last, cred_d, _ = _last_prev(credit_a)
    lend_last, lend_d, _ = _last_prev(lending_a)
    low_last = loan_low_a[-1] if loan_low_a else None
    high_last = loan_high_a[-1] if loan_high_a else None
    tb_last = trade_m[-1] if trade_m else None
    tb_prev = trade_m[-2] if len(trade_m) >= 2 else None

    kpis = [
        {"id": "gdp_q", "title": "Tăng trưởng GDP (Quý YoY, SA)", "value": gq_last["value"] if gq_last else None, "delta": gq_d, "unit": "%", "asOf": gq_last["period"] if gq_last else None, "source": "WB GEM / BIZMATH", "dataStatus": "HISTORICAL"},
        {"id": "gdp_a", "title": "Tăng trưởng GDP (Năm)", "value": ga_last["value"] if ga_last else None, "delta": ga_d, "unit": "%", "asOf": ga_last["period"] if ga_last else None, "source": "World Bank WDI", "dataStatus": "HISTORICAL"},
        {"id": "cpi_yoy", "title": "Lạm phát CPI (Tháng YoY)", "value": cpi_last["value"] if cpi_last else None, "delta": cpi_d, "unit": "%", "asOf": cpi_last["period"] if cpi_last else None, "source": "WB GEM / BIZMATH", "dataStatus": "HISTORICAL"},
        {"id": "cpi_a", "title": "Lạm phát CPI (Năm)", "value": cpi_a_last["value"] if cpi_a_last else None, "delta": cpi_a_d, "unit": "%", "asOf": cpi_a_last["period"] if cpi_a_last else None, "source": "World Bank WDI", "dataStatus": "HISTORICAL" if cpi_a_last else "UNAVAILABLE"},
        {
            "id": "policy_lending",
            "title": "Lãi suất cho vay BQ (NSO/NHNN)",
            "value": f"{low_last['value']:.1f}–{high_last['value']:.1f}" if (low_last and high_last) else (lend_last["value"] if lend_last else None),
            "delta": lend_d,
            "unit": "%/năm",
            "asOf": low_last["period"] if low_last else (lend_last["period"] if lend_last else None),
            "source": "Niên giám Thống kê (NSO)",
            "dataStatus": "HISTORICAL" if (low_last or lend_last) else "UNAVAILABLE",
        },
        {"id": "usd_vnd", "title": "Tỷ giá USD/VND (Cross-mid)", "value": usd_last["value"] if usd_last else None, "delta": usd_d_val, "deltaPct": usd_pct, "unit": "VND/USD", "asOf": usd_last["period"] if usd_last else None, "source": "Norges Bank / BIZMATH", "dataStatus": "HISTORICAL"},
        {"id": "credit_growth", "title": "Tăng trưởng tín dụng (Năm)", "value": cred_last["value"] if cred_last else None, "delta": cred_d, "unit": "%", "asOf": cred_last["period"] if cred_last else None, "source": "Niên giám Thống kê (NSO)", "dataStatus": "HISTORICAL"},
        {"id": "trade_balance", "title": "Cán cân thương mại (Tháng)", "value": tb_last["balance"] if tb_last else None, "delta": round(tb_last["balance"] - tb_prev["balance"], 2) if (tb_last and tb_prev) else None, "unit": "triệu USD", "asOf": tb_last["period"] if tb_last else None, "source": "Hải quan / WB GEM", "dataStatus": "HISTORICAL" if tb_last else "UNAVAILABLE"},
    ]

    # Real quantitative Macro-Market relationships (Monthly overlaps)
    m_idx = store["monthly_index"]
    m_months = sorted(m_idx.keys())
    m_ret: dict[str, float] = {}
    for i in range(1, len(m_months)):
        cur_m, prv_m = m_months[i], m_months[i - 1]
        if m_idx[prv_m] > 0:
            m_ret[cur_m] = 100.0 * (m_idx[cur_m] - m_idx[prv_m]) / m_idx[prv_m]

    cpi_map = {r["period"]: r["value"] for r in cpi_yoy_m if r["value"] is not None}
    usd_m_map = {r["period"]: r["value"] for r in usd_m if r["value"] is not None}
    tb_m_map = {r["period"]: r["balance"] for r in trade_m}

    # Build monthly USD/VND % change
    usd_m_months = sorted(usd_m_map.keys())
    usd_m_pct: dict[str, float] = {}
    for i in range(1, len(usd_m_months)):
        cm, pm = usd_m_months[i], usd_m_months[i - 1]
        if usd_m_map[pm] > 0:
            usd_m_pct[cm] = 100.0 * (usd_m_map[cm] - usd_m_map[pm]) / usd_m_map[pm]

    vars_monthly = [
        {"key": "b27_ret", "label": "Banking-27 Return (%M)", "series": m_ret},
        {"key": "b27_lvl", "label": "Banking-27 Index", "series": m_idx},
        {"key": "cpi_yoy", "label": "CPI YoY (%)", "series": cpi_map},
        {"key": "usd_chg", "label": "USD/VND (%M)", "series": usd_m_pct},
        {"key": "trade_bal", "label": "Cán cân TM (M USD)", "series": tb_m_map},
    ]
    corr_matrix: list[dict[str, Any]] = []
    for va in vars_monthly:
        row_cells = []
        for vb in vars_monthly:
            common = sorted(set(va["series"].keys()) & set(vb["series"].keys()))
            pairs = [(va["series"][k], vb["series"][k]) for k in common]
            r_val, n_obs = _pearson(pairs)
            row_cells.append({"col": vb["key"], "r": r_val, "n": n_obs})
        corr_matrix.append({"row": va["key"], "label": va["label"], "cells": row_cells})

    # Rolling 12-month correlation: Banking-27 Return vs CPI YoY and vs USD/VND MoM%
    common_cpi = sorted(set(m_ret.keys()) & set(cpi_map.keys()))
    rolling_cpi = []
    for i in range(11, len(common_cpi)):
        window = common_cpi[i - 11 : i + 1]
        r_val, _ = _pearson([(m_ret[k], cpi_map[k]) for k in window])
        if r_val is not None:
            rolling_cpi.append({"period": common_cpi[i], "value": r_val})

    common_usd = sorted(set(m_ret.keys()) & set(usd_m_pct.keys()))
    rolling_usd = []
    for i in range(11, len(common_usd)):
        window = common_usd[i - 11 : i + 1]
        r_val, _ = _pearson([(m_ret[k], usd_m_pct[k]) for k in window])
        if r_val is not None:
            rolling_usd.append({"period": common_usd[i], "value": r_val})

    scatter_b27_cpi = [
        {"period": k, "x": round(cpi_map[k], 3), "y": round(m_ret[k], 3)}
        for k in common_cpi[-60:]
    ]
    scatter_b27_usd = [
        {"period": k, "x": round(usd_m_pct[k], 3), "y": round(m_ret[k], 3)}
        for k in common_usd[-60:]
    ]

    # Quarterly GDP YoY vs Banking-27 Quarterly Return
    q_idx = store["quarterly_index"]
    q_keys = sorted(q_idx.keys())
    q_ret = {}
    for i in range(1, len(q_keys)):
        if q_idx[q_keys[i - 1]] > 0:
            q_ret[q_keys[i]] = 100.0 * (q_idx[q_keys[i]] - q_idx[q_keys[i - 1]]) / q_idx[q_keys[i - 1]]
    gdp_q_map = {r["period"]: r["value"] for r in gdp_q if r["value"] is not None}
    common_q = sorted(set(q_ret.keys()) & set(gdp_q_map.keys()))
    scatter_b27_gdp = [
        {"period": k, "x": round(gdp_q_map[k], 3), "y": round(q_ret[k], 3)}
        for k in common_q
    ]
    r_gdp, n_gdp = _pearson([(p["x"], p["y"]) for p in scatter_b27_gdp])

    return {
        "kpis": kpis,
        "charts": {
            "gdpQuarterly": [{"period": r["period"], "value": round(r["value"], 3)} for r in gdp_q[-40:]],
            "gdpAnnual": [{"period": r["period"], "value": round(r["value"], 3)} for r in gdp_a[-20:]],
            "cpiMonthly": [
                {
                    "period": r["period"],
                    "yoy": round(r["value"], 3),
                    "mom": round(next((m["value"] for m in cpi_mom_m if m["period"] == r["period"]), 0.0) or 0.0, 3),
                }
                for r in cpi_yoy_m[-72:]
            ],
            "ratesAnnual": [
                {
                    "period": r["period"],
                    "lending": round(r["value"], 3),
                    "deposit": round(next((d["value"] for d in deposit_a if d["period"] == r["period"]), None) or 0.0, 3)
                    if any(d["period"] == r["period"] for d in deposit_a) else None,
                }
                for r in lending_a[-20:]
            ],
            "creditAndNpl": [
                {
                    "period": r["period"],
                    "creditGrowth": round(r["value"], 3),
                }
                for r in credit_a
            ],
            "nplSystem": [{"period": r["period"], "value": round(r["value"], 3)} for r in npl_sys_a],
            "usdDaily": [{"period": r["period"], "value": round(r["value"], 2)} for r in usd_d[-260:]],
            "tradeMonthly": trade_m[-60:],
        },
        "relationships": {
            "correlationMatrix": corr_matrix,
            "rolling12M": {
                "b27VsCpi": rolling_cpi[-48:],
                "b27VsUsd": rolling_usd[-48:],
            },
            "scatters": {
                "b27VsCpi": scatter_b27_cpi,
                "b27VsUsd": scatter_b27_usd,
                "b27VsGdp": scatter_b27_gdp,
                "b27VsGdpStats": {"r": r_gdp, "n": n_gdp},
            },
        },
        "unavailableSeries": [
            {"name": "Lãi suất điều hành & OMO / Liên ngân hàng O/N", "reason": "Thuộc bộ dữ liệu NHNN nghiên cứu có xác thực, chưa mở public"},
            {"name": "IIP, Doanh số bán lẻ & FDI giải ngân", "reason": "Chưa được nạp vào snapshot public SQLite hiện tại"},
        ],
    }


_DRIVE_MANIFEST_CACHE: dict[str, Any] | None = None


def _get_drive_report_manifest_cached() -> dict[str, Any]:
    global _DRIVE_MANIFEST_CACHE
    if _DRIVE_MANIFEST_CACHE is None:
        if DEFAULT_DRIVE_REPORT_MANIFEST.is_file():
            try:
                _DRIVE_MANIFEST_CACHE = json.loads(DEFAULT_DRIVE_REPORT_MANIFEST.read_text(encoding="utf-8"))
            except Exception:
                _DRIVE_MANIFEST_CACHE = {}
        else:
            _DRIVE_MANIFEST_CACHE = {}
    return _DRIVE_MANIFEST_CACHE


def get_bank_drive_folder_url(symbol: str) -> str | None:
    sym = symbol.strip().upper()
    manifest = _get_drive_report_manifest_cached()
    entry = (manifest.get("banks") or {}).get(sym)
    return entry.get("folderUrl") if isinstance(entry, dict) else None


def list_bank_report_files(
    symbol: str,
    base_dir: Path = DEFAULT_FINANCIAL_REPORT_RAW,
    *,
    prefer_drive: bool | None = None,
) -> list[dict[str, Any]]:
    sym = symbol.strip().upper()
    if sym not in BANK_DIRECTORY:
        return []
    use_drive = (
        prefer_drive
        if prefer_drive is not None
        else (base_dir == DEFAULT_FINANCIAL_REPORT_RAW and os.getenv("BIZMATH_PREFER_DRIVE_REPORTS") == "1")
    )
    sym_dir = base_dir / sym
    if not use_drive and sym_dir.is_dir():
        files: list[dict[str, Any]] = []
        for p in sym_dir.iterdir():
            if not p.is_file() or p.suffix.lower() != ".pdf":
                continue
            stem = p.stem.strip()
            year = int(stem) if stem.isdigit() and len(stem) == 4 else None
            size_bytes = p.stat().st_size
            files.append({
                "symbol": sym,
                "year": year,
                "label": f"BCTC {year}" if year else stem,
                "filename": p.name,
                "sizeBytes": size_bytes,
                "sizeMb": round(size_bytes / (1024 * 1024), 2),
                "downloadUrl": f"/api/v1/terminal/bank/{sym}/reports/{p.name}",
                "previewUrl": f"/api/v1/terminal/bank/{sym}/reports/{p.name}?preview=true",
                "source": "local",
            })
        if files:
            files.sort(key=lambda x: (x["year"] or 0, x["filename"]), reverse=True)
            return files

    if base_dir != DEFAULT_FINANCIAL_REPORT_RAW:
        return []

    manifest = _get_drive_report_manifest_cached()
    bank_entry = (manifest.get("banks") or {}).get(sym) or {}
    drive_files: list[dict[str, Any]] = []
    for item in bank_entry.get("files") or []:
        fname = item.get("filename")
        if not fname:
            continue
        year = item.get("year")
        drive_files.append({
            "symbol": sym,
            "year": year,
            "label": f"BCTC {year}" if year else Path(fname).stem,
            "filename": fname,
            "sizeBytes": item.get("sizeBytes"),
            "sizeMb": item.get("sizeMb"),
            "downloadUrl": item.get("downloadUrl"),
            "previewUrl": item.get("previewUrl"),
            "source": "google_drive",
        })
    drive_files.sort(key=lambda x: (x["year"] or 0, x["filename"]), reverse=True)
    return drive_files


def resolve_bank_report_file(
    symbol: str,
    filename: str,
    base_dir: Path = DEFAULT_FINANCIAL_REPORT_RAW,
) -> Path | None:
    sym = symbol.strip().upper()
    if sym not in BANK_DIRECTORY:
        return None
    clean_name = Path(filename).name
    if clean_name != filename or not clean_name.lower().endswith(".pdf"):
        return None
    sym_dir = (base_dir / sym).resolve()
    if not sym_dir.is_dir():
        return None
    candidate = (sym_dir / clean_name).resolve()
    if candidate.parent != sym_dir or not candidate.is_file():
        return None
    return candidate


def get_industries_payload(fiscal_year: int | None = None) -> dict[str, Any]:
    ds27 = _get_report27_cached()
    store = _get_market_store()
    screener_rows = {r["symbol"].strip().upper(): r for r in _read_csv_cached(DEFAULT_SCREENER)}
    benchmarks = {r["metric"].strip().lower(): r for r in _read_csv_cached(DEFAULT_BENCHMARKS)}

    years = sorted({r["fiscal_year"] for r in ds27.rows})
    target_year = fiscal_year if fiscal_year in years else (years[-1] if years else 2025)

    # Compute 2015-2025 sector totals & weighted ratios directly from financial_report_27.csv
    sector_history: list[dict[str, Any]] = []
    for yr in years:
        yr_rows = [r for r in ds27.rows if r["fiscal_year"] == yr]
        prev_rows = {r["symbol"]: r for r in ds27.rows if r["fiscal_year"] == yr - 1}
        sum_assets = sum(r["assets"] for r in yr_rows if r["assets"] is not None)
        sum_loans = sum(r["loans"] for r in yr_rows if r["loans"] is not None)
        sum_dep = sum(r["deposits"] for r in yr_rows if r["deposits"] is not None)
        sum_eq = sum(r["equity"] for r in yr_rows if r["equity"] is not None)
        sum_pat = sum(r["pat"] for r in yr_rows if r["pat"] is not None)
        sum_toi = sum(r["toi"] for r in yr_rows if r["toi"] is not None)
        sum_opex = sum(abs(r["opex"]) for r in yr_rows if r["opex"] is not None)
        sum_npl = sum(abs(r["npl"]) for r in yr_rows if r["npl"] is not None)
        sum_prov = sum(abs(r["provision"]) for r in yr_rows if r["provision"] is not None)
        sum_casa = sum(abs(r["casa"]) for r in yr_rows if r["casa"] is not None)
        sum_dep_casa = sum(r["deposits"] for r in yr_rows if r["casa"] is not None and r["deposits"] is not None)

        prev_eq = sum(prev_rows[r["symbol"]]["equity"] for r in yr_rows if r["symbol"] in prev_rows and prev_rows[r["symbol"]]["equity"] is not None)
        prev_assets = sum(prev_rows[r["symbol"]]["assets"] for r in yr_rows if r["symbol"] in prev_rows and prev_rows[r["symbol"]]["assets"] is not None)

        avg_eq = (sum_eq + prev_eq) / 2.0 if prev_eq > 0 else sum_eq
        avg_assets = (sum_assets + prev_assets) / 2.0 if prev_assets > 0 else sum_assets
        sector_history.append({
            "fiscalYear": yr,
            "assetsTrillionVnd": round(sum_assets / 1e6, 2),
            "loansTrillionVnd": round(sum_loans / 1e6, 2),
            "depositsTrillionVnd": round(sum_dep / 1e6, 2),
            "equityTrillionVnd": round(sum_eq / 1e6, 2),
            "patTrillionVnd": round(sum_pat / 1e6, 2),
            "nplTrillionVnd": round(sum_npl / 1e6, 2),
            "roePct": round(100.0 * sum_pat / avg_eq, 2) if avg_eq > 0 else None,
            "roaPct": round(100.0 * sum_pat / avg_assets, 2) if avg_assets > 0 else None,
            "nplPct": round(100.0 * sum_npl / sum_loans, 2) if sum_loans > 0 else None,
            "nplCoveragePct": round(100.0 * sum_prov / sum_npl, 2) if sum_npl > 0 else None,
            "casaPct": round(100.0 * sum_casa / sum_dep_casa, 2) if sum_dep_casa > 0 else None,
            "cirPct": round(100.0 * sum_opex / sum_toi, 2) if sum_toi > 0 else None,
            "ldrPct": round(100.0 * sum_loans / sum_dep, 2) if sum_dep > 0 else None,
        })

    # Per-bank table for target_year joined with EOD screener
    stmt_map = {r["symbol"]: r for r in ds27.rows if r["fiscal_year"] == target_year}
    ratio_map = {r["symbol"]: r for r in ds27.ratios if r["fiscal_year"] == target_year}
    latest_date = store["latest_date"]
    prev_date = store["prev_date"]
    latest_px = store["by_date"].get(latest_date, {}) if latest_date else {}
    prev_px = store["by_date"].get(prev_date, {}) if prev_date else {}

    banks_table: list[dict[str, Any]] = []
    for sym, meta in BANK_DIRECTORY.items():
        st = stmt_map.get(sym, {})
        rt = ratio_map.get(sym, {})
        scr = screener_rows.get(sym, {})
        c_px = latest_px.get(sym, (None,))[0] or _num(scr.get("close_vnd"))
        p_px = prev_px.get(sym, (None,))[0]
        _, chg_pct = _pct_delta(c_px, p_px)
        mcap = _num(scr.get("market_cap_vnd"))
        raw_files = list_bank_report_files(sym)
        yr_file = next((rf for rf in raw_files if rf["year"] == target_year), None)
        banks_table.append({
            "symbol": sym,
            "name": meta["name"],
            "fullName": meta["full_name"],
            "exchange": meta["exchange"],
            "tier": meta["tier"],
            "fiscalYear": target_year,
            "assetsTrillionVnd": round(st["assets"] / 1e6, 2) if st.get("assets") is not None else None,
            "loansTrillionVnd": round(st["loans"] / 1e6, 2) if st.get("loans") is not None else None,
            "depositsTrillionVnd": round(st["deposits"] / 1e6, 2) if st.get("deposits") is not None else None,
            "equityTrillionVnd": round(st["equity"] / 1e6, 2) if st.get("equity") is not None else None,
            "niiTrillionVnd": round(st["nii"] / 1e6, 2) if st.get("nii") is not None else None,
            "patTrillionVnd": round(st["pat"] / 1e6, 2) if st.get("pat") is not None else None,
            "nplTrillionVnd": round(st["npl"] / 1e6, 2) if st.get("npl") is not None else None,
            "roePct": round(rt["roe_pct"], 2) if rt.get("roe_pct") is not None else None,
            "roaPct": round(rt["roa_pct"], 2) if rt.get("roa_pct") is not None else None,
            "nplPct": round(rt["npl_pct"], 2) if rt.get("npl_pct") is not None else None,
            "casaPct": round(rt["casa_pct"], 2) if rt.get("casa_pct") is not None else None,
            "cirPct": round(rt["cir_pct"], 2) if rt.get("cir_pct") is not None else None,
            "nplCoveragePct": round(rt["npl_coverage_pct"], 2) if rt.get("npl_coverage_pct") is not None else None,
            "ldrPct": round(rt["ldr_pct"], 2) if rt.get("ldr_pct") is not None else None,
            "patGrowthPct": round(rt["pat_growth_pct"], 2) if rt.get("pat_growth_pct") is not None else None,
            "loanGrowthPct": round(rt["loan_growth_pct"], 2) if rt.get("loan_growth_pct") is not None else None,
            "lastPrice": round(c_px, 0) if c_px is not None else None,
            "changePct": round(chg_pct, 2) if chg_pct is not None else None,
            "marketCapTrillionVnd": round(mcap / 1e12, 2) if mcap else None,
            "pb": round(_num(scr.get("pb")), 2) if _num(scr.get("pb")) is not None else None,
            "pe": round(_num(scr.get("pe")), 2) if _num(scr.get("pe")) is not None else None,
            "valuationStatus": scr.get("data_status") or "partial_valuation",
            "reportCount": len(raw_files),
            "fiscalYearReportUrl": yr_file["downloadUrl"] if yr_file else None,
            "fiscalYearReportSizeMb": yr_file["sizeMb"] if yr_file else None,
            "dataStatus": "HISTORICAL",
        })

    banks_table.sort(key=lambda x: x["assetsTrillionVnd"] or 0.0, reverse=True)

    # Sector registry enriched with Banking live EOD performance
    b27_series = store["index_series"]
    ret_1d = _pct_delta(b27_series[-1]["banking27"], b27_series[-2]["banking27"])[1] if len(b27_series) >= 2 else None
    pts_1m = _slice_timeframe(b27_series, "1M")
    ret_1m = _pct_delta(pts_1m[-1]["banking27"], pts_1m[0]["banking27"])[1] if len(pts_1m) >= 2 else None
    pts_ytd = _slice_timeframe(b27_series, "YTD")
    ret_ytd = _pct_delta(pts_ytd[-1]["banking27"], pts_ytd[0]["banking27"])[1] if len(pts_ytd) >= 2 else None
    pts_1y = _slice_timeframe(b27_series, "1Y")
    ret_1y = _pct_delta(pts_1y[-1]["banking27"], pts_1y[0]["banking27"])[1] if len(pts_1y) >= 2 else None

    total_mcap = sum(b["marketCapTrillionVnd"] or 0.0 for b in banks_table)
    sectors_out = []
    for sec in SECTOR_REGISTRY:
        if sec["id"] == "banking":
            sectors_out.append({
                **sec,
                "return1D": round(ret_1d, 2) if ret_1d is not None else None,
                "return1M": round(ret_1m, 2) if ret_1m is not None else None,
                "returnYTD": round(ret_ytd, 2) if ret_ytd is not None else None,
                "return1Y": round(ret_1y, 2) if ret_1y is not None else None,
                "marketCapTrillionVnd": round(total_mcap, 2),
                "peMedian": round(float(benchmarks["pe"]["group_median"]), 2) if "pe" in benchmarks else None,
                "pbMedian": round(float(benchmarks["pb"]["group_median"]), 2) if "pb" in benchmarks else None,
                "eligibleValuationCount": int(benchmarks["pb"]["eligible_count"]) if "pb" in benchmarks else 0,
            })
        else:
            sectors_out.append({
                **sec,
                "return1D": None,
                "return1M": None,
                "returnYTD": None,
                "return1Y": None,
                "marketCapTrillionVnd": None,
                "peMedian": None,
                "pbMedian": None,
                "eligibleValuationCount": 0,
            })

    return {
        "fiscalYear": target_year,
        "availableYears": years,
        "asOf": latest_date,
        "report27Summary": ds27.summary,
        "sectors": sectors_out,
        "sectorHistory": sector_history,
        "bankingConstituents": banks_table,
    }


def get_bank_detail_payload(symbol: str, years: int = 5) -> dict[str, Any] | None:
    sym = symbol.strip().upper()
    if sym not in BANK_DIRECTORY:
        return None
    ds27 = _get_report27_cached()
    store = _get_market_store()
    screener_rows = {r["symbol"].strip().upper(): r for r in _read_csv_cached(DEFAULT_SCREENER)}
    scr = screener_rows.get(sym, {})

    stmts = sorted([r for r in ds27.rows if r["symbol"] == sym], key=lambda x: x["fiscal_year"], reverse=True)
    rats = sorted([r for r in ds27.ratios if r["symbol"] == sym], key=lambda x: x["fiscal_year"], reverse=True)
    px_all = store["by_symbol"].get(sym, [])

    if years > 0 and px_all:
        end_dt = datetime.strptime(px_all[-1]["date"], "%Y-%m-%d")
        px_slice = [p for p in px_all if (end_dt - datetime.strptime(p["date"], "%Y-%m-%d")).days <= years * 366]
    else:
        px_slice = list(px_all)

    if len(px_slice) > 280:
        step = max(1, len(px_slice) // 260)
        sampled = px_slice[::step]
        if sampled[-1]["date"] != px_slice[-1]["date"]:
            sampled.append(px_slice[-1])
        px_slice = sampled

    latest_px = px_all[-1] if px_all else None
    prev_px = px_all[-2] if len(px_all) >= 2 else None
    chg, chg_pct = _pct_delta(latest_px["close"] if latest_px else None, prev_px["close"] if prev_px else None)

    return {
        "symbol": sym,
        "profile": BANK_DIRECTORY[sym],
        "unit": "million_VND",
        "fieldLabelsVi": FIELD_LABELS_VI,
        "availableMetrics": ds27.summary.get("metrics", []),
        "latestMarket": {
            "asOf": latest_px["date"] if latest_px else None,
            "closeVnd": latest_px["close"] if latest_px else None,
            "changeVnd": round(chg, 0) if chg is not None else None,
            "changePct": round(chg_pct, 2) if chg_pct is not None else None,
            "marketCapTrillionVnd": round(_num(scr.get("market_cap_vnd")) / 1e12, 2) if _num(scr.get("market_cap_vnd")) else None,
            "pb": round(_num(scr.get("pb")), 2) if _num(scr.get("pb")) is not None else None,
            "pe": round(_num(scr.get("pe")), 2) if _num(scr.get("pe")) is not None else None,
            "bvpsVnd": round(_num(scr.get("bvps_vnd")), 0) if _num(scr.get("bvps_vnd")) is not None else None,
            "epsAnnualVnd": round(_num(scr.get("eps_annual_vnd")), 0) if _num(scr.get("eps_annual_vnd")) is not None else None,
            "outstandingShares": _num(scr.get("outstanding_shares")) or _num(scr.get("registered_shares")),
            "valuationStatus": scr.get("data_status") or "partial_valuation",
            "reportUrl": scr.get("report_url") or None,
            "dataStatus": "HISTORICAL",
        },
        "statements": stmts,
        "ratios": rats,
        "priceHistory": px_slice,
        "reportFiles": list_bank_report_files(sym),
        "reportDriveFolderUrl": get_bank_drive_folder_url(sym),
    }
