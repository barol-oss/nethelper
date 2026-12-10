"""Optional browser workflow check; runs against real routes with fake network services.

Install playwright and a Chromium browser, then run python tests/browser_smoke.py.
On Windows the installed Microsoft Edge is used, otherwise Playwright Chromium.
"""

import json
import os
import sys
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from test_workflows import WorkflowTest
from playwright.sync_api import sync_playwright, expect


def main():
    WorkflowTest.setUpClass()
    case = WorkflowTest("test_original_analysis_survives_recovery")
    case.setUp()
    try:
        with sync_playwright() as runtime, patch.object(case.main.requests, "get", return_value=Mock(
                status_code=200, json=lambda: {"ok": True, "datapaths": [1, 2]})):
            browser = runtime.chromium.launch(headless=True, **({"channel": "msedge"} if os.name == "nt" else {}))
            page = browser.new_page(viewport={"width": 1360, "height": 1000})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))

            def route_request(route):
                request = route.request
                if ":8080" in request.url:
                    route.fulfill(status=200, content_type="text/html", body="<p>Ryu test view</p>")
                    return
                response = case.client.request(request.method,
                    request.url.replace("http://nethelper.test", ""), content=request.post_data,
                    headers={"content-type": request.headers.get("content-type", "application/json")})
                if response.status_code >= 400:
                    print(request.url, response.status_code, response.text)
                route.fulfill(status=response.status_code, body=response.content,
                              content_type=response.headers.get("content-type", "application/json"))

            # Hold a real browser request open: initial network inspection must
            # not blank the selectors or disable history, and stale replies
            # must not overwrite a newer observed state.
            slow_page = browser.new_page()
            slow_page.on("pageerror", lambda error: errors.append(str(error)))
            stalled = []
            slow_page.route("http://nethelper.test/**", route_request)
            slow_page.route("http://nethelper.test/api/network/state", lambda route: stalled.append(route))
            slow_page.goto("http://nethelper.test/")
            expect(slow_page.locator("#faultLink option")).to_have_count(1)
            expect(slow_page.locator("#btnHistory")).to_be_enabled()
            expect(slow_page.locator("#btnToggle")).to_have_text("断开此链路")
            slow_page.wait_for_function("state.checkingNetwork === true")
            slow_page.locator("#btnHistory").click()
            expect(slow_page.locator("#historyPage")).to_contain_text("0 条")
            slow_page.evaluate("state.topologyRevision=(state.topologyRevision||0)+1; state.topo.links[0].status='down'; syncFaultMode()")
            response = case.client.get("/api/network/state")
            stalled[0].fulfill(status=200, content_type="application/json", body=response.content)
            slow_page.wait_for_function("state.checkingNetwork === false")
            expect(slow_page.locator("#btnToggle")).to_have_text("恢复此链路")
            # Shorten just this test's deadline rather than waiting 30 seconds.
            slow_page.evaluate("""() => {
                const originalApi=api;
                api=(path,options={})=>originalApi(path,{...options,timeoutMs:path==='/api/network/state'?100:options.timeoutMs});
            }""")
            slow_page.locator("#btnRefreshNetwork").click()
            expect(slow_page.locator("#msg")).to_contain_text("读取超时")
            expect(slow_page.locator("#btnHistory")).to_be_enabled()
            expect(slow_page.locator("#btnRefreshNetwork")).to_be_enabled()
            for route in stalled[1:]:
                route.abort()
            slow_page.close()

            page.route("http://nethelper.test/**", route_request)
            page.goto("http://nethelper.test/")
            expect(page.locator("#btnToggle")).to_have_text("断开此链路")
            expect(page.locator("#faultLink option")).to_have_count(1)
            expect(page.locator("#hostField")).to_be_hidden()
            expect(page.locator("#switchField")).to_be_hidden()
            page.locator("#btnToggle").click()
            expect(page.locator("#currentEvent")).to_contain_text("#1")
            expect(page.locator("#btnToggle")).to_have_text("恢复此链路")
            expect(page.locator("#targetStatus")).to_contain_text("已断开")
            expect(page.locator("#connectivity")).to_contain_text("100%")
            expect(page.locator("#analysisBox")).to_be_hidden()
            page.locator("#btnAnalyze").click()
            expect(page.locator("#faultType")).to_have_text("link_down")
            expect(page.locator("#sourceBadge")).to_contain_text("非大模型")
            expect(page.locator("#affectedDevices")).to_contain_text("s1")
            page.locator(".cmd button").first.click()
            expect(page.locator(".cmd button").first).to_have_text("已复制")
            page.locator("#feedbackComment").fill("Verified from observed port state")
            page.locator('[data-rating="helpful"]').click()
            expect(page.locator("#feedbackStatus")).to_contain_text("反馈已保存")
            page.locator("#btnAnalyze").click()
            expect(page.locator("#analysisVersion option")).to_have_count(2)
            page.locator("#analysisVersion").select_option(index=1)
            expect(page.locator("#feedbackComment")).to_have_value("Verified from observed port state")
            with page.expect_download() as download:
                page.locator("#btnExport").click()
            assert download.value.suggested_filename == "nethelper-event-1.json"
            page.locator("#btnToggle").click()
            expect(page.locator("#currentEvent")).to_contain_text("#2")
            expect(page.locator("#btnToggle")).to_have_text("断开此链路")
            expect(page.locator("#targetStatus")).to_contain_text("接口正常")
            expect(page.locator("#connectivity")).to_contain_text("2/2")
            expect(page.locator("#analysisBox")).to_be_hidden()
            page.locator("#btnObserve").click()
            expect(page.locator("#faultType")).to_have_text("normal")
            expect(page.locator("#currentEvent")).to_contain_text("#3")
            page.locator("#historyBody tr").last.click()
            expect(page.locator("#faultType")).to_have_text("link_down")
            expect(page.locator("#connectivity")).to_contain_text("2/2")
            expect(page.locator("#btnToggle")).to_have_text("断开此链路")
            page.locator("#snapshotDetails summary").click()
            expect(page.locator("#snapshotState")).to_contain_text("0/2")
            # Even after a full reload, the last saved faulty analysis must not
            # replace the current successful connectivity check.
            page.reload()
            expect(page.locator("#btnToggle")).to_have_text("断开此链路")
            expect(page.locator("#connectivity")).to_contain_text("2/2")
            case.topo["links"][0]["status"]="unknown"
            page.locator("#btnRefreshNetwork").click()
            expect(page.locator("#btnToggle")).to_have_text("状态未知，点击重新检测")
            before=case.control_post.call_count
            page.locator("#btnToggle").click()
            expect(page.locator("#btnToggle")).to_be_enabled()
            assert case.control_post.call_count==before
            case.topo["links"][0]["status"]="up"
            page.locator("#btnRefreshNetwork").click()
            expect(page.locator("#btnToggle")).to_have_text("断开此链路")
            page.locator("#faultMode").select_option("host")
            expect(page.locator("#btnToggle")).to_have_text("模拟主机不可达")
            page.locator("#btnToggle").click()
            expect(page.locator("#btnToggle")).to_have_text("恢复此主机")
            page.locator("#btnToggle").click()
            expect(page.locator("#btnToggle")).to_have_text("模拟主机不可达")
            page.locator("#faultMode").select_option("link")
            page.locator("#historyBody tr").last.click()
            expect(page.locator("#faultType")).to_have_text("link_down")
            expect(page.locator("#connectivity")).to_contain_text("2/2")
            expect(page.locator("#btnToggle")).to_have_text("断开此链路")
            # A real control HTTP error must reach the page, keep the current
            # down state, and allow successful recovery after the cause clears.
            page.locator("#btnToggle").click()
            expect(page.locator("#btnToggle")).to_have_text("恢复此链路")
            failed_response = case.main.requests.Response()
            failed_response.status_code = 500
            failed_response._content = b'{"ok":false,"error":"OVS s1/s1-eth2: permission denied"}'
            with patch.object(case.main, "control_post", case.actual_control_post), patch.object(
                    case.main.requests, "post", return_value=failed_response):
                page.locator("#btnToggle").click()
                expect(page.locator("#msg")).to_contain_text("OVS s1/s1-eth2: permission denied")
                expect(page.locator("#btnToggle")).to_have_text("恢复此链路")
                expect(page.locator("#eventStatus")).to_have_text("操作结果待核查")
                expect(page.locator("#rawJson")).to_contain_text("/link/up")
            expect(page.locator("#connectivity")).to_contain_text("100%")
            page.locator("#btnToggle").click()
            expect(page.locator("#btnToggle")).to_have_text("断开此链路")
            expect(page.locator("#connectivity")).to_contain_text("2/2")
            with patch.object(case.main, "operation_lock") as lock:
                lock.acquire.return_value = False
                page.locator("#btnToggle").click()
                expect(page.locator("#msg")).to_contain_text("另一项网络操作或检测正在进行")
                expect(page.locator("#btnToggle")).to_have_text("断开此链路")
                expect(page.locator("#connectivity")).to_contain_text("2/2")
            page.locator("#historyBody tr").last.click()
            expect(page.locator("#faultType")).to_have_text("link_down")
            expect(page.locator("#connectivity")).to_contain_text("2/2")
            output = Path(__file__).resolve().parent.parent / ".screenshots" / "analysis-review.png"
            output.parent.mkdir(exist_ok=True)
            page.screenshot(path=str(output), full_page=True)
            page.goto("http://nethelper.test/topology")
            expect(page.locator("#graph")).to_be_visible()
            page.goto("http://nethelper.test/logs")
            expect(page.locator("#logOutput")).to_contain_text("baseline")
            assert not errors, errors
            browser.close()
            print(json.dumps({"browser_workflows": "passed", "page_errors": errors,
                              "screenshot": str(output)}))
    finally:
        case.doCleanups()
        WorkflowTest.tearDownClass()


if __name__ == "__main__":
    main()
