#!/usr/bin/env python3
"""Mindsets without accounts: one passwordless local owner with several mindsets, kept in <data>/local-desk.

Library part: the record, in its own root. HTTP part: a scratch Surface (loopback, LAN off, accounts off) lists,
creates and switches mindsets, each with its own layout; the real users dir stays empty; accounts stay off.
Scratch data only; never touches her layouts or users.
"""

from __future__ import annotations

import http.client
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SURFACE = HERE.parent
for _libs in (SURFACE.parents[2] / ".mypi" / "libs", SURFACE.parent / ".mypi" / "libs"):  # parent .mypi first, then the repo's own
    if (_libs / "accounts" / "__init__.py").is_file():
        sys.path.insert(0, str(_libs))
        break
import accounts  # noqa: E402

PORT = int(os.environ.get("SURFACE_TEST_PORT") or 43978)


class LocalOwner(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="srf-local-"))
        accounts.configure(self.tmp / "users")  # the "real" users root: must stay untouched

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_01_lib_functions_work_on_a_passwordless_owner_in_its_own_root(self) -> None:
        # the same lib calls the server makes for a desk with accounts off (the lib itself is unchanged)
        root = self.tmp / "local-desk"
        accounts.save_account(accounts.OWNER_SLUG, {"display": "Owner", "role": "owner", "created": 1, "last_profile": "host",
                              "password": {}, "profiles": [{"id": "host", "display": "Studio", "skin": "", "roms": []}]}, root)
        acct = accounts.load_account("owner", root)
        self.assertEqual((acct["role"], acct["last_profile"], acct["password"]["hash"]), ("owner", "host", ""))
        prof, err = accounts.add_owner_profile("Night shift", root)
        self.assertEqual((prof or {}).get("id"), "night-shift", err)
        self.assertEqual(accounts.set_last_profile(accounts.OWNER_SLUG, "night-shift", root).profile, "night-shift")
        self.assertIsNone(accounts.set_last_profile(accounts.OWNER_SLUG, "nope", root))
        self.assertIsNone(accounts.add_owner_profile("Night shift", root)[0])  # no duplicates
        self.assertFalse((self.tmp / "users").exists(), "the real users root was written")


def req(method: str, path: str, obj: object | None = None):
    c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=30)
    try:
        body = json.dumps(obj).encode("utf-8") if obj is not None else None
        c.request(method, path, body=body, headers={"Content-Type": "application/json"} if body else {})
        r = c.getresponse()
        raw = r.read()
        try:
            return r.status, json.loads(raw.decode("utf-8") or "{}")
        except ValueError:
            return r.status, {}
    finally:
        c.close()


