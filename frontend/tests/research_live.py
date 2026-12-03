"""Authenticated browser acceptance on the pinned private handoff. Emits counts only."""
import argparse
import csv
import hashlib
import os
import re
import sqlite3
import json
import socket
import sys
import threading
import time
from pathlib import Path

import uvicorn
from playwright.sync_api import expect, sync_playwright

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from src.platform_data.access import TeamAccess,access_path
from src.platform_data.api import create_app
from src.platform_data.private_store import DB_NAME


def compare_cloud(page, url, data):
    """Compare actual cloud API values with the operator's source without printing private content."""
    def get(route, **params):
        reply = page.request.get(url + "/api/v1/" + route, params=params)
        assert reply.ok and "no-store" in reply.headers.get("cache-control", ""), route
        return reply.json()

    source = (data / "raw/platform" / DB_NAME).resolve()
    with sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as local:
        local.row_factory = sqlite3.Row
        for resource in ("prices", "financials"):
            row = local.execute("""SELECT symbol, code, period, scope, definition_version, value, unit,
                source_sha256, record_sha FROM research_facts WHERE resource=? LIMIT 1""", (resource,)).fetchone()
            filters = {k: row[k] for k in ("symbol", "code", "scope", "definition_version")}
            found = get(resource, start=row["period"], end=row["period"], **filters)["items"]
            assert len(found) == 1 and all(found[0][k] == row[k] for k in row.keys()), resource
        row = local.execute("""SELECT code, period, scope, method, basis, definition_version, unit, value,
                sample_size, source_sha256 FROM research_benchmarks LIMIT 1""").fetchone()
        found = get("benchmarks", code=row["code"], start=row["period"], end=row["period"])["items"]
        assert any(all(item[k] == row[k] for k in row.keys()) for item in found), "benchmarks"
    with (data / "raw/sbv_exports/research/observations.csv").open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream)
        row = next(r for r in rows if r["dataset_id"] == "1")
        for key in ("provenance", "inputs", "review_reasons"):
            row[key] = json.loads(row[key]) if row[key] else []
    found = get("team/sbv-observations", code=row["code"], start=row["period"], end=row["period"])["items"]
    assert row in found, "SBV exchange rate"
    files = {}
    for kind in ("pdf","ocr"):
        first = get("team/drive-originals", kind=kind, limit=200)
        sample = min(first["items"], key=lambda item:item["size"])
        url_path = "/api/v1/team/drive-originals/" + first["manifest_sha256"] + "/" + sample["drive_file_id"]
        reply = page.request.get(url + url_path, timeout=45000)
        assert reply.ok and "no-store" in reply.headers.get("cache-control", ""), (kind,reply.status)
        raw = reply.body()
        assert len(raw) == sample["size"] and hashlib.sha256(raw).hexdigest() == sample["source_sha256"]
        assert raw.startswith(b"%PDF-") if kind == "pdf" else raw.decode("utf-8-sig").strip()
        files[kind] = {"total":first["total"],"verified_bytes":len(raw),"sha256":sample["source_sha256"]}
    return {"matched": ["prices", "financials", "benchmarks", "sbv_exchange_rate"], "originals":files,
            "sbv_series":get("team/sbv-series", limit=1)["total"],
            "sbv_rows":get("team/sbv-observations", limit=1)["total"]}


