"""Backend RSS proxy and normalizer for Vietnamese financial and macro news.

Fetches RSS feeds from CafeF, VnExpress, and Vietstock, normalizes entries into a
standardized NewsArticle payload, caches responses to avoid redundant upstream calls,
and degrades gracefully when offline or when an individual feed is unavailable.
"""
from __future__ import annotations

import hashlib
import html
import re
import threading
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

import httpx

FEED_CONFIGS = [
    {
        "sourceId": "cafef",
        "source": "CafeF",
        "category": "Chứng khoán & Kinh tế",
        "url": "https://cafef.vn/thi-truong-chung-khoan.rss",
    },
    {
        "sourceId": "vnexpress",
        "source": "VnExpress",
        "category": "Kinh doanh",
        "url": "https://vnexpress.net/rss/kinh-doanh.rss",
    },
    {
        "sourceId": "vietstock",
        "source": "Vietstock",
        "category": "Thị trường tài chính",
        "url": "https://vietstock.vn/739/chung-khoan.rss",
    },
]

CACHE_TTL_SECONDS = 300
REQUEST_TIMEOUT_SECONDS = 6.0
MAX_ITEMS_PER_FEED = 12
TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")
IMG_SRC_RE = re.compile(r"<img\b[^>]*?\bsrc\s*=\s*(?:\"([^\"]+)\"|'([^']+)'|([^\s>]+))", re.IGNORECASE)
MEDIA_NS = "http://search.yahoo.com/mrss/"
CONTENT_NS = "http://purl.org/rss/1.0/modules/content/"

_LOCK = threading.Lock()
_CACHE: dict[str, tuple[float, dict]] = {}


def _safe_url(value: str | None) -> str | None:
    if not value:
        return None
    parts = urlsplit(value.strip())
    if parts.scheme not in {"https", "http"} or not parts.hostname:
        return None
    return value.strip()


def _extract_image_url(node: ET.Element, raw_html: str | None) -> str | None:
    for enc in node.findall("enclosure"):
        enc_type = (enc.attrib.get("type") or "").lower()
        candidate = _safe_url(html.unescape(enc.attrib.get("url") or ""))
        if candidate and (not enc_type or enc_type.startswith("image/")):
            return candidate
    for tag in (f"{{{MEDIA_NS}}}content", f"{{{MEDIA_NS}}}thumbnail"):
        for media_el in node.findall(tag):
            medium = (media_el.attrib.get("medium") or "").lower()
            m_type = (media_el.attrib.get("type") or "").lower()
            candidate = _safe_url(html.unescape(media_el.attrib.get("url") or ""))
            if candidate and (not medium or medium == "image") and (not m_type or m_type.startswith("image/")):
                return candidate
    for html_chunk in (raw_html, node.findtext(f"{{{CONTENT_NS}}}encoded")):
        if not html_chunk:
            continue
        match = IMG_SRC_RE.search(html.unescape(html_chunk))
        if match:
            src = match.group(1) or match.group(2) or match.group(3)
            candidate = _safe_url(html.unescape(src))
            if candidate:
                return candidate
    return None


def _clean_text(value: str | None, limit: int = 240) -> str:
    if not value:
        return ""
    unescaped = html.unescape(value)
    stripped = TAG_RE.sub(" ", unescaped)
    compact = WS_RE.sub(" ", stripped).strip()
    if len(compact) > limit:
        return compact[: limit - 1].rstrip() + "…"
    return compact


