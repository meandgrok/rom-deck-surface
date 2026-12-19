#!/usr/bin/env python3
"""HTTP tests for desk styles (deskstyle-p1) against a scratch Surface (scratch data/, users/,
lan.local with a fake passphrase). Never touches her real data/styles or mindsets."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("SURFACE_TEST_PORT", "43978")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_http_accounts as T  # noqa: E402  (Scratch, login, jget, jpost, cookies_from)

LAN = T.LAN
GOOD = ":root {\n  --srf-accent: #ff66aa;\n  --srf-desk-bg: #101820;\n}\n:root { --srf-bg-type: dots; --srf-bg-size: 20px; }\n"


@unittest.skipIf(LAN is None, "no LAN address on this PC")
class DeskStyle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.active_before = T.real_active_json()
        cls.s = T.Scratch(None)

    @classmethod
    def tearDownClass(cls):
        out = cls.s.stop()
        assert T.FAKE_PASS not in out, "passphrase leaked to server output"

    def owner(self, profile="host") -> str:
        st, ck = T.login(LAN, "owner", T.FAKE_PASS)
        self.assertEqual(st, 303)
        cookie = f"srf_sess={ck['srf_sess']}"
        st, j, h = T.jpost(LAN, "/api/profile/switch", {"profile": profile}, cookie)
        self.assertEqual(st, 200, j)
        return f"srf_sess={T.cookies_from(h)['srf_sess']}"

    def styles(self) -> Path:
        return self.s.data / "styles"

    def test_01_gate_and_empty(self):
        self.assertEqual(T.jget(LAN, "/api/deskstyle")[0], 401)
        self.assertEqual(T.jpost(LAN, "/api/deskstyle/save", {"text": GOOD})[0], 401)
        st, d, _ = T.jget(LAN, "/api/deskstyle", self.owner())
        self.assertEqual(st, 200)
        self.assertEqual((d["profile"], d["tokens"], d["can_edit"], d["saved"]), ("host", {}, True, False))
        names = [t["name"] for t in d["schema"]["tokens"]]
        self.assertIn("--srf-accent", names)
        self.assertIn("--srf-bg-type", names)

    def test_02_check_never_writes(self):
        st, d, _ = T.jpost(LAN, "/api/deskstyle/check", {"text": GOOD + "body{left:0}\n@import url(x);"}, self.owner())
        self.assertEqual(st, 200)
        self.assertEqual(d["tokens"]["--srf-bg-type"], "dots")
        self.assertEqual(len(d["errors"]), 2)
        self.assertFalse(self.styles().joinpath("host.css").exists())

    def test_03_per_profile_save_load_and_switch(self):
        host = self.owner("host")
        st, d, _ = T.jpost(LAN, "/api/deskstyle/save", {"text": GOOD + "\n:root{ --srf-text: url(x); }"}, host)
        self.assertEqual(st, 200, d)
        self.assertEqual(len(d["errors"]), 1)
        self.assertNotIn("--srf-text", d["tokens"])
        rose = self.owner("demo-host")
        self.assertEqual(T.jget(LAN, "/api/deskstyle", rose)[1]["tokens"], {})
        T.jpost(LAN, "/api/deskstyle/save", {"text": ":root{--srf-accent:#00ccaa; --srf-bg-type: gradient; --srf-bg-stop-1:#000; --srf-bg-stop-2:#123}"}, rose)
        self.assertEqual(T.jget(LAN, "/api/deskstyle", rose)[1]["tokens"]["--srf-accent"], "#00ccaa")
        host = self.owner("host")
        d = T.jget(LAN, "/api/deskstyle", host)[1]
        self.assertEqual(d["tokens"]["--srf-accent"], "#ff66aa")
        self.assertTrue(d["saved"])
        raw = self.styles().joinpath("host.css").read_bytes()
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
        self.assertNotIn(b"url(", raw)
        self.assertTrue(self.styles().joinpath("demo-host.css").is_file())
        # loopback = the owner on their last mindset
        self.assertEqual(T.jget("127.0.0.1", "/api/deskstyle")[1]["profile"], "host")
        # layouts untouched
        self.assertIn("studio-desk", T.jget(LAN, "/api/layout", host)[1]["windows"])

    def test_04_reset_to_skin(self):
        rose = self.owner("demo-host")
        st, d, _ = T.jpost(LAN, "/api/deskstyle/reset", {}, rose)
        self.assertEqual((st, d["tokens"], d["saved"]), (200, {}, False))
        self.assertFalse(self.styles().joinpath("demo-host.css").exists())
        self.assertTrue(self.styles().joinpath("host.css").exists(), "other mindsets keep their style")

    def test_05_guest_own_style_and_owner_lock(self):
        host = self.owner()
        st, j, _ = T.jpost(LAN, "/api/accounts/guest", {"name": "qa-style", "password": "scratch-guest-pw", "roms": []}, host)
        self.assertEqual(st, 200, j)
        st, ck = T.login(LAN, "qa-style", "scratch-guest-pw")
        g = f"srf_sess={ck['srf_sess']}"
        d = T.jget(LAN, "/api/deskstyle", g)[1]
        self.assertEqual((d["profile"], d["can_edit"]), ("qa-style", True))
        st, d, _ = T.jpost(LAN, "/api/deskstyle/save", {"text": ":root{--srf-accent:#abcdef}", "profile": "host"}, g)
        self.assertEqual(st, 200)
        self.assertEqual(d["profile"], "qa-style", "a guest writes only their own style")
        self.assertEqual(T.jget(LAN, "/api/deskstyle", host)[1]["tokens"]["--srf-accent"], "#ff66aa")
        # guests can't change the policy
        self.assertEqual(T.jpost(LAN, "/api/deskstyle/policy", {"guest": "qa-style", "allow": True}, g)[0], 403)
        guests = T.jget(LAN, "/api/accounts", host)[1]["guests"]
        self.assertTrue(next(x for x in guests if x["name"] == "qa-style")["style"])
        # owner locks it
        st, j, _ = T.jpost(LAN, "/api/deskstyle/policy", {"guest": "qa-style", "allow": False}, host)
        self.assertEqual((st, j["allow"]), (200, False))
        self.assertFalse(T.jget(LAN, "/api/deskstyle", g)[1]["can_edit"])
        self.assertEqual(T.jpost(LAN, "/api/deskstyle/save", {"text": ":root{--srf-accent:#000}"}, g)[0], 403)
        self.assertEqual(T.jpost(LAN, "/api/deskstyle/reset", {}, g)[0], 403)
        self.assertEqual(T.jget(LAN, "/api/deskstyle", g)[1]["tokens"]["--srf-accent"], "#abcdef", "locked style still shows")
        guests = T.jget(LAN, "/api/accounts", host)[1]["guests"]
        self.assertFalse(next(x for x in guests if x["name"] == "qa-style")["style"])
        T.jpost(LAN, "/api/accounts/delete", {"name": "qa-style"}, host)

    def test_06_junk_bodies(self):
        host = self.owner()
        for body in ({"text": 42}, {"text": None}, {}, {"text": "x" * 25000}):
            st, d, _ = T.jpost(LAN, "/api/deskstyle/check", body, host)
            self.assertEqual(st, 200)
            self.assertEqual(d["tokens"], {})
        self.assertEqual(T.jget(LAN, "/api/deskstyle/nope", host)[0], 405)

    def test_07_page_wires_the_editor(self):
        st, _, html = T.req("127.0.0.1", "GET", "/")
        self.assertEqual(st, 200)
        self.assertIn(b"deskstyle.js?v=", html)
        self.assertIn(b"deskstyle.css?v=", html)
        self.assertIn(b'id="setDeskStyle"', html)
        self.assertEqual(T.req("127.0.0.1", "GET", "/deskstyle.js")[0], 200)

    def test_08_skins_active_json_untouched(self):
        self.assertEqual(T.real_active_json(), self.active_before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
