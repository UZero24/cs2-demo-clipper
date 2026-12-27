"""Exercise the actual local editor HTTP endpoints with synthetic demo events."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import queue
import subprocess
import sys
import threading
import unittest
from urllib.request import urlopen, Request

PROJECT = Path(__file__).resolve().parents[1]
# CI need not install Windows-only game recording dependencies or share a real match.
# The real API, filtering, merge calculation and asset serving run unchanged.
START_SERVER = r"""
import sys
import time
from pathlib import Path
from types import SimpleNamespace

def no_record(*args, **kwargs):
    raise AssertionError("The preview must never start game recording")

sys.modules["recorder"] = SimpleNamespace(
    RECORDER=Path("runtime/csvg/not-installed.exe"), record_demo=no_record
)

import web_app

events = [
    {"tick": tick, "total_rounds_played": round_id,
     "attacker_identity": "1", "attacker_team_num": 2,
     "user_identity": str(tick), "user_team_num": 3,
     "weapon": "ak47", "headshot": True}
    for tick, round_id in [(640, 1), (832, 1), (1920, 3), (2240, 3)]
]
web_app.read_demo = lambda _: (events, {"Selected [1]": "1"})
original_preview = web_app.preview_selection

def delayed_preview(*args, **kwargs):
    time.sleep(0.25)
    return original_preview(*args, **kwargs)

web_app.preview_selection = delayed_preview
web_app.webbrowser.open = lambda _: None
web_app.serve()
"""


class WebPreviewApiTests(unittest.TestCase):
    def test_upload_preview_and_script_asset(self):
        process = subprocess.Popen(
            [sys.executable, "-B", "-c", START_SERVER],
            cwd=PROJECT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True,
        )
        lines = queue.Queue()
        reader = threading.Thread(target=lambda: lines.put(process.stdout.readline()), daemon=True)
        reader.start()
        try:
            started = lines.get(timeout=8).strip()
            self.assertTrue(started.startswith("CS2 editor: "), started)
            url = started.removeprefix("CS2 editor: ")
            with urlopen(url + "preview-queue.js", timeout=5) as response:
                self.assertEqual(200, response.status)
                self.assertIn("text/javascript", response.headers["Content-Type"])
            upload = Request(url + "demo", data=b"synthetic parser fixture", method="POST")
            with urlopen(upload, timeout=5) as response:
                self.assertEqual({"players": ["Selected [1]"]}, json.load(response))
            payload = {
                "player": "Selected [1]", "mode": "单回合特剪", "weapon": "全部枪械",
                "highlights": ["headshot"], "round": 1,
                "advanced": None, "counter": "击杀-死亡", "showLabel": False,
            }
            self.assertEqual({
                "events": 2, "clips": 1, "rounds": [1, 3],
                "selected_round": 1, "duration_seconds": 7.5,
                "segments": [{"start": 7.0, "end": 14.5}],
            }, self.preview(url, payload))
            payload["round"] = 3
            self.assertEqual({
                "events": 2, "clips": 2, "rounds": [1, 3],
                "selected_round": 3, "duration_seconds": 9.0,
                "segments": [{"start": 27.0, "end": 31.5}, {"start": 32.0, "end": 36.5}],
            }, self.preview(url, payload))
            # Preview is read-only. Two simultaneous previews must not turn
            # the shared upload/export busy flag into a transient 409.
            with ThreadPoolExecutor(max_workers=2) as executor:
                first = executor.submit(self.preview, url, {**payload, "round": 1})
                second = executor.submit(self.preview, url, {**payload, "round": 3})
                self.assertEqual(1, first.result(timeout=5)["selected_round"])
                self.assertEqual(3, second.result(timeout=5)["selected_round"])
            with urlopen(url + "status", timeout=5) as response:
                self.assertFalse(json.load(response)["busy"])
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
            reader.join(timeout=2)
            process.stdout.close()

    def preview(self, url, payload):
        request = Request(url + "preview", data=json.dumps(payload).encode(), method="POST")
        with urlopen(request, timeout=5) as response:
            return json.load(response)


if __name__ == "__main__":
    unittest.main()
