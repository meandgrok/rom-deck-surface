#!/usr/bin/env python3
"""Unit tests for per-mindset colorway storage (mindset-tint 20261120).

Uses a scratch directory only. Never touches her real data/tints.json,
account.yaml, layouts, or skins.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SURFACE = HERE.parent
sys.path.insert(0, str(SURFACE))
import tints  # noqa: E402


class Tints(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="srf-tints-unit-"))
        tints.configure(self.tmp)

    def test_01_empty_get_does_not_write(self):
        self.assertEqual(tints.get("owner", "host", "elle.phx"), "")
        self.assertFalse(tints.store_path().exists())
        self.assertFalse(tints.migrated())

    def test_02_per_profile_no_crosstalk(self):
        stored, err = tints.set_tint("owner", "host", "elle.phx", "red")
        self.assertEqual((stored, err), ("red", ""))
        stored, err = tints.set_tint("owner", "guest", "elle.phx", "amber")
        self.assertEqual((stored, err), ("amber", ""))
        self.assertEqual(tints.get("owner", "host", "elle.phx"), "red")
        self.assertEqual(tints.get("owner", "guest", "elle.phx"), "amber")
        self.assertEqual(tints.get("owner", "demo-guest", "elle.phx"), "")
        # a different skin on the same mindset stays independent
        tints.set_tint("owner", "host", "cc.dex", "blue")
        self.assertEqual(tints.get("owner", "host", "elle.phx"), "red")
        self.assertEqual(tints.get("owner", "host", "cc.dex"), "blue")

    def test_03_clear_override_and_reject_junk(self):
        tints.set_tint("owner", "host", "elle.phx", "green")
        stored, err = tints.set_tint("owner", "host", "elle.phx", "")
        self.assertEqual((stored, err), ("", ""))
        self.assertEqual(tints.get("owner", "host", "elle.phx"), "")
        self.assertEqual(tints.set_tint("owner", "host", "not-a-skin", "red"), ("", "bad skin"))
        self.assertEqual(tints.set_tint("owner", "host", "elle.phx", "RED!!"), ("", "bad colorway"))
        self.assertEqual(tints.set_tint("", "host", "elle.phx", "red"), ("", "bad mindset"))
        self.assertEqual(tints.get("owner", "host", "elle.phx"), "")

    def test_04_migrate_seeds_everyone_once(self):
        people = [("owner", "host"), ("owner", "guest"), ("owner", "demo-guest"),
                  ("owner", "demo-host"), ("owner", "demo-night")]
        # one mindset already picked a color: leave it alone
        tints.set_tint("owner", "host", "elle.phx", "blue")
        # reset migrated so we can watch first-load seeding of the others
        doc = tints.load()
        doc["migrated"] = False
        tints._write(doc)
        out = tints.migrate({"elle.phx": "amber", "nope": "x", "cc.dex": "green"}, people)
        self.assertTrue(out["migrated"])
        self.assertEqual(tints.get("owner", "host", "elle.phx"), "blue")  # already had one
        for _, pid in people[1:]:
            self.assertEqual(tints.get("owner", pid, "elle.phx"), "amber", pid)
            self.assertEqual(tints.get("owner", pid, "cc.dex"), "green", pid)
        # a later migrate must not clobber a new pick
        tints.set_tint("owner", "guest", "elle.phx", "red")
        tints.migrate({"elle.phx": "amber"}, people)
        self.assertEqual(tints.get("owner", "guest", "elle.phx"), "red")
        self.assertEqual(tints.get("owner", "demo-guest", "elle.phx"), "amber")

    def test_05_attach_and_file_hygiene(self):
        skin = {"code": "elle.phx", "name": "PHOSPHOR TERMINAL", "scheme": "dark"}
        attached = tints.attach(skin, "owner", "guest")
        self.assertEqual(attached["tint"], "")
        self.assertEqual(skin.get("tint", "unset"), "unset")  # original untouched
        tints.set_tint("owner", "guest", "elle.phx", "amber")
        self.assertEqual(tints.attach(skin, "owner", "guest")["tint"], "amber")
        self.assertIsNone(tints.attach(None, "owner", "guest"))
        raw = tints.store_path().read_bytes()
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
        self.assertNotIn(b"\r\n", raw)
        self.assertTrue(raw.endswith(b"\n"))
        json.loads(raw)


    def test_06_declared_colorways(self):
        css = """:root {\n  --dex-tints: green red amber blue;\n  --dex-tint-label: "Phosphor";\n}\n"""
        dec = tints.declared(css)
        self.assertEqual(dec["tints"], ["green", "red", "amber", "blue"])
        self.assertEqual(dec["tintLabel"], "Phosphor")
        self.assertEqual(tints.declared("")["tints"], [])
        skin = {"code": "elle.phx", "name": "PHOSPHOR TERMINAL"}
        out = tints.enrich(skin, css)
        self.assertEqual(out["tints"], ["green", "red", "amber", "blue"])
        self.assertEqual(out["tintLabel"], "Phosphor")
        self.assertNotIn("tints", skin)  # original untouched
        self.assertEqual(tints.enrich(skin, "")["code"], "elle.phx")
        self.assertNotIn("tints", tints.enrich(skin, "") or {})


if __name__ == "__main__":
    unittest.main()
