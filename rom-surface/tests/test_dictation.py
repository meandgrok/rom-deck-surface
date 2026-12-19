#!/usr/bin/env python3
"""dictation: settings, the signed remote door, and client fallback to the local engine (fake engine, temp dirs)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import dictation  # noqa: E402
import updater  # noqa: E402

WAV = b"RIFF" + b"\0" * 60


class FakeEngine(BaseHTTPRequestHandler):
    def log_message(self, *a: object) -> None:
        pass

    def do_GET(self) -> None:
        self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"ok")

    def do_POST(self) -> None:
        n = int(self.headers.get("Content-Length") or 0); self.rfile.read(n)
        raw = json.dumps({"text": " hello from the fake engine\n"}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)


def serve(handler: type) -> ThreadingHTTPServer:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


class Settings(unittest.TestCase):
    def test_missing_file_is_off(self) -> None:
        self.assertEqual(dictation.settings(Path(tempfile.mkdtemp()) / "none.yaml")["role"], "off")

    def test_flat_yaml(self) -> None:
        p = Path(tempfile.mkdtemp()) / "d.yaml"
        p.write_text("# c\nrole: client\nmodel: base.en\nserver_url: http://10.0.0.9:43177  # cs9\nbogus: x\n", encoding="utf-8")
        s = dictation.settings(p)
        self.assertEqual((s["role"], s["model"], s["server_url"]), ("client", "base.en", "http://10.0.0.9:43177"))
        self.assertNotIn("bogus", s)
        p.write_text("role: boss\n", encoding="utf-8")
        self.assertEqual(dictation.settings(p)["role"], "off")

    def test_model_path(self) -> None:
        self.assertEqual(dictation.model_path({"model": "large-v3-turbo-q5_0"}).name, "ggml-large-v3-turbo-q5_0.bin")


class Signing(unittest.TestCase):
    def test_round_trip_and_tamper(self) -> None:
        h = dictation.signed_headers("pw", "/api/dictate", WAV)
        self.assertTrue(dictation.check_sig("pw", h, "/api/dictate", WAV))
        self.assertFalse(dictation.check_sig("pw", h, "/api/dictate", WAV + b"x"))
        self.assertFalse(dictation.check_sig("other", h, "/api/dictate", WAV))
        self.assertFalse(dictation.check_sig("", h, "/api/dictate", WAV))
        old = {"X-Dictate-Ts": str(int(time.time()) - 1000)}
        old["X-Dictate-Sig"] = updater.sign("pw", old["X-Dictate-Ts"], dictation._sig_path("/api/dictate", WAV))
        self.assertFalse(dictation.check_sig("pw", old, "/api/dictate", WAV))


class Flow(unittest.TestCase):
    def setUp(self) -> None:
        self.eng = serve(FakeEngine)
        self.port = self.eng.server_address[1]

    def tearDown(self) -> None:
        self.eng.shutdown()

    def s(self, **kw: str) -> dict[str, str]:
        s = dict(dictation.DEFAULTS, role="client", model="base.en", engine_port=str(self.port))
        s.update(kw)
        return s

    def test_client_falls_back_when_server_unreachable(self) -> None:
        t0 = time.time()
        out = dictation.transcribe(self.s(server_url="http://127.0.0.1:9", probe_timeout_ms="300"), WAV)
        self.assertEqual((out["where"], out["text"]), ("local", "hello from the fake engine"))
        self.assertLess(time.time() - t0, 3)

    def test_client_uses_signed_server(self) -> None:
        seen: dict[str, bool] = {}

        class Remote(BaseHTTPRequestHandler):
            def log_message(self, *a: object) -> None:
                pass

            def _go(self) -> None:
                path = self.path
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n else b""
                seen[path] = dictation.check_sig("pw", self.headers, path, body)
                raw = json.dumps({"ok": True, "ready": True, "text": "from cs9", "model": "big"}).encode()
                self.send_response(200); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
            do_GET = do_POST = _go

        r = serve(Remote)
        try:
            with mock.patch.object(updater, "settings", return_value={"pass": "pw"}):
                out = dictation.transcribe(self.s(server_url=f"http://127.0.0.1:{r.server_address[1]}"), WAV)
        finally:
            r.shutdown()
        self.assertEqual((out["where"], out["text"]), ("server", "from cs9"))
        self.assertEqual(seen, {"/api/dictate/ping": True, "/api/dictate": True})


class RemoteDoor(unittest.TestCase):
    def call(self, role: str, addr: str, headers: dict[str, str], body: bytes = b"", method: str = "GET",
             path: str = "/api/dictate/ping") -> int:
        sent: dict[str, int] = {}

        class H:
            command = method
            client_address = (addr, 1)

            def __init__(self) -> None:
                self.headers = dict(headers, **({"Content-Length": str(len(body))} if body else {}))
                import io
                self.rfile = io.BytesIO(body)
                self.wfile = io.BytesIO()

            def send_response(self, c: int) -> None:
                sent["c"] = c

            def send_header(self, *a: object) -> None:
                pass

            def end_headers(self) -> None:
                pass

        with mock.patch.object(dictation, "settings", return_value=dict(dictation.DEFAULTS, role=role, engine_port="9")), \
             mock.patch.object(updater, "settings", return_value={"pass": "pw"}), mock.patch("time.sleep"):
            dictation.handle_remote(H(), path)
        return sent["c"]

    def test_only_server_role(self) -> None:
        self.assertEqual(self.call("client", "192.168.1.5", dictation.signed_headers("pw", "/api/dictate/ping")), 404)

    def test_unsigned_or_wrong_is_locked(self) -> None:
        self.assertEqual(self.call("server", "192.168.1.5", {}), 401)
        self.assertEqual(self.call("server", "192.168.1.5", dictation.signed_headers("nope", "/api/dictate/ping")), 401)

    def test_outside_home_network_refused(self) -> None:
        self.assertEqual(self.call("server", "8.8.8.8", dictation.signed_headers("pw", "/api/dictate/ping")), 403)

    def test_signed_ping_ok(self) -> None:
        self.assertEqual(self.call("server", "192.168.1.5", dictation.signed_headers("pw", "/api/dictate/ping")), 200)


class CodeFeed(unittest.TestCase):
    def test_dictation_engine_and_settings_never_ship(self) -> None:
        self.assertFalse(updater.code_path_ok("Maker_CC/ROM_DECK/rom-surface/dictation.local.yaml"))
        self.assertFalse(updater.code_path_ok("Maker_CC/ROM_DECK/rom-surface/dictation/models/ggml-base.en.bin"))
        self.assertTrue(updater.code_path_ok("Maker_CC/ROM_DECK/rom-surface/dictation.py"))


if __name__ == "__main__":
    unittest.main()