class AccountsOffDesk(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp(prefix="srf-local-http-"))
        cls.data, cls.users = cls.tmp / "data", cls.tmp / "users"
        (cls.data / "layouts").mkdir(parents=True)
        cls.users.mkdir()
        lan = cls.tmp / "lan.local"
        lan.write_text("SURFACE_LAN=off\n", encoding="utf-8")
        env = dict(os.environ)
        for k in ("SURFACE_LAN", "SURFACE_LAN_PASS", "SURFACE_ACCOUNTS"):
            env.pop(k, None)
        env.update({"SURFACE_PORT": str(PORT), "SURFACE_DATA_DIR": str(cls.data), "SURFACE_USERS_DIR": str(cls.users),
                    "SURFACE_LAN_FILE": str(lan), "PYTHONDONTWRITEBYTECODE": "1"})
        cls.log = (cls.tmp / "server.log").open("w", encoding="utf-8")
        cls.proc = subprocess.Popen([sys.executable, "server.py"], cwd=str(SURFACE), env=env, stdout=cls.log,
                                    stderr=subprocess.STDOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        deadline = time.time() + 30
        while time.time() < deadline:
            try:
                if req("GET", "/api/health")[0] == 200:
                    return
            except OSError:
                time.sleep(0.3)
        cls.tearDownClass()
        raise RuntimeError("scratch surface did not start")

    @classmethod
    def tearDownClass(cls) -> None:
        if cls.proc.poll() is None:
            if sys.platform == "win32":
                subprocess.run(["taskkill", "/PID", str(cls.proc.pid), "/T", "/F"], capture_output=True)
            else:
                cls.proc.terminate()
        try:
            cls.proc.wait(10)
        except subprocess.TimeoutExpired:
            cls.proc.kill()
        cls.log.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_01_config_lists_mindsets_with_accounts_off(self) -> None:
        st, c = req("GET", "/api/config")
        self.assertEqual(st, 200)
        self.assertIs(c["accounts"], False)
        self.assertIs(c["mindsets"], True)
        self.assertEqual(c["profile"], "host")
        self.assertEqual([p["id"] for p in c["profiles"]], ["host"])

    def test_02_new_switch_and_layout_per_mindset(self) -> None:
        self.assertEqual(req("POST", "/api/layout", {"windows": {"studio-win": {"x": 1, "y": 2, "w": 300, "h": 200, "open": True}}})[0], 200)
        st, j = req("POST", "/api/profile/new", {"name": "second"})
        self.assertTrue(j.get("ok"), j)
        st, j = req("POST", "/api/profile/switch", {"profile": "second"})
        self.assertEqual((st, j.get("profile")), (200, "second"))
        self.assertEqual(req("GET", "/api/config")[1]["profile"], "second")
        self.assertEqual(req("GET", "/api/layout")[1]["windows"], {})  # its own, empty desk
        req("POST", "/api/layout", {"windows": {"second-win": {"x": 5, "y": 6, "w": 300, "h": 200, "open": True}}})
        self.assertEqual(req("POST", "/api/profile/switch", {"profile": "host"})[0], 200)
        self.assertEqual(list(req("GET", "/api/layout")[1]["windows"]), ["studio-win"])  # Studio kept its own
        self.assertEqual(list(json.loads((self.data / "layouts" / "second.json").read_text())["windows"]), ["second-win"])
        self.assertEqual(req("POST", "/api/profile/switch", {"profile": "nope"})[0], 404)

    def test_03_accounts_stay_off_and_real_users_untouched(self) -> None:
        self.assertEqual(req("GET", "/api/accounts")[0], 403)  # guests and desks still need accounts
        self.assertEqual(req("POST", "/api/profile/roms", {"profile": "host", "roms": []})[0], 409)  # rom lists need accounts
        self.assertEqual(list(self.users.iterdir()), [], "the real users dir was written")
        text = (self.data / "local-desk" / "owner" / "account.yaml").read_text(encoding="utf-8")
        self.assertNotIn("srf_sess", text)
        self.assertRegex(text, r'hash: ""')

    def test_04_rename_veil_delete_with_accounts_off(self) -> None:
        layout = self.data / "layout.json"
        studio_before = layout.read_bytes() if layout.exists() else b""
        self.assertEqual(req("POST", "/api/profile/switch", {"profile": "host"})[0], 200)
        # rename: same rules as the accounts-on rename
        st, j = req("POST", "/api/profile/rename", {"profile": "second", "name": "Night shift"})
        self.assertEqual((st, j.get("display")), (200, "Night shift"), j)
        self.assertEqual(req("POST", "/api/profile/rename", {"profile": "second", "name": "Studio"})[0], 400)  # name taken
        self.assertEqual(req("POST", "/api/profile/rename", {"profile": "nope", "name": "x"})[0], 404)
        # veil color: a color, none, or refused
        self.assertEqual(req("POST", "/api/profile/veil", {"profile": "second", "veil": "#1b1a17"})[1].get("veil"), "#1b1a17")
        self.assertEqual(req("POST", "/api/profile/veil", {"profile": "second", "veil": "red alert"})[0], 400)
        veils = {p["id"]: p["veil"] for p in req("GET", "/api/config")[1]["profiles"]}
        self.assertEqual(veils, {"host": "", "second": "#1b1a17"})
        # delete never takes the active mindset, Studio, or the last one
        req("POST", "/api/profile/switch", {"profile": "second"})
        st, j = req("POST", "/api/profile/delete", {"profile": "second"})
        self.assertEqual(st, 409, j)
        self.assertIn("on screen", j["error"])
        req("POST", "/api/profile/switch", {"profile": "host"})
        st, j = req("POST", "/api/profile/delete", {"profile": "host"})  # active and Studio
        self.assertEqual(st, 409, j)
        self.assertEqual(req("POST", "/api/profile/delete", {"profile": "nope"})[0], 404)
        self.assertEqual(sorted(p["id"] for p in req("GET", "/api/config")[1]["profiles"]), ["host", "second"])
        # confirmed delete of an inactive mindset removes its own layout file and nothing else
        self.assertTrue((self.data / "layouts" / "second.json").exists())
        st, j = req("POST", "/api/profile/delete", {"profile": "second"})
        self.assertEqual((st, j.get("ok")), (200, True), j)
        self.assertFalse((self.data / "layouts" / "second.json").exists())
        self.assertEqual([p["id"] for p in req("GET", "/api/config")[1]["profiles"]], ["host"])
        self.assertEqual(layout.read_bytes() if layout.exists() else b"", studio_before, "Studio's layout.json changed")
        # the last one stays even if it were not the active one
        req("POST", "/api/profile/new", {"name": "third"})
        req("POST", "/api/profile/switch", {"profile": "third"})
        self.assertEqual(req("POST", "/api/profile/delete", {"profile": "host"})[0], 409)  # Studio stays
        req("POST", "/api/profile/switch", {"profile": "host"})
        self.assertEqual(req("POST", "/api/profile/delete", {"profile": "third"})[0], 200)
        self.assertEqual(req("POST", "/api/profile/delete", {"profile": "host"})[0], 409)  # now the last and the active one
        self.assertEqual(list(self.users.iterdir()), [], "the real users dir was written")

    def test_05_about_build_and_skin_read_by_rom_frames(self) -> None:
        a = req("GET", "/api/config")[1]["about"]
        self.assertTrue(a["platform"])
        c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=30)
        try:
            c.request("GET", "/skins/active")
            r = c.getresponse(); r.read()
            self.assertEqual(r.status, 200)
            self.assertEqual(r.getheader("Access-Control-Allow-Origin"), "*")  # rom iframes read it from their own ports
        finally:
            c.close()


class AboutBuild(unittest.TestCase):
    def test_about_falls_back_to_the_applied_build_when_there_is_no_git(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="srf-about-"))
        try:
            (tmp / "data").mkdir()
            (tmp / "data" / "update.json").write_text(json.dumps({"build": "cd386300f5526e9c1c9e5a844fab300f750cdf4a"}), encoding="utf-8")
            code = ("import os,sys; sys.argv=['x']; import server; print(server.ABOUT['commit'])")
            env = dict(os.environ, SURFACE_DATA_DIR=str(tmp / "data"), SURFACE_USERS_DIR=str(tmp / "users"),
                       SURFACE_LAN_FILE=str(tmp / "lan.local"), GIT_DIR=str(tmp / "nogit"), PYTHONDONTWRITEBYTECODE="1")
            out = subprocess.run([sys.executable, "-c", code], cwd=str(SURFACE), env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(out.stdout.strip().splitlines()[-1], "cd38630", out.stdout + out.stderr)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=1)
