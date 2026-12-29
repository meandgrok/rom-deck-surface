#!/usr/bin/env python3
"""Unit, HTTP API, Mira registration, and CLI tests for Rosewood host Drive-with-Grok surface."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

SURF_DIR = Path(__file__).resolve().parent.parent
HOST_ROOT = SURF_DIR.parent
DRIVE_CLI = HOST_ROOT / "tools" / "drive.py"

sys.path.insert(0, str(SURF_DIR))
import drive_surface  # noqa: E402
import mira_cli  # noqa: E402
import mira_sessions  # noqa: E402


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_json(url: str, method: str = "GET", body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


class DriveUnitTests(unittest.TestCase):
    def setUp(self):
        drive_surface.reset_state()

    def test_parse_say_phrases(self):
        cases = [
            ("switch full screen to datBOX", {"action": "fullscreen", "rom": "datBOX"}),
            ("full screen datBOX", {"action": "fullscreen", "rom": "datBOX"}),
            ("make datBOX fullscreen", {"action": "fullscreen", "rom": "datBOX"}),
            ("exit full screen", {"action": "exit-fullscreen"}),
            ("leave fullscreen", {"action": "exit-fullscreen"}),
            ("put roseDOC and sideCAB side by side", {"action": "tile", "roms": ["roseDOC", "sideCAB"]}),
            ("tile datBOX and roseDOC", {"action": "tile", "roms": ["datBOX", "roseDOC"]}),
            ("open roseDOC at notes/hello.rose", {"action": "open", "rom": "roseDOC", "item": "notes/hello.rose"}),
            ("focus datBOX", {"action": "focus", "rom": "datBOX"}),
            ("minimize datBOX", {"action": "minimize", "rom": "datBOX"}),
            ("restore datBOX", {"action": "restore", "rom": "datBOX"}),
            ("close roseDOC", {"action": "close", "rom": "roseDOC", "force": False}),
            ("force close roseDOC", {"action": "close", "rom": "roseDOC", "force": True}),
            ("what is open", {"action": "status"}),
            ("list roms", {"action": "roms"}),
            ("read datBOX manual", {"action": "manual", "rom": "datBOX"}),
        ]
        for phrase, expected in cases:
            with self.subTest(phrase=phrase):
                parsed, err = drive_surface.parse_say(phrase)
                self.assertEqual(err, "")
                self.assertEqual(parsed, expected)

    def test_parse_say_rejects_unknown(self):
        parsed, err = drive_surface.parse_say("do a barrel roll")
        self.assertIsNone(parsed)
        self.assertIn("could not map phrase", err)

    def test_rom_discovery_and_manual(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            dbx_dir = root / "datBOX"
            dbx_dir.mkdir()
            (dbx_dir / "rom.manifest").write_text(json.dumps({
                "id": "cc.dbx", "sku": "cc.dbx", "name": "datBOX", "version": "0.1.3"
            }), encoding="utf-8")
            (dbx_dir / "DRIVE.md").write_text("# datBOX Drive Manual\n", encoding="utf-8")

            doc_dir = root / "roseDOC"
            doc_dir.mkdir()
            (doc_dir / "rom.manifest").write_text(json.dumps({
                "id": "cc.doc", "sku": "cc.doc", "name": "roseDOC", "version": "0.1.2"
            }), encoding="utf-8")

            roms = drive_surface.list_roms(
                tiles=[],
                help_roms=[("datBOX", dbx_dir), ("roseDOC", doc_dir)],
                host_dir=SURF_DIR,
            )
            by_id = {r["id"]: r for r in roms}
            self.assertIn("cc.srf", by_id)
            self.assertTrue(by_id["cc.srf"]["has_manual"])
            self.assertEqual(by_id["cc.srf"]["manual_kind"], "DRIVE.md")

            self.assertTrue(by_id["cc.dbx"]["has_manual"])
            self.assertEqual(by_id["cc.dbx"]["manual_kind"], "DRIVE.md")
            self.assertFalse(by_id["cc.doc"]["has_manual"])

            r, err = drive_surface.resolve_rom("datbox", roms)
            self.assertEqual(err, "")
            self.assertEqual(r["id"], "cc.dbx")

            code, man = drive_surface.read_manual("datBOX", roms)
            self.assertEqual(code, 200)
            self.assertIn("datBOX Drive Manual", man["content"])

            code2, man2 = drive_surface.read_manual("host", roms)
            self.assertEqual(code2, 200)
            self.assertIn("Drive it with Grok", man2["content"])

            code3, man3 = drive_surface.read_manual("roseDOC", roms)
            self.assertEqual(code3, 404)
            self.assertFalse(man3["ok"])

    def test_mira_cli_registers_drive_and_gates_writes(self):
        clis = mira_cli.discover([], host_root=HOST_ROOT)
        drive_ent = next((c for c in clis if c["name"] == "drive"), None)
        self.assertIsNotNone(drive_ent)
        self.assertEqual(drive_ent["kind"], "host")
        self.assertFalse(mira_cli.is_write(drive_ent, ["status", "--json"]))
        self.assertFalse(mira_cli.is_write(drive_ent, ["--as", "Grok", "roms"]))
        self.assertFalse(mira_cli.is_write(drive_ent, ["manual", "datBOX"]))
        self.assertTrue(mira_cli.is_write(drive_ent, ["fullscreen", "datBOX"]))
        self.assertTrue(mira_cli.is_write(drive_ent, ["close", "roseDOC"]))

    def test_mira_audit_log_persists_actor(self):
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td)
            res = drive_surface.log_drive_action(data_dir, "Grok", "Switched full screen to datBOX")
            self.assertTrue(res["ok"])
            sess = mira_sessions.read_session(data_dir, res["session_id"])
            self.assertIsNotNone(sess)
            self.assertEqual(sess["entries"][-1]["source"], "Drive · Grok")
            self.assertEqual(sess["entries"][-1]["message"], "Switched full screen to datBOX")


class DriveHttpAndCliTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.data_dir = root / "data"
        cls.data_dir.mkdir()
        cls.roms_dir = root / "roms"
        cls.roms_dir.mkdir()

        # Create two lightweight static mock ROMs for isolated HTTP/CLI testing
        for name, sku, has_man in [("datBOX", "cc.dbx", True), ("roseDOC", "cc.doc", False)]:
            rd = cls.roms_dir / name
            rd.mkdir()
            (rd / "rom.manifest").write_text(json.dumps({
                "id": sku, "sku": sku, "name": name, "version": "0.1.0",
                "launchable": True, "entry": "index.html",
            }), encoding="utf-8")
            (rd / "index.html").write_text(f"<!doctype html><title>{name}</title><h1>{name}</h1>", encoding="utf-8")
            if has_man:
                (rd / "DRIVE.md").write_text(f"# {name} Drive Manual\nUse carefully.\n", encoding="utf-8")

        cls.port = _free_port()
        cls.base_url = f"http://127.0.0.1:{cls.port}"
        env = dict(os.environ)
        env.update({
            "SURFACE_PORT": str(cls.port),
            "SURFACE_DATA_DIR": str(cls.data_dir),
            "SURFACE_NO_WATCHDOG": "1",
            "DECK_HOST_ROMS": str(cls.roms_dir),
        })
        cls.proc = subprocess.Popen(
            [sys.executable, str(SURF_DIR / "server.py")],
            cwd=str(SURF_DIR),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        deadline = time.time() + 10
        ready = False
        while time.time() < deadline:
            try:
                code, j = _http_json(f"{cls.base_url}/api/health")
                if code == 200 and j.get("ok"):
                    ready = True
                    break
            except Exception:
                time.sleep(0.15)
        if not ready:
            cls.proc.terminate()
            out = (cls.proc.stdout.read() if cls.proc.stdout else b"").decode("utf-8", errors="replace")
            raise RuntimeError(f"scratch server failed to start:\n{out}")

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        try:
            cls.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            cls.proc.kill()
        cls.tmp.cleanup()

    def _run_cli(self, *args: str) -> tuple[int, dict]:
        proc = subprocess.run(
            [sys.executable, str(DRIVE_CLI), "--url", self.base_url, "--json", *args],
            capture_output=True, text=True, timeout=10,
        )
        payload = json.loads(proc.stdout) if proc.stdout.strip() else {}
        return proc.returncode, payload

    def test_01_status_roms_and_manual(self):
        rc, st = self._run_cli("status")
        self.assertEqual(rc, 0)
        self.assertTrue(st["ok"])
        self.assertEqual(st["port"], self.port)

        rc, rms = self._run_cli("roms")
        self.assertEqual(rc, 0)
        by_id = {r["id"]: r for r in rms["roms"]}
        self.assertIn("cc.srf", by_id)
        self.assertIn("cc.dbx", by_id)
        self.assertIn("cc.doc", by_id)
        self.assertTrue(by_id["cc.dbx"]["has_manual"])
        self.assertFalse(by_id["cc.doc"]["has_manual"])

        rc, man = self._run_cli("manual", "datBOX")
        self.assertEqual(rc, 0)
        self.assertIn("datBOX Drive Manual", man["content"])

        rc, hman = self._run_cli("manual", "host")
        self.assertEqual(rc, 0)
        self.assertIn("Rosewood OS", hman["content"])

    def test_02_open_fullscreen_tile_and_say(self):
        rc, res = self._run_cli("--as", "Grok", "open", "datBOX", "cards/satoshi.rose")
        self.assertEqual(rc, 0, res)
        self.assertEqual(res["action"], "open")
        self.assertEqual(res["item"], "cards/satoshi.rose")

        rc, res = self._run_cli("--as", "Grok", "say", "switch full screen to datBOX")
        self.assertEqual(rc, 0, res)
        self.assertEqual(res["action"], "fullscreen")
        self.assertEqual(res["rom"], "cc.dbx")

        rc, res = self._run_cli("--as", "Grok", "exit-fullscreen")
        self.assertEqual(rc, 0, res)
        self.assertEqual(res["action"], "exit-fullscreen")

        rc, res = self._run_cli("--as", "Grok", "say", "put roseDOC and sideCAB side by side")
        self.assertEqual(rc, 0, res)
        self.assertEqual(res["action"], "tile")
        self.assertIn("cc.doc", res["roms"])

    def test_03_close_refuses_dirty_until_force_and_logs_to_mira(self):
        # Mark roseDOC dirty
        code, d = _http_json(
            f"{self.base_url}/api/drive/dirty",
            method="POST",
            body={"rom": "roseDOC", "dirty": True, "reason": "unsaved edits in draft.rose"},
        )
        self.assertEqual(code, 200, d)
        self.assertTrue(d["dirty"])

        # Close without --force MUST refuse
        rc, res = self._run_cli("--as", "Grok", "close", "roseDOC")
        self.assertNotEqual(rc, 0)
        self.assertTrue(res.get("refused"))
        self.assertIn("[marked dirty by caller: unsaved edits in draft.rose]", res.get("reason", ""))

        # Close with --force succeeds
        rc, res = self._run_cli("--as", "Grok", "close", "roseDOC", "--force")
        self.assertEqual(rc, 0, res)
        self.assertTrue(res["ok"])

        # Verify Mira session history recorded the actor and refusal
        sessions = mira_sessions.list_sessions(self.data_dir)
        self.assertTrue(sessions, "expected persisted Mira drive session")
        sess = mira_sessions.read_session(self.data_dir, sessions[0]["id"])
        msgs = [e["message"] for e in sess["entries"]]
        srcs = {e["source"] for e in sess["entries"]}
        self.assertIn("Drive · Grok", srcs)
        self.assertTrue(any("Refused to close roseDOC" in m for m in msgs), msgs)

    def test_04_cli_refuses_non_loopback_url(self):
        proc = subprocess.run(
            [sys.executable, str(DRIVE_CLI), "--url", "http://192.168.1.99:43177", "--json", "status"],
            capture_output=True, text=True, timeout=5,
        )
        self.assertNotEqual(proc.returncode, 0)
        payload = json.loads(proc.stdout)
        self.assertFalse(payload["ok"])
        self.assertIn("loopback", payload["error"].lower())

    def test_05_mira_cli_list_includes_drive(self):
        code, res = _http_json(f"{self.base_url}/api/mira/cli/list")
        self.assertEqual(code, 200, res)
        names = [c["name"] for c in res.get("clis", [])]
        self.assertIn("drive", names)


if __name__ == "__main__":
    unittest.main()