def run(data,db,cloud=False):
    team=TeamAccess(access_path())
    connections = ({"postgres_dsn": os.environ["BIZMATH_POSTGRES_READ_DSN"],
                    "team_postgres_dsn": os.environ["BIZMATH_POSTGRES_TEAM_METADATA_DSN"]} if cloud else {})
    app=create_app(db,mode="research",data_dir=None if cloud else data,team=team,**connections)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1",0))
        listener.listen()
        url=f"http://127.0.0.1:{listener.getsockname()[1]}"
        server=uvicorn.Server(uvicorn.Config(app,log_level="error",access_log=False,timeout_graceful_shutdown=2))
        worker=threading.Thread(target=server.run,kwargs={"sockets":[listener]},daemon=True)
        worker.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(.05)
            with sync_playwright() as playwright:
                with playwright.chromium.launch() as browser:
                    page=browser.new_page()
                    faults=[]
                    page.on("pageerror",lambda err:faults.append(type(err).__name__))
                    assert page.request.get(url+"/api/v1/ratios").status==401
                    if cloud:
                        assert page.request.get(url + "/api/v1/team/sbv-observations").status == 401
                        assert page.request.get(url + "/api/v1/team/drive-originals").status == 401
                    ticket=team.ticket()
                    page.goto(url+"/login#ticket="+ticket)
                    expect(page.locator("#audience")).to_contain_text("Nội bộ")
                    assert "ticket" not in page.url
                    proof = {}
                    if cloud:
                        expect(page.locator("#audience")).to_contain_text("PostgreSQL")
                        proof = compare_cloud(page, url, data)
                    assert page.request.post(url+"/auth/session",data={"ticket":ticket},headers={"Origin":url}).status==401
                    for name in ("macro","industry","screener","stock","reports"):
                        page.goto(url+"/#/"+name,wait_until="domcontentloaded")
                        expect(page.locator("nav a[aria-current=page]")).to_have_attribute("href","#/"+name)
                        expect(page.locator("#results")).to_have_attribute("aria-busy","false",timeout=45000)
                        expect(page.locator("#results .error")).to_have_count(0)
                        expect(page.locator("#results tbody tr").first).to_be_visible()
                        if cloud and name=="macro":
                            region = page.locator("details").filter(has=page.get_by_text("Quan sát nghiên cứu của Ngân hàng Nhà nước", exact=True))
                            region.locator("summary").click()
                            expect(region.locator("tbody tr").first).to_be_visible(timeout=30000)
                            expect(region.locator("select option")).to_have_count(proof["sbv_series"])
                        if cloud and name=="reports":
                            region = page.locator("details").filter(has=page.get_by_text("Kho PDF và OCR nội bộ trên Azure",exact=True))
                            region.locator("summary").click()
                            expect(region.locator("a[download]").first).to_be_visible(timeout=25000)
                            expect(region.locator("a[download]").first).to_have_attribute("href", re.compile(r"^/api/v1/team/drive-originals/[0-9a-f]{64}/"))
                        if name=="industry":
                            expect(page.locator("select[name=benchmark]")).to_be_visible()
                            options=page.locator("select[name=benchmark] option").evaluate_all("(xs)=>xs.map(x=>JSON.parse(x.value)[0])")
                            assert set(options)=={"CASA","NPL","ROA","ROE","CIR","CREDIT_GROWTH","DEPOSIT_GROWTH"}
                            sample_meta=page.locator("section").filter(has=page.get_by_role("heading",name="Chỉ tiêu đại diện mẫu 27 ngân hàng"))
                            sample_meta.locator(".indicator-info summary").first.click()
                            expect(sample_meta.locator(".definition-body").first).to_contain_text("Công thức tính")
                        if name=="stock":
                            expect(page.locator("select[name=ratioCode] option").nth(1)).to_be_attached()
                            expect(page.locator("select[name=statementCode] option").nth(1)).to_be_attached()
                            expect(page.locator("#results")).to_contain_text("Giá cuối phiên")
                    counts={}
                    for resource in ("financials","ratios","prices","quotes","valuations","benchmarks","financial-quality","reports"):
                        resp=page.request.get(url+"/api/v1/"+resource,params={"limit":1})
                        assert resp.ok and "no-store" in resp.headers.get("cache-control",""), (resource,resp.status)
                        counts[resource]=resp.json()["total"]
                        assert counts[resource]>0
                    page.get_by_role("button",name="Đăng xuất").click()
                    expect(page.locator("h1")).to_contain_text("nội bộ")
                    assert page.request.get(url+"/api/v1/benchmarks").status==401
                    assert not faults,faults
                    return {"audience":"authenticated_team","pages_verified":5,"anonymous":401,"replayed_ticket":401,
                            "after_logout":401,"javascript_errors":len(faults),"counts":counts,"cloud_readback":proof}
        finally:
            server.should_exit=True
            worker.join(10)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir",type=Path,required=True)
    parser.add_argument("--db",type=Path,required=True)
    parser.add_argument("--cloud",action="store_true",help="Use Azure for all values and compare samples to --data-dir")
    args=parser.parse_args()
    print(json.dumps(run(args.data_dir,args.db,args.cloud)))
