#!/usr/bin/env python3
"""updater.code_path_ok: python code under .mypi/libs/<lib>/ (accounts included) is code; data stays refused."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import updater  # noqa: E402


class CodePaths(unittest.TestCase):
    def test_lib_code_is_allowed_including_accounts(self) -> None:
        for rel in (".mypi/libs/accounts/__init__.py", ".mypi/libs/cabs/connections.py", ".mypi/libs/connectors/x.py",
                    ".mypi/libs/find/tools/lift.py", ".mypi/libs/colorpick/colorpick.js", ".mypi/libs/sky/__init__.py"):
            self.assertTrue(updater.code_path_ok(rel), rel)

    def test_data_is_still_refused(self) -> None:
        for rel in (".mypi/users/owner/account.yaml", ".mypi/users/guest-x/account.yaml",
                    ".mypi/libs/accounts/account.yaml", ".mypi/libs/accounts/accounts.yaml", ".mypi/libs/accounts/users/owner.py",
                    ".mypi/libs/accounts/data/profile.py", ".mypi/libs/accounts/profiles.json", ".mypi/libs/accounts/lan.local",
                    ".mypi/libs/accounts/accounts_store.py", ".mypi/libs/accounts/secret_key.py", ".mypi/libs/accounts/__pycache__/x.pyc",
                    ".mypi/libs/accounts/store/tokens.py", ".mypi/decks/a.yaml", ".mypi/data/x.py",
                    "Maker_CC/ROM_DECK/rom-surface/data/layout.json", "Maker_CC/ROM_DECK/rom-surface/data/local-desk/owner/account.yaml",
                    "Maker_CC/ROM_DECK/rom-surface/data/styles/host.css", "Maker_CC/X/users/a.py", "../etc/passwd", "/abs/x.py"):
            self.assertFalse(updater.code_path_ok(rel), rel)

    def test_rom_code_unchanged(self) -> None:
        self.assertTrue(updater.code_path_ok("Maker_CC/ROM_DECK/rom-surface/server.py"))
        self.assertTrue(updater.code_path_ok("Maker_CC/ROM_DECK/rom-surface/rom/app.js"))
        self.assertFalse(updater.code_path_ok("Maker_CC/ROM_DECK/rom-surface/lan.local"))
        self.assertFalse(updater.code_path_ok("Maker_CC/ROM_DECK/rom-surface/active.json"))


if __name__ == "__main__":
    unittest.main(verbosity=1)
