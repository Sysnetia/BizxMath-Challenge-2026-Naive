"""Market index provider using vnstock SDK with keyless public exchange fallback.

Priority:
1. Official `vnstock` 6.x SDK (`Market(source).index(...)`) when a brokerage OpenAPI key
   (`VNSTOCK_SOURCE` + `SSI_API_KEY` / `DNSE_API_KEY` / `TCBS_API_KEY` / `FHSC_API_KEY`)
   is configured in the environment.
2. Public VNDirect market-index endpoint (`api-finfo.vndirect.com.vn/v4/vnmarket_prices`)
   for keyless real-time/EOD daily OHLCV, trading value, volume, and breadth for
   VNINDEX, VN30, HNX, and UPCOM.
3. Optional `vnstock.Retail("fhsc").gold().price()` for SJC Gold when `FHSC_API_KEY`
   is configured; otherwise marks SJC Gold honestly as UNAVAILABLE.
"""
from __future__ import annotations

import os
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

try:
    import vnstock  # noqa: F401
    from vnstock import Macro, Market, Retail
    VNSTOCK_AVAILABLE = True
    VNSTOCK_VERSION = getattr(vnstock, "__version__", "unknown")
except Exception:  # noqa: BLE001
    Macro = None  # type: ignore[assignment]
    Market = None  # type: ignore[assignment]
    Retail = None  # type: ignore[assignment]
    VNSTOCK_AVAILABLE = False
    VNSTOCK_VERSION = None

CACHE_TTL_SECONDS = 120
REQUEST_TIMEOUT_SECONDS = 8.0
VNDIRECT_URL = "https://api-finfo.vndirect.com.vn/v4/vnmarket_prices"

_LOCK = threading.Lock()
_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}

INDEX_CODES = ("VNINDEX", "VN30", "HNX", "UPCOM")


def _detect_vnstock_source() -> str | None:
    explicit = (os.getenv("VNSTOCK_SOURCE") or "").strip().lower()
    key_map = {
        "dnse": "DNSE_API_KEY",
        "ssi": "SSI_API_KEY",
        "tcbs": "TCBS_API_KEY",
        "fhsc": "FHSC_API_KEY",
    }
    if explicit and explicit in key_map and os.getenv(key_map[explicit]):
        return explicit
    for src, env_name in key_map.items():
        if os.getenv(env_name):
            return src
    return None


def _fetch_via_vnstock(source: str, days: int = 420) -> dict[str, list[dict[str, Any]]] | None:
    if not VNSTOCK_AVAILABLE or Market is None:
        return None
    end_dt = datetime.now(timezone.utc).date()
    start_dt = end_dt - timedelta(days=days)
    out: dict[str, list[dict[str, Any]]] = {}
    try:
        mkt = Market(source)
        for code in INDEX_CODES:
            df = mkt.index(code).ohlcv(
                start=start_dt.isoformat(),
                end=end_dt.isoformat(),
                interval="1D",
            )
            if df is None or df.empty:
                continue
            rows: list[dict[str, Any]] = []
            prev_close: float | None = None
            for _, row in df.iterrows():
                dt = str(row.get("time") or row.get("date") or "")[:10]
                close = float(row["close"])
                chg = (close - prev_close) if prev_close is not None else 0.0
                pct = (100.0 * chg / prev_close) if prev_close else 0.0
                rows.append({
                    "code": code,
                    "date": dt,
                    "open": float(row.get("open", close)),
                    "high": float(row.get("high", close)),
                    "low": float(row.get("low", close)),
                    "close": round(close, 2),
                    "change": round(chg, 2),
                    "pctChange": round(pct, 2),
                    "volume": float(row.get("volume", 0) or 0),
                    "value": None,
                    "advances": None,
                    "declines": None,
                    "noChange": None,
                    "provider": f"vnstock:{source}",
                })
                prev_close = close
            rows.sort(key=lambda x: x["date"])
            if rows:
                out[code] = rows
        return out if out else None
    except Exception:  # noqa: BLE001
        return None


CAFEF_GOLD_URL = "https://cafef.vn/du-lieu/Ajax/ajaxgoldpricehistory.ashx?index=all"
PNJ_GOLD_URL = "https://edge-api.pnj.io/ecom-frontend/v1/get-gold-price?zone=00"


def _fetch_sjc_gold_via_vnstock() -> dict[str, Any] | None:
    if not VNSTOCK_AVAILABLE or Retail is None or not os.getenv("FHSC_API_KEY"):
        return None
    try:
        df = Retail("fhsc").gold().price()
        if df is None or df.empty:
            return None
        row = df.iloc[0]
        sell = row.get("sell") or row.get("price")
        buy = row.get("buy")
        return {
            "value": round(float(sell), 2) if sell is not None else None,
            "buy": round(float(buy), 2) if buy is not None else None,
            "change": None,
            "changePct": None,
            "asOf": datetime.now(timezone.utc).date().isoformat(),
            "provider": "vnstock:fhsc",
            "dataStatus": "LIVE",
        }
    except Exception:  # noqa: BLE001
        return None


