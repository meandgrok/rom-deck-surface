"""Removed-ROM handling, visible registry problems, and a real host start (Dec 29 finish pass)."""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

SURF = Path(__file__).resolve().parents[1]
DECK = SURF.parent
if str(SURF) not in sys.path:
    sys.path.insert(0, str(SURF))

import folder_registry as fr  # noqa: E402

CAB_SYS = Path(os.environ.get("FILECAB_SYS") or (DECK.parent / "fileCAB" / "prod" / "tfc_sys"))
FIND_SYS = Path(os.environ.get("FILEFIND_SYS") or (DECK.parent / "fileFIND" / "prod" / "fnd_sys"))


def _desk(prefix="reg-rom-"):
    root = Path(tempfile.mkdtemp(prefix=prefix))
    mypi = root / ".mypi"
    (mypi / "decks" / "letters").mkdir(parents=True)
    (mypi / "decks" / "letters" / "moon.md").write_text("moon", encoding="utf-8")
    ad = root / "app-data"
    ad.mkdir()
    return root, mypi, ad


def _names(mypi: Path, root: Path):
    rows, _, _, _ = fr.read_registry(mypi / "connectors.yaml")
    out = []
    for r in rows:
        p = Path(r["path"])
        out.append((r["name"], p.relative_to(root).as_posix() if str(p).startswith(str(root)) else str(p)))
    return out


def _raw_removed(mypi: Path):
    import yaml
    doc = yaml.safe_load((mypi / "connectors.yaml").read_text(encoding="utf-8"))
    return [str(x) for x in (doc.get("removed") or [])]


