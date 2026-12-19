#!/usr/bin/env python3
"""HTTP tests for Surface accounts (acct-p1..p4) against a scratch Surface.

Starts rom-surface/server.py on a scratch port with temp data/, users/ and lan.local
(fake passphrase). Never reads or prints the real passphrase, never touches her
layouts, accounts or the machine-wide skins active.json. LAN-style requests go to
this PC's LAN address so the server sees a non-loopback client.
"""

from __future__ import annotations

import hashlib
import hmac
import http.client
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from urllib.parse import urlencode

HERE = Path(__file__).resolve().parent
SURFACE = HERE.parent
PORT = int(os.environ.get("SURFACE_TEST_PORT") or 43977)
FAKE_PASS = "scratch-" + secrets.token_hex(6)


def lan_ip() -> str | None:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.168.4.1", 9))
        ip = s.getsockname()[0]
        s.close()
        return None if ip.startswith("127.") else ip
    except OSError:
        return None


LAN = lan_ip()


def req(host: str, method: str, path: str, body: bytes | None = None, headers: dict[str, str] | None = None):
    c = http.client.HTTPConnection(host, PORT, timeout=30)
    try:
        c.request(method, path, body=body, headers=headers or {})
        r = c.getresponse()
        data = r.read()
        return r.status, r.getheaders(), data
    finally:
        c.close()


def cookies_from(headers) -> dict[str, str]:
    out = {}
    for k, v in headers:
        if k.lower() == "set-cookie":
            pair = v.split(";", 1)[0]
            if "=" in pair:
                n, val = pair.split("=", 1)
                out[n.strip()] = val.strip()
    return out


def jget(host, path, cookie=""):
    st, h, d = req(host, "GET", path, headers={"Cookie": cookie} if cookie else {})
    try:
        return st, json.loads(d.decode("utf-8") or "{}"), h
    except ValueError:
        return st, {"_raw": d[:200].decode("utf-8", "replace")}, h


def jpost(host, path, obj, cookie=""):
    hdr = {"Content-Type": "application/json"}
    if cookie:
        hdr["Cookie"] = cookie
    st, h, d = req(host, "POST", path, json.dumps(obj).encode("utf-8"), hdr)
    try:
        return st, json.loads(d.decode("utf-8") or "{}"), h
    except ValueError:
        return st, {"_raw": d[:200].decode("utf-8", "replace")}, h


def login(host, user, pw):
    body = urlencode({"user": user, "pass": pw, "next": "/"}).encode("utf-8")
    st, h, _ = req(host, "POST", "/__lan/login", body, {"Content-Type": "application/x-www-form-urlencoded"})
    return st, cookies_from(h)


class Scratch:
    def __init__(self, accounts: str | None):
        self.tmp = Path(tempfile.mkdtemp(prefix="srf-acct-test-"))
        self.data = self.tmp / "data"
        (self.data / "layouts").mkdir(parents=True)
        self.users = self.tmp / "users"
        self.users.mkdir()
        self.lan = self.tmp / "lan.local"
        lines = ["SURFACE_LAN=on", f"SURFACE_LAN_PASS={FAKE_PASS}"]
        if accounts:
            lines.append(f"SURFACE_ACCOUNTS={accounts}")
        self.lan.write_text("\n".join(lines) + "\n", encoding="utf-8")
        for name, marker in (("layout.json", "studio-desk"),):
            (self.data / name).write_text(json.dumps({"windows": {marker: {"x": 1, "y": 2, "w": 300, "h": 200, "open": True}}}), encoding="utf-8")
        for name in ("demo-host", "guest"):
            (self.data / "layouts" / f"{name}.json").write_text(
                json.dumps({"windows": {f"{name}-desk": {"x": 1, "y": 2, "w": 300, "h": 200, "open": True}}}), encoding="utf-8")
        env = dict(os.environ)
        env.update({"SURFACE_PORT": str(PORT), "SURFACE_DATA_DIR": str(self.data),
                    "SURFACE_USERS_DIR": str(self.users), "SURFACE_LAN_FILE": str(self.lan),
                    "PYTHONDONTWRITEBYTECODE": "1"})
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        # Drain logs to a file so a long Accounts class cannot fill a PIPE and stall a later request.
        self.log_path = self.tmp / "server.log"
        self.log_f = self.log_path.open("w", encoding="utf-8")
        self.proc = subprocess.Popen([sys.executable, "server.py"], cwd=str(SURFACE), env=env,
                                     stdout=self.log_f, stderr=subprocess.STDOUT, creationflags=flags)
        deadline = time.time() + 30
        while time.time() < deadline:
            try:
                st, _, _ = req("127.0.0.1", "GET", "/api/health")
                if st == 200:
                    break
            except OSError:
                time.sleep(0.3)
        else:
            self.stop()
            raise RuntimeError("scratch surface did not start")

    def stop(self) -> str:
        out = ""
        if self.proc.poll() is None:
            if sys.platform == "win32":
                subprocess.run(["taskkill", "/PID", str(self.proc.pid), "/T", "/F"], capture_output=True)
            else:
                self.proc.terminate()
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass
        try:
            self.log_f.close()
        except Exception:
            pass
        try:
            out = self.log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            out = ""
        shutil.rmtree(self.tmp, ignore_errors=True)
        return out


