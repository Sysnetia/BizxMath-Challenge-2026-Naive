"""Exercise a running local platform against its own released database, without provider requests."""
import argparse
import json
from playwright.sync_api import expect, sync_playwright


def smoke(base_url):
    with sync_playwright() as driver:
        browser = driver.chromium.launch()
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 900})
            faults = []
            page.on("pageerror", lambda error: faults.append(str(error)))

            def ready():
                expect(page.locator("#results")).to_have_attribute("aria-busy", "false")
                expect(page.locator("#results .error")).to_have_count(0)

            def navigate(route):
                page.goto(f"{base_url}/#/{route}", wait_until="domcontentloaded")
                page.wait_for_function("document.querySelector('nav a[aria-current=page]')?.hash === location.hash.split('?')[0]")
                ready()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth+1"), f"Page overflows viewport: {route}"

            navigate("macro")
            assert page.locator("html").get_attribute("lang")=="vi"
            sample = page.evaluate("""async () => {
                const {periodLabel, periodFilter, fmt, amount, numberFilter, fold}=await import('/assets/locale.js');
                return [
                    periodLabel('2026-12-03T18:00:00Z'), periodLabel('2026-Q3'), periodLabel('2026-07'),
                    periodFilter('Quý III/2026'), periodFilter('31/02/2026'), periodFilter('29/02/2024'),
                    amount(12.35,'%'), fmt(1250.5), numberFilter('1.250,50'), numberFilter('1.25,50'),
                    amount(null,'%'), fold('Định giá')===fold('dinh gia')
                ];
            }""")
            assert sample == ["04/12/2026","Quý III/2026","07/2026","2026-Q3",None,"2024-02-29",
                              "12,35%","1.250,5","1250.50",None,"—",True],sample
            codes = page.locator('select[name="code"] option')
            assert codes.count() > 1, "No released indicators"
            # Take an actual published code, and compare with the API record for that code.
            benchmark_code = "cpi_growth_mom_nsa_m"
            page.get_by_label("Chỉ tiêu",exact=True).select_option(benchmark_code)
            page.get_by_role("button",name="Áp dụng").click()
            api_row = page.request.get(f"{base_url}/api/v1/observations", params={"code": benchmark_code, "limit": 1}).json()["items"][0]
            month = api_row["period"][5:7] + "/" + api_row["period"][:4]
            expect(page.locator("tbody tr").first).to_contain_text(month)
            expect(page.locator("tbody tr").first).to_contain_text("%")
            expected_number = page.evaluate("(n) => new Intl.NumberFormat('vi-VN',{maximumFractionDigits:6}).format(n)", api_row["value"])
            expect(page.locator("tbody tr").first.get_by_role("cell").nth(1)).to_have_text(expected_number)
            chart = page.locator("section").filter(has=page.get_by_role("heading",name="Diễn biến theo kỳ"))
            chart.locator(".indicator-info summary").click()
            expect(chart.locator(".definition-body")).to_contain_text("Công thức tính")
            expect(chart.locator(".definition-body dd").nth(1)).not_to_have_text("Theo công bố của nguồn")
            glossary = page.locator(".glossary")
            glossary.locator("summary").first.click()
            glossary.get_by_role("searchbox").fill("chi so gia tieu dung")
            matched = glossary.locator(".indicator-info").count()
            assert matched > 0
            glossary.get_by_role("searchbox").fill("chỉ số giá tiêu dùng")
            assert glossary.locator(".indicator-info").count() == matched
            glossary.locator("summary").first.click()
            expect(page.locator("svg[role=img]").first).to_be_visible()
            page.get_by_label("Từ kỳ").fill("2500")
            page.get_by_role("button", name="Áp dụng").click()
            expect(page.locator("#results")).to_contain_text("Không có quan sát")
            page.get_by_label("Từ kỳ").fill("")
            page.get_by_role("button", name="Áp dụng").click()
            expect(page.locator("tbody tr").first).to_be_visible()
            navigate("industry")
            expect(page.locator("#results")).to_contain_text("Chỉ tiêu đại diện mẫu 27 ngân hàng")
            expect(page.locator("#results")).to_contain_text("Thống kê toàn hệ thống")
            indicators = page.request.get(base_url+"/api/v1/indicators?limit=500").json()["items"]
            assert {r["code"] for r in indicators if r["scope"]=="banking_system"} == set(page.locator("select[name=code] option").evaluate_all("(xs)=>xs.map(x=>x.value)"))

            navigate("screener")
            boxes = page.locator('input[name="pick"]')
            assert boxes.count() == 27, boxes.count()
            metrics = page.locator("select[name=metric] option").evaluate_all("(xs)=>xs.map(x=>x.value)")
            assert "roe" in metrics and not {"nim","car"}.intersection(metrics)
            page.get_by_label("Ngưỡng tối thiểu").fill("12,35")
            page.get_by_role("button", name="Áp dụng").click()
            expect(page.locator("#results")).to_contain_text("Không có ngân hàng")
            assert "min=12.35" in page.url
            page.get_by_label("Ngưỡng tối thiểu").fill("")
            page.get_by_role("button", name="Áp dụng").click()
            ready()
            picked = [boxes.nth(i).get_attribute("value") for i in range(2)]
            for i in range(2):
                boxes.nth(i).check()
            page.get_by_role("button", name="Áp dụng").click()
            compare = page.locator("section").filter(has=page.get_by_role("heading", name="So sánh ·", exact=False))
            for symbol in picked:
                expect(compare.get_by_role("cell", name=symbol, exact=True)).to_be_visible()
            page.get_by_label("Tìm ngân hàng").fill(picked[0])
            page.get_by_role("button", name="Áp dụng").click()
            bank_link = page.locator("tbody tr a").first
            expect(bank_link).to_have_text(picked[0])
            bank_link.click()
            expect(page.get_by_label("Ngân hàng", exact=True)).to_have_value(picked[0])
            ready()
            expect(page.get_by_role("heading", name="Định giá theo kỳ")).to_be_visible()
            page.get_by_label("Khoảng lịch sử").select_option("3")
            page.get_by_role("button", name="Áp dụng").click()
            ready()
            navigate("reports")
            expect(page.locator("tbody tr").first).to_be_visible()
            page.get_by_label("Tìm tiêu đề, đơn vị").fill("zz-no-matching-document")
            page.get_by_role("button", name="Áp dụng").click()
            expect(page.locator("#results")).to_contain_text("Không có tài liệu")
            page.set_viewport_size({"width": 390, "height": 844})
            expect(page.get_by_role("button", name="Áp dụng")).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth+1")
            # Exercise actual network failure in a fresh browser context; no fabricated API success.
            offline = browser.new_page()
            offline.route("**/api/v1/indicators?**", lambda route: route.abort())
            offline.goto(f"{base_url}/#/macro", wait_until="domcontentloaded")
            expect(offline.get_by_role("alert").last).to_contain_text("Chưa thể nạp")
            offline.unroute("**/api/v1/indicators?**")
            offline.get_by_role("button",name="Thử lại").click()
            expect(offline.locator("tbody tr").first).to_be_visible()
            offline.close()
            assert not faults, faults
            return {"tested_pages": 5, "compared_symbols": picked, "matched_api_code": benchmark_code,
                    "matched_reference_period": api_row["period"], "mobile_width": 390,
                    "vi_date_and_value": True, "accent_insensitive_glossary": True, "seven_benchmark_scope": True,
                    "filter_empty_state": True, "connection_recovery": True, "javascript_errors": faults}
        finally:
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8765")
    print(json.dumps(smoke(parser.parse_args().url.rstrip("/")), ensure_ascii=False))
