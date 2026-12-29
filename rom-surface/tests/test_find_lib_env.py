"""Host _rom_env FIND_LIB guard tests."""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

SURF = Path(__file__).resolve().parents[1]
if str(SURF) not in sys.path:
    sys.path.insert(0, str(SURF))

import server as srf


def test_rom_env_omits_missing_find_lib(monkeypatch):
    with tempfile.TemporaryDirectory(prefix="host-fl-missing-") as td:
        mypi = Path(td) / ".mypi"
        mypi.mkdir()
        monkeypatch.setattr(srf, "_MYPI", mypi)
        monkeypatch.delenv("FIND_LIB", raising=False)
        env = srf._rom_env()
        assert "FIND_LIB" not in env


def test_rom_env_strips_stale_env_find_lib(monkeypatch):
    with tempfile.TemporaryDirectory(prefix="host-fl-stale-") as td:
        mypi = Path(td) / ".mypi"
        mypi.mkdir()
        monkeypatch.setattr(srf, "_MYPI", mypi)
        monkeypatch.setenv("FIND_LIB", str(Path(td) / "nonexistent"))
        env = srf._rom_env()
        assert "FIND_LIB" not in env


def test_rom_env_sets_find_lib_when_present_or_symlinked(monkeypatch):
    with tempfile.TemporaryDirectory(prefix="host-fl-ok-") as td:
        root = Path(td)
        target = root / "real-find"
        target.mkdir()
        (target / "find_engine.py").write_text("# stub\n", encoding="utf-8")
        mypi = root / ".mypi"
        (mypi / "libs").mkdir(parents=True)
        (mypi / "libs" / "find").symlink_to(target)
        monkeypatch.setattr(srf, "_MYPI", mypi)
        monkeypatch.delenv("FIND_LIB", raising=False)
        env = srf._rom_env()
        assert env.get("FIND_LIB") == str(mypi / "libs" / "find")
