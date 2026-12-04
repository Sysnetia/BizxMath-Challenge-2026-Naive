#!/usr/bin/env python
"""Build a static GitHub Pages site from the FastAPI terminal.

Usage (from repo root, after `python -m src.platform_data sync`):
    python scripts/export_static_site.py --out site

The script runs the real FastAPI app in-process (TestClient), saves every API
response the frontend needs as a JSON file under site/data/, copies the frontend
to site/assets/ and rewrites index.html so it works under any sub-path
(e.g. https://<user>.github.io/<repo>/).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("BIZMATH_PREFER_DRIVE_REPORTS", "1")

from fastapi.testclient import TestClient  # noqa: E402

from src.platform_data.api import create_app  # noqa: E402

TIMEFRAMES = ["1D", "1W", "1M", "3M", "6M", "1Y", "YTD", "All"]
PX_YEARS = ["1", "3", "5", "0"]
FISCAL_YEARS = list(range(2015, 2026))
NEWS_SOURCES = ["all", "cafef", "vnexpress", "vietstock"]
LISTINGS = ["banks", "reports", "indicator-dictionary", "indicators"]


def slug(name: str, params: dict | None = None) -> str:
    """Deterministic file name shared with static-shim.js."""
    base = name.strip("/").replace("/", "__")
    if params:
        base += "@" + "&".join(f"{k}={v}" for k, v in sorted(params.items()))
    return re.sub(r"[^A-Za-z0-9_.@=&,-]", "_", base) + ".json"


class Exporter:
    def __init__(self, client: TestClient, out: Path):
        self.client, self.out = client, out
        self.ok, self.failed = 0, []
        (out / "data").mkdir(parents=True, exist_ok=True)

    def save(self, path: str, params: dict | None = None, *, required=True):
        resp = self.client.get("/api/v1/" + path, params=params)
        label = path + (f"?{params}" if params else "")
        if resp.status_code != 200:
            self.failed.append((label, resp.status_code))
            if required:
                print(f"  ! {label} -> HTTP {resp.status_code}")
            return None
        body = resp.json()
        (self.out / "data" / slug(path, params)).write_text(
            json.dumps(body, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        self.ok += 1
        return body

    def save_listing(self, resource: str):
        """Fetch every page and store one merged {items,total} file."""
        items, total, offset = [], None, 0
        while True:
            resp = self.client.get(f"/api/v1/{resource}", params={"limit": 100, "offset": offset})
            if resp.status_code != 200:
                self.failed.append((resource, resp.status_code))
                return
            page = resp.json()
            if not isinstance(page.get("items"), list):
                self.failed.append((resource, "bad-shape"))
                return
            total = page["total"]
            items += page["items"]
            if not page["items"] or len(items) >= total:
                break
            offset = len(items)
        (self.out / "data" / slug(resource)).write_text(
            json.dumps({"items": items, "total": total}, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8")
        self.ok += 1
        print(f"  {resource}: {len(items)}/{total}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=ROOT / "site")
    ap.add_argument("--db", type=Path, default=ROOT / "data/raw/platform/bizmath.sqlite3")
    args = ap.parse_args()

    if not args.db.exists():
        sys.exit(f"Missing {args.db}. Run: python -m src.platform_data sync")

    out = args.out
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    client = TestClient(create_app(args.db, frontend=ROOT / "frontend"))
    ex = Exporter(client, out)

    print("Terminal payloads")
    ex.save("terminal/bootstrap")
    for tf in TIMEFRAMES:
        ex.save("terminal/overview", {"timeframe": tf})
    ex.save("terminal/macro")
    ex.save("terminal/industries")
    for fy in FISCAL_YEARS:
        ex.save("terminal/industries", {"fiscal_year": fy})

    print("Banks")
    industries = json.loads((out / "data" / slug("terminal/industries")).read_text(encoding="utf-8"))
    symbols = sorted(set(re.findall(r'"(?:symbol|code)":"([A-Z]{3})"', json.dumps(industries))))
    if not symbols:  # fallback: README list
        symbols = ("VCB CTG BID TCB VPB MBB ACB HDB SHB STB VIB TPB MSB LPB SSB OCB NAB EIB NVB ABB "
                   "BAB VBB VAB KLB PGB BVB SGB").split()
    for sym in symbols:
        for yv in PX_YEARS:
            ex.save(f"terminal/bank/{sym}", {"years": yv}, required=False)

    print("Listings")
    for res in LISTINGS:
        ex.save_listing(res)

    print("News (best effort; needs internet)")
    for src in NEWS_SOURCES:
        ex.save("terminal/news", {"source": src}, required=False)

    # Frontend -> site/assets, index.html -> site/index.html (relative paths)
    shutil.copytree(ROOT / "frontend", out / "assets", ignore=shutil.ignore_patterns("tests", "__pycache__"))
    html = (ROOT / "frontend/index.html").read_text(encoding="utf-8")
    html = html.replace('"/assets/', '"assets/')
    html = html.replace('<script type="module"', '<script src="assets/static-shim.js"></script>\n  <script type="module"', 1)
    (out / "index.html").write_text(html, encoding="utf-8")
    shutil.copy(ROOT / "scripts/static-shim.js", out / "assets/static-shim.js")
    (out / ".nojekyll").write_text("")

    meta = {"built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "files_ok": ex.ok, "failed": [f"{a} ({b})" for a, b in ex.failed]}
    (out / "data" / "_build.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nDone: {ex.ok} JSON files, {len(ex.failed)} skipped/failed -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