def _parse_date(raw: str | None) -> datetime | None:
    if not raw:
        return None
    text = raw.strip()
    try:
        dt = parsedate_to_datetime(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except (TypeError, ValueError):
        pass
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _relative_vi(dt: datetime | None, now: datetime) -> str:
    if dt is None:
        return "Không rõ thời gian"
    delta = max(0, int((now - dt).total_seconds()))
    if delta < 60:
        return "Vừa xong"
    if delta < 3600:
        return f"{delta // 60} phút trước"
    if delta < 86400:
        return f"{delta // 3600} giờ trước"
    days = delta // 86400
    if days < 30:
        return f"{days} ngày trước"
    return dt.strftime("%d/%m/%Y")


def _parse_feed_xml(xml_text: str, cfg: dict, now: datetime) -> list[dict]:
    root = ET.fromstring(xml_text)
    items: list[dict] = []
    # Support RSS 2.0 (<channel>/<item>) and Atom (<entry>)
    nodes = root.findall(".//item")
    is_atom = False
    if not nodes:
        nodes = root.findall(".//{http://www.w3.org/2005/Atom}entry")
        is_atom = True

    for node in nodes[:MAX_ITEMS_PER_FEED]:
        if is_atom:
            title_el = node.find("{http://www.w3.org/2005/Atom}title")
            link_el = node.find("{http://www.w3.org/2005/Atom}link")
            sum_el = node.find("{http://www.w3.org/2005/Atom}summary")
            pub_el = node.find("{http://www.w3.org/2005/Atom}updated")
            link = link_el.attrib.get("href") if link_el is not None else None
        else:
            title_el = node.find("title")
            link_el = node.find("link")
            sum_el = node.find("description")
            pub_el = node.find("pubDate")
            link = link_el.text if link_el is not None else None

        title = _clean_text(title_el.text if title_el is not None else "", 220)
        url = _safe_url(link)
        if not title or not url:
            continue
        raw_summary = sum_el.text if sum_el is not None else ""
        summary = _clean_text(raw_summary, 220)
        if summary == title:
            summary = ""
        image_url = _extract_image_url(node, raw_summary)
        dt = _parse_date(pub_el.text if pub_el is not None else None)
        aid = hashlib.sha256(f"{cfg['sourceId']}|{url}".encode()).hexdigest()[:16]
        items.append({
            "id": aid,
            "title": title,
            "summary": summary,
            "imageUrl": image_url,
            "source": cfg["source"],
            "sourceId": cfg["sourceId"],
            "originalUrl": url,
            "publishedAt": dt.isoformat() if dt else None,
            "relativeTime": _relative_vi(dt, now),
            "category": cfg["category"],
            "dataStatus": "LIVE",
        })
    return items


def _fetch_single(cfg: dict, now: datetime) -> tuple[list[dict], dict]:
    try:
        resp = httpx.get(
            cfg["url"],
            timeout=REQUEST_TIMEOUT_SECONDS,
            follow_redirects=True,
            headers={"User-Agent": "NAIVE-Market-Macro-Terminal/1.0 (+https://github.com/BizxMath)"},
        )
        resp.raise_for_status()
        articles = _parse_feed_xml(resp.text, cfg, now)
        status = {
            "sourceId": cfg["sourceId"],
            "source": cfg["source"],
            "feedUrl": cfg["url"],
            "count": len(articles),
            "dataStatus": "LIVE" if articles else "UNAVAILABLE",
            "error": None if articles else "Empty feed",
        }
        return articles, status
    except Exception as exc:  # noqa: BLE001
        status = {
            "sourceId": cfg["sourceId"],
            "source": cfg["source"],
            "feedUrl": cfg["url"],
            "count": 0,
            "dataStatus": "UNAVAILABLE",
            "error": type(exc).__name__,
        }
        return [], status


def get_news(source: str = "all", refresh: bool = False) -> dict:
    source_key = (source or "all").strip().lower()
    if source_key not in {"all", "cafef", "vnexpress", "vietstock"}:
        source_key = "all"

    now_ts = time.time()
    if not refresh:
        with _LOCK:
            cached = _CACHE.get("all")
            if cached and (now_ts - cached[0]) < CACHE_TTL_SECONDS:
                payload = cached[1]
                return _filter_news_payload(payload, source_key, cached=True)

    now = datetime.now(timezone.utc)
    all_articles: list[dict] = []
    sources_health: list[dict] = []
    for cfg in FEED_CONFIGS:
        articles, st = _fetch_single(cfg, now)
        all_articles.extend(articles)
        sources_health.append(st)

    all_articles.sort(key=lambda a: a["publishedAt"] or "", reverse=True)
    any_live = any(s["dataStatus"] == "LIVE" for s in sources_health)
    full_payload = {
        "items": all_articles,
        "sources": sources_health,
        "dataStatus": "LIVE" if any_live else "UNAVAILABLE",
        "updatedAt": now.isoformat(),
        "cached": False,
    }
    with _LOCK:
        _CACHE["all"] = (now_ts, full_payload)
    return _filter_news_payload(full_payload, source_key, cached=False)


def _filter_news_payload(payload: dict, source_key: str, *, cached: bool) -> dict:
    items = payload["items"] if source_key == "all" else [
        a for a in payload["items"] if a["sourceId"] == source_key
    ]
    sources = payload["sources"] if source_key == "all" else [
        s for s in payload["sources"] if s["sourceId"] == source_key
    ]
    status = "LIVE" if any(s["dataStatus"] == "LIVE" for s in sources) else "UNAVAILABLE"
    return {
        "items": items,
        "total": len(items),
        "sources": sources,
        "dataStatus": status,
        "updatedAt": payload["updatedAt"],
        "cached": cached,
    }
