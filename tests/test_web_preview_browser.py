"""Optional end-to-end browser test using synthetic clip data and Chromium."""
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading
import time
import unittest

from app import ALL, HIGHLIGHTS, MODES, WEAPONS
from capture_settings import SIZES

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

CHROMIUM = os.environ.get("CS2_TEST_CHROMIUM")
PROJECT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sync_playwright and CHROMIUM, "需要可选 Playwright + Chromium")
class WebPreviewBrowserTests(unittest.TestCase):
    def test_latest_preview_wins_when_filters_change_quickly(self):
        active, peak = 0, 0
        requests = []
        condition = threading.Condition()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def send(self, content, content_type, status=200):
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)

            def reply(self, data, status=200):
                self.send(json.dumps(data).encode(), "application/json", status)

            def do_GET(self):
                files = {
                    "/": ("editor.html", "text/html; charset=utf-8"),
                    "/advanced.js": ("advanced.js", "text/javascript; charset=utf-8"),
                    "/preview-queue.js": ("preview-queue.js", "text/javascript; charset=utf-8"),
                    "/preview-frame.jpg": ("preview-frame.jpg", "image/jpeg"),
                }
                if self.path in files:
                    name, content_type = files[self.path]
                    self.send((PROJECT / name).read_bytes(), content_type)
                elif self.path == "/status":
                    self.reply({
                        "ready": True, "busy": False, "message": "", "download": False,
                        "players": ["Selected [1]"], "highlights": HIGHLIGHTS, "sizes": SIZES,
                        "modes": MODES, "weapons": [ALL, *WEAPONS],
                    })
                else:
                    self.send_error(404)

            def do_POST(self):
                nonlocal active, peak
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path != "/preview":
                    self.send_error(404)
                    return
                with condition:
                    active += 1
                    peak = max(peak, active)
                    requests.append(data["mode"])
                    overlap = active > 1
                    condition.notify_all()
                try:
                    if overlap:
                        self.reply({"error": "正在处理，请稍候。"}, 409)
                    else:
                        time.sleep(0.5)
                        final = data["mode"] == "击杀和死亡"
                        self.reply({
                            "events": 3 if final else 1,
                            "clips": 2 if final else 1,
                            "rounds": [], "selected_round": None,
                            "duration_seconds": 12 if final else 4.5,
                            "segments": ([{"start": 10, "end": 16}, {"start": 30, "end": 36}]
                                         if final else [{"start": 10, "end": 14.5}]),
                        })
                finally:
                    with condition:
                        active -= 1

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(
                    executable_path=CHROMIUM, headless=True, args=["--no-sandbox"]
                )
                try:
                    page = browser.new_page()
                    page.goto(f"http://127.0.0.1:{server.server_port}/")
                    page.wait_for_function("document.querySelector('#mode').options.length > 0")
                    with condition:
                        if not condition.wait_for(lambda: active == 1, timeout=3):
                            self.fail("初始预览请求未启动")
                    page.evaluate("""() => {
                        const select = document.querySelector('#mode');
                        for (const mode of ['全部死亡', '击杀和死亡']) {
                            select.value = mode;
                            select.dispatchEvent(new Event('change'));
                        }
                    }""")
                    page.wait_for_function(
                        "!document.querySelector('#export').disabled && "
                        "document.querySelector('#preview').textContent.includes('3 条')", timeout=3000
                    )
                    self.assertEqual(1, peak)
                    self.assertEqual("击杀和死亡", requests[-1])
                    self.assertEqual("00:12", page.locator("#estimatedDuration").inner_text())
                    self.assertEqual(2, page.locator("#segmentList li").count())
                finally:
                    browser.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
