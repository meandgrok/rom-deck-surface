"""livesheet: the launcher's sheet-save counter (/skins/rev, /skins/current "rev", POST /skins/reload).
Scratch only: an in-process server on a free loopback port; the Surface lookup is pointed at a dead port.
Run: python -m unittest discover -s Maker_CC/ROM_DECK/rom-launcher/tests"""
from __future__ import annotations

import importlib.util
import json
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "prod" / "launch_sys" / "server.py"
spec = importlib.util.spec_from_file_location("launch_server_under_test", SRC)
L = importlib.util.module_from_spec(spec)
spec.loader.exec_module(L)


def call(port: int, path: str, body: bytes | None = None):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=body, method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


class SkinRev(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._port_fn = L._surface_port
        L._surface_port = lambda: 9  # nothing listens: /skins/current answers from the launcher
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), L.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        L._surface_port = cls._port_fn

    def test_reload_bumps_counter_everywhere(self):
        st, a = call(self.port, "/skins/rev")
        self.assertEqual(st, 200)
        st, cur = call(self.port, "/skins/current")
        self.assertEqual((st, cur.get("rev")), (200, a["rev"]))
        st, b = call(self.port, "/skins/reload", b"{}")
        self.assertEqual(st, 200)
        self.assertTrue(b["ok"] and b["rev"] > a["rev"])
        st, c = call(self.port, "/skins/rev")
        self.assertEqual(c["rev"], b["rev"])
        st, cur = call(self.port, "/skins/current")
        self.assertEqual(cur["rev"], b["rev"])
        st, d = call(self.port, "/skins/reload", b"{}")
        self.assertGreater(d["rev"], b["rev"])

    def test_reload_is_local_only(self):
        before = L._SKIN_REV["n"]
        h = L.Handler.__new__(L.Handler)
        sent = {}
        h.client_address = ("192.168.1.20", 5555)
        h.path = "/skins/reload"
        h.headers = {"Content-Length": "0"}
        h._read_json = lambda: {}
        h._json = lambda code, obj: sent.update(code=code, obj=obj)
        L.Handler.do_POST(h)
        self.assertEqual(sent["code"], 403)
        self.assertEqual(L._SKIN_REV["n"], before)


if __name__ == "__main__":
    unittest.main()