def _cab_remove_and_add(mypi: Path):
    """Drive the real fileCAB remove/add functions against this registry."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("filecab_server_for_registry_test", CAB_SYS / "server.py")
    cab = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = cab
    sys.path.insert(0, str(CAB_SYS))
    spec.loader.exec_module(cab)
    old = (cab.CONNECTORS, cab.CONNECTORS_JSON)
    cab.CONNECTORS = mypi / "connectors.yaml"
    cab.CONNECTORS_JSON = mypi / "connectors.json"
    return cab, old


def test_filecab_remove_records_rom_and_no_other_datbox_folder_returns():
    root, mypi, ad = _desk()
    roms = [{"id": "cc.dbx", "title": "datBOX"}]
    kw = dict(my_files=root / "my-files", app_data=ad, roms=roms, include_home_rosewood=False)
    fr.sync_registry(mypi, **kw)
    assert ("datBOX", ".mypi/decks") in _names(mypi, root)
    cab, old = _cab_remove_and_add(mypi)
    try:
        cid = next(r["id"] for r in cab.load_connectors() if r["name"] == "datBOX")
        assert cab.remove_connector(cid)["ok"]
    finally:
        cab.CONNECTORS, cab.CONNECTORS_JSON = old
    assert "rom:datbox" in _raw_removed(mypi)
    for roms_now in (roms, roms, roms + [{"id": "cc.dry", "title": "roseDIARY"}]):  # restart, restart, ROM update
        fr.sync_registry(mypi, **dict(kw, roms=roms_now))
        listed = _names(mypi, root)
        assert not any(n == "datBOX" for n, _ in listed), listed
        assert not (mypi / "datBOX").exists()
    assert (mypi / "decks" / "letters" / "moon.md").read_text(encoding="utf-8") == "moon"


def test_removed_datbox_stays_out_when_app_data_folder_appears_later():
    root, mypi, ad = _desk()
    roms = [{"id": "cc.dbx", "title": "datBOX"}]
    kw = dict(my_files=root / "my-files", app_data=ad, roms=roms, include_home_rosewood=False)
    fr.sync_registry(mypi, **kw)
    rows, rem, head, _ = fr.read_registry(mypi / "connectors.yaml")
    gone = [r for r in rows if r["name"] == "datBOX"]
    fr.write_registry_atomic(mypi / "connectors.yaml", [r for r in rows if r not in gone],
                             rem + [fr.real_key(g["path"]) for g in gone], head)
    (ad / "datBOX").mkdir()
    (ad / "datBOX" / "later.md").write_text("later", encoding="utf-8")
    (mypi / "datBOX").mkdir()  # an empty folder an earlier build left behind
    for _ in range(2):
        fr.sync_registry(mypi, **kw)
    listed = _names(mypi, root)
    assert not any(n == "datBOX" for n, _ in listed), listed
    assert (ad / "datBOX" / "later.md").exists()


def test_add_back_restores_one_entry_at_the_folder_with_files():
    root, mypi, ad = _desk()
    roms = [{"id": "cc.dbx", "title": "datBOX"}]
    kw = dict(my_files=root / "my-files", app_data=ad, roms=roms, include_home_rosewood=False)
    fr.sync_registry(mypi, **kw)
    cab, old = _cab_remove_and_add(mypi)
    try:
        cid = next(r["id"] for r in cab.load_connectors() if r["name"] == "datBOX")
        cab.remove_connector(cid)
        fr.sync_registry(mypi, **kw)
        (mypi / "datBOX").mkdir(exist_ok=True)
        res = cab.add_connector("datBOX", str(mypi / "datBOX"), "")
        assert res["ok"], res
    finally:
        cab.CONNECTORS, cab.CONNECTORS_JSON = old
    fr.sync_registry(mypi, **kw)
    fr.sync_registry(mypi, **kw)
    listed = [p for n, p in _names(mypi, root) if n == "datBOX"]
    assert listed == [".mypi/decks"], listed
    assert not any(x.startswith("rom:") for x in _raw_removed(mypi))
    assert (mypi / "decks" / "letters" / "moon.md").exists()


def test_unreadable_registry_is_reported_as_problem():
    root, mypi, ad = _desk()
    fr.sync_registry(mypi, my_files=root / "my-files", include_home_rosewood=False)
    (mypi / "connectors.yaml").write_text("::: not yaml [\n", encoding="utf-8")
    res = fr.sync_registry(mypi, my_files=root / "my-files", include_home_rosewood=False)
    assert any("could not be read" in p for p in res["problems"]), res


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_real_host_start_writes_registry_with_my_files_help_and_datbox():
    root = Path(tempfile.mkdtemp(prefix="reg-host-"))
    desk = root / "desk"
    shutil.copytree(DECK, desk, ignore=shutil.ignore_patterns(".git", "__pycache__", "node_modules", "data"))
    (desk / "roms" / "datBOX").mkdir(parents=True, exist_ok=True)
    src_manifest = DECK.parent / "verify-desk" / "roms" / "datBOX" / "rom.manifest"
    if src_manifest.is_file():
        shutil.copy2(src_manifest, desk / "roms" / "datBOX" / "rom.manifest")
    else:
        (desk / "roms" / "datBOX" / "rom.manifest").write_text(json.dumps({"id": "cc.dbx", "title": "datBOX"}), encoding="utf-8")
    (desk / ".mypi" / "decks").mkdir(parents=True, exist_ok=True)
    (desk / ".mypi" / "decks" / "card.md").write_text("card", encoding="utf-8")
    reg = desk / ".mypi" / "connectors.yaml"
    if reg.exists():
        reg.unlink()
    port = _free_port()
    env = dict(os.environ, SURFACE_PORT=str(port), SURFACE_DATA_DIR=str(root / "surface-data"))
    log = open(root / "host.out", "w")
    proc = subprocess.Popen([sys.executable, str(desk / "rom-surface" / "server.py")], env=env, stdout=log, stderr=subprocess.STDOUT)
    try:
        ok = False
        for _ in range(80):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1) as r:
                    ok = r.status == 200
                    break
            except Exception:
                time.sleep(0.25)
        assert ok, (root / "host.out").read_text()
        assert proc.poll() is None
        assert reg.is_file(), "registry file missing after host start"
        rows, _, _, valid = fr.read_registry(reg)
        assert valid
        names = [r["name"] for r in rows]
        for want in ("My Files", "Help", "datBOX"):
            assert want in names, names
        dat = next(r for r in rows if r["name"] == "datBOX")
        assert Path(dat["path"]).resolve() == (desk / ".mypi" / "decks").resolve()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.close()
        shutil.rmtree(root, ignore_errors=True)
