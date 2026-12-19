"""sleep-fix: POST /api/surface/start on the launcher starts Surface through rom_restart.restart() only when it is
down, never touches a port something still holds, and answers CORS for the Surface page's own origin only.
Scratch only: an in-process launcher on a free loopback port; rom_restart is a stand-in, nothing is started."""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import threading
import types
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "prod" / "launch_sys" / "server.py"
spec = importlib.util.spec_from_file_location("launch_server_surface_start", SRC)
L = importlib.util.module_from_spec(spec)
spec.loader.exec_module(L)


class FakeRestart(types.ModuleType):
    def __init__(self):
        super().__init__("rom_restart")
        self.calls, self.held = [], set()

    def listeners(self, port):
        return set(self.held)

    def restart(self, port, spawn, cwd, health=None, title="rom", env=None, **kw):
        self.calls.append({"port": port, "spawn": spawn, "cwd": cwd, "health": health, "env": env})
        return {"ok": True, "new_pid": 4242, "old_pids": [], "message": "", "proc": object()}


def scratch_surface(port: int) -> Path:
    d = Path(tempfile.mkdtemp()) / "rom-surface"
    d.mkdir()
    (d / "config.json").write_text(json.dumps({"port": port}), encoding="utf-8")
    return d


class SurfaceStart(unittest.TestCase):
    def setUp(self):
        self.fake = FakeRestart()
        self._mod = sys.modules.get("rom_restart")
        sys.modules["rom_restart"] = self.fake

    def tearDown(self):
        if self._mod is not None:
            sys.modules["rom_restart"] = self._mod
        else:
            sys.modules.pop("rom_restart", None)

    def test_recipe_reads_port_and_runs_server_py(self):
        root = scratch_surface(53177)
        rec = L.surface_recipe(root)
        self.assertEqual(rec["port"], 53177)
        self.assertEqual(rec["spawn"][1:], ["server.py"])
        self.assertEqual(rec["health"], "http://127.0.0.1:53177/api/health")
        (root / "config.local.json").write_text(json.dumps({"port": 53178}), encoding="utf-8")
        self.assertEqual(L.surface_recipe(root)["port"], 53178)

    def test_already_up_does_nothing(self):
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), L.Handler)  # anything answering /api/health counts as up
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            res = L.surface_start(scratch_surface(httpd.server_address[1]))
        finally:
            httpd.shutdown()
        self.assertTrue(res["already"], res)
        self.assertEqual(self.fake.calls, [])

    def test_down_starts_through_rom_restart_without_surface_env(self):
        os.environ["SURFACE_DATA_DIR"] = "/nowhere"
        try:
            res = L.surface_start(scratch_surface(9))
        finally:
            os.environ.pop("SURFACE_DATA_DIR", None)
        self.assertTrue(res["ok"], res)
        self.assertNotIn("proc", res)
        self.assertEqual(len(self.fake.calls), 1)
        call = self.fake.calls[0]
        self.assertEqual(call["port"], 9)
        self.assertFalse([k for k in call["env"] if k.startswith("SURFACE_")])

    def test_held_port_is_left_alone(self):
        self.fake.held = {777}
        res = L.surface_start(scratch_surface(9))
        self.assertFalse(res["ok"])
        self.assertEqual(res["held_by"], [777])
        self.assertEqual(self.fake.calls, [])

    def test_http_cors_only_for_the_surface_origin(self):
        orig = L.surface_start
        L.surface_start = lambda root=None: {"ok": True, "already": True}
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), L.Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        port = httpd.server_address[1]
        own = f"http://127.0.0.1:{L.surface_recipe()['port']}"
        try:
            for origin, want in ((own, own), ("http://evil.example", None), ("http://localhost:43177", None)):
                req = urllib.request.Request(f"http://127.0.0.1:{port}/api/surface/start", data=b"{}", method="POST",
                                             headers={"Content-Type": "text/plain", "Origin": origin})
                with urllib.request.urlopen(req, timeout=5) as r:
                    self.assertEqual(r.status, 200)
                    self.assertEqual(r.headers.get("Access-Control-Allow-Origin"), want, origin)
                    self.assertTrue(json.loads(r.read())["ok"])
        finally:
            httpd.shutdown()
            L.surface_start = orig


if __name__ == "__main__":
    unittest.main()
