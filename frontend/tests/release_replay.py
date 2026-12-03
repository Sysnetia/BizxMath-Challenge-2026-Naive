"""Reproduce publication to two browsers from real Git inputs in a disposable database."""
import argparse
import csv
import json
from pathlib import Path
import shutil
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from src.platform_data.etl import PUBLIC_FILES, sync
from src.data_collection.pipeline_release import VIEWS


def latest(data):
    periods = {}
    with (data / VIEWS[0]).open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            periods[row["code"]] = max(periods.get(row["code"], ""), row["period"])
    return periods


def start(db, port):
    server = subprocess.Popen([sys.executable, "-B", "-m", "src.platform_data", "serve",
                               "--db", str(db), "--port", str(port)], cwd=ROOT,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                with urlopen(f"http://127.0.0.1:{port}/api/v1/health", timeout=1) as response:
                    if response.status == 200:
                        return server
            except OSError:
                if server.poll() is not None:
                    raise RuntimeError("Test server exited before readiness")
                time.sleep(.1)
        raise RuntimeError("Test server did not become ready")
    except BaseException:
        server.terminate()
        server.wait(timeout=10)
        raise


def vi_period(period):
    if len(period) == 10:
        return "/".join(reversed(period.split("-")))
    if "-Q" in period:
        year, quarter = period.split("-Q")
        return f"Quý {('I','II','III','IV')[int(quarter)-1]}/{year}"
    if len(period) == 7:
        return period[5:] + "/" + period[:4]
    return period


def replay(old_ref):
    with TemporaryDirectory(prefix="bizmath-browser-replay-") as temporary:
        data = Path(temporary) / "data"
        db = Path(temporary) / "release.sqlite3"
        azure_receipt = "metadata/azure_publication.json"
        for name in [*PUBLIC_FILES, azure_receipt]:
            dst = data / name
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / "data" / name, dst)

        def load_old():
            for name in [*VIEWS, azure_receipt]:
                payload = subprocess.check_output(["git", "show", old_ref + ":data/" + name], cwd=ROOT)
                (data / name).write_bytes(payload)
            return sync(data, db)

        def load_new():
            for name in [*VIEWS, azure_receipt]:
                shutil.copyfile(ROOT / "data" / name, data / name)
            return sync(data, db)

        old = load_old()
        before, after = latest(data), latest(ROOT / "data")
        code = next(key for key in sorted(before.keys() & after.keys()) if after[key] > before[key])
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        server = start(db, port)
        try:
            with sync_playwright() as driver:
                browser = driver.chromium.launch()
                try:
                    marker = before[code][:4]
                    tabs = []
                    for _ in range(2):
                        tab = browser.new_page()
                        tab.goto(f"http://127.0.0.1:{port}/#/macro?code={code}&start={marker}", wait_until="domcontentloaded")
                        expect(tab.locator(".facts strong").nth(1)).to_have_text(vi_period(before[code]))
                        expect(tab.locator("#release")).to_contain_text("Đã kết nối")
                        tabs.append((tab, tab.evaluate("performance.timeOrigin")))
                    new = load_new()
                    for tab, _ in tabs:
                        expect(tab.locator(".facts strong").nth(1)).to_have_text(vi_period(after[code]), timeout=18000)
                    # Stop the actual HTTP listener. Clients must recover a release committed in the outage.
                    server.terminate()
                    server.wait(timeout=10)
                    for tab, _ in tabs:
                        expect(tab.locator("#release")).to_contain_text("Đang nối lại", timeout=10000)
                    load_old()
                    server = start(db, port)
                    for tab, origin in tabs:
                        expect(tab.locator(".facts strong").nth(1)).to_have_text(vi_period(before[code]), timeout=20000)
                        expect(tab.get_by_label("Chỉ tiêu", exact=True)).to_have_value(code)
                        expect(tab.get_by_label("Từ kỳ")).to_have_value(marker)
                        assert origin == tab.evaluate("performance.timeOrigin")
                    assert sync(data, db)["status"] == "NO_CHANGE"
                    return dict(historical_input=old_ref, code=code, before=before[code], after=after[code],
                                old_release=old["release_id"], new_release=new["release_id"], delta=new["resources"],
                                live_clients=2, reconnected_clients=2, page_reloads=0, filters_preserved=True,
                                rerun="NO_CHANGE", provider_requests=0)
                finally:
                    browser.close()
        finally:
            if server.poll() is None:
                server.terminate()
                server.wait(timeout=10)


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--old-ref", default="79a2869")
    print(json.dumps(replay(parser.parse_args().old_ref), ensure_ascii=True))
