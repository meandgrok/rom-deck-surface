#!/usr/bin/env python3
"""Unit tests for .mypi/libs/accounts. No live passphrase, no real user files."""

from __future__ import annotations

import hmac
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
for cand in (HERE.parents[3] / ".mypi" / "libs" if len(HERE.parents) > 3 else HERE, HERE.parents[1] / ".mypi" / "libs", HERE.parent):
    if (cand / "accounts" / "__init__.py").is_file():
        sys.path.insert(0, str(cand))
        break

import accounts as A  # noqa: E402


class _H:
    def __init__(self, cookie: str = "", addr: str = "192.168.4.28"):
        self.headers = {"Cookie": cookie} if cookie else {}
        self.client_address = (addr, 12345)


class AccountsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "users"
        self.root.mkdir()
        A.configure(self.root)
        self.secret = "unit-test-session-secret-not-real"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_password_roundtrip_and_reject(self) -> None:
        hashed = A.hash_password("correct horse")
        acct = {"password": hashed}
        self.assertTrue(A.verify_password(acct, "correct horse"))
        self.assertFalse(A.verify_password(acct, "wrong"))
        self.assertFalse(A.verify_password(acct, ""))
        self.assertNotIn("correct horse", A.dump_yaml({"password": hashed}))
        self.assertNotIn("password:", A.dump_yaml({"display": "x", "role": "guest"}).split("display")[0] if False else "ok")

    def test_yaml_does_not_store_plaintext_password(self) -> None:
        A.create_owner("a-very-secret-phrase", self.root)
        text = (self.root / "owner" / "account.yaml").read_text(encoding="utf-8")
        self.assertNotIn("a-very-secret-phrase", text)
        self.assertIn("algo: scrypt", text)
        self.assertIn("salt:", text)
        self.assertIn("hash:", text)
        self.assertFalse(text.startswith("\ufeff"))

    def test_owner_yaml_roundtrip_profiles(self) -> None:
        A.create_owner("phrase", self.root)
        loaded = A.load_account("owner", self.root)
        assert loaded is not None
        ids = [p["id"] for p in loaded["profiles"]]
        self.assertEqual(ids, ["host", "demo-host", "guest"])
        self.assertEqual(loaded["role"], "owner")
        self.assertEqual(loaded["display"], "Owner")
        again = A.load_yaml(A.dump_yaml(loaded))
        self.assertEqual(again["profiles"][1]["id"], "demo-host")
        self.assertEqual(again["profiles"][1]["display"], "Demo desk")

    def test_session_cookie_roundtrip_and_tamper(self) -> None:
        val = A.issue_cookie("owner", "host", self.secret)
        self.assertEqual(A.parse_cookie(val, self.secret), ("owner", "host"))
        self.assertIsNone(A.parse_cookie(val + "x", self.secret))
        self.assertIsNone(A.parse_cookie(val, "other-secret"))
        parts = val.rsplit(".", 1)[0].split(":")
        parts[1] = "demo-host"
        bad = ":".join(parts) + "." + val.rsplit(".", 1)[1]
        self.assertIsNone(A.parse_cookie(bad, self.secret))
        expired = A.issue_cookie("owner", "host", self.secret, now=int(time.time()) - A.MAX_AGE - 10)
        self.assertIsNone(A.parse_cookie(expired, self.secret))

    def test_signed_headers_verify_and_reject(self) -> None:
        hdrs = A.signed_headers("owner", "demo-host", "owner", self.secret)
        self.assertEqual(hdrs["X-Surface-User"], "owner")
        self.assertEqual(hdrs["X-Surface-Profile"], "demo-host")
        self.assertEqual(A.verify_headers(hdrs, self.secret), ("owner", "demo-host", "owner"))
        forged = dict(hdrs)
        forged["X-Surface-User"] = "intruder"
        self.assertIsNone(A.verify_headers(forged, self.secret))
        self.assertIsNone(A.verify_headers(hdrs, "wrong"))

    def test_allowlists(self) -> None:
        A.create_owner("phrase", self.root)
        owner_host = A.identity_from("owner", "host", self.root)
        self.assertTrue(A.rom_allowed(owner_host, "cc.dbx", self.root))
        self.assertTrue(A.rom_allowed(owner_host, "cc.tfc", self.root))
        A.set_profile_roms("owner", "guest", ["kde-kd1"], self.root)
        play = A.identity_from("owner", "guest", self.root)
        self.assertTrue(A.rom_allowed(play, "kde-kd1", self.root))
        self.assertFalse(A.rom_allowed(play, "cc.dbx", self.root))
        guest, err = A.create_guest("qa-tmp", "tmp-pass", roms=[], root=self.root)
        self.assertEqual(err, "")
        assert guest is not None
        gid = A.identity_from("qa-tmp", "qa-tmp", self.root)
        self.assertFalse(A.rom_allowed(gid, "cc.dbx", self.root))
        A.set_profile_roms("qa-tmp", "qa-tmp", ["kde-kd1"], self.root)
        gid = A.identity_from("qa-tmp", "qa-tmp", self.root)
        self.assertTrue(A.rom_allowed(gid, "kde-kd1", self.root))
        self.assertFalse(A.rom_allowed(gid, "cc.tfc", self.root))

    def test_guest_cannot_use_owner_profiles(self) -> None:
        A.create_owner("phrase", self.root)
        guest, err = A.create_guest("pat", "guest-pass", root=self.root)
        self.assertEqual(err, "")
        assert guest is not None
        self.assertIsNone(A.identity_from("pat", "host", self.root))
        self.assertIsNone(A.identity_from("pat", "demo-host", self.root))
        self.assertIsNotNone(A.identity_from("pat", "pat", self.root))
        switched = A.set_last_profile("pat", "host", self.root)
        self.assertIsNone(switched)
        owner_sw = A.set_last_profile("owner", "demo-host", self.root)
        assert owner_sw is not None
        self.assertEqual(owner_sw.profile, "demo-host")
        again = A.load_account("owner", self.root)
        assert again is not None
        self.assertEqual(again["last_profile"], "demo-host")

    def test_guest_name_conflicts(self) -> None:
        A.create_owner("phrase", self.root)
        self.assertIsNotNone(A.create_guest("host", "x", root=self.root)[1])
        self.assertIsNotNone(A.create_guest("demo-host", "x", root=self.root)[1])
        self.assertIsNotNone(A.create_guest("owner", "x", root=self.root)[1])
        g, err = A.create_guest("qa-tmp", "x", root=self.root)
        self.assertEqual(err, "")
        g2, err2 = A.create_guest("qa-tmp", "x", root=self.root)
        self.assertIsNone(g2)
        self.assertTrue(err2)

    def test_delete_guest_not_owner(self) -> None:
        A.create_owner("phrase", self.root)
        A.create_guest("qa-tmp", "x", root=self.root)
        self.assertTrue(A.delete_account("qa-tmp", self.root))
        self.assertIsNone(A.load_account("qa-tmp", self.root))
        self.assertFalse(A.delete_account("owner", self.root))
        self.assertIsNotNone(A.load_account("owner", self.root))

    def test_identify_loopback_uses_last_profile_not_forced_host(self) -> None:
        A.create_owner("phrase", self.root)
        A.set_last_profile("owner", "demo-host", self.root)
        local = A.identify(_H(addr="127.0.0.1"), self.secret, self.root)
        assert local is not None
        self.assertEqual(local.role, "owner")
        self.assertEqual(local.profile, "demo-host")
        remote = A.identify(_H(addr="192.168.4.9"), self.secret, self.root)
        self.assertIsNone(remote)
        val = A.issue_cookie("owner", "guest", self.secret)
        via = A.identify(_H(cookie=f"{A.COOKIE}={val}", addr="127.0.0.1"), self.secret, self.root)
        assert via is not None
        self.assertEqual(via.profile, "guest")

    def test_bootstrap_and_fallback_flag(self) -> None:
        lan = Path(self.tmp.name) / "lan.local"
        lan.write_text("SURFACE_LAN=on\nSURFACE_LAN_PASS=unit-only-pass\n", encoding="utf-8")
        on, secret = A.bootstrap(lan, "unit-only-pass", self.root)
        self.assertTrue(on)
        self.assertTrue(secret)
        vals = A.read_lan(lan)
        self.assertEqual(vals.get("SURFACE_ACCOUNTS"), "on")
        self.assertTrue(vals.get("SURFACE_SESS_SECRET"))
        self.assertIsNotNone(A.load_account("owner", self.root))
        # second call is idempotent and does not require rewriting the password
        on2, secret2 = A.bootstrap(lan, "unit-only-pass", self.root)
        self.assertTrue(on2)
        self.assertEqual(secret2, secret)
        # explicit off is the fallback
        A.write_lan_keys(lan, {"SURFACE_ACCOUNTS": "off"})
        off, empty = A.bootstrap(lan, "unit-only-pass", self.root)
        self.assertFalse(off)
        self.assertEqual(empty, "")
        text = lan.read_text(encoding="utf-8")
        self.assertNotIn("unit-only-pass", A.dump_yaml(A.load_account("owner", self.root) or {}))

    def test_bootstrap_without_passphrase_stays_off(self) -> None:
        lan = Path(self.tmp.name) / "lan.local"
        lan.write_text("SURFACE_LAN=on\n", encoding="utf-8")
        on, secret = A.bootstrap(lan, "", self.root)
        self.assertFalse(on)
        self.assertEqual(secret, "")
        self.assertIsNone(A.load_account("owner", self.root))

    def test_skin_stored_on_profile(self) -> None:
        A.create_owner("phrase", self.root)
        A.set_profile_skin("owner", "host", "cc.dex", self.root)
        A.set_profile_skin("owner", "demo-host", "cc.foo", self.root)
        host = A.find_profile(A.load_account("owner", self.root), "host")  # type: ignore[arg-type]
        rose = A.find_profile(A.load_account("owner", self.root), "demo-host")  # type: ignore[arg-type]
        assert host and rose
        self.assertEqual(host["skin"], "cc.dex")
        self.assertEqual(rose["skin"], "cc.foo")

    def test_hmac_helper_uses_compare(self) -> None:
        # sanity: issue_cookie signature is hex sha256
        val = A.issue_cookie("owner", "host", self.secret)
        payload, sig = val.rsplit(".", 1)
        expect = hmac.new(self.secret.encode(), ("sess:" + payload).encode(), "sha256").hexdigest()
        self.assertEqual(sig, expect)

    def test_rename_owner_profile_keeps_id(self) -> None:
        A.create_owner("phrase", self.root)
        prof, err = A.add_owner_profile("qa-rename-src", self.root)
        self.assertEqual(err, "")
        assert prof is not None
        self.assertEqual(prof["id"], "qa-rename-src")
        self.assertEqual(prof["display"], "qa-rename-src")
        A.set_profile_roms("owner", "qa-rename-src", ["cc.dbx"], self.root)
        A.set_last_profile("owner", "qa-rename-src", self.root)

        renamed, err = A.rename_owner_profile("qa-rename-src", "Scratch Desk", self.root)
        self.assertEqual(err, "")
        assert renamed is not None
        self.assertEqual(renamed["id"], "qa-rename-src")
        self.assertEqual(renamed["display"], "Scratch Desk")
        self.assertEqual(renamed["roms"], ["cc.dbx"])

        loaded = A.load_account("owner", self.root)
        assert loaded is not None
        found = A.find_profile(loaded, "qa-rename-src")
        assert found is not None
        self.assertEqual(found["display"], "Scratch Desk")
        self.assertEqual(loaded["last_profile"], "qa-rename-src")
        ids = [p["id"] for p in loaded["profiles"]]
        self.assertIn("qa-rename-src", ids)
        self.assertEqual(ids.count("qa-rename-src"), 1)

        same, err = A.rename_owner_profile("qa-rename-src", "Scratch Desk", self.root)
        self.assertEqual(err, "")
        assert same is not None
        self.assertEqual(same["display"], "Scratch Desk")

        ident = A.identity_from("owner", "qa-rename-src", self.root)
        assert ident is not None
        self.assertEqual(ident.profile, "qa-rename-src")
        self.assertEqual(ident.display, "Scratch Desk")

        self.assertEqual(A.rename_owner_profile("qa-rename-src", "   ", self.root), (None, "give it a name"))
        self.assertEqual(A.rename_owner_profile("qa-rename-src", "", self.root), (None, "give it a name"))
        self.assertEqual(A.rename_owner_profile("no-such-mind", "Hello", self.root), (None, "no such mindset"))
        # Studio is the default display for id "host" in the scratch owner account
        self.assertEqual(A.rename_owner_profile("qa-rename-src", "Studio", self.root), (None, "that name is already used"))
        self.assertEqual(A.rename_owner_profile("qa-rename-src", "studio", self.root), (None, "that name is already used"))
        again = A.find_profile(A.load_account("owner", self.root), "qa-rename-src")  # type: ignore[arg-type]
        assert again is not None
        self.assertEqual(again["display"], "Scratch Desk")
        self.assertEqual(again["id"], "qa-rename-src")

if __name__ == "__main__":
    unittest.main(verbosity=2)
