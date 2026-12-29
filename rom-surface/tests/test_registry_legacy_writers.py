"""Older fileCAB saves keep only schema, sku and connectors; the host restores the rest."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

SURF = Path(__file__).resolve().parents[1]
if str(SURF) not in sys.path:
    sys.path.insert(0, str(SURF))

import folder_registry as fr

yaml = pytest.importorskip("yaml")


@pytest.fixture
def desk(tmp_path):
    mypi = tmp_path / ".mypi"
    (mypi / "decks").mkdir(parents=True)
    (mypi / "decks" / "card.md").write_text("card", encoding="utf-8")
    (mypi / "roseDIARY").mkdir()
    (mypi / "roseDIARY" / "day.md").write_text("day", encoding="utf-8")
    gone = tmp_path / "gone"
    gone.mkdir()
    kept = tmp_path / "kept"
    kept.mkdir()
    kw = dict(
        my_files=tmp_path / "my-files",
        roms=[{"id": "cc.dbx", "title": "datBOX"}],
        include_home_rosewood=False,
    )
    fr.sync_registry(mypi, **kw)
    reg = mypi / "connectors.yaml"
    doc = yaml.safe_load(reg.read_text())
    doc["connectors"] = [r for r in doc["connectors"] if r.get("name") not in ("datBOX", "roseDIARY")]
    doc["connectors"].append({"id": "kept1", "name": "Kept", "path": str(kept), "icon": "", "color": "#123456", "starred": True})
    doc["removed"] = [str(mypi / "decks"), str(gone), "rom:datbox", "rom:rosediary"]
    doc["migrated_from"] = str(tmp_path / "old.yaml")
    doc["custom"] = {"labels": ["one", "two"]}
    reg.write_text(yaml.safe_dump(doc, sort_keys=False))
    fr.protect_registry(reg)
    return tmp_path, mypi, reg, kw


def old_save(reg, change=None):
    doc = yaml.safe_load(reg.read_text())
    rows = doc["connectors"]
    if change:
        change(rows)
    reg.write_text(yaml.safe_dump({"schema": doc["schema"], "sku": doc["sku"], "connectors": rows}, sort_keys=False))


def load(reg):
    return yaml.safe_load(reg.read_text())


def test_host_start_restores_removals_and_metadata_after_old_save(desk):
    root, mypi, reg, kw = desk
    extra = root / "extra"
    extra.mkdir()
    old_save(reg, lambda rows: rows.append({"id": "extra1", "name": "Extra", "path": str(extra), "icon": ""}))
    res = fr.sync_registry(mypi, **kw)
    assert res["legacy_restored"]
    doc = load(reg)
    assert set(doc["removed"]) == {str(mypi / "decks"), str(root / "gone"), "rom:datbox", "rom:rosediary"}
    assert doc["migrated_from"] == str(root / "old.yaml")
    assert doc["custom"] == {"labels": ["one", "two"]}
    by_name = {r["name"]: r for r in doc["connectors"]}
    assert "datBOX" not in by_name and "roseDIARY" not in by_name
    assert "Extra" in by_name
    assert by_name["Kept"]["color"] == "#123456" and by_name["Kept"]["starred"] is True
    assert not (mypi / "datBOX").exists()
    fr.sync_registry(mypi, **kw)
    assert load(reg) == doc


def test_running_host_restores_and_remembers_removal_made_in_old_app(desk):
    root, mypi, reg, kw = desk
    # Remove a ROM folder in the old app, which does not record removals.
    (mypi / "bugBAY").mkdir()
    (mypi / "bugBAY" / "a.md").write_text("a")
    fr.sync_registry(mypi, **kw)
    assert any(r["name"] == "bugBAY" for r in load(reg)["connectors"])
    old_save(reg, lambda rows: rows.__setitem__(slice(None), [r for r in rows if r["name"] != "bugBAY"]))
    fr.watch_registry(reg, interval=0.02)
    for _ in range(100):
        if load(reg).get(fr.REGISTRY_FORMAT) == 1:
            break
        time.sleep(0.02)
    doc = load(reg)
    assert str(mypi / "bugBAY") in doc["removed"]
    assert "rom:bugbay" in doc["removed"]
    assert "rom:datbox" in doc["removed"]
    fr.sync_registry(mypi, **kw)
    assert not any(r["name"] in ("bugBAY", "datBOX") for r in load(reg)["connectors"])


def test_add_back_is_respected_in_old_and_new_apps(desk):
    root, mypi, reg, kw = desk
    old_save(reg, lambda rows: rows.append({"id": "back1", "name": "datBOX", "path": str(mypi / "decks"), "icon": ""}))
    fr.sync_registry(mypi, **kw)
    doc = load(reg)
    assert any(r["name"] == "datBOX" for r in doc["connectors"])
    assert "rom:datbox" not in doc["removed"]
    assert str(root / "gone") in doc["removed"]

    # Updated apps keep the marker and may clear every remaining removal.
    doc.pop("removed")
    doc["custom"] = {"labels": ["changed"]}
    reg.write_text(json.dumps(doc) + "\n")
    assert fr.protect_registry(reg) is False
    fr.sync_registry(mypi, **dict(kw, my_files=root / "my-files"))
    after = load(reg)
    assert not after.get("removed")
    assert after["custom"] == {"labels": ["changed"]}

    # A later old save must not resurrect the removals that were intentionally cleared.
    old_save(reg)
    fr.sync_registry(mypi, **kw)
    assert not load(reg).get("removed")
