#!/usr/bin/env python3
"""HTTP tests for per-mindset skin colorways (mindset-tint 20261120).

Runs against a scratch Surface (temp data/, users/, fake passphrase). Never
touches her real data, layouts, accounts, or the machine-wide active.json.
"""

from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("SURFACE_TEST_PORT", "43979")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_http_accounts as T  # noqa: E402  (Scratch, login, jget, jpost, cookies_from)

LAN = T.LAN


@unittest.skipIf(LAN is None, "no LAN address on this PC")
class MindsetTints(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.active_before = T.real_active_json()
        cls.s = T.Scratch(None)
        # record scratch layout + account skin values so we can prove they stay put
        cls.layout_before = (cls.s.data / "layout.json").read_bytes()
        cls.layouts_before = {
            p.name: p.read_bytes() for p in (cls.s.data / "layouts").glob("*.json")
        }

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

    def _skin_code(self, cookie: str) -> str:
        st, sk, _ = T.jget(LAN, "/skins/list", cookie)
        self.assertEqual(st, 200, sk)
        codes = [x["code"] for x in sk.get("skins", [])]
        self.assertTrue(codes, "need at least one installed skin")
        return "elle.phx" if "elle.phx" in codes else codes[0]

    def test_01_gate(self):
        # a signed-out POST must not write a colorway (GET /skins/active may be a login page
        # or the launcher relay; writing is what has to stay gated).
        st, j, _ = T.jpost(LAN, "/skins/tint", {"code": "elle.phx", "tint": "red"})
        self.assertIn(st, (401, 403), j)
        self.assertFalse((self.s.data / "tints.json").exists())

    def test_02_active_includes_tint_and_starts_empty(self):
        host = self.owner("host")
        st, d, _ = T.jget(LAN, "/skins/active", host)
        self.assertEqual(st, 200, d)
        self.assertIn("tint", d["skin"])
        self.assertEqual(d["skin"]["tint"], "")
        self.assertEqual(d["profile"], "host")
        st, lst, _ = T.jget(LAN, "/skins/list", host)
        self.assertEqual(st, 200, lst)
        self.assertIn("tint", lst["active"])
        self.assertFalse((self.s.data / "tints.json").exists(), "no write until a color is saved")

    def test_03_same_skin_two_mindsets_keep_their_own_color(self):
        host = self.owner("host")
        rose = self.owner("demo-host")
        code = self._skin_code(host)
        # put both mindsets on the same terminal set (scratch accounts only)
        st, j, _ = T.jpost(LAN, "/skins/active", {"code": code}, host)
        self.assertEqual(st, 200, j)
        st, j, _ = T.jpost(LAN, "/skins/active", {"code": code}, rose)
        self.assertEqual(st, 200, j)
        st, j, _ = T.jpost(LAN, "/skins/tint", {"code": code, "tint": "red"}, host)
        self.assertEqual(st, 200, j)
        self.assertEqual(j["skin"]["tint"], "red")
        st, j, _ = T.jpost(LAN, "/skins/tint", {"code": code, "tint": "amber"}, rose)
        self.assertEqual(st, 200, j)
        self.assertEqual(j["skin"]["tint"], "amber")
        self.assertEqual(T.jget(LAN, "/skins/active", host)[1]["skin"]["tint"], "red")
        self.assertEqual(T.jget(LAN, "/skins/active", rose)[1]["skin"]["tint"], "amber")
        self.assertEqual(T.jget(LAN, "/skins/list", host)[1]["active"]["tint"], "red")
        self.assertEqual(T.jget(LAN, "/api/config", rose)[1]["skin"]["tint"], "amber")
        # switching back does not adopt the other mindset's color
        host = self.owner("host")
        self.assertEqual(T.jget(LAN, "/skins/active", host)[1]["skin"]["tint"], "red")

    def test_04_migrate_seeds_all_mindsets_without_clobber(self):
        host = self.owner("host")
        code = self._skin_code(host)
        st, j, _ = T.jpost(LAN, "/skins/tint/migrate", {"tints": {code: "green"}}, host)
        self.assertEqual(st, 200, j)
        self.assertTrue(j.get("migrated"))
        # host already has red from test_03; demo-host already has amber
        self.assertEqual(T.jget(LAN, "/skins/active", self.owner("host"))[1]["skin"]["tint"], "red")
        self.assertEqual(T.jget(LAN, "/skins/active", self.owner("demo-host"))[1]["skin"]["tint"], "amber")
        # a mindset that had no color yet gets today's shared color once it wears that set
        guest = self.owner("guest")
        T.jpost(LAN, "/skins/active", {"code": code}, guest)
        self.assertEqual(T.jget(LAN, "/skins/active", guest)[1]["skin"]["tint"], "green")
        # second migrate must not reset anyone
        T.jpost(LAN, "/skins/tint/migrate", {"tints": {code: "green"}}, host)
        self.assertEqual(T.jget(LAN, "/skins/active", self.owner("host"))[1]["skin"]["tint"], "red")

    def test_05_bad_input_and_hygiene(self):
        host = self.owner("host")
        st, j, _ = T.jpost(LAN, "/skins/tint", {"code": "not-a-skin", "tint": "red"}, host)
        self.assertEqual(st, 400, j)
        st, j, _ = T.jpost(LAN, "/skins/tint", {"code": "elle.phx", "tint": "RED!!"}, host)
        self.assertEqual(st, 400, j)
        path = self.s.data / "tints.json"
        self.assertTrue(path.is_file())
        raw = path.read_bytes()
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
        self.assertNotIn(b"\r\n", raw)
        json.loads(raw)
        # her protected files on this scratch desk, and the machine-wide skin, stayed put
        self.assertEqual((self.s.data / "layout.json").read_bytes(), self.layout_before)
        for name, before in self.layouts_before.items():
            self.assertEqual((self.s.data / "layouts" / name).read_bytes(), before, name)
        # tint / migrate must not write the machine-wide launcher skin
        self.assertEqual(T.real_active_json(), self.active_before, "machine-wide active.json changed")
        # live tints store lives only in scratch data/
        self.assertTrue(str(path).startswith(str(self.s.data)))

    def test_06_use_skin_keeps_saved_colorway(self):
        host = self.owner("host")
        st, sk, _ = T.jget(LAN, "/skins/list", host)
        codes = [x["code"] for x in sk.get("skins", [])]
        if len(codes) < 2:
            self.skipTest("need two skins installed")
        a, b = codes[0], codes[1]
        T.jpost(LAN, "/skins/active", {"code": a}, host)
        T.jpost(LAN, "/skins/tint", {"code": a, "tint": "amber"}, host)
        st, j, _ = T.jpost(LAN, "/skins/active", {"code": b}, host)
        self.assertEqual(st, 200, j)
        st, j, _ = T.jpost(LAN, "/skins/active", {"code": a}, host)
        self.assertEqual(st, 200, j)
        self.assertEqual(j["skin"]["code"], a)
        self.assertEqual(j["skin"]["tint"], "amber")
        # Use must not rewrite the machine-wide launcher skin
        self.assertEqual(T.real_active_json(), self.active_before)


if __name__ == "__main__":
    unittest.main()