def real_active_json() -> bytes | None:
    local = os.environ.get("LOCALAPPDATA") or ""
    p = Path(local) / "DeckHost" / "skins" / "active.json"
    try:
        return p.read_bytes()
    except OSError:
        return None


@unittest.skipIf(LAN is None, "no LAN address on this PC")
class FallbackGate(unittest.TestCase):
    """SURFACE_ACCOUNTS=off: the old shared-passphrase gate still works."""

    @classmethod
    def setUpClass(cls):
        cls.s = Scratch("off")

    @classmethod
    def tearDownClass(cls):
        out = cls.s.stop()
        assert FAKE_PASS not in out, "passphrase leaked to server output"

    def test_old_gate(self):
        st, h, d = req(LAN, "GET", "/")
        self.assertEqual(st, 200)
        self.assertIn(b"passphrase", d)
        st, cj, _ = jget(LAN, "/api/config")
        self.assertEqual(st, 401)
        body = urlencode({"name": "bob", "pass": FAKE_PASS, "next": "/"}).encode()
        st, h, _ = req(LAN, "POST", "/__lan/login", body, {"Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual(st, 303)
        ck = cookies_from(h)
        self.assertIn("srf_lan", ck)
        st, cfg, _ = jget(LAN, "/api/config", f"srf_lan={ck['srf_lan']}")
        self.assertEqual(st, 200)
        self.assertFalse(cfg.get("accounts"))
        self.assertEqual(cfg.get("who"), "bob")
        self.assertFalse((self.s.users / "owner").exists(), "accounts=off must not bootstrap")
        st, cfg, _ = jget("127.0.0.1", "/api/config")
        self.assertEqual(cfg.get("who"), "host")


@unittest.skipIf(LAN is None, "no LAN address on this PC")
class Accounts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.active_before = real_active_json()
        cls.s = Scratch(None)

    @classmethod
    def tearDownClass(cls):
        out = cls.s.stop()
        assert FAKE_PASS not in out, "passphrase leaked to server output"

    def owner(self) -> str:
        st, ck = login(LAN, "owner", FAKE_PASS)
        self.assertEqual(st, 303)
        return f"srf_sess={ck['srf_sess']}"

    def test_01_bootstrap(self):
        acct = self.s.users / "owner" / "account.yaml"
        self.assertTrue(acct.is_file())
        text = acct.read_text(encoding="utf-8")
        self.assertNotIn(FAKE_PASS, text)
        self.assertIn("role: owner", text)
        lan = self.s.lan.read_text(encoding="utf-8")
        self.assertIn("SURFACE_ACCOUNTS=on", lan)
        self.assertIn("SURFACE_SESS_SECRET=", lan)
        self.assertIn(f"SURFACE_LAN_PASS={FAKE_PASS}", lan, "bootstrap must keep the LAN passphrase line")
        self.assertFalse(lan.startswith("\ufeff"))

    def test_02_lan_still_gated(self):
        st, _, d = req(LAN, "GET", "/")
        self.assertEqual(st, 200)
        self.assertIn(b"Sign in", d)
        self.assertEqual(jget(LAN, "/api/config")[0], 401)
        self.assertEqual(jget(LAN, "/api/tiles")[0], 401)
        self.assertEqual(jget(LAN, "/api/layout")[0], 401)

    def test_03_old_cookie_no_longer_impersonates(self):
        sig = hmac.new(FAKE_PASS.encode(), b"lan:demo-host", hashlib.sha256).hexdigest()
        st, _, _ = jget(LAN, "/api/layout", f"srf_lan=demo-host.{sig}")
        self.assertEqual(st, 401)

    def test_04_login_wrong_and_right(self):
        st, ck = login(LAN, "owner", "nope")
        self.assertEqual(st, 401)
        self.assertNotIn("srf_sess", ck)
        cookie = self.owner()
        st, cfg, _ = jget(LAN, "/api/config", cookie)
        self.assertEqual(st, 200)
        self.assertTrue(cfg["accounts"])
        self.assertEqual(cfg["role"], "owner")
        self.assertEqual(cfg["profile"], "host")
        self.assertFalse(cfg["local"])
        self.assertEqual([p["id"] for p in cfg["profiles"]], ["host", "demo-host", "guest"])

    def test_05_switch_mindsets_loads_own_layout(self):
        cookie = self.owner()
        st, lay, _ = jget(LAN, "/api/layout", cookie)
        self.assertIn("studio-desk", lay["windows"])
        for pid in ("demo-host", "guest", "host"):
            st, j, h = jpost(LAN, "/api/profile/switch", {"profile": pid}, cookie)
            self.assertEqual(st, 200, j)
            cookie = f"srf_sess={cookies_from(h)['srf_sess']}"
            st, lay, _ = jget(LAN, "/api/layout", cookie)
            want = "studio-desk" if pid == "host" else f"{pid}-desk"
            self.assertEqual(list(lay["windows"].keys()), [want])
        st, j, _ = jpost(LAN, "/api/profile/switch", {"profile": "nope"}, cookie)
        self.assertEqual(st, 404)

    def test_06_loopback_follows_last_mindset_not_forced_host(self):
        cookie = self.owner()
        st, j, h = jpost(LAN, "/api/profile/switch", {"profile": "demo-host"}, cookie)
        self.assertEqual(st, 200)
        st, cfg, _ = jget("127.0.0.1", "/api/config")
        self.assertEqual(cfg["role"], "owner")
        self.assertEqual(cfg["profile"], "demo-host")
        self.assertTrue(cfg["local"])
        st, lay, _ = jget("127.0.0.1", "/api/layout")
        self.assertIn("demo-host-desk", lay["windows"])
        # loopback switch with its own cookie
        st, j, h = jpost("127.0.0.1", "/api/profile/switch", {"profile": "host"})
        self.assertEqual(st, 200)
        st, lay, _ = jget("127.0.0.1", "/api/layout", f"srf_sess={cookies_from(h)['srf_sess']}")
        self.assertIn("studio-desk", lay["windows"])

    def test_07_skin_per_profile_never_writes_active_json(self):
        cookie = self.owner()
        st, sk, _ = jget(LAN, "/skins/list", cookie)
        self.assertEqual(st, 200, sk)
        codes = [x["code"] for x in sk.get("skins", [])]
        if len(codes) < 2:
            self.skipTest("need two skins installed")
        a, b = codes[0], codes[1]
        st, j, h = jpost(LAN, "/api/profile/switch", {"profile": "host"}, cookie)
        host = f"srf_sess={cookies_from(h)['srf_sess']}"
        st, j, _ = jpost(LAN, "/skins/active", {"code": a}, host)
        self.assertEqual(st, 200, j)
        st, j, h = jpost(LAN, "/api/profile/switch", {"profile": "demo-host"}, cookie)
        rose = f"srf_sess={cookies_from(h)['srf_sess']}"
        st, j, _ = jpost(LAN, "/skins/active", {"code": b}, rose)
        self.assertEqual(st, 200, j)
        self.assertEqual(jget(LAN, "/skins/active", host)[1]["skin"]["code"], a)
        self.assertEqual(jget(LAN, "/skins/active", rose)[1]["skin"]["code"], b)
        self.assertEqual(jget(LAN, "/api/config", rose)[1]["skin"]["code"], b)
        self.assertEqual(jget(LAN, "/skins/list", host)[1]["active"]["code"], a)
        self.assertEqual(real_active_json(), self.active_before, "machine-wide active.json changed")

    def test_08_guest_allowlist(self):
        cookie = self.owner()
        st, tl, _ = jget(LAN, "/api/tiles", cookie)
        ids = [t["id"] for t in tl["tiles"]]
        if len(ids) < 2:
            self.skipTest("needs at least two ROM tiles (a standalone checkout ships an empty roms/ folder)")
        allowed = next((i for i in ids if "kd" in i or "detective" in i), ids[0])
        blocked = next((i for i in ("cc.dbx", "cc.tfc", "mira.ide") if i in ids and i != allowed),
                       next(i for i in ids if i != allowed))
        st, j, _ = jpost(LAN, "/api/accounts/guest", {"name": "qa-scratch", "password": "scratch-guest-pw", "roms": [allowed]}, cookie)
        self.assertEqual(st, 200, j)
        st, ck = login(LAN, "qa-scratch", "scratch-guest-pw")
        self.assertEqual(st, 303)
        g = f"srf_sess={ck['srf_sess']}"
        st, cfg, _ = jget(LAN, "/api/config", g)
        self.assertEqual((cfg["role"], cfg["profile"], cfg["profiles"]), ("guest", "qa-scratch", []))
        st, gt, _ = jget(LAN, "/api/tiles", g)
        self.assertEqual([t["id"] for t in gt["tiles"]], [allowed])
        self.assertEqual(jpost(LAN, "/api/open", {"id": blocked}, g)[0], 403)
        self.assertEqual(req(LAN, "GET", f"/rom/{blocked}/", headers={"Cookie": g})[0], 403)
        self.assertEqual(req(LAN, "GET", f"/cart/{blocked}/", headers={"Cookie": g})[0], 403)
        self.assertEqual(req(LAN, "GET", "/stray.css", headers={"Cookie": g, "Referer": f"http://{LAN}:{PORT}/rom/{blocked}/"})[0], 403)
        st, cab, _ = jget(LAN, "/api/cabdock", g)
        self.assertTrue(cab.get("blocked"))
        self.assertEqual(req(LAN, "GET", "/rom/cc.cab/", headers={"Cookie": g})[0], 403)
        self.assertEqual(jpost(LAN, "/api/profile/switch", {"profile": "host"}, g)[0], 403)
        self.assertEqual(jget(LAN, "/api/accounts", g)[0], 403)
        self.assertEqual(jpost(LAN, "/api/accounts/guest", {"name": "x2", "password": "y"}, g)[0], 403)
        self.assertEqual(jpost(LAN, "/api/install", {"path": "C:\\nope"}, g)[0], 403)
        self.assertEqual(jpost(LAN, "/skins/install", {"path": "C:\\nope"}, g)[0], 403)
        # owner still reaches the blocked rom (not 403)
        self.assertNotEqual(req(LAN, "GET", f"/rom/{blocked}/", headers={"Cookie": cookie})[0], 403)
        # owner's "play" mindset can be narrowed too
        st, j, _ = jpost(LAN, "/api/profile/roms", {"account": "owner", "profile": "guest", "roms": [allowed]}, cookie)
        self.assertEqual(st, 200)
        st, j, h = jpost(LAN, "/api/profile/switch", {"profile": "guest"}, cookie)
        play = f"srf_sess={cookies_from(h)['srf_sess']}"
        self.assertEqual([t["id"] for t in jget(LAN, "/api/tiles", play)[1]["tiles"]], [allowed])
        self.assertEqual(jpost(LAN, "/api/open", {"id": blocked}, play)[0], 403)
        jpost(LAN, "/api/profile/roms", {"account": "owner", "profile": "guest", "roms": []}, cookie)
        # remove the scratch guest; their cookie stops working
        st, j, _ = jpost(LAN, "/api/accounts/delete", {"name": "qa-scratch"}, cookie)
        self.assertEqual(st, 200)
        self.assertFalse((self.s.users / "qa-scratch").exists())
        self.assertEqual(jget(LAN, "/api/config", g)[0], 401)

    def test_09_new_mindset_and_names(self):
        cookie = self.owner()
        st, j, _ = jpost(LAN, "/api/profile/new", {"name": "qa-mind"}, cookie)
        self.assertEqual(st, 200, j)
        st, j, _ = jpost(LAN, "/api/accounts/guest", {"name": "qa-mind", "password": "x"}, cookie)
        self.assertEqual(st, 400)
        for bad in ("host", "owner", "demo-host"):
            self.assertEqual(jpost(LAN, "/api/accounts/guest", {"name": bad, "password": "x"}, cookie)[0], 400, bad)
        st, j, h = jpost(LAN, "/api/profile/switch", {"profile": "qa-mind"}, cookie)
        self.assertEqual(st, 200)
        st, lay, _ = jget(LAN, "/api/layout", f"srf_sess={cookies_from(h)['srf_sess']}")
        self.assertEqual(lay["windows"], {})

    def test_10_logout(self):
        cookie = self.owner()
        st, h, _ = req(LAN, "GET", "/__lan/logout", headers={"Cookie": cookie})
        self.assertEqual(st, 303)
        cleared = [v for k, v in h if k.lower() == "set-cookie" and v.startswith("srf_sess=;")]
        self.assertTrue(cleared)

    def test_11_forged_identity_headers_ignored(self):
        st, _, _ = jget(LAN, "/api/config", "")
        hdr = {"X-Surface-User": "owner", "X-Surface-Profile": "host", "X-Surface-Role": "owner", "X-Surface-Sig": "0" * 64}
        st, _, _ = req(LAN, "GET", "/api/config", headers=hdr)
        self.assertEqual(st, 401)

    def test_12_rename_mindset_keeps_id(self):
        cookie = self.owner()
        st, j, _ = jpost(LAN, "/api/profile/new", {"name": "qa-rename-src"}, cookie)
        self.assertEqual(st, 200, j)
        self.assertEqual(j.get("profile"), "qa-rename-src")
        st, j, _ = jpost(LAN, "/api/profile/rename", {"profile": "qa-rename-src", "name": "Scratch Desk"}, cookie)
        self.assertEqual(st, 200, j)
        self.assertTrue(j.get("ok"))
        self.assertEqual(j.get("profile"), "qa-rename-src")
        self.assertEqual(j.get("display"), "Scratch Desk")
        st, d, _ = jget(LAN, "/api/accounts", cookie)
        self.assertEqual(st, 200, d)
        row = next(p for p in d["profiles"] if p["id"] == "qa-rename-src")
        self.assertEqual(row["display"], "Scratch Desk")
        st, j, h = jpost(LAN, "/api/profile/switch", {"profile": "qa-rename-src"}, cookie)
        self.assertEqual(st, 200, j)
        self.assertEqual(j.get("profile"), "qa-rename-src")
        self.assertEqual(j.get("display"), "Scratch Desk")
        switched = f"srf_sess={cookies_from(h)['srf_sess']}"
        st, cfg, _ = jget(LAN, "/api/profile", switched)
        self.assertEqual(st, 200, cfg)
        self.assertEqual(cfg.get("profile"), "qa-rename-src")
        self.assertEqual(cfg.get("display"), "Scratch Desk")
        st, j, _ = jpost(LAN, "/api/profile/rename", {"profile": "qa-rename-src", "name": "   "}, cookie)
        self.assertEqual(st, 400)
        self.assertFalse(j.get("ok"))
        st, j, _ = jpost(LAN, "/api/profile/rename", {"profile": "qa-rename-src", "name": "Studio"}, cookie)
        self.assertEqual(st, 400)
        self.assertEqual(j.get("error"), "that name is already used")
        st, j, _ = jpost(LAN, "/api/profile/rename", {"profile": "no-such-mind", "name": "Hello"}, cookie)
        self.assertEqual(st, 404)
        st, j, _ = jpost(LAN, "/api/profile/rename", {"profile": "qa-rename-src", "name": "Scratch Desk"}, cookie)
        self.assertEqual(st, 200, j)
        # guest cannot rename owner mindsets
        st, g, _ = jpost(LAN, "/api/accounts/guest", {"name": "qa-ren-guest", "password": "scratch-guest-pw", "roms": []}, cookie)
        self.assertEqual(st, 200, g)
        st, ck = login(LAN, "qa-ren-guest", "scratch-guest-pw")
        self.assertEqual(st, 303)
        guest_ck = f"srf_sess={ck['srf_sess']}"
        st, j, _ = jpost(LAN, "/api/profile/rename", {"profile": "qa-rename-src", "name": "Nope"}, guest_ck)
        self.assertEqual(st, 403)
        jpost(LAN, "/api/accounts/delete", {"name": "qa-ren-guest"}, cookie)

FORWARD_PROBE = r"""
import io, json, os, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
sys.path.insert(0, os.getcwd())
import server as S
import accounts as A
seen = {}
class Echo(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        seen.update({k: v for k, v in self.headers.items()})
        b = b"{}"
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
srv = ThreadingHTTPServer(("127.0.0.1", 0), Echo)
threading.Thread(target=srv.serve_forever, daemon=True).start()
class H:
    command = "GET"; path = "/x"
    client_address = ("192.168.4.50", 1)
    def __init__(self):
        self.headers = {"Cookie": "srf_sess=abc; keep=1", "X-Surface-User": "intruder", "X-Surface-Sig": "0"}
        self.rfile = io.BytesIO(b""); self.wfile = io.BytesIO(); self.close_connection = False
        self.ident = A.Identity("qa-fwd", "qa-fwd", "guest", "qa", "qa")
    def send_response(self, *a): pass
    def send_header(self, *a): pass
    def end_headers(self): pass
    def send_error(self, *a): raise SystemExit("502")
S.forward(H(), srv.server_address[1], "/x", None)
ok = A.verify_headers(seen, S.SESS_SECRET)
print(json.dumps({"on": S.ACCOUNTS_ON, "verified": list(ok) if ok else None,
                  "cookie": seen.get("Cookie", ""), "user": seen.get("X-Surface-User")}))
"""


@unittest.skipIf(LAN is None, "no LAN address on this PC")
class ForwardSigning(unittest.TestCase):
    def test_forward_adds_signed_identity_and_strips_forgery(self):
        tmp = Path(tempfile.mkdtemp(prefix="srf-fwd-test-"))
        try:
            (tmp / "data").mkdir()
            (tmp / "users").mkdir()
            (tmp / "lan.local").write_text(f"SURFACE_LAN=on\nSURFACE_LAN_PASS={FAKE_PASS}\n", encoding="utf-8")
            env = dict(os.environ, SURFACE_DATA_DIR=str(tmp / "data"), SURFACE_USERS_DIR=str(tmp / "users"),
                       SURFACE_LAN_FILE=str(tmp / "lan.local"), PYTHONDONTWRITEBYTECODE="1")
            r = subprocess.run([sys.executable, "-c", FORWARD_PROBE], cwd=str(SURFACE), env=env,
                               capture_output=True, text=True, timeout=120)
            self.assertEqual(r.returncode, 0, r.stderr[-800:])
            self.assertNotIn(FAKE_PASS, r.stdout + r.stderr)
            out = json.loads(r.stdout.strip().splitlines()[-1])
            self.assertTrue(out["on"])
            self.assertEqual(out["verified"], ["qa-fwd", "qa-fwd", "guest"])
            self.assertEqual(out["user"], "qa-fwd")
            self.assertEqual(out["cookie"], "keep=1")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
