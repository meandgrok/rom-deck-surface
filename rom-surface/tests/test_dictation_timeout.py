"""dictation: a CS9 that answers the ping but never returns the clip -> fall back to the local engine within remote_timeout_s."""
from __future__ import annotations
import json, sys, threading, time, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import dictation  # noqa: E402
from unittest import mock

WAV = b"RIFF\0\0\0\0WAVE" + b"\0" * 3200

class SlowRemote(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _go(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n: self.rfile.read(n)
        if self.command == "POST": time.sleep(8)
        raw = json.dumps({"ok": True, "ready": True, "text": "remote", "model": "big"}).encode()
        try:
            self.send_response(200); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
        except OSError: pass
    do_GET = do_POST = _go

class Engine(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"ok")
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0); self.rfile.read(n)
        raw = json.dumps({"text": " local"}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)

def serve(h):
    s = ThreadingHTTPServer(("127.0.0.1", 0), h); s.daemon_threads = True
    threading.Thread(target=s.serve_forever, daemon=True).start(); return s

class TimeoutFallback(unittest.TestCase):
    def test_slow_remote_falls_back_to_local(self):
        r, e = serve(SlowRemote), serve(Engine)
        try:
            s = dict(dictation.DEFAULTS, role="client", model="base.en", remote_timeout_s="2",
                     server_url=f"http://127.0.0.1:{r.server_address[1]}", engine_port=str(e.server_address[1]))
            import updater
            t0 = time.time()
            with mock.patch.object(updater, "settings", return_value={"pass": "pw"}):
                out = dictation.transcribe(s, WAV)
            dt = time.time() - t0
        finally:
            r.shutdown(); e.shutdown()
        self.assertEqual(out["where"], "local")
        self.assertLess(dt, 5, dt)

if __name__ == "__main__":
    unittest.main()
