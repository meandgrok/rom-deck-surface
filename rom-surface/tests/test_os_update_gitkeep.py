#!/usr/bin/env python3
"""Rosewood OS updater: .gitkeep placeholders never block an update; real tracked edits still do."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

SERVER_DIR = Path(__file__).resolve().parents[1]

DRIVER = textwrap.dedent("""
    import json, os, subprocess, sys
    from pathlib import Path
    sys.path.insert(0, os.environ["SRV"])
    import server as S
    base = Path(os.environ["BASE"])
    def git(cwd, *a):
        subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, capture_output=True)
    up, me = base / "up", base / "me"
    up.mkdir()
    git(up, "init", "-q", "-b", "main")
    (up / "roms").mkdir()
    (up / "roms" / ".gitkeep").write_text("")
    (up / "app.txt").write_text("one")
    git(up, "add", "-A"); git(up, "commit", "-qm", "one")
    git(base, "clone", "-q", str(up), str(me))
    (up / "app.txt").write_text("two")
    (up / "roms" / ".gitkeep").write_text("keep")
    git(up, "commit", "-qam", "two")
    S._os_repo_root = lambda: me
    S.sync_help_binder = lambda: {"ok": True}
    keep = me / "roms" / ".gitkeep"
    case = os.environ["CASE"]
    if case == "missing":
        keep.unlink()
    elif case == "modified":
        keep.write_text("local")
    elif case == "staged":
        git(me, "rm", "-q", "roms/.gitkeep")
    elif case == "real":
        keep.unlink()
        (me / "app.txt").write_text("mine")
    elif case == "rename":
        git(me, "mv", "roms/.gitkeep", "roms/notes.txt")
    st = S.surface_update_status(check=True)
    code, res = S.surface_update_apply()
    print("RESULT" + json.dumps({"status": st["status"], "dirty": st["dirty"], "code": code, "apply": res["status"],
        "app": (me / "app.txt").read_text(), "keep": keep.exists()}))
""")


class OsUpdateGitkeep(unittest.TestCase):
    def run_case(self, case: str) -> dict:
        with tempfile.TemporaryDirectory() as d:
            env = dict(os.environ, SRV=str(SERVER_DIR), BASE=d, CASE=case, SURFACE_DATA_DIR=str(Path(d) / "data"),
                       SURFACE_LAN_FILE=str(Path(d) / "lan.local"), SURFACE_USERS_DIR=str(Path(d) / "users"),
                       ROSEWOOD_UPDATE_REMOTE="origin", ROSEWOOD_UPDATE_BRANCH="main", PYTHONDONTWRITEBYTECODE="1")
            r = subprocess.run([sys.executable, "-c", DRIVER], env=env, capture_output=True, text=True, timeout=120)
            line = next((ln for ln in r.stdout.splitlines() if ln.startswith("RESULT")), None)
            self.assertIsNotNone(line, r.stdout + r.stderr)
            return json.loads(line[len("RESULT"):])

    def test_placeholder_changes_do_not_block(self) -> None:
        for case in ("missing", "modified", "staged"):
            with self.subTest(case=case):
                res = self.run_case(case)
                self.assertEqual(res["status"], "update_available")
                self.assertFalse(res["dirty"])
                self.assertEqual(res["code"], 200)
                self.assertEqual(res["apply"], "updated")
                self.assertEqual(res["app"], "two")
                self.assertTrue(res["keep"])

    def test_real_edits_still_block(self) -> None:
        res = self.run_case("real")
        self.assertEqual(res["status"], "dirty")
        self.assertTrue(res["dirty"])
        self.assertEqual(res["code"], 409)
        self.assertEqual(res["app"], "mine")
        self.assertFalse(res["keep"])

    def test_renaming_a_placeholder_still_blocks(self) -> None:
        res = self.run_case("rename")
        self.assertEqual(res["status"], "dirty")
        self.assertEqual(res["code"], 409)


if __name__ == "__main__":
    unittest.main()
