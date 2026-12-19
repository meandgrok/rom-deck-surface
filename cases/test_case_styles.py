"""Case styles: wilt thresholds, pack list, and ROM CAT persistence on scratch data."""

from __future__ import annotations

import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from http.client import HTTPConnection
from pathlib import Path

HERE = Path(__file__).resolve().parent
# Allow running from the work dir or from ROM_DECK/cases
for candidate in (HERE, HERE / "cases"):
    if (candidate / "fitlib.py").is_file():
        sys.path.insert(0, str(candidate))
        break

import fitlib  # noqa: E402


def _packs() -> Path:
    env = os.environ.get("ROMFIT_PACKS", "").strip()
    if env and Path(env).is_dir():
        return Path(env)
    for p in (
        HERE,
        HERE.parent / "cases",
    ):
        if (p / "BASICS.romfit" / "romfit.manifest").is_file():
            return p
    raise FileNotFoundError("BASICS.romfit not found")


class WiltTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 13, 12, 0, 0)

    def test_missing_last_used_is_healthy_fresh(self):
        self.assertEqual(fitlib.wilt_stage(None, now=self.now), "fresh")
        self.assertEqual(fitlib.wilt_stage("", now=self.now), "fresh")
        self.assertEqual(fitlib.wilt_stage("not-a-date", now=self.now), "fresh")

    def test_thresholds(self):
        def ago(days, hours=0):
            return (self.now - timedelta(days=days, hours=hours)).isoformat()

        self.assertEqual(fitlib.wilt_stage(ago(0), now=self.now, warm=True), "bloom")
        self.assertEqual(fitlib.wilt_stage(ago(0, 2), now=self.now), "fresh")
        self.assertEqual(fitlib.wilt_stage(ago(2, 23), now=self.now), "fresh")
        self.assertEqual(fitlib.wilt_stage(ago(3), now=self.now), "droop")
        self.assertEqual(fitlib.wilt_stage(ago(6, 23), now=self.now), "droop")
        self.assertEqual(fitlib.wilt_stage(ago(7), now=self.now), "wilt")
        self.assertEqual(fitlib.wilt_stage(ago(13), now=self.now), "wilt")
        self.assertEqual(fitlib.wilt_stage(ago(14), now=self.now), "dry")
        self.assertEqual(fitlib.wilt_stage(ago(29), now=self.now), "dry")
        self.assertEqual(fitlib.wilt_stage(ago(30), now=self.now), "dormant")
        self.assertEqual(fitlib.wilt_stage(ago(400), now=self.now), "dormant")


class PackListTests(unittest.TestCase):
    def setUp(self):
        self.lib = fitlib.FitLib(_packs())

    def test_selectable_types(self):
        pub = self.lib.fit_public()
        self.assertTrue(pub["ok"])
        ids = set(pub["types"])
        for tid in ("classicboi", "julie", "cubie", "flowerpot", "icon"):
            self.assertIn(tid, ids, tid)
        self.assertEqual(pub["types"]["flowerpot"]["decay_default"], True)
        self.assertEqual(pub["types"]["cubie"]["decay_default"], False)
        self.assertEqual(pub["types"]["icon"]["decay_default"], False)
        self.assertIn("abujo", pub["glyphs"])
        self.assertTrue(pub["glyphs"]["abujo"].endswith("abujo.svg"))

    def test_fit_css_and_glyph(self):
        css = self.lib.fit_css(["icon", "flowerpot", "cubie"], ["cc.bsc/glossy", "cc.bsc/terracotta", "cc.bsc/vinyl"])
        self.assertIn(".rf-case.shell-icon", css)
        self.assertIn(".rf-case.shell-flowerpot", css)
        self.assertIn(".rf-case.shell-cubie", css)
        self.assertIn("/cases/cc.bsc/glyphs/abujo.svg", css)
        self.assertNotIn("127.0.0.1", css)

    def test_path_escape_rejected(self):
        self.assertIsNone(self.lib.pack_file("cc.bsc", "../romfit-load.js"))
        self.assertIsNone(self.lib.serve_get("/api/catalog"))


def _free_port() -> int:
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    return port


def _http(port, method, path, body=None):
    conn = HTTPConnection("127.0.0.1", port, timeout=8)
    headers = {"Content-Type": "application/json"} if body is not None else {}
    conn.request(method, path, body=json.dumps(body).encode() if body is not None else None, headers=headers)
    res = conn.getresponse()
    raw = res.read()
    conn.close()
    return res.status, raw


