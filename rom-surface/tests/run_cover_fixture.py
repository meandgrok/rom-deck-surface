"""Loopback-only fixture: delayed CSS vs cover lift. Never binds 0.0.0.0."""
from __future__ import annotations
import json, os, socket, subprocess, sys, threading, time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROM = HERE.parent / "rom"
EDGE = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
RESULT = {"payload": None}

class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return

    def _send(self, code, body, ctype):
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path in ("/", "/cover-fixture.html"):
            self._send(200, (HERE / "cover-fixture.html").read_bytes(), "text/html; charset=utf-8")
            return
        if path == "/mindset-cover.js" or path.startswith("/mindset-cover.js"):
            self._send(200, (ROM / "mindset-cover.js").read_bytes(), "text/javascript; charset=utf-8")
            return
        if path == "/late.css" or path.startswith("/late.css"):
            time.sleep(0.40)
            self._send(200, (HERE / "late.css").read_bytes(), "text/css")
            return
        if path == "/blank.html":
            self._send(200, (HERE / "blank.html").read_bytes(), "text/html; charset=utf-8")
            return
        self._send(404, "no", "text/plain")

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if path != "/done":
            self._send(404, "no", "text/plain")
            return
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b"{}"
        try:
            RESULT["payload"] = json.loads(raw.decode("utf-8"))
        except Exception as e:
            RESULT["payload"] = {"error": str(e), "raw": raw.decode("utf-8", "replace")}
        self._send(200, "ok", "text/plain")

def main():
    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    profile = Path(os.environ.get("TEMP", ".") ) / f"srf-cover-edge-{port}"
    profile.mkdir(parents=True, exist_ok=True)
    url = f"http://127.0.0.1:{port}/cover-fixture.html"
    cmd = [
        str(EDGE),
        "--headless=new",
        "--disable-gpu",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-extensions",
        f"--user-data-dir={profile}",
        url,
    ]
    print("FIXTURE", url, flush=True)
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.time() + 15
        while RESULT["payload"] is None and time.time() < deadline:
            time.sleep(0.05)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except Exception:
            proc.kill()
        httpd.shutdown()
    payload = RESULT["payload"]
    if not payload:
        print("FAIL: no /done payload from the fixture")
        return 2
    print(json.dumps(payload, indent=2))
    css = payload.get("cssLoaded")
    hid = payload.get("coverHidden")
    if css is None:
        print("FAIL: late CSS never loaded")
        return 3
    if hid is None:
        print("FAIL: cover never lifted")
        return 4
    if hid <= css:
        print(f"FAIL: cover lifted at {hid}ms before or with CSS at {css}ms")
        return 5
    if hid < css + 200:
        print(f"FAIL: cover lifted only {hid-css}ms after CSS (want quiet period)")
        return 6
    print(f"OK: CSS at {css}ms, cover lifted at {hid}ms (delta {hid-css}ms)")
    return 0

if __name__ == "__main__":
    sys.exit(main())
