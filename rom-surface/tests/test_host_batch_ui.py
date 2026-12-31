"""Desktop behavior in a real browser, on a scratch copy of the host."""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def scratch_host(tmp: Path) -> Path:
    dst = tmp / "host"
    dst.mkdir()
    ignore = shutil.ignore_patterns("__pycache__", "*.local", "data", "tests", "users", "connectors*.yaml")
    for name in ("rom-surface", "rom-launcher", "skins", "shell", "tools", ".mypi", "cases"):
        if (ROOT / name).is_dir():
            shutil.copytree(ROOT / name, dst / name, ignore=ignore)
    (dst / "roms").mkdir()
    return dst


def scratch_env(tmp: Path, host: Path) -> dict:
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("SURFACE_", "ROSEWOOD_", "DECK_", "MYPI_"))}
    lan = tmp / "lan.local"
    lan.write_text("SURFACE_LAN=off\n", encoding="utf-8")
    (tmp / "home").mkdir(exist_ok=True)
    env.update({
        "HOME": str(tmp / "home"),
        "PYTHONDONTWRITEBYTECODE": "1",
        "SURFACE_DATA_DIR": str(tmp / "data"),
        "SURFACE_USERS_DIR": str(tmp / "users"),
        "SURFACE_LAN_FILE": str(lan),
        "SURFACE_NO_WATCHDOG": "1",
        "DECK_HOST_ROMS": str(host / "roms"),
    })
    return env