class ScratchCatalogTests(unittest.TestCase):
    """POST case_type on a temp catalog — never touches the live ROM CAT drawer."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="romcat-cases-test-"))
        self.cat = self.tmp / "catalog.json"
        self.cat.write_text(json.dumps({
            "schema": "rom-cat.v1",
            "house": "TEST",
            "sku": "test",
            "title": "scratch",
            "whisper": "",
            "producers": [{"id": "cc", "name": "CC"}],
            "roms": [{"id": "scratch-rom", "producer_id": "cc", "name": "Scratch",
                      "chip_code": "cc.scr", "status": "idea", "case_shell": "classicboi"}],
        }, indent=2) + "\n", encoding="utf-8")
        src = os.environ.get("ROMCAT_SYS", "").strip()
        candidates = [
            Path(src) if src else None,
        ]
        self.sys = next((p for p in candidates if p and (p / "server.py").is_file()), None)
        if self.sys is None:
            self.skipTest("ROM CAT server.py not available")
        self.port = _free_port()
        self._prev = {
            "ROMCAT_HOST": os.environ.get("ROMCAT_HOST"),
            "ROMCAT_PORT": os.environ.get("ROMCAT_PORT"),
            "ROMCAT_CATALOG": os.environ.get("ROMCAT_CATALOG"),
        }
        os.environ["ROMCAT_HOST"] = "127.0.0.1"
        os.environ["ROMCAT_PORT"] = str(self.port)
        os.environ["ROMCAT_CATALOG"] = str(self.cat)
        # Import a fresh server module from that tree
        sys.path.insert(0, str(self.sys))
        if "server" in sys.modules:
            del sys.modules["server"]
        import server as romcat_server  # noqa
        self.mod = romcat_server
        self.httpd = romcat_server.ThreadingHTTPServer(("127.0.0.1", self.port), romcat_server.Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        time.sleep(0.15)

    def tearDown(self):
        try:
            self.httpd.shutdown()
            self.httpd.server_close()
        except Exception:
            pass
        for k, v in self._prev.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        if "server" in sys.modules:
            del sys.modules["server"]
        if str(self.sys) in sys.path:
            sys.path.remove(str(self.sys))
        for child in self.tmp.rglob("*"):
            if child.is_file():
                child.unlink()
        self.tmp.rmdir()

    def test_save_and_clear_case_type(self):
        status, raw = _http(self.port, "GET", "/api/catalog")
        self.assertEqual(status, 200)
        doc = json.loads(raw)
        row = next(r for r in doc["roms"] if r["id"] == "scratch-rom")
        self.assertNotIn("case_type", row)

        status, raw = _http(self.port, "POST", "/api/rom", {
            "action": "upsert",
            "id": "scratch-rom",
            "producer_id": "cc",
            "name": "Scratch",
            "chip_code": "cc.scr",
            "status": "idea",
            "case_shell": "classicboi",
            "case_type": "flowerpot",
            "case_look": "cc.bsc/glazed",
            "case_decay": True,
        })
        self.assertEqual(status, 200, raw)
        doc = json.loads(raw)["catalog"]
        row = next(r for r in doc["roms"] if r["id"] == "scratch-rom")
        self.assertEqual(row["case_type"], "flowerpot")
        self.assertEqual(row["case_look"], "cc.bsc/glazed")
        self.assertIs(row["case_decay"], True)

        status, raw = _http(self.port, "POST", "/api/rom", {
            "action": "upsert",
            "id": "scratch-rom",
            "producer_id": "cc",
            "name": "Scratch",
            "chip_code": "cc.scr",
            "status": "idea",
            "case_shell": "classicboi",
            "case_type": "",
            "case_look": "",
            "case_decay": "",
        })
        self.assertEqual(status, 200, raw)
        row = next(r for r in json.loads(raw)["catalog"]["roms"] if r["id"] == "scratch-rom")
        self.assertNotIn("case_type", row)
        self.assertNotIn("case_look", row)
        saved = json.loads(self.cat.read_text(encoding="utf-8"))
        srow = next(r for r in saved["roms"] if r["id"] == "scratch-rom")
        self.assertNotIn("case_type", srow)

    def test_cases_list_from_romcat(self):
        status, raw = _http(self.port, "GET", "/cases/list")
        if status == 404:
            self.skipTest("ROM CAT does not serve /cases yet in this tree")
        self.assertEqual(status, 200, raw)
        pub = json.loads(raw)
        for tid in ("classicboi", "julie", "cubie", "flowerpot", "icon"):
            self.assertIn(tid, pub["types"])


if __name__ == "__main__":
    unittest.main()
