#!/usr/bin/env python3
"""Close guards, request-origin checks, tiling, and manual discovery for Drive."""
import http.client
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import test_drive as base
import drive_surface


class ManualPriorityTests(unittest.TestCase):
    def test_drive_manual_precedes_readme(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "README.md").write_text("# Drive it with Grok\n", encoding="utf-8")
            find = drive_surface._find_manual
            self.assertEqual(find(root, {})[1], "README.md")
            (root / "DRIVE.md").write_text("# Manual\n", encoding="utf-8")
            self.assertEqual(find(root, {})[1], "DRIVE.md")
            self.assertEqual(find(root, {"drive": {"manual": "README.md"}})[1], "DRIVE.md")
            (root / "DRIVE.md").unlink()
            nested = root / "prod" / "dbx_sys"
            nested.mkdir(parents=True)
            (nested / "DRIVE.md").write_text("# Nested manual\n", encoding="utf-8")
            man = {"spawn": ["python", "prod\\dbx_sys\\server.py"]}
            found = find(root, man)
            self.assertEqual(found[1], "DRIVE.md")
            self.assertEqual(Path(found[2]), (nested / "DRIVE.md").resolve())

    def test_readme_link_and_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "extra").mkdir()
            (root / "extra" / "DRIVE.md").write_text("# Extra\n", encoding="utf-8")
            (root / "README.md").write_text("Drive it with Grok: [manual](extra/DRIVE.md)\n", encoding="utf-8")
            self.assertEqual(drive_surface._find_manual(root, {})[1], "DRIVE.md")
            (root / "extra" / "DRIVE.md").unlink()
            self.assertEqual(drive_surface._find_manual(root, {})[1], "README.md")
            (root / "README.md").write_text("# Plain readme\n", encoding="utf-8")
            self.assertEqual(drive_surface._find_manual(root, {}), (False, None, None))


class DriveGuardHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base.DriveHttpAndCliTests.setUpClass()
        cls.b = base.DriveHttpAndCliTests

    @classmethod
    def tearDownClass(cls):
        cls.b.tearDownClass()

    def call(self, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.b.port, timeout=10)
        h = dict(headers or {})
        data = None
        if body is not None:
            data = json.dumps(body)
            h["Content-Type"] = "application/json"
        c.request("POST" if body is not None else "GET", path, body=data, headers=h)
        r = c.getresponse()
        out = json.loads(r.read().decode())
        c.close()
        return r.status, out

    def test_origin_and_host_checks(self):
        p = self.b.port
        allowed = [
            {},
            {"Origin": f"http://127.0.0.1:{p}"},
            {"Host": f"localhost:{p}", "Origin": f"http://localhost:{p}"},
            {"Host": f"[::1]:{p}", "Origin": f"http://[::1]:{p}"},
        ]
        denied = [
            {"Origin": "http://evil.example"},
            {"Origin": "http://192.168.1.50"},
            {"Origin": f"http://127.0.0.1:{p + 1}"},
            {"Origin": "http://localhost"},
            {"Origin": "null"},
            {"Origin": ""},
            {"Origin": f"https://127.0.0.1:{p}"},
            {"Origin": f"http://127.0.0.1.evil.example:{p}"},
            {"Host": "example.com"},
            {"Host": f"192.168.1.50:{p}"},
            {"Host": f"127.0.0.1:{p + 1}"},
            {"Sec-Fetch-Site": "cross-site"},
        ]
        for headers in allowed:
            with self.subTest(allowed=headers):
                self.assertEqual(self.call("/api/drive/status", headers=headers)[0], 200)
                self.assertEqual(self.call("/api/drive/op", {"action": "status"}, headers)[0], 200)
        before = json.loads((self.b.data_dir / "layout.json").read_text()) if (self.b.data_dir / "layout.json").exists() else {}
        for headers in denied:
            for path in ("/api/drive/status", "/api/drive/roms", "/api/drive/manual?rom=host"):
                with self.subTest(denied=headers, path=path):
                    self.assertEqual(self.call(path, headers=headers)[0], 403)
            for path in ("/api/drive/op", "/api/drive/say", "/api/drive/state", "/api/drive/dirty", "/api/drive/ack"):
                with self.subTest(denied=headers, path=path):
                    body = {"action": "open", "rom": "datBOX", "phrase": "open datBOX"}
                    self.assertEqual(self.call(path, body, headers)[0], 403)
        after = json.loads((self.b.data_dir / "layout.json").read_text()) if (self.b.data_dir / "layout.json").exists() else {}
        self.assertEqual(before, after)

    def test_dirty_reason_uses_live_document(self):
        self.call("/api/drive/op", {"action": "open", "rom": "roseDOC"})
        state = {"windows": {"cc.doc": {
            "name": "roseDOC", "item": "/papers/actual.rosedoc",
            "document_title": "The Actual Paper", "dirty": False,
            "dirty_reason": "caller text should be ignored",
        }}}
        self.call("/api/drive/state", state)
        code, entry = self.call("/api/drive/dirty", {"rom": "roseDOC", "dirty": True, "reason": "see other.rose"})
        self.assertEqual(code, 200)
        self.assertEqual(entry["source"], "caller")
        self.assertEqual(entry["caller_note"], "see other.rose")
        code, out = self.call("/api/drive/op", {"action": "close", "rom": "roseDOC"})
        self.assertEqual(code, 409)
        self.assertIn("roseDOC has unsaved edits in The Actual Paper", out["reason"])
        self.assertIn("[marked dirty by caller: see other.rose]", out["reason"])
        self.call("/api/drive/dirty", {"rom": "roseDOC", "dirty": False})
        self.assertEqual(self.call("/api/drive/op", {"action": "close", "rom": "roseDOC"})[0], 200)
        self.call("/api/drive/state", {"windows": {}})

    def desk(self, answer):
        """Connect a simulated desk page over SSE and answer one drive command."""
        ready = threading.Event()
        result = {}

        def run():
            c = http.client.HTTPConnection("127.0.0.1", self.b.port, timeout=10)
            try:
                c.request("GET", "/api/events")
                r = c.getresponse()
                while True:
                    line = r.readline()
                    if not line:
                        break
                    if line.startswith(b": hi"):
                        ready.set()
                    if line.startswith(b"data:"):
                        msg = json.loads(line[5:])
                        for op in msg.get("ops", []):
                            if op.get("t") == "drive" and op.get("action") == "close":
                                result["op"] = op
                                if answer is not None:
                                    self.call("/api/drive/ack", {"cmd_id": op["cmd_id"], **answer})
                                return
            finally:
                c.close()

        t = threading.Thread(target=run, daemon=True)
        t.start()
        self.assertTrue(ready.wait(5))
        return t, result

    def wait_disconnected(self, t):
        t.join(5)
        self.assertFalse(t.is_alive())

    def test_live_desk_refusal_and_success_are_returned(self):
        for answer, expected in [
            ({"ok": False, "refused": True, "unconfirmed": True, "reason": "can't confirm saved, pass --force"}, 409),
            ({"ok": False, "refused": True, "reason": "unsaved edits in Actual", "document_title": "Actual"}, 409),
            ({"ok": True}, 200),
        ]:
            with self.subTest(answer=answer):
                t, result = self.desk(answer)
                code, out = self.call("/api/drive/op", {"action": "close", "rom": "roseDOC"})
                self.assertEqual(code, expected, out)
                self.assertIn("deadline", result["op"])
                t.join(5)
                self.assertFalse(t.is_alive())
                time.sleep(.15)

    def test_no_answer_from_connected_desk_is_unconfirmed_not_refused(self):
        self.call("/api/drive/dirty", {"rom": "roseDOC", "dirty": True})
        t, _ = self.desk(None)
        try:
            code, out = self.call("/api/drive/op", {"action": "close", "rom": "roseDOC"})
            self.assertEqual(code, 504, out)
            self.assertFalse(out.get("refused", False))
            self.assertIn("Could not confirm the close", out["reason"])
            self.assertIn("drive status", out["reason"])
        finally:
            # Unblock the simulated stream with another command.
            self.call("/api/drive/op", {"action": "close", "rom": "roseDOC", "force": True})
            t.join(5)
            time.sleep(.15)

    def test_offline_tile_minimizes_background_without_closing(self):
        self.call("/api/drive/op", {"action": "open", "rom": "datBOX"})
        self.call("/api/drive/op", {"action": "open", "rom": "roseDOC"})
        # Tile needs two entries; sideCAB resolves to the built-in dock.
        code, out = self.call("/api/drive/op", {"action": "tile", "roms": ["roseDOC", "sideCAB"]})
        self.assertEqual(code, 200, out)
        layout = json.loads((self.b.data_dir / "layout.json").read_text())
        self.assertTrue(layout["windows"]["cc.dbx"]["open"])
        self.assertTrue(layout["windows"]["cc.dbx"]["min"])
        self.assertFalse(layout["windows"]["cc.doc"]["min"])
        self.call("/api/drive/op", {"action": "close", "rom": "datBOX", "force": True})
        self.call("/api/drive/op", {"action": "close", "rom": "roseDOC", "force": True})


class DriveFrontendGuardTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_frontend_close_decisions(self):
        script = Path(__file__).with_name("drive_close_harness.js")
        p = subprocess.run(["node", str(script)], capture_output=True, text=True, timeout=20)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)


if __name__ == "__main__":
    unittest.main()