@unittest.skipIf(sync_playwright is None, "Playwright is needed for desktop browser tests")
class DesktopBatch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="srf-host-batch-"))
        cls.addClassCleanup(shutil.rmtree, cls.tmp, True)
        cls.host = scratch_host(cls.tmp)
        for sku, name, width, height in (("cc.big", "bigTEST", 2400, 1800), ("cc.sml", "smallTEST", 400, 300)):
            d = cls.host / "roms" / name
            d.mkdir()
            (d / "rom.manifest").write_text(json.dumps({
                "id": sku, "sku": sku, "name": name, "version": "0.1.0",
                "launchable": True, "entry": "index.html", "width": width, "height": height,
            }), encoding="utf-8")
            (d / "index.html").write_text(f"<!doctype html><title>{name}</title><h1>{name}</h1>", encoding="utf-8")
        env = scratch_env(cls.tmp, cls.host)
        port = free_port()
        env["SURFACE_PORT"] = str(port)
        cls.base = f"http://127.0.0.1:{port}"
        log = (cls.tmp / "server.log").open("w")
        cls.addClassCleanup(log.close)
        proc = subprocess.Popen([sys.executable, str(cls.host / "rom-surface" / "server.py")],
                                cwd=str(cls.host), env=env, stdout=log, stderr=subprocess.STDOUT,
                                start_new_session=(os.name != "nt"))

        def stop():
            if os.name != "nt":
                import signal
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
            else:
                proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        cls.addClassCleanup(stop)
        deadline = time.time() + 20
        while True:
            try:
                if cls.http("/api/health")[0] == 200:
                    break
            except OSError:
                pass
            if proc.poll() is not None or time.time() > deadline:
                raise RuntimeError("scratch surface did not start")
            time.sleep(.1)

        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        try:
            cls.browser = pw.chromium.launch()
        except Exception:
            chrome = shutil.which("google-chrome") or shutil.which("chromium")
            if not chrome:
                cls.browser = None
            else:
                cls.browser = pw.chromium.launch(executable_path=chrome)
        if cls.browser is None:
            raise unittest.SkipTest("no Chromium browser available")
        cls.addClassCleanup(cls.browser.close)

    @classmethod
    def http(cls, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        r = urllib.request.Request(cls.base + path, data=data, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(r, timeout=20) as f:
                return f.status, json.loads(f.read().decode())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode() or "{}")

    def setUp(self):
        self.ctx = None
        self.addCleanup(self.close_context)

    def close_context(self):
        if self.ctx is not None:
            self.ctx.close()
            self.ctx = None

    def desk(self, windows=None, width=1440, height=900, cab=False):
        self.close_context()
        code, _ = self.http("/api/layout", {"windows": windows or {}, "settings": {"cabdock": {"side": "right", "open": cab, "pop": False}}})
        self.assertEqual(code, 200)
        self.ctx = self.browser.new_context(viewport={"width": width, "height": height})
        self.page = self.ctx.new_page()
        self.page.goto(self.base + "/")
        self.page.wait_for_function("() => window.RosewoodDesk && RosewoodDesk.layoutReady && RosewoodDesk.layoutReady()", timeout=15000)

    def drive(self, action, rom=None, **kw):
        body = {"action": action, "actor": "Grok", **kw}
        if rom:
            body["rom"] = rom
        code, res = self.http("/api/drive/op", body)
        self.assertEqual(code, 200, res)
        self.assertTrue(res.get("ok"), res)
        return res

    def wait(self, fn, message="condition", timeout=8):
        end = time.time() + timeout
        while time.time() < end:
            if fn():
                return
            self.page.wait_for_timeout(100)
        self.fail(f"timed out waiting for {message}")

    def windows(self):
        return self.page.evaluate("""() => Object.fromEntries(Object.entries(RosewoodDesk.wins).map(([id,w]) =>
            [id, {x:w.x, y:w.y, w:w.w, h:w.h, hidden:w.el.hidden}]))""")

    def status(self):
        return self.http("/api/drive/status")[1]

    def dock_on(self):
        return self.page.locator("#dockGrok").evaluate("e => e.classList.contains('is-on')")

    def test_drive_grokchat_open_close_status_and_dock(self):
        self.desk()
        roms = {r["id"]: r for r in self.http("/api/drive/roms")[1]["roms"]}
        self.assertEqual(roms["cc.grk"]["name"], "grokCHAT")
        self.assertTrue(roms["cc.grk"]["desk_window"])
        self.assertFalse(self.dock_on())

        self.drive("open", "grokCHAT")
        self.wait(lambda: "cc.grk" in self.windows(), "grokCHAT to open")
        self.wait(lambda: "cc.grk" in json.dumps(self.reported_status()), "grokCHAT in drive status")
        self.wait(self.dock_on, "dock running state after Drive open")

        self.drive("minimize", "grokCHAT")
        self.wait(lambda: not self.dock_on(), "dock off when minimized")
        self.drive("restore", "grokCHAT")
        self.wait(self.dock_on, "dock on when restored")

        self.drive("close", "grokCHAT")
        self.wait(lambda: "cc.grk" not in self.windows(), "grokCHAT to close")
        self.wait(lambda: "cc.grk" not in json.dumps(self.reported_status()), "grokCHAT gone from status")
        self.wait(lambda: not self.dock_on(), "dock off after close")

        self.page.locator("#dockGrok").click()
        self.wait(lambda: "cc.grk" in self.windows(), "grokCHAT from dock")
        self.wait(self.dock_on, "dock running state after dock open")
        self.assertNotIn("cc.grok", self.windows())

    def reported_status(self):
        return [w["id"] for w in self.status()["windows"]]

    def test_old_grok_layout_migrates(self):
        old = {"x": 80, "y": 70, "w": 540, "h": 360, "open": True}
        self.desk({"cc.grok": old})
        self.wait(lambda: "cc.grk" in self.windows(), "migrated grokCHAT")
        self.assertNotIn("cc.grok", self.windows())
        self.wait(self.dock_on, "dock running state after migration")
        def saved():
            w = self.http("/api/layout")[1]["windows"]
            return "cc.grok" not in w and w.get("cc.grk", {}).get("open")
        self.wait(saved, "saved migrated layout")

        self.desk({"cc.grok": dict(old, open=False)})
        self.page.wait_for_timeout(300)
        self.assertNotIn("cc.grok", self.windows())
        self.assertNotIn("cc.grk", self.windows())

        current = {"x": 120, "y": 90, "w": 480, "h": 500, "open": True}
        self.desk({"cc.grok": old, "cc.grk": current})
        self.wait(lambda: "cc.grk" in self.windows(), "existing grokCHAT")
        w = self.windows()
        self.assertEqual(list(w), ["cc.grk"])
        self.assertEqual((w["cc.grk"]["w"], w["cc.grk"]["h"]), (480, 500))

    def test_new_windows_fit_visible_desk(self):
        self.desk(width=1000, height=650, cab=True)
        self.drive("open", "bigTEST")
        self.drive("open", "smallTEST")
        wins = self.windows()
        big = wins["cc.big"]
        small = wins["cc.sml"]
        visible = self.page.evaluate("""() => {
          const v = RosewoodDesk.vp.getBoundingClientRect();
          const c = document.getElementById('cabdock');
          let right = v.right;
          if (c && !c.hidden) { const b = c.getBoundingClientRect(); if (b.width && b.left < right) right = b.left; }
          return {w: right-v.left, h: v.height};
        }""")
        self.assertLessEqual(big["w"], visible["w"])
        self.assertLessEqual(big["h"], visible["h"])
        self.assertEqual((small["w"], small["h"]), (400, 300))

        self.drive("open", "grokCHAT")
        g = self.windows()["cc.grk"]
        self.assertLessEqual(g["h"], 650)

        self.desk({"cc.big": {"x": 0, "y": 0, "w": 1100, "h": 700, "open": True}}, width=1000, height=650)
        self.page.wait_for_timeout(100)
        self.assertEqual((self.windows()["cc.big"]["w"], self.windows()["cc.big"]["h"]), (1100, 700))

    def test_tiles_respread_but_leave_dragged_window(self):
        self.desk()
        self.drive("open", "bigTEST")
        self.drive("open", "smallTEST")
        ids = list(self.windows())
        self.assertEqual(len(ids), 2)
        self.drive("tile", roms=ids)
        self.page.wait_for_timeout(250)
        before = self.windows()

        def toggle(selector):
            self.page.locator(selector).evaluate("e => e.click()")
            self.page.wait_for_timeout(400)

        toggle("#cabtab")
        opened = self.windows()
        for i in ids:
            self.assertLess(opened[i]["w"], before[i]["w"])
        toggle("#cabHide")
        self.assertEqual(self.windows(), before)

        first = ids[0]
        self.page.evaluate("id => RosewoodDesk.front(RosewoodDesk.wins[id])", first)
        box = self.page.locator(f'.srf-win[data-rom="{first}"] .rw-win-title').bounding_box()
        self.assertIsNotNone(box)
        x, y = box["x"] + 10, box["y"] + box["height"] / 2
        self.page.mouse.move(x, y)
        self.page.mouse.down()
        self.page.mouse.move(x + 60, y + 80, steps=8)
        self.page.mouse.up()
        self.page.wait_for_timeout(250)
        dragged = self.windows()
        self.assertNotEqual((dragged[first]["x"], dragged[first]["y"]), (before[first]["x"], before[first]["y"]))

        toggle("#cabtab")
        self.assertEqual(self.windows()[first], dragged[first])
        toggle("#cabHide")
        self.assertEqual(self.windows()[first], dragged[first])


class ProxyHostHeader(unittest.TestCase):
    def test_proxy_only_forwards_loopback_hosts(self):
        code = r"""
import http.client, json, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
sys.path.insert(0, sys.argv[1])
import server

hits = []
class Up(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        if self.command == "GET" and self.path == "/api/health":
            body = b'{"ok": true, "rom": "cc.test"}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        hits.append(self.command)
        body = b"rom ok"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    do_POST = do_GET

up = ThreadingHTTPServer(("127.0.0.1", 0), Up)
threading.Thread(target=up.serve_forever, daemon=True).start()
port = server.proxy_for(up.server_address[1], "cc.test")

def call(method, hosts):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.putrequest(method, "/", skip_host=True)
    for h in hosts:
        c.putheader("Host", h)
    if method == "POST":
        c.putheader("Content-Length", "0")
    c.endheaders()
    r = c.getresponse()
    body = r.read().decode()
    c.close()
    return r.status, body

out = {"allowed": [], "refused": []}
for method in ("GET", "POST"):
  for h in ("127.0.0.1", f"127.0.0.1:{port}", "localhost", f"LOCALHOST:{port}", f"[::1]:{port}"):
    out["allowed"].append(call(method, [h]))
before = len(hits)
for method in ("GET", "POST"):
  for hs in ([], ["example.com"], [f"example.com:{port}"], ["localhost.example.com"],
             ["192.0.2.10"], ["localhost:bad"], ["[::1"], ["localhost", "example.com"]):
    out["refused"].append(call(method, hs)[0])
out["forwarded_refused"] = len(hits) - before
print(json.dumps(out))
"""
        with tempfile.TemporaryDirectory(prefix="srf-proxy-host-") as td:
            tmp = Path(td)
            host = scratch_host(tmp)
            p = subprocess.run([sys.executable, "-c", code, str(host / "rom-surface")],
                               cwd=str(host), env=scratch_env(tmp, host),
                               capture_output=True, text=True, timeout=30)
            self.assertEqual(p.returncode, 0, p.stderr)
            out = json.loads(p.stdout.strip().splitlines()[-1])
        self.assertEqual(out["allowed"], [[200, "rom ok"]] * 10)
        self.assertEqual(out["refused"], [403] * 16)
        self.assertEqual(out["forwarded_refused"], 0)


if __name__ == "__main__":
    unittest.main()
