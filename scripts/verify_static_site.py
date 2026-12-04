#!/usr/bin/env python
"""Verify a static site produced by scripts/export_static_site.py before it is published.

    python scripts/verify_static_site.py site             # fast file-level checks
    python scripts/verify_static_site.py site --browser   # + Chromium smoke test under a /<repo>/ sub-path

Exit code 0 = safe to deploy. Anything else = do not deploy.
Only same-origin problems fail the check; third-party hosts (Google Fonts, Drive links,
live market APIs) are allowed to be unavailable.
"""
from __future__ import annotations

import argparse
import functools
import http.server
import json
import re
import shutil
import socketserver
import sys
import tempfile
import threading
from pathlib import Path

TIMEFRAMES = ["1D", "1W", "1M", "3M", "6M", "1Y", "YTD", "All"]
REQUIRED = ["terminal__bootstrap.json", "terminal__macro.json", "terminal__industries.json",
            "banks.json", "reports.json", "indicator-dictionary.json"]
OPTIONAL_PREFIXES = ("terminal/news",)         # live RSS: may legitimately be unavailable
MAX_BYTES = 900 * 1024 * 1024                  # GitHub Pages hard limit is 1 GB
TABS = ["introduction", "overview", "macro", "industries", "reports"]
BASE_PATH = "/BizxMath-Challenge-2026-Naive/"  # simulate a project-page sub-path


def fail(errors: list[str], msg: str) -> None:
    errors.append(msg)
    print(f"  FAIL  {msg}")


def check_files(site: Path) -> list[str]:
    errors: list[str] = []
    data = site / "data"
    index = site / "index.html"

    for need in (index, site / ".nojekyll", site / "assets/static-shim.js", site / "assets/app.js", data / "_build.json"):
        if not need.is_file():
            fail(errors, f"missing {need.relative_to(site)}")
    if errors:
        return errors

    html = index.read_text(encoding="utf-8")
    for bad in re.findall(r'(?:src|href)="(/(?:assets|api)/[^"]*)"', html):
        fail(errors, f"index.html still has an absolute path that breaks under /<repo>/: {bad}")
    if html.find("static-shim.js") == -1 or html.find("static-shim.js") > html.find('type="module"'):
        fail(errors, "static-shim.js must be loaded before the app module in index.html")
    for ref in re.findall(r'(?:src|href)="(?!https?:|data:|#)([^"?#]+)', html):
        if not (site / ref).exists():
            fail(errors, f"index.html references a missing file: {ref}")

    # Relative ES-module imports inside assets/*.js must resolve
    for js in (site / "assets").glob("*.js"):
        for ref in re.findall(r'''from\s+["'](\.{1,2}/[^"']+)["']''', js.read_text(encoding="utf-8")):
            if not (js.parent / ref.split("?")[0]).resolve().exists():
                fail(errors, f"{js.name} imports a missing module: {ref}")

    build = json.loads((data / "_build.json").read_text(encoding="utf-8"))
    for item in build.get("failed", []):
        if not str(item).startswith(OPTIONAL_PREFIXES):
            fail(errors, f"exporter reported a failed API call: {item}")

    required = list(REQUIRED) + [f"terminal__overview@timeframe={tf}.json" for tf in TIMEFRAMES]
    for name in required:
        f = data / name
        if not f.is_file():
            fail(errors, f"missing data/{name}")
            continue
        try:
            json.loads(f.read_text(encoding="utf-8"))
        except ValueError as exc:
            fail(errors, f"data/{name} is not valid JSON: {exc}")

    banks_file = data / "banks.json"
    if banks_file.is_file():
        banks = json.loads(banks_file.read_text(encoding="utf-8"))
        if banks.get("total") != len(banks.get("items", [])) or len(banks["items"]) < 27:
            fail(errors, f"expected 27 banks in banks.json, found {len(banks.get('items', []))}")
        for b in banks.get("items", []):
            for yrs in ("1", "3", "5", "0"):
                if not (data / f"terminal__bank__{b['symbol']}@years={yrs}.json").is_file():
                    fail(errors, f"missing bank file {b['symbol']} years={yrs}")

    total = sum(p.stat().st_size for p in site.rglob("*") if p.is_file())
    print(f"  site size: {total / 1e6:.1f} MB, {sum(1 for p in site.rglob('*') if p.is_file())} files")
    if total > MAX_BYTES:
        fail(errors, f"site is {total / 1e6:.0f} MB, above the GitHub Pages limit")
    return errors


def live_data_warnings(site: Path) -> None:
    """Non-fatal: GitHub annotations when live sources (VNDirect indices, RSS news) were unreachable at build time."""
    data = site / "data"
    try:
        boot = json.loads((data / "terminal__bootstrap.json").read_text(encoding="utf-8"))
        down = [t["label"] for t in boot.get("tickerStrip", []) if t.get("dataStatus") == "UNAVAILABLE"]
        if down:
            print(f"::warning title=Live market data unavailable::{', '.join(down)} were not reachable at build time; "
                  "the site will show historical/N-A values.")
        news = json.loads((data / "terminal__news@source=all.json").read_text(encoding="utf-8"))
        if not news.get("items"):
            print("::warning title=News unavailable::No RSS items were fetched at build time.")
    except (OSError, ValueError):
        print("::warning title=Live data check skipped::could not read bootstrap/news snapshot.")


def check_browser(site: Path) -> list[str]:
    from playwright.sync_api import sync_playwright

    errors: list[str] = []
    tmp = Path(tempfile.mkdtemp())
    mount = tmp / BASE_PATH.strip("/")
    shutil.copytree(site, mount)

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *_):
            pass

    handler = functools.partial(Quiet, directory=str(tmp))
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(("127.0.0.1", 0), handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    origin = f"http://127.0.0.1:{port}"

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            problems: list[str] = []
            page.on("pageerror", lambda e: problems.append(f"JS error: {e}"))
            page.on("response", lambda r: problems.append(f"HTTP {r.status} {r.url}")
                    if r.url.startswith(origin) and r.status >= 400 else None)
            for route in [*TABS, "industries?symbol=VCB&pxYears=3"]:
                page.goto(f"{origin}{BASE_PATH}#/{route}")
                page.wait_for_timeout(2500)
                text = page.inner_text("#view-root").strip()
                print(f"  tab {route:<32} rendered {len(text):>5} chars")
                if len(text) < 80:
                    problems.append(f"tab '{route}' rendered almost nothing")
            browser.close()
    finally:
        httpd.shutdown()
        shutil.rmtree(tmp, ignore_errors=True)

    for item in sorted(set(problems)):
        fail(errors, item)
    return errors


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("site", type=Path)
    ap.add_argument("--browser", action="store_true", help="also load every tab in headless Chromium")
    args = ap.parse_args()

    print(f"Verifying {args.site} ...")
    errors = check_files(args.site)
    live_data_warnings(args.site)
    if args.browser and not errors:
        errors += check_browser(args.site)
    print("OK: static site is consistent." if not errors else f"\n{len(errors)} problem(s) found - do not deploy.")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