def _fetch_sjc_gold_public() -> dict[str, Any] | None:
    headers = {"User-Agent": "NaiveLab-Market-Macro-Terminal/1.0"}
    try:
        with httpx.Client(timeout=REQUEST_TIMEOUT_SECONDS, headers=headers) as client:
            try:
                resp = client.get(CAFEF_GOLD_URL)
                resp.raise_for_status()
                histories = (resp.json().get("Data") or {}).get("goldPriceWorldHistories") or []
                sjc_rows = [
                    r for r in histories
                    if str(r.get("name") or "").strip().upper() == "SJC" and r.get("sellPrice") is not None
                ]
                if sjc_rows:
                    sjc_rows.sort(key=lambda r: str(r.get("createdAt") or ""), reverse=True)
                    cur = sjc_rows[0]
                    sell = float(cur["sellPrice"])
                    buy = float(cur["buyPrice"]) if cur.get("buyPrice") is not None else None
                    cur_date = str(cur.get("createdAt") or "")[:10]
                    prev = next((r for r in sjc_rows[1:] if str(r.get("createdAt") or "")[:10] != cur_date), None)
                    if prev is None and len(sjc_rows) >= 2:
                        prev = sjc_rows[1]
                    prev_sell = float(prev["sellPrice"]) if prev and prev.get("sellPrice") is not None else None
                    chg = round(sell - prev_sell, 2) if prev_sell is not None else None
                    pct = round((100.0 * (sell - prev_sell) / prev_sell), 2) if prev_sell else None
                    return {
                        "value": round(sell, 2),
                        "buy": round(buy, 2) if buy is not None else None,
                        "change": chg,
                        "changePct": pct,
                        "asOf": cur_date or datetime.now(timezone.utc).date().isoformat(),
                        "provider": "CafeF SJC Public API",
                        "dataStatus": "LIVE",
                    }
            except Exception:  # noqa: BLE001
                pass

            try:
                resp = client.get(PNJ_GOLD_URL)
                resp.raise_for_status()
                rows = resp.json().get("data") or []
                sjc = next((r for r in rows if str(r.get("masp") or "").strip().upper() == "SJC"), None)
                if sjc and sjc.get("giaban") is not None:
                    sell = float(sjc["giaban"]) / 100.0
                    buy = float(sjc["giamua"]) / 100.0 if sjc.get("giamua") is not None else None
                    return {
                        "value": round(sell, 2),
                        "buy": round(buy, 2) if buy is not None else None,
                        "change": None,
                        "changePct": None,
                        "asOf": datetime.now(timezone.utc).date().isoformat(),
                        "provider": "PNJ SJC Public API",
                        "dataStatus": "LIVE",
                    }
            except Exception:  # noqa: BLE001
                pass
    except Exception:  # noqa: BLE001
        return None
    return None


def fetch_core_cpi_via_vnstock(refresh: bool = False) -> dict[str, Any] | None:
    """Query Core CPI via vnstock Macro('fhsc').economy.cpi when FHSC_API_KEY is set."""
    if not VNSTOCK_AVAILABLE or Macro is None or not os.getenv("FHSC_API_KEY"):
        return None
    now_ts = time.time()
    if not refresh:
        with _LOCK:
            cached = _CACHE.get("core_cpi")
            if cached and (now_ts - cached[0]) < CACHE_TTL_SECONDS:
                return cached[1]
    try:
        end_dt = datetime.now(timezone.utc).date()
        start_dt = end_dt - timedelta(days=420)
        df = Macro("fhsc").economy.cpi(
            start=start_dt.isoformat(),
            end=end_dt.isoformat(),
            country="VN",
        )
        if df is None or df.empty:
            return None
        name_col = "indicator_name" if "indicator_name" in df.columns else "indicator"
        mask = df[name_col].astype(str).str.lower().str.contains("core|cơ bản", regex=True, na=False)
        if not mask.any():
            return None
        sub = df[mask]
        sub = sub.sort_values("time") if "time" in sub.columns else sub
        last_row = sub.iloc[-1]
        prev_row = sub.iloc[-2] if len(sub) >= 2 else None
        val = float(last_row["indicator_value"])
        prev_val = float(prev_row["indicator_value"]) if prev_row is not None else None
        payload = {
            "value": round(val, 2),
            "delta": round(val - prev_val, 2) if prev_val is not None else None,
            "unit": str(last_row.get("value_unit") or "%"),
            "asOf": str(last_row.get("time") or "")[:10],
            "provider": "vnstock:fhsc",
            "dataStatus": "LIVE",
        }
        with _LOCK:
            _CACHE["core_cpi"] = (now_ts, payload)
        return payload
    except Exception:  # noqa: BLE001
        return None


