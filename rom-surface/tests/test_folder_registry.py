"""Tests for the shared .mypi folder registry, migration, interrupted recovery, and clasp refusal."""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

SURF = Path(__file__).resolve().parents[1]
if str(SURF) not in sys.path:
    sys.path.insert(0, str(SURF))

import folder_registry as fr


def test_fresh_seed_registers_my_files_help_and_roms_and_skips_libs_skins():
    with tempfile.TemporaryDirectory(prefix="reg-fresh-") as td:
        root = Path(td)
        mypi = root / ".mypi"
        (mypi / "libs" / "accounts").mkdir(parents=True)
        (mypi / "skins" / "VOSS.dsc").mkdir(parents=True)
        my_files = root / "my-files"
        help_dir = root / "help"
        help_dir.mkdir()
        roms = [
            {"id": "cc.tfc", "title": "fileCAB"},
            {"id": "cc.fnd", "title": "fileFIND"},
            {"id": "cc.dry", "title": "roseDIARY"},
            {"id": "cc.dbx", "title": "datBOX"},
        ]
        res = fr.sync_registry(mypi, my_files=my_files, help_dir=help_dir, roms=roms, include_home_rosewood=False)
        assert res["ok"]
        rows, removed, _, valid = fr.read_registry(mypi / "connectors.yaml")
        assert valid
        names = [r["name"] for r in rows]
        assert "My Files" in names
        assert "Help" in names
        assert "roseDIARY" in names
        assert "datBOX" in names
        assert "fileCAB" not in names
        assert "fileFIND" not in names
        assert "libs" not in names
        assert "skins" not in names
        assert (mypi / "roseDIARY").is_dir()
        assert (mypi / "datBOX").is_dir()


def test_migration_preserves_names_icons_colors_stars_and_keeps_original():
    with tempfile.TemporaryDirectory(prefix="reg-mig-") as td:
        root = Path(td)
        mypi = root / ".mypi"
        (mypi / "decks").mkdir(parents=True)  # existing datBOX cards
        (mypi / "decks" / "card1.chip").write_text("title: Card 1\n", encoding="utf-8")
        custom_dir = root / "my-art"
        custom_dir.mkdir()
        legacy = root / "old-filecab" / "store" / "connectors.yaml"
        legacy.parent.mkdir(parents=True)
        (legacy.parent / "icons").mkdir()
        (legacy.parent / "icons" / "abcd1234.png").write_bytes(b"PNGDATA")
        legacy.write_text(
            f"""schema: cc.tfc.connectors.v1
sku: cc.tfc
connectors:
  - id: c1
    name: Art Vault
    path: {json.dumps(str(custom_dir))}
    icon: "★"
    color: "#E2A39A"
    starred: true
    icon_file: abcd1234.png
""",
            encoding="utf-8",
        )
        res = fr.sync_registry(
            mypi,
            my_files=root / "my-files",
            help_dir=None,
            roms=[{"id": "cc.dbx", "title": "datBOX"}],
            legacy_candidates=[legacy],
            include_home_rosewood=False,
        )
        assert res["migrated_from"] == str(legacy)
        assert legacy.is_file()  # original untouched
        assert (mypi / "connector-icons" / "abcd1234.png").read_bytes() == b"PNGDATA"
        rows, _, _, _ = fr.read_registry(mypi / "connectors.yaml")
        art = next(r for r in rows if r["id"] == "c1")
        assert art["name"] == "Art Vault"
        assert art["icon"] == "★"
        assert art["color"] == "#E2A39A"
        assert art["starred"] is True
        assert art["icon_file"] == "abcd1234.png"
        # datBOX existing .mypi/decks is registered where it is, no duplicate .mypi/datBOX created
        dbx = [r for r in rows if r["name"] == "datBOX"]
        assert len(dbx) == 1
        assert Path(dbx[0]["path"]).resolve() == (mypi / "decks").resolve()
        assert not (mypi / "datBOX").exists()


def test_interrupted_migration_recovers_cleanly():
    with tempfile.TemporaryDirectory(prefix="reg-interrupt-") as td:
        root = Path(td)
        mypi = root / ".mypi"
        mypi.mkdir()
        # Simulate crash: half-written .tmp and corrupt/empty connectors.yaml
        (mypi / "connectors.yaml.tmp").write_text("schema: cc.tfc\nconnectors:\n  - id: half", encoding="utf-8")
        (mypi / "connectors.yaml").write_text("", encoding="utf-8")
        custom_dir = root / "notes"
        custom_dir.mkdir()
        legacy = root / "legacy" / "connectors.json"
        legacy.parent.mkdir()
        legacy.write_text(
            json.dumps({
                "schema": "cc.tfc.connectors.v1",
                "connectors": [{"id": "n1", "name": "My Notes", "path": str(custom_dir), "color": "#112233", "starred": True}],
            }),
            encoding="utf-8",
        )
        res = fr.sync_registry(mypi, my_files=root / "my-files", legacy_candidates=[legacy], include_home_rosewood=False)
        assert res["recovered_tmp"] is True
        assert not (mypi / "connectors.yaml.tmp").exists()
        rows, _, _, valid = fr.read_registry(mypi / "connectors.yaml")
        assert valid
        assert any(r["name"] == "My Notes" and r["color"] == "#112233" and r["starred"] is True for r in rows)


