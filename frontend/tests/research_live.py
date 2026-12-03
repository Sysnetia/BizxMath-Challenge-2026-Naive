"""Authenticated browser acceptance on the pinned private handoff. Emits counts only."""
import argparse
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


def run(data,db):
    team=TeamAccess(access_path())
    app=create_app(db,mode="research",data_dir=data,team=team)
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
                    ticket=team.ticket()
                    page.goto(url+"/login#ticket="+ticket)
                    expect(page.locator("#audience")).to_contain_text("Nội bộ")
                    assert "ticket" not in page.url
                    assert page.request.post(url+"/auth/session",data={"ticket":ticket},headers={"Origin":url}).status==401
                    for name in ("macro","industry","screener","stock","reports"):
                        page.goto(url+"/#/"+name,wait_until="domcontentloaded")
                        expect(page.locator("nav a[aria-current=page]")).to_have_attribute("href","#/"+name)
                        expect(page.locator("#results")).to_have_attribute("aria-busy","false",timeout=45000)
                        expect(page.locator("#results .error")).to_have_count(0)
                        expect(page.locator("#results tbody tr").first).to_be_visible()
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
                        assert resp.ok and "no-store" in resp.headers.get("cache-control","")
                        counts[resource]=resp.json()["total"]
                        assert counts[resource]>0
                    page.get_by_role("button",name="Đăng xuất").click()
                    expect(page.locator("h1")).to_contain_text("nội bộ")
                    assert page.request.get(url+"/api/v1/benchmarks").status==401
                    assert not faults,faults
                    return {"audience":"authenticated_team","pages_verified":5,"anonymous":401,"replayed_ticket":401,
                            "after_logout":401,"javascript_errors":len(faults),"counts":counts}
        finally:
            server.should_exit=True
            worker.join(10)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir",type=Path,required=True)
    parser.add_argument("--db",type=Path,required=True)
    args=parser.parse_args()
    print(json.dumps(run(args.data_dir,args.db)))