def _fetch_via_vndirect(size_per_pair: int = 1200) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {c: [] for c in INDEX_CODES}
    headers = {"User-Agent": "NaiveLab-Market-Macro-Terminal/1.0"}
    with httpx.Client(timeout=REQUEST_TIMEOUT_SECONDS, headers=headers) as client:
        for group in ("VNINDEX,VN30", "HNX,UPCOM"):
            resp = client.get(
                VNDIRECT_URL,
                params={"q": f"code:{group}", "sort": "date:desc", "size": size_per_pair},
            )
            resp.raise_for_status()
            data = resp.json().get("data") or []
            for item in data:
                code = str(item.get("code") or "").upper()
                if code not in out:
                    continue
                close = item.get("close")
                if close is None:
                    continue
                out[code].append({
                    "code": code,
                    "date": str(item.get("date") or "")[:10],
                    "open": item.get("open"),
                    "high": item.get("high"),
                    "low": item.get("low"),
                    "close": round(float(close), 2),
                    "change": round(float(item.get("change") or 0.0), 2),
                    "pctChange": round(float(item.get("pctChange") or 0.0), 2),
                    "volume": float(item.get("accumulatedVol") or 0.0),
                    "value": float(item.get("accumulatedVal") or 0.0),
                    "nmValue": float(item.get("nmValue") or 0.0),
                    "ptValue": float(item.get("ptValue") or 0.0),
                    "advances": int(item["advances"]) if item.get("advances") is not None else None,
                    "declines": int(item["declines"]) if item.get("declines") is not None else None,
                    "noChange": int(item["noChange"]) if item.get("noChange") is not None else None,
                    "ceilingStocks": int(item["ceilingStocks"]) if item.get("ceilingStocks") is not None else None,
                    "floorStocks": int(item["floorStocks"]) if item.get("floorStocks") is not None else None,
                    "provider": "vnstock-bridge:vndirect",
                })
    for code in out:
        # Deduplicate by date keeping latest
        dedup: dict[str, dict[str, Any]] = {}
        for row in out[code]:
            if row["date"]:
                dedup[row["date"]] = row
        out[code] = [dedup[d] for d in sorted(dedup.keys())]
    return out


def get_market_indices(refresh: bool = False) -> dict[str, Any]:
    """Return cached or freshly fetched Vietnamese market indices (VNINDEX, VN30, HNX, UPCOM)."""
    now_ts = time.time()
    if not refresh:
        with _LOCK:
            cached = _CACHE.get("indices")
            if cached and (now_ts - cached[0]) < CACHE_TTL_SECONDS:
                return cached[1]

    source = _detect_vnstock_source()
    series_by_code: dict[str, list[dict[str, Any]]] | None = None
    provider_label = "unavailable"
    error_msg: str | None = None

    if source:
        series_by_code = _fetch_via_vnstock(source)
        if series_by_code:
            provider_label = f"vnstock ({source.upper()})"

    if not series_by_code:
        try:
            series_by_code = _fetch_via_vndirect()
            if any(series_by_code.values()):
                provider_label = (
                    f"vnstock {VNSTOCK_VERSION} + VNDirect Public API"
                    if VNSTOCK_AVAILABLE
                    else "VNDirect Public API"
                )
        except Exception as exc:  # noqa: BLE001
            series_by_code = {c: [] for c in INDEX_CODES}
            error_msg = type(exc).__name__

    sjc_gold = _fetch_sjc_gold_via_vnstock() or _fetch_sjc_gold_public()
    latest: dict[str, dict[str, Any]] = {}
    for code, rows in (series_by_code or {}).items():
        if rows:
            latest[code] = rows[-1]

    is_live = any(latest.values())
    payload = {
        "series": series_by_code or {c: [] for c in INDEX_CODES},
        "latest": latest,
        "sjcGold": sjc_gold,
        "dataStatus": "LIVE" if is_live else "UNAVAILABLE",
        "provider": provider_label,
        "vnstockInstalled": VNSTOCK_AVAILABLE,
        "vnstockVersion": VNSTOCK_VERSION,
        "vnstockKeySource": source,
        "error": error_msg,
        "updatedAt": datetime.now(timezone.utc).isoformat(),
    }
    if is_live:
        with _LOCK:
            _CACHE["indices"] = (now_ts, payload)
    return payload