def test_removed_folder_stays_removed_and_dedupe_by_real_path():
    with tempfile.TemporaryDirectory(prefix="reg-rem-") as td:
        root = Path(td)
        mypi = root / ".mypi"
        diary = mypi / "roseDIARY"
        diary.mkdir(parents=True)
        (diary / "keep.txt").write_text("untouched", encoding="utf-8")
        alias = root / "diary-link"
        alias.symlink_to(diary)
        # First sync registers roseDIARY
        fr.sync_registry(mypi, my_files=root / "my-files", roms=[{"id": "cc.dry", "title": "roseDIARY"}], include_home_rosewood=False)
        # Simulate user removing roseDIARY
        rows, removed, head, _ = fr.read_registry(mypi / "connectors.yaml")
        rows = [r for r in rows if r["name"] != "roseDIARY"]
        removed.append(fr.real_key(diary))
        fr.write_registry_atomic(mypi / "connectors.yaml", rows, removed, head)
        # Re-sync on startup / install: must NOT re-add roseDIARY or its symlink, and files untouched
        fr.sync_registry(mypi, my_files=root / "my-files", roms=[{"id": "cc.dry", "title": "roseDIARY"}], include_home_rosewood=False)
        rows2, _, _, _ = fr.read_registry(mypi / "connectors.yaml")
        assert not any(fr.real_key(r["path"]) == fr.real_key(diary) for r in rows2)
        assert (diary / "keep.txt").read_text(encoding="utf-8") == "untouched"
        # Symlink dedupe check
        rows2.append({"id": "a1", "name": "My Files Alias", "path": str(alias)})
        rows2.append({"id": "a2", "name": "Real Diary", "path": str(diary)})
        deduped = fr._dedupe_rows(rows2, set())
        assert sum(1 for r in deduped if fr.real_key(r["path"]) == fr.real_key(diary)) == 1


def test_copy_verify_folder_keeps_originals():
    with tempfile.TemporaryDirectory(prefix="reg-copy-") as td:
        src = Path(td) / "old"
        dst = Path(td) / "new"
        (src / "sub").mkdir(parents=True)
        (src / "sub" / "a.md").write_text("hello", encoding="utf-8")
        res = fr.copy_verify_folder(src, dst)
        assert res["ok"] and res["copied"] == 1 and res["originals_kept"]
        assert (src / "sub" / "a.md").read_text(encoding="utf-8") == "hello"
        assert (dst / "sub" / "a.md").read_text(encoding="utf-8") == "hello"


def test_clasped_path_refused():
    with tempfile.TemporaryDirectory(prefix="reg-clasp-") as td:
        root = Path(td)
        clasped = root / "roseDIARY" / "volumes" / "v1" / "2026-12-28.rosedoc" / "clasped"
        clasped.mkdir(parents=True)
        link = root / "sneaky"
        link.symlink_to(clasped)
        assert fr.is_clasped_path(clasped)
        assert fr.is_clasped_path(link)


def test_account_folder_is_not_shared_automatically():
    with tempfile.TemporaryDirectory(prefix="reg-users-") as td:
        root = Path(td)
        mypi = root / ".mypi"
        users = mypi / "users"
        users.mkdir(parents=True)
        record = users / "account.yaml"
        record.write_text("private", encoding="utf-8")
        sync = lambda: fr.sync_registry(
            mypi, my_files=root / "my-files",
            roms=[{"id": "cc.usr", "title": "Users"}], include_home_rosewood=False)
        reg = mypi / "connectors.yaml"

        sync()
        rows, removed, head, _ = fr.read_registry(reg)
        assert not any(fr.real_key(r["path"]) == fr.real_key(users) for r in rows)

        entry = {"id": "u1", "name": "users", "path": str(users), "rom": "users"}
        fr.write_registry_atomic(reg, rows + [entry], removed, head)
        sync()
        rows, removed, head, _ = fr.read_registry(reg)
        assert not any(fr.real_key(r["path"]) == fr.real_key(users) for r in rows)
        assert record.read_text(encoding="utf-8") == "private"

        manual = {"id": "u2", "name": "Accounts", "path": str(users)}
        fr.write_registry_atomic(reg, rows + [manual], removed, head)
        sync()
        rows, _, _, _ = fr.read_registry(reg)
        assert any(r["id"] == "u2" for r in rows)
