"""Registry fixes found while verifying the Dec 29 batch end to end."""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

SURF = Path(__file__).resolve().parents[1]
if str(SURF) not in sys.path:
    sys.path.insert(0, str(SURF))

import folder_registry as fr  # noqa: E402


def _tmp_with_user_folder(root: Path, mypi: Path) -> Path:
    user = root / "user-added"
    user.mkdir()
    gone = root / "gone"
    gone.mkdir()
    fr.write_registry_atomic(
        mypi / "connectors.yaml.tmp",
        [{"id": "u1", "name": "User Added", "path": str(user), "icon": ""}],
        [fr.real_key(gone)],
    )
    return gone


def test_complete_tmp_restored_when_registry_empty_and_no_legacy():
    with tempfile.TemporaryDirectory(prefix="reg-tmp-good-") as td:
        root = Path(td)
        mypi = root / ".mypi"
        mypi.mkdir()
        gone = _tmp_with_user_folder(root, mypi)
        (mypi / "connectors.yaml").write_text("", encoding="utf-8")
        fr.sync_registry(mypi, my_files=root / "my-files", include_home_rosewood=False)
        rows, removed, _, valid = fr.read_registry(mypi / "connectors.yaml")
        assert valid
        assert any(r["name"] == "User Added" for r in rows)
        assert fr.real_key(gone) in removed
        assert not (mypi / "connectors.yaml.tmp").exists()


def test_complete_tmp_restored_when_registry_missing():
    with tempfile.TemporaryDirectory(prefix="reg-tmp-missing-") as td:
        root = Path(td)
        mypi = root / ".mypi"
        mypi.mkdir()
        _tmp_with_user_folder(root, mypi)
        fr.sync_registry(mypi, my_files=root / "my-files", include_home_rosewood=False)
        rows, _, _, valid = fr.read_registry(mypi / "connectors.yaml")
        assert valid and any(r["name"] == "User Added" for r in rows)


def test_valid_registry_wins_over_leftover_tmp():
    with tempfile.TemporaryDirectory(prefix="reg-tmp-valid-") as td:
        root = Path(td)
        mypi = root / ".mypi"
        mypi.mkdir()
        keep = root / "keep"
        keep.mkdir()
        fr.write_registry_atomic(mypi / "connectors.yaml", [{"id": "k1", "name": "Keep", "path": str(keep)}], [])
        _tmp_with_user_folder(root, mypi)
        fr.sync_registry(mypi, my_files=root / "my-files", include_home_rosewood=False)
        rows, _, _, _ = fr.read_registry(mypi / "connectors.yaml")
        assert any(r["name"] == "Keep" for r in rows)
        assert not any(r["name"] == "User Added" for r in rows)
        assert not (mypi / "connectors.yaml.tmp").exists()


def test_removed_legacy_datbox_folder_does_not_come_back_as_new_folder():
    with tempfile.TemporaryDirectory(prefix="reg-legacy-removed-") as td:
        root = Path(td)
        mypi = root / ".mypi"
        (mypi / "decks").mkdir(parents=True)
        (mypi / "decks" / "card.md").write_text("card", encoding="utf-8")
        roms = [{"id": "cc.dbx", "title": "datBOX"}]
        fr.sync_registry(mypi, my_files=root / "my-files", roms=roms, include_home_rosewood=False)
        rows, _, head, _ = fr.read_registry(mypi / "connectors.yaml")
        assert any(r["name"] == "datBOX" for r in rows)
        kept = [r for r in rows if r["name"] != "datBOX"]
        fr.write_registry_atomic(mypi / "connectors.yaml", kept, [fr.real_key(mypi / "decks")], head)
        for _ in range(2):  # restart, then a ROM update re-sync
            fr.sync_registry(mypi, my_files=root / "my-files", roms=roms, include_home_rosewood=False)
        rows, removed, _, _ = fr.read_registry(mypi / "connectors.yaml")
        assert not any(r["name"] == "datBOX" for r in rows)
        assert not (mypi / "datBOX").exists()
        assert (mypi / "decks" / "card.md").read_text(encoding="utf-8") == "card"
