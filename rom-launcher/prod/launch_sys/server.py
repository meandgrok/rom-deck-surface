#!/usr/bin/env python3
"""
ROM Launcher · cc.lch
Primary Deck Host face — start menu for ROMs.

ROM Cat (catalog.json) is identity source of truth: names, chip codes,
descriptions, producers, launcher_show. launches.json recipes are launch
mechanics only: run_script, port, broken / coming_soon flags.

Quiet spawn via run-in-deck-host.py.
"""

from __future__ import annotations

import json
import mimetypes
import os
import shlex
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
import urllib.error
import urllib.request
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent
# launch_sys -> prod -> rom-launcher -> ROM_DECK (repo root) -> Maker_CC -> the Pocket ROMs tree
# Shipped = launched by Deck Host.exe (it exports DECK_HOST_EXE). Dev behaves as before.
SHIPPED = bool(os.environ.get("DECK_HOST_EXE", "").strip())
# dev: the Pocket ROMs tree root when ROM DECK sits at <tree>/Maker_CC/ROM_DECK; a standalone
# clone uses the repo root itself. shipped: the app folder (dist\Deck Host) - no repo assumed.
DECK_ROOT = ROOT.parents[2]  # launch_sys -> prod -> rom-launcher -> ROM_DECK (the repo root)
_IN_TREE = len(DECK_ROOT.parents) > 1 and DECK_ROOT.parent.name == "Maker_CC"
ALICE = ROOT.parents[2] if SHIPPED else (DECK_ROOT.parents[1] if _IN_TREE else DECK_ROOT)
# Dev: ROM Cat (Maker_CC/ROM-CAT) owns the catalog, so one file drives both.
# Shipped exe: use the bundled catalog and cart css beside this file.
ROMCAT_SYS = ALICE / "Maker_CC" / "ROM-CAT" / "prod" / "romcat_sys"
LOCAL_CATALOG = ROOT / "data" / "catalog.json"
BUNDLED_CART_CSS = ROOT / "rom-cart-face.css"
DEWEY_CATALOG = LOCAL_CATALOG if SHIPPED else ROMCAT_SYS / "data" / "catalog.json"
DEWEY_CART_CSS = BUNDLED_CART_CSS if SHIPPED else ROMCAT_SYS / "rom-cart-face.css"
# launches.json recipes point into the dev repo: dev-only.
LAUNCHES = ROOT / "data" / ("launches.ship.json" if SHIPPED else "launches.json")
# Shelf only = list just the carts installed on the shelf (no catalog tiles for roms that are not here).
# On when shipped, or when ROM Cat is not beside this deck (a bare Surface on any OS has no roms behind
# the bundled catalog). DECK_HOST_SHELF_ONLY=1/0 forces it either way. A full repo (CS9, Rosewood) keeps its tiles.
_SHELF_ENV = os.environ.get("DECK_HOST_SHELF_ONLY", "").strip().lower()
SHELF_ONLY = (_SHELF_ENV in ("1", "on", "yes", "true")) if _SHELF_ENV else (SHIPPED or not DEWEY_CATALOG.is_file())
HOST = "127.0.0.1"
PORT = 43170
SEATED_PORT_BASE = 43200
SEATED_PORT_MAX = 43399
DECK_HOST_PY = (ALICE / "shell" / "deck_host.py") if (SHIPPED or not _IN_TREE) else (DECK_ROOT / "shell" / "deck_host.py")

# Known ROM ports not yet in launches.json (still get unstuck)
EXTRA_UNSTICK_PORTS = (
    42960,  # Great Road Mapper
    42962,  # ReqRep
    43111,  # meta-time-machine (sometimes)
    43145,  # Eddy's Encoder
)


def python_for_carts() -> str:
    """Real Python for ROM servers. Deck Host.exe exports DECK_HOST_PYTHON."""
    env = os.environ.get("DECK_HOST_PYTHON", "").strip()
    if env and Path(env).is_file():
        return env
    return sys.executable


_PY_NAMES = {"python", "pythonw", "python3", "python.exe", "pythonw.exe", "python3.exe", "py", "py.exe"}


def _is_python_exe(tok: str) -> bool:
    name = Path(tok.strip('"')).name.lower()
    return name in _PY_NAMES or (name.startswith("python3") and name.endswith(".exe"))


def _on_shelf(folder: Path) -> bool:
    try:
        f = folder.resolve()
    except OSError:
        return False
    for root in shelf_dirs():
        try:
            f.relative_to(root.resolve())
            return True
        except (ValueError, OSError):
            continue
    return False


def cart_spawn(spawn: str, folder: Path) -> str:
    """Installed (.rom) carts always, and any cart when shipped: swap a python
    interpreter (bare `python` or a saved absolute path) for python_for_carts()."""
    s = (spawn or "").strip()
    if not s or not (SHIPPED or _on_shelf(folder)):
        return s
    if s.startswith('"'):
        end = s.find('"', 1)
        head, rest = (s[1:end], s[end + 1:]) if end > 0 else (s, "")
    else:
        low = s.lower()
        cut = low.find(".exe ")
        if cut > 0 and _is_python_exe(s[: cut + 4]):
            head, rest = s[: cut + 4], s[cut + 4:]
        else:
            head, _, rest = s.partition(" ")
            rest = " " + rest if rest else ""
    if not _is_python_exe(head):
        return s
    py = python_for_carts()
    q = f'"{py}"' if " " in py else py
    return q + rest


def spawn_text(spawn: Any) -> str:
    """rom.manifest and links.json may keep spawn as an argv list (["python", "prod\\x_sys\\server.py"]).
    Deck Host's --spawn takes one command line, so join the list instead of str()-ing it."""
    if isinstance(spawn, (list, tuple)):
        if os.name != "nt":
            # Linux: forward slashes and POSIX quoting
            return shlex.join([str(x).replace("\\", "/") for x in spawn])
        return subprocess.list2cmdline([str(x) for x in spawn])
    s = str(spawn or "")
    return s.replace("\\", "/") if os.name != "nt" else s


def deck_host_cmd() -> list[str]:
    """Command that opens a Deck Host window: the shipped exe, else python deck_host.py."""
    exe = os.environ.get("DECK_HOST_EXE", "").strip()
    if exe and Path(exe).is_file():
        return [exe]
    return [python_for_carts(), str(DECK_HOST_PY)]


def load_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def catalog_path() -> Path | None:
    """ROM Cat's catalog when that product is here, else the deck's installed catalog."""
    if DEWEY_CATALOG.is_file():
        return DEWEY_CATALOG
    if LOCAL_CATALOG.is_file():
        return LOCAL_CATALOG
    return None


def catalog_path_for_write() -> Path:
    if DEWEY_CATALOG.is_file():
        return DEWEY_CATALOG
    return LOCAL_CATALOG


def read_catalog() -> dict[str, Any]:
    path = catalog_path()
    if path is None:
        return {}
    return load_json(path)


def save_catalog(doc: dict[str, Any]) -> None:
    path = catalog_path_for_write()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def cart_face_css() -> Path | None:
    # CLASSIC.romfit carries the classicboi + julie paint; the old copies stay as fallbacks.
    classic = BUILTIN_CASES / "CLASSIC.romfit" / "types" / "cart.css"
    for path in (classic, DEWEY_CART_CSS, BUNDLED_CART_CSS):
        if path.is_file():
            return path
    return None


def _blank_catalog() -> dict[str, Any]:
    return {
        "schema": "rom-cat.v1",
        "house": "cc",
        "sku": "cc.lch",
        "title": "Installed ROMs",
        "whisper": "carts seated on this deck · ROM Cat reads these cards once it lives here",
        "producers": [
            {
                "id": "installed",
                "name": "Installed",
                "chip_code": "SEAT",
                "mission": "Carts the person installed into this ROM Deck.",
                "hands_ven": "",
                "notes": "",
                "address": "DeckHost/roms",
            }
        ],
        "roms": [],
    }


def file_installed_rom(man: dict[str, Any], folder: Path) -> None:
    """Write the seated cart into the catalog ROM Cat will list."""
    doc = read_catalog()
    if not doc:
        doc = _blank_catalog()
    producers = doc.get("producers")
    if not isinstance(producers, list):
        producers = []
        doc["producers"] = producers
    roms = doc.get("roms")
    if not isinstance(roms, list):
        roms = []
        doc["roms"] = roms
    pid = str(man.get("producer_id") or "installed").strip() or "installed"
    pname = str(man.get("producer") or "Installed").strip() or "Installed"
    if not any(isinstance(p, dict) and p.get("id") == pid for p in producers):
        producers.append(
            {
                "id": pid,
                "name": pname,
                "chip_code": str(man.get("producer_chip") or "SEAT"),
                "mission": "",
                "hands_ven": "",
                "notes": "",
                "address": "",
            }
        )
    rid = str(man.get("id") or "")
    card = {
        "id": rid,
        "producer_id": pid,
        "name": str(man.get("title") or man.get("name") or rid),
        "chip_code": str(man.get("sku") or man.get("chip_code") or ""),
        "description": str(man.get("description") or ""),
        "category": str(man.get("category") or ""),
        "status": "desk",
        "address": str(folder),
        "notes": "Installed into ROM Deck.",
        "launcher_show": True,
        "case_shell": str(man.get("case_shell") or "classicboi"),
        "julie_tint": str(man.get("julie_tint") or "clear"),
    }
    if man.get("plate_css"):
        card["plate_css"] = str(man.get("plate_css"))
    replaced = False
    for i, rom in enumerate(roms):
        if isinstance(rom, dict) and rom.get("id") == rid:
            roms[i] = {**rom, **card}
            replaced = True
            break
    if not replaced:
        roms.append(card)
    save_catalog(doc)


def sanitize_plate_css(raw: Any) -> str:
    """Declarations for the cart logo plate only (background, font, color, …)."""
    if raw is None:
        return ""
    s = str(raw).strip()
    if not s:
        return ""
    lower = s.lower()
    # desk tool — still block dumb breakouts; normal url(...) for bg images ok
    for bad in ("</", "<script", "expression(", "javascript:", "@import"):
        if bad in lower:
            return ""
    if "data:text" in lower or "data:application" in lower:
        return ""
    return s[:4000]


def plate_from_chip(chip: str, rid: str = "") -> str:
    """Short logo-plate text from Cat chip_code (SKU tail). Not recipe callsigns."""
    chip = (chip or "").strip()
    if not chip:
        return ((rid or "ROM")[:8]).upper()
    # CO.DCC-001-ROMCAT → ROMCAT; CO.DAT-LORE → LORE; SPR-403 → SPR-403
    parts = [p for p in chip.replace(".", "-").split("-") if p]
    if not parts:
        return chip[:10].upper()
    tail = parts[-1]
    if len(tail) <= 2 and len(parts) >= 2:
        tail = "-".join(parts[-2:])
    # bare numeric tail (SPR-403) → keep house token
    elif tail.isdigit() and len(parts) >= 2:
        tail = "-".join(parts[-2:])
    # keep numeric SKU prefix when useful (001-CHAPS style)
    elif len(parts) >= 2 and parts[-2].isdigit():
        tail = f"{parts[-2]}-{parts[-1]}"
    return tail[:14].upper()


def merge_tiles() -> list[dict[str, Any]]:
    """
    ROM Cat is identity source of truth (name, chip, description, producer, show).
    launches.json recipes are launch mechanics only: run_script, port, broken/coming flags.
    """
    cat = read_catalog()
    launch = load_json(LAUNCHES)
    recipes = launch.get("recipes") or {}
    producers = {p.get("id"): p for p in (cat.get("producers") or [])}
    seated = {
        slugify(str(man.get("id") or folder.name)): man
        for folder, man in iter_seated()
    }
    tiles: list[dict[str, Any]] = []
    fit_idx = fit_index()
    usage = load_usage()
    for rom in cat.get("roms") or []:
        rid = rom.get("id") or ""
        # shelf only (shipped / bare deck): catalog is identity only - show a card only if that cart is on the shelf
        if SHELF_ONLY and slugify(str(rid)) not in seated:
            continue
        # default: show desk/shipped with address
        show = rom.get("launcher_show")
        if show is None:
            show = rom.get("status") in ("desk", "shipped") and bool(
                rom.get("address")
            )
        if not show:
            continue
        rec = recipes.get(rid) or {}
        # recipes may still mark broken / coming_soon; Cat status also counts
        broken = bool(rec.get("broken")) or rom.get("status") == "broken"
        has_script = bool(rec.get("run_script")) or rid in seated
        coming = bool(rec.get("coming_soon")) or broken or not has_script
        if coming and rid not in recipes and rom.get("status") in (
            "idea",
            "mausoleum",
        ):
            if rid not in recipes:
                continue
        prod = producers.get(rom.get("producer_id") or "", {})
        name = rom.get("name") or rid
        chip = rom.get("chip_code") or ""
        status = "broken" if broken else (rom.get("status") or "idea")
        if broken:
            sub = "broken"
        elif coming:
            sub = status if status not in ("desk", "shipped") else "soon"
        else:
            sub = prod.get("chip_code") or "ready"
        # classicboi / julie shells from ROM Cat (fallback classicboi)
        case_shell = str(rom.get("case_shell") or "classicboi").strip().lower()
        if case_shell not in ("classicboi", "julie"):
            case_shell = "classicboi"
        # preset id (CLASSIC.romfit tints) or #hex (intense custom plastic, e.g. Detective K crimson)
        julie_tint = _tint_ok(rom.get("julie_tint") or "red") or "red"
        hue = "classic"
        if broken:
            hue = "broken"
        elif coming:
            hue = "soon"
        plate_css = sanitize_plate_css(rom.get("plate_css"))
        tiles.append(
            {
                "id": rid,
                "name": name,
                "chip_code": chip,
                "description": rom.get("description") or "",
                "category": str(rom.get("category") or ""),
                "status": status,
                "producer_id": rom.get("producer_id") or "",
                "producer": prod.get("name") or "",
                "producer_chip": prod.get("chip_code") or "",
                "label": plate_from_chip(chip, rid),
                "sub": sub,
                "hue": hue,
                "case_shell": case_shell,
                "julie_tint": julie_tint,
                "plate_css": plate_css,
                "coming_soon": coming and not broken,
                "broken": broken,
                "launchable": has_script and not coming and not broken,
                "port": rec.get("port") or (seated.get(rid) or {}).get("port"),
            }
        )
        # .romfit case fields (case_type / case_look / case_tint / case_decay / daily)
        t = tiles[-1]
        t.update(resolve_case(rom, rid, case_shell, fit_idx))
        t["last_used"] = usage_last(usage, rid)
        # optional manifest role/tagline: Start Menu chip fallback for ROMs outside the shelf map
        man_opt = seated.get(slugify(str(rid))) or {}
        if man_opt.get("role"):
            t["role"] = str(man_opt.get("role"))
        if man_opt.get("tagline"):
            t["tagline"] = str(man_opt.get("tagline"))
        if t["case_type"] in FIT_CART_TYPES:
            t["case_shell"] = t["case_type"]
            if t["case_type"] == "julie" and t["case_tint"]:
                t["julie_tint"] = t["case_tint"]
    island_ids = {str(t.get("id") or "") for t in tiles}
    tiles.extend(seated_tiles(island_ids))
    for t in tiles:
        if t.get("seated"):
            t.update({"case_type": "classicboi", "case_look": "", "case_look_class": "", "case_tint": "",
                      "case_decay": False, "daily": False, "last_used": usage_last(usage, str(t.get("id") or ""))})
    tiles.sort(
        key=lambda t: (
            (t.get("producer") or "\uffff").lower(),
            (t.get("name") or "").lower(),
        )
    )
    return tiles


def health_up(port: int | None) -> bool:
    if not port:
        return False
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=0.4)
        return True
    except Exception:
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=0.4)
            return True
        except Exception:
            return False


def slugify(name: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9._-]+", "-", (name or "").strip()).strip("-._")
    return (s or "cart").lower()[:64]


def primary_shelf() -> Path:
    env = os.environ.get("DECK_HOST_ROMS", "").strip()
    if env:
        p = Path(env).expanduser()
    else:
        local = os.environ.get("LOCALAPPDATA") or os.environ.get("HOME") or ""
        p = (
            Path(local) / "DeckHost" / "roms"
            if local
            else DECK_ROOT / "roms"
        )
    p.mkdir(parents=True, exist_ok=True)
    return p


def links_file() -> Path:
    return primary_shelf() / "links.json"


def read_links() -> list[dict[str, Any]]:
    data = load_json(links_file())
    rows = data.get("links") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return []
    return [row for row in rows if isinstance(row, dict) and row.get("path")]


def write_links(rows: list[dict[str, Any]]) -> None:
    path = links_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"links": rows}, indent=2) + "\n", encoding="utf-8"
    )


def _looks_like_cart(folder: Path) -> bool:
    return (
        (folder / "rom.manifest").is_file()
        or (folder / "index.html").is_file()
        or (folder / "rom" / "index.html").is_file()
        or (folder / "server.py").is_file()
    )


def _launch_view(folder: Path, saved: dict[str, Any] | None = None) -> dict[str, Any]:
    """Manifest plus launch fields. Does not write the working folder."""
    saved = saved or {}
    man = dict(_manifest_in(folder))
    rid = slugify(str(man.get("id") or saved.get("id") or folder.name))
    man["id"] = rid
    man["title"] = str(man.get("title") or man.get("name") or folder.name)
    if not man.get("rom_dir"):
        if (folder / "rom" / "index.html").is_file():
            man["rom_dir"] = "rom"
        elif (folder / "index.html").is_file():
            man["rom_dir"] = "."
    if not man.get("port"):
        man["port"] = saved.get("port") or next_seated_port()
    if not str(man.get("spawn") or "").strip() and (folder / "server.py").is_file():
        man["spawn"] = saved.get("spawn") or f"{python_for_carts()} server.py"
    if not man.get("producer_id") and saved.get("producer_id"):
        man["producer_id"] = saved.get("producer_id")
    if not man.get("producer") and saved.get("producer"):
        man["producer"] = saved.get("producer")
    return man


def link_cart(src: Path) -> dict[str, Any]:
    """Point the launcher at an unpacked working folder. Do not copy it."""
    src = src.expanduser().resolve()
    if not src.is_dir():
        return {"ok": False, "error": "choose a cart folder"}
    if not _looks_like_cart(src):
        return {"ok": False, "error": "that folder has no rom.manifest, rom/, or server.py"}
    man = _launch_view(src)
    rows = read_links()
    rid = str(man.get("id") or "")
    kept: list[dict[str, Any]] = []
    replaced = False
    for row in rows:
        try:
            same_path = Path(str(row.get("path"))).resolve() == src
        except OSError:
            same_path = False
        same_id = slugify(str(row.get("id") or "")) == rid
        if same_path or same_id:
            if replaced:
                continue
            kept.append(
                {
                    "id": rid,
                    "path": str(src),
                    "port": man.get("port"),
                    "spawn": man.get("spawn") or "",
                }
            )
            replaced = True
            continue
        kept.append(row)
    if not replaced:
        kept.append(
            {
                "id": rid,
                "path": str(src),
                "port": man.get("port"),
                "spawn": man.get("spawn") or "",
            }
        )
    write_links(kept)
    file_installed_rom(man, src)
    return {
        "ok": True,
        "linked": True,
        "id": rid,
        "title": man.get("title"),
        "port": man.get("port"),
        "folder": str(src),
        "message": f"linked {man.get('title')} :{man.get('port')}",
    }


def shelf_dirs() -> list[Path]:
    seen: set[str] = set()
    out: list[Path] = []
    for p in (primary_shelf(), DECK_ROOT / "roms"):  # repo roms/: any ROM folder with a rom.manifest dropped here shows up
        key = str(p.resolve()).lower()
        if key in seen:
            continue
        seen.add(key)
        if p.is_dir():
            out.append(p)
    return out


def _manifest_in(folder: Path) -> dict[str, Any]:
    man = folder / "rom.manifest"
    if not man.is_file():
        return {}
    try:
        data = json.loads(man.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_manifest(folder: Path, data: dict[str, Any]) -> None:
    (folder / "rom.manifest").write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def iter_seated() -> list[tuple[Path, dict[str, Any]]]:
    found: list[tuple[Path, dict[str, Any]]] = []
    seen_ids: set[str] = set()
    for root in shelf_dirs():
        try:
            kids = sorted(root.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue
        for child in kids:
            if not child.is_dir() or child.name.startswith("."):
                continue
            man = _manifest_in(child)
            if not man and not (child / "index.html").is_file() and not (
                child / "rom" / "index.html"
            ).is_file():
                continue
            rid = slugify(str(man.get("id") or man.get("sku") or child.name))
            if rid in seen_ids:
                continue
            seen_ids.add(rid)
            if not man:
                man = {"id": rid, "title": child.name}
            else:
                man = {**man, "id": man.get("id") or rid}
            found.append((child, man))
    for row in read_links():
        try:
            folder = Path(str(row.get("path") or "")).resolve()
        except OSError:
            continue
        if not folder.is_dir() or not _looks_like_cart(folder):
            continue
        man = _manifest_in(folder)
        rid = slugify(str(man.get("id") or row.get("id") or folder.name))
        if rid in seen_ids:
            continue
        seen_ids.add(rid)
        view = dict(man) if man else {"title": folder.name}
        view["id"] = rid
        view["title"] = str(view.get("title") or view.get("name") or folder.name)
        if not view.get("rom_dir"):
            if (folder / "rom" / "index.html").is_file():
                view["rom_dir"] = "rom"
            elif (folder / "index.html").is_file():
                view["rom_dir"] = "."
        if not view.get("port") and row.get("port"):
            view["port"] = row.get("port")
        if not str(view.get("spawn") or "").strip() and (folder / "server.py").is_file():
            view["spawn"] = spawn_text(row.get("spawn")) or f"{python_for_carts()} server.py"
        found.append((folder, view))
    return found


def seated_used_ports() -> set[int]:
    ports: set[int] = set()
    launch = load_json(LAUNCHES)
    for rec in (launch.get("recipes") or {}).values():
        try:
            if rec.get("port"):
                ports.add(int(rec["port"]))
        except (TypeError, ValueError):
            pass
    ports.add(PORT)
    for _folder, man in iter_seated():
        try:
            if man.get("port"):
                ports.add(int(man["port"]))
        except (TypeError, ValueError):
            pass
    return ports


def next_seated_port() -> int:
    used = seated_used_ports()
    for p in range(SEATED_PORT_BASE, SEATED_PORT_MAX + 1):
        if p not in used and not health_up(p):
            return p
    raise RuntimeError("no free seated port in 43200-43399")


def find_seated(rid: str) -> tuple[Path, dict[str, Any]] | None:
    want = slugify(rid)
    for folder, man in iter_seated():
        if slugify(str(man.get("id") or folder.name)) == want:
            return folder, man
    return None


def seated_tiles(existing_ids: set[str]) -> list[dict[str, Any]]:
    tiles: list[dict[str, Any]] = []
    for folder, man in iter_seated():
        rid = slugify(str(man.get("id") or folder.name))
        if rid in existing_ids:
            continue
        title = str(man.get("title") or man.get("name") or folder.name)
        chip = str(man.get("sku") or man.get("chip_code") or "SEAT")
        port = man.get("port")
        try:
            port_i = int(port) if port else None
        except (TypeError, ValueError):
            port_i = None
        tiles.append(
            {
                "id": rid,
                "name": title,
                "chip_code": chip,
                "description": str(man.get("description") or "seated cart"),
                "category": str(man.get("category") or ""),
                "status": "desk",
                "producer_id": "seated",
                "producer": "seated",
                "producer_chip": "SEAT",
                "label": plate_from_chip(chip, rid),
                "sub": "seated",
                "hue": "classic",
                "case_shell": "classicboi",
                "julie_tint": "clear",
                "plate_css": "",
                "coming_soon": False,
                "broken": False,
                "launchable": True,
                "port": port_i,
                "seated": True,
                "folder": str(folder),
            }
        )
        if man.get("role"):
            tiles[-1]["role"] = str(man.get("role"))
        if man.get("tagline"):
            tiles[-1]["tagline"] = str(man.get("tagline"))
    return tiles


CART_ARCHIVE_SUFFIXES = {".rom", ".zip"}


def is_cart_archive(path: Path) -> bool:
    return path.is_file() and path.suffix.lower() in CART_ARCHIVE_SUFFIXES


def _safe_zip_extract(zf: zipfile.ZipFile, dest: Path) -> None:
    dest = dest.resolve()
    for info in zf.infolist():
        target = (dest / info.filename).resolve()
        if dest != target and not str(target).startswith(str(dest) + os.sep):
            raise ValueError("refusing zip path that escapes the shelf")
    zf.extractall(dest)


def _cart_root_from_extract(extract: Path) -> Path:
    if (
        (extract / "rom.manifest").is_file()
        or (extract / "index.html").is_file()
        or (extract / "rom" / "index.html").is_file()
    ):
        return extract
    kids = [p for p in extract.iterdir() if p.is_dir() and not p.name.startswith(".")]
    files = [p for p in extract.iterdir() if p.is_file()]
    if len(kids) == 1 and not files:
        inner = kids[0]
        return inner
    return extract


def _ensure_seated_manifest(folder: Path, suggested: str) -> dict[str, Any]:
    man = _manifest_in(folder)
    rid = slugify(str(man.get("id") or suggested or folder.name))
    title = str(man.get("title") or man.get("name") or folder.name)
    if not man.get("rom_dir"):
        if (folder / "rom" / "index.html").is_file():
            man["rom_dir"] = "rom"
        elif (folder / "index.html").is_file():
            man["rom_dir"] = "."
    if not man.get("port"):
        man["port"] = next_seated_port()
    if not str(man.get("spawn") or "").strip() and (folder / "server.py").is_file():
        man["spawn"] = "python server.py" if SHIPPED else f"{sys.executable} server.py"  # shipped: resolved at launch by cart_spawn()
    man["id"] = rid
    man["title"] = title
    _write_manifest(folder, man)
    return man


def install_cart(src: Path) -> dict[str, Any]:
    src = src.expanduser().resolve()
    if not src.exists():
        return {"ok": False, "error": f"not found: {src}"}
    shelf = primary_shelf()
    tmp: Path | None = None
    folder_src = src
    try:
        if is_cart_archive(src):
            if not zipfile.is_zipfile(src):
                return {"ok": False, "error": "not a ROM cart (expected a zip payload)"}
            tmp = Path(tempfile.mkdtemp(prefix="deck-seat-"))
            with zipfile.ZipFile(src) as zf:
                _safe_zip_extract(zf, tmp)
            folder_src = _cart_root_from_extract(tmp)
            suggested = src.stem
        elif not src.is_dir():
            return {"ok": False, "error": "choose a .rom cart (or a folder)"}
        else:
            return link_cart(src)
        slug = slugify(suggested)
        dest = shelf / slug
        n = 2
        while dest.exists():
            dest = shelf / f"{slug}-{n}"
            n += 1
            if n > 80:
                return {"ok": False, "error": "too many copies of that cart"}
        ignore = shutil.ignore_patterns(
            "__pycache__",
            ".git",
            "node_modules",
            ".webview_profiles",
            "*.pyc",
            "desk-server.log",
        )
        shutil.copytree(folder_src, dest, ignore=ignore)
        man = _ensure_seated_manifest(dest, slug)
        file_installed_rom(man, dest)
        return {
            "ok": True,
            "id": man.get("id"),
            "title": man.get("title"),
            "port": man.get("port"),
            "folder": str(dest),
            "message": f"seated {man.get('title')} :{man.get('port')}",
        }
    except (OSError, zipfile.BadZipFile, ValueError, RuntimeError) as e:
        return {"ok": False, "error": str(e)}
    finally:
        if tmp and tmp.is_dir():
            shutil.rmtree(tmp, ignore_errors=True)


def _rom_launch_env() -> dict[str, str]:
    """ARS-238: environment for a rom this launcher starts, with the shared Help binder path
    (ROSEWOOD_HELP_DIR, beside the roms/ shelf unless already set)."""
    env = dict(os.environ)
    if not env.get("ROSEWOOD_HELP_DIR", "").strip():
        try:
            env["ROSEWOOD_HELP_DIR"] = str(primary_shelf().expanduser().parent / "help")
        except OSError:
            pass
    return env


def _popen_rom(
    argv: list[str], cwd: Path, title: str, man: dict[str, Any]
) -> dict[str, Any]:
    port = man.get("port")
    already = False
    try:
        already = bool(port and health_up(int(port)))
    except (TypeError, ValueError):
        already = False
    log_path = ROOT / "data" / "launch.log"
    log_f = open(log_path, "a", encoding="utf-8", errors="replace")
    log_f.write(f"\n--- launch seated {title} ---\n{argv}\n")
    if already:
        log_f.write(f"(server already warm on :{port} — still opening glass)\n")
    log_f.flush()
    kwargs: dict[str, Any] = {
        "cwd": str(cwd),
        "stdout": log_f,
        "stderr": subprocess.STDOUT,
        "env": _rom_launch_env(),
    }
    if sys.platform == "win32":
        cf = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        cf |= getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        kwargs["creationflags"] = cf
    else:
        kwargs["start_new_session"] = True
    proc = subprocess.Popen(argv, **kwargs)
    msg = (
        f"glass pid={proc.pid} · server already warm on :{port}"
        if already
        else f"seated launched pid={proc.pid}"
    )
    return {
        "ok": True,
        "already": already,
        "pid": proc.pid,
        "port": port,
        "message": msg,
        "seated": True,
    }


def launch_seated(folder: Path, man: dict[str, Any]) -> dict[str, Any]:
    if not os.environ.get("DECK_HOST_EXE") and not DECK_HOST_PY.is_file():
        return {"ok": False, "error": f"Deck Host missing: {DECK_HOST_PY}"}
    title = str(man.get("title") or folder.name)
    profile = str(man.get("profile") or "desk")
    run_script = str(man.get("run_script") or "").strip()
    if run_script:
        script = folder / run_script
        if not script.is_file():
            return {"ok": False, "error": f"run_script missing: {script}"}
        glass = shared_glass_spec(script, man.get("port"), str(man.get("id") or folder.name))
        if glass:
            port_i = man.get("port")
            already = bool(port_i and health_up(int(port_i)))
            return {
                "ok": True,
                "shared": True,
                "already": already,
                "port": port_i,
                "glass": glass,
                "seated": True,
                "message": f"shared window · :{port_i}",
            }
        return _popen_rom([python_for_carts(), str(script)], script.parent, title, man)

    port = man.get("port")
    try:
        port_i = int(port) if port else None
    except (TypeError, ValueError):
        port_i = None
    spawn = cart_spawn(spawn_text(man.get("spawn")), folder)
    url = str(man.get("url") or "").strip()
    cmd = [
        *deck_host_cmd(),
        "--title",
        title,
        "--profile",
        profile,
    ]
    cwd = folder
    if spawn:
        if not port_i:
            return {"ok": False, "error": "seated spawn carts need a stable port"}
        entry = url or f"http://127.0.0.1:{port_i}/"
        cmd += [
            "--url",
            entry,
            "--spawn",
            spawn,
            "--spawn-cwd",
            str(folder),
            "--health",
            str(man.get("health") or entry.rstrip("/") + "/api/health"),
        ]
    elif url:
        cmd += ["--url", url]
    else:
        rom_dir = str(man.get("rom_dir") or "").strip()
        if rom_dir:
            rom_path = folder if rom_dir in (".", "") else (folder / rom_dir).resolve()
        elif (folder / "rom" / "index.html").is_file():
            rom_path = folder / "rom"
        else:
            rom_path = folder
        if not (rom_path / "index.html").is_file():
            return {"ok": False, "error": "no index.html to serve"}
        cmd += ["--rom-dir", str(rom_path), "--manifest", str(folder / "rom.manifest")]
        if port_i:
            cmd += ["--rom-port", str(port_i)]
    return _popen_rom(cmd, cwd, title, man)


def _win_no_window() -> dict[str, Any]:
    kwargs: dict[str, Any] = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return kwargs


def _pids_listening_on_port(port: int) -> set[int]:
    """Windows-friendly: who is LISTENing on localhost:port."""
    if sys.platform != "win32":
        try:
            out = subprocess.check_output(
                ["lsof", "-ti", f":{port}"],
                text=True,
                stderr=subprocess.DEVNULL,
            )
            return {int(x) for x in out.split() if x.isdigit()}
        except (subprocess.CalledProcessError, FileNotFoundError, ValueError):
            return set()
    try:
        cmd = (
            f"(Get-NetTCPConnection -LocalPort {int(port)} -State Listen "
            f"-ErrorAction SilentlyContinue).OwningProcess"
        )
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", cmd],
            text=True,
            stderr=subprocess.DEVNULL,
            **_win_no_window(),
        )
        return {int(x) for x in out.split() if x.isdigit() and int(x) > 0}
    except (subprocess.CalledProcessError, ValueError, OSError):
        return set()


def _ship_markers() -> list[str]:
    out = [str(ALICE).lower().replace("/", "\\")]
    for root in shelf_dirs():
        out.append(str(root).lower().replace("/", "\\"))
    return out


def _python_server_pids_under_alice() -> list[dict[str, Any]]:
    """Orphan python server.py processes under ALICE_BOX (not this launcher)."""
    me = os.getpid()
    alice_s = str(ALICE).lower().replace("/", "\\")
    launch_marker = str(ROOT).lower().replace("/", "\\")
    found: list[dict[str, Any]] = []
    if sys.platform != "win32":
        return found
    try:
        cmd = (
            "Get-CimInstance Win32_Process -Filter \"name='python.exe' OR name='pythonw.exe'\" "
            "| Select-Object ProcessId, CommandLine | ConvertTo-Json -Compress"
        )
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", cmd],
            text=True,
            stderr=subprocess.DEVNULL,
            **_win_no_window(),
        )
        if not out.strip():
            return found
        data = json.loads(out)
        rows = data if isinstance(data, list) else [data]
        for row in rows:
            pid = int(row.get("ProcessId") or 0)
            cl = str(row.get("CommandLine") or "")
            cl_l = cl.lower().replace("/", "\\")
            if not pid or pid == me:
                continue
            # ROM servers: python server.py / serve_rom.py / php -S under ALICE_BOX
            is_rom = (
                "server.py" in cl_l
                or "serve_rom.py" in cl_l
                or ("php" in cl_l and "-s" in cl_l)
            )
            if not is_rom:
                continue
            # never kill the launcher itself
            if "rom-launcher" in cl_l or "launch_sys" in cl_l or launch_marker in cl_l:
                continue
            # only when CommandLine points at ALICE_BOX (port kill covers cwd-only spawns)
            if SHIPPED:
                # shipped: only servers under this app or its shelf
                if not any(m in cl_l for m in _ship_markers()):
                    continue
            elif alice_s not in cl_l and "alice_box" not in cl_l:
                continue
            found.append({"pid": pid, "cmd": cl[:200]})
    except (subprocess.CalledProcessError, json.JSONDecodeError, OSError, ValueError):
        return found
    return found


def _kill_pid(pid: int) -> bool:
    me = os.getpid()
    if pid <= 0 or pid == me:
        return False
    try:
        if sys.platform == "win32":
            subprocess.check_call(
                ["taskkill", "/PID", str(pid), "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                **_win_no_window(),
            )
        else:
            os.kill(pid, 15)
        return True
    except (subprocess.CalledProcessError, OSError):
        return False


def unstick_rom_servers() -> dict[str, Any]:
    """
    Kill stuck ROM server.py listeners (zombie ports after Deck Host windows close).
    Keeps this launcher (port 43170 / our PID) alive.
    """
    me = os.getpid()
    launch = load_json(LAUNCHES)
    ports: set[int] = set()
    for rec in (launch.get("recipes") or {}).values():
        p = rec.get("port")
        if p:
            try:
                ports.add(int(p))
            except (TypeError, ValueError):
                pass
    for p in EXTRA_UNSTICK_PORTS:
        ports.add(int(p))
    for _folder, man in iter_seated():
        try:
            if man.get("port"):
                ports.add(int(man["port"]))
        except (TypeError, ValueError):
            pass
    # never unstick ourselves
    ports.discard(PORT)

    killed: list[dict[str, Any]] = []
    seen_pids: set[int] = set()

    for port in sorted(ports):
        for pid in _pids_listening_on_port(port):
            if pid == me or pid in seen_pids:
                continue
            if _kill_pid(pid):
                seen_pids.add(pid)
                killed.append({"pid": pid, "port": port, "how": "listen"})

    for row in _python_server_pids_under_alice():
        pid = int(row["pid"])
        if pid == me or pid in seen_pids:
            continue
        if _kill_pid(pid):
            seen_pids.add(pid)
            killed.append(
                {
                    "pid": pid,
                    "port": None,
                    "how": "orphan-server.py",
                    "cmd": row.get("cmd"),
                }
            )

    log_path = ROOT / "data" / "launch.log"
    try:
        with open(log_path, "a", encoding="utf-8", errors="replace") as log_f:
            log_f.write(f"\n--- unstick killed={len(killed)} ---\n")
            for k in killed:
                log_f.write(f"  {k}\n")
    except OSError:
        pass

    return {
        "ok": True,
        "killed": killed,
        "count": len(killed),
        "kept_launcher_port": PORT,
        "kept_pid": me,
        "ports_scanned": sorted(ports),
        "message": (
            f"unstuck {len(killed)} process(es)"
            if killed
            else "nothing stuck · all quiet"
        ),
    }


def shared_glass_spec(script: Path, port: object, key: str) -> dict[str, Any] | None:
    """Read a run-in-deck-host script. Return the server to start and the window to open.

    The LAUNCH process opens the window. This does not start another Deck Host.
    Scripts that do not match the usual shape return None, and the old launch remains.
    """
    try:
        port_i = int(port)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    try:
        text = script.read_text(encoding="utf-8")
    except OSError:
        return None
    if "--spawn" not in text or "server.py" not in text:
        return None
    sys_m = re.search(r'^SYS = PROD / "([^"]+)"', text, re.M)
    if not sys_m:
        return None
    cwd = (script.parent / sys_m.group(1)).resolve()
    if not (cwd / "server.py").is_file():
        return None
    title_m = re.search(r'"--title",\s*(?:\n\s*)?"([^"]+)"', text)
    title = title_m.group(1) if title_m else key

    def dim(name: str, default: int) -> int:
        found = re.search(
            rf'environ\.get\(\s*"[A-Z0-9_]*{name}"\s*,\s*"(\d+)"\s*\)',
            text,
        )
        return int(found.group(1)) if found else default

    url = f"http://127.0.0.1:{port_i}/"
    return {
        "key": key,
        "title": title,
        "url": url,
        "health": url + "api/health",
        "width": dim("WIDTH", 1100),
        "height": dim("HEIGHT", 720),
        # script asks deck_host for full-screen take-over (ROM Surface)
        "fullscreen": 'env["DECK_HOST_FULLSCREEN"] = "1"' in text,
        "spawn": [python_for_carts(), "server.py"],
        "cwd": str(cwd),
    }


def launch_rom(rid: str) -> dict[str, Any]:
    launch = load_json(LAUNCHES)
    rec = (launch.get("recipes") or {}).get(rid)
    if not rec or not rec.get("run_script"):
        seated = find_seated(rid)
        if seated:
            return launch_seated(seated[0], seated[1])
        return {"ok": False, "error": "no launch recipe (coming soon?)"}
    if rec.get("coming_soon"):
        return {"ok": False, "error": "coming soon"}
    script = ALICE / rec["run_script"]
    if not script.is_file():
        return {"ok": False, "error": f"run script missing: {script}"}
    port = rec.get("port")
    glass = shared_glass_spec(script, port, rid)
    if glass:
        already = bool(port and health_up(int(port)))
        return {
            "ok": True,
            "shared": True,
            "already": already,
            "port": port,
            "glass": glass,
            "message": f"shared window · :{port}",
        }
    # Server already listening ≠ glass is open. Old path returned early with
    # "already warm" and never opened Deck Host — felt like a silent launch.
    # Carts that do not match the shared shape still start their own host.
    already = bool(port and health_up(int(port)))
    # Quiet: no console window; log next to launch_sys
    log_path = ROOT / "data" / "launch.log"
    log_f = open(log_path, "a", encoding="utf-8", errors="replace")
    log_f.write(f"\n--- launch {rid} ---\n{script}\n")
    if already:
        log_f.write(f"(server already warm on :{port} — still opening glass)\n")
    log_f.flush()
    kwargs: dict[str, Any] = {
        "cwd": str(script.parent),
        "stdout": log_f,
        "stderr": subprocess.STDOUT,
        "env": _rom_launch_env(),
    }
    if sys.platform == "win32":
        cf = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        cf |= getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        kwargs["creationflags"] = cf
    else:
        kwargs["start_new_session"] = True
    proc = subprocess.Popen([python_for_carts(), str(script)], **kwargs)
    msg = (
        f"glass pid={proc.pid} · server already warm on :{port}"
        if already
        else f"launched pid={proc.pid}"
    )
    return {
        "ok": True,
        "already": already,
        "pid": proc.pid,
        "port": port,
        "message": msg,
    }


# The font book lives beside the rom shelf. This process only reads it.
# VOX writes the folder; a bad VOX day must not take the launcher down.
FONT_NAME = re.compile(r"^[A-Za-z0-9._-]+$")
FONT_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
FONT_TYPES = {
    ".ttf": "font/ttf",
    ".otf": "font/otf",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
}
BARE_FAMILY = {
    "serif", "sans-serif", "monospace", "cursive", "fantasy", "system-ui",
    "ui-monospace", "ui-serif", "ui-sans-serif", "ui-rounded", "emoji", "math",
    "fangsong", "Consolas", "Georgia", "Courier", "Impact",
}


def fonts_root() -> Path:
    """User font book. Sibling of primary_shelf()."""
    env = os.environ.get("DECK_HOST_FONTS", "").strip()
    if env:
        return Path(env).expanduser()
    local = os.environ.get("LOCALAPPDATA") or os.environ.get("HOME") or ""
    if local:
        return Path(local) / "DeckHost" / "fonts"
    return DECK_ROOT / "fonts"


# ---------- DEX skins (.dsc packages) ----------
# A .dsc is a zip (or, built in, a folder) holding dsc.manifest + tokens.css + optional
# roms/<romcode>.css, fonts and images. Built-in skins ship with the deck (dev: ROM_DECK\skins;
# shipped: <app>\skins). Installed skins and active.json live in DeckHost\skins.
# (Not the launcher's own shell skins: those are single files in launch_sys\skins\*.dsc.)
BUILTIN_SKINS = (ALICE / "skins") if SHIPPED else (DECK_ROOT / "skins")

# cc.spl: GET /skins/spell/... (the shared text right-click menu with spelling) lives beside dsc-load.js.
try:
    if str(BUILTIN_SKINS) not in sys.path:
        sys.path.insert(0, str(BUILTIN_SKINS))
    import spell_serve as _spell  # noqa: E402
except Exception:  # noqa: BLE001  no spelling routes: text fields still get the menu wherever spell.js loads
    _spell = None
SKIN_DEFAULT = "cc.dex"
SKIN_CODE_RE = re.compile(r"[a-z0-9]+\.[a-z0-9]{3}")
SKIN_NAME_RE = re.compile(r"[A-Za-z0-9._-]{1,64}")
SKIN_ARCHIVE_SUFFIXES = {".dsc", ".zip"}
SKIN_FONT_SUFFIXES = {".woff", ".woff2", ".ttf", ".otf"}
SKIN_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
SKIN_FILE_SUFFIXES = {".css"} | SKIN_FONT_SUFFIXES | SKIN_IMAGE_SUFFIXES


def skins_root() -> Path:
    """Installed skins + active.json. Sibling of primary_shelf()."""
    env = os.environ.get("DECK_HOST_SKINS", "").strip()
    if env:
        p = Path(env).expanduser()
    else:
        local = os.environ.get("LOCALAPPDATA") or os.environ.get("HOME") or ""
        p = Path(local) / "DeckHost" / "skins" if local else BUILTIN_SKINS
    p.mkdir(parents=True, exist_ok=True)
    return p


def _skin_manifest(folder: Path) -> dict[str, Any] | None:
    try:
        man = json.loads((folder / "dsc.manifest").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(man, dict):
        return None
    code = str(man.get("code") or "").strip()
    name = str(man.get("name") or "").strip()
    if not SKIN_CODE_RE.fullmatch(code) or not SKIN_NAME_RE.fullmatch(name):
        return None
    return man


def skin_list() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for root, builtin in ((BUILTIN_SKINS, True), (skins_root(), False)):
        if not root.is_dir():
            continue
        for d in sorted(root.iterdir()):
            if not (d.is_dir() and d.name.lower().endswith(".dsc")):
                continue
            man = _skin_manifest(d)
            if man is None or man["code"] in seen:
                continue
            seen.add(man["code"])
            roms = sorted(p.stem for p in (d / "roms").glob("*.css")) if (d / "roms").is_dir() else []
            try:
                ver = int(man.get("version") or 1)
            except (TypeError, ValueError):
                ver = 1
            out.append({
                "code": man["code"],
                "name": man["name"],
                "label": str(man.get("label") or man["name"]),
                "scheme": str(man.get("scheme") or "dark"),
                "preview": [str(c) for c in (man.get("preview") or [])][:8],
                "builtin": builtin,
                "v": ver,
                "roms": roms,
                "_dir": d,
            })
    return out


def skin_find(code: str) -> dict[str, Any] | None:
    for s in skin_list():
        if s["code"] == code:
            return s
    return None


def skin_public(s: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in s.items() if not k.startswith("_")}


def skin_active() -> dict[str, Any]:
    try:
        code = str(json.loads((skins_root() / "active.json").read_text(encoding="utf-8")).get("code") or "")
    except (OSError, ValueError, AttributeError):
        code = ""
    s = (skin_find(code) if code else None) or skin_find(SKIN_DEFAULT)
    if s:
        return skin_public(s)
    return {"code": SKIN_DEFAULT, "name": "DEX_DARK", "builtin": True, "roms": [], "v": 1}


def _surface_port() -> int:
    """skinfollow: the ROM Surface desk's port, from rom-surface/config.json (default 43177)."""
    try:
        cfg = json.loads((Path(__file__).resolve().parents[3] / "rom-surface" / "config.json").read_text(encoding="utf-8"))
        return int(cfg.get("port") or 43177)
    except (OSError, ValueError, TypeError, AttributeError):
        return 43177


# livesheet: bumped when a sheet editor (mira.dsc) saved a skin file. Windows follow it on
# /skins/current ("rev") and the desk on /skins/rev; a move means "re-read your sheets".
_SKIN_REV = {"n": 0}


def skin_rev_bump() -> int:
    _SKIN_REV["n"] = max(_SKIN_REV["n"] + 1, int(time.time() * 1000))
    return _SKIN_REV["n"]


def skin_current() -> dict[str, Any]:
    """skinfollow: the ONE current skin every rom follows = the Surface desk's profile skin
    (her current mindset), asked over loopback. active.json (skin_active) only answers when
    the desk is not running. Read-only: never writes active.json or the profile."""
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{_surface_port()}/skins/active",
                                     headers={"X-Dsc-Hop": "launcher"})
        with urllib.request.urlopen(req, timeout=0.8) as r:
            d = json.loads(r.read().decode("utf-8"))
        s = d.get("skin") if isinstance(d, dict) else None
        code = str(s.get("code") or "") if isinstance(s, dict) else ""
        found = skin_find(code) if code else None
        if found:
            return {"skin": skin_public(found), "from": "desk", "profile": str(d.get("profile") or "")}
    except (OSError, ValueError, urllib.error.URLError, AttributeError):
        pass
    return {"skin": skin_active(), "from": "launcher"}


def skin_set(code: str) -> dict[str, Any]:
    s = skin_find(code)
    if s is None:
        return {"ok": False, "error": f"no skin {code}"}
    root = skins_root()
    tmp = root / "active.tmp"
    tmp.write_text(json.dumps({"code": code}, indent=2) + "\n", encoding="utf-8")
    tmp.replace(root / "active.json")
    return {"ok": True, "skin": skin_public(s)}


_SKIN_DATA_IMAGE_DQ_RE = re.compile(r'url\(\s*"data:image/[a-z0-9.+-]+[^)"]*"\s*\)', re.I)
_SKIN_DATA_IMAGE_SQ_RE = re.compile(r"url\(\s*'data:image/[a-z0-9.+-]+[^)']*'\s*\)", re.I)
_SKIN_DATA_IMAGE_NQ_RE = re.compile(r"url\(\s*data:image/[a-z0-9.+-]+[^)\s]*\s*\)", re.I)


def _strip_data_images(css: str) -> str:
    """Blank out inline data:image/... url() values (quotes inside them, e.g. SVG xmlns, are fine)."""
    for rx in (_SKIN_DATA_IMAGE_DQ_RE, _SKIN_DATA_IMAGE_SQ_RE, _SKIN_DATA_IMAGE_NQ_RE):
        css = rx.sub("url(data-image)", css)
    return css


def _skin_license_file(rel: str) -> bool:
    """Font license text files may ship inside a .dsc: *.txt under fonts/, or LICENSE*/OFL* anywhere."""
    p = Path(rel)
    if p.suffix.lower() != ".txt":
        return False
    name = p.name.lower()
    return (len(p.parts) > 1 and p.parts[0].lower() == "fonts") or name.startswith(("license", "licence", "ofl"))


def _skin_check(folder: Path) -> str:
    """'' when the unpacked skin is only css/fonts/images + dsc.manifest, else why not."""
    if _skin_manifest(folder) is None:
        return "dsc.manifest missing or bad (needs code <maker>.<abc> and a name without spaces)"
    if not (folder / "tokens.css").is_file():
        return "tokens.css missing"
    for f in folder.rglob("*"):
        if f.is_dir():
            continue
        rel = f.relative_to(folder).as_posix()
        if rel == "dsc.manifest":
            continue
        if f.suffix.lower() not in SKIN_FILE_SUFFIXES and not _skin_license_file(rel):
            return f"not allowed in a skin: {rel}"
        if rel.startswith("roms/") and rel != "roms/_all.css" and not SKIN_CODE_RE.fullmatch(f.stem):
            return f"roms/ files are named <romcode>.css (or roms/_all.css): {rel}"
        if f.suffix.lower() == ".css":
            css = f.read_text(encoding="utf-8", errors="replace")
            # inline data:image/... URIs (e.g. SVG patterns) belong to the skin, not a remote fetch
            probe = _strip_data_images(css)
            if re.search(r"@import|url\(\s*['\"]?\s*(?:[a-z]+:|//)", probe, re.I):
                return f"{rel} reaches outside the skin (@import or remote url)"
    return ""


def install_skin(src: Path) -> dict[str, Any]:
    """Seat a .dsc skin (zip) in DeckHost\\skins. Copies; the source file is left alone."""
    src = src.expanduser().resolve()
    if not src.exists():
        return {"ok": False, "error": f"not found: {src}"}
    if not (src.is_file() and src.suffix.lower() in SKIN_ARCHIVE_SUFFIXES):
        return {"ok": False, "error": "choose a .dsc skin"}
    if not zipfile.is_zipfile(src):
        return {"ok": False, "error": "not a .dsc skin (expected a zip payload)"}
    tmp = Path(tempfile.mkdtemp(prefix="deck-skin-"))
    try:
        with zipfile.ZipFile(src) as zf:
            _safe_zip_extract(zf, tmp)
        folder = tmp
        if not (folder / "dsc.manifest").is_file():
            kids = [p for p in tmp.iterdir() if p.is_dir() and not p.name.startswith(".")]
            files = [p for p in tmp.iterdir() if p.is_file()]
            if len(kids) == 1 and not files:
                folder = kids[0]
        why = _skin_check(folder)
        if why:
            return {"ok": False, "error": why}
        man = _skin_manifest(folder) or {}
        if skin_find(man["code"]) is not None:
            return {"ok": False, "error": f"a skin with code {man['code']} is already installed"}
        root = skins_root()
        dest = root / f"{man['name']}.dsc"
        n = 2
        while dest.exists():
            dest = root / f"{man['name']}-{n}.dsc"
            n += 1
            if n > 80:
                return {"ok": False, "error": "too many copies of that skin"}
        shutil.copytree(folder, dest)
        return {"ok": True, "code": man["code"], "name": man["name"], "folder": str(dest),
                "message": f"installed skin {man['name']}"}
    except (OSError, zipfile.BadZipFile, ValueError, RuntimeError) as e:
        return {"ok": False, "error": str(e)}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def serve_skin(handler: Any, path: str) -> bool:
    """GET /skins/list | /skins/active | /skins/current | /skins/rev | /skins/dsc-load.js | /skins/<code>/<file>."""
    if path == "/skins/list":
        handler._json(200, {"ok": True, "active": skin_active(), "skins": [skin_public(x) for x in skin_list()]})
        return True
    if path == "/skins/active":
        handler._json(200, {"ok": True, "skin": skin_active()})
        return True
    if path == "/skins/current":
        handler._json(200, {"ok": True, **skin_current(), "rev": _SKIN_REV["n"]})
        return True
    if path == "/skins/rev":
        handler._json(200, {"ok": True, "rev": _SKIN_REV["n"]})
        return True
    f: Path | None = None
    if path == "/skins/dsc-load.js":
        f = BUILTIN_SKINS / "dsc-load.js"
    else:
        m = re.fullmatch(r"/skins/([a-z0-9]+\.[a-z0-9]{3})/((?:[A-Za-z0-9._-]+/)*[A-Za-z0-9._-]+)", path)
        if not m:
            return False
        sk = skin_find(m.group(1))
        if sk is None:
            handler.send_error(404, "skin")
            return True
        base = sk["_dir"].resolve()
        f = (base / m.group(2)).resolve()
        if not str(f).startswith(str(base) + os.sep) or f.suffix.lower() not in SKIN_FILE_SUFFIXES:
            handler.send_error(404, "skin file")
            return True
    if f is None or not f.is_file():
        handler.send_error(404, "skin file")
        return True
    kind = "text/javascript; charset=utf-8" if f.suffix == ".js" else (
        "text/css; charset=utf-8" if f.suffix.lower() == ".css" else (mimetypes.guess_type(f.name)[0] or "application/octet-stream"))
    handler._font_bytes(200, kind, f.read_bytes())
    return True


# ---------- ROM fits (.romfit case packs) ----------
# A .romfit is a zip: romfit.manifest + css (case types, looks, base) + images.
# Built-in fits ship with the deck (dev: ROM_DECK\cases; shipped: <app>\cases).
# Installed fits live in DeckHost\cases. Packs carry no js; svg glyphs are checked.
BUILTIN_CASES = (ALICE / "cases") if SHIPPED else (DECK_ROOT / "cases")
FIT_CART_TYPES = ("classicboi", "julie")
FIT_ID_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
FIT_ARCHIVE_SUFFIXES = {".romfit", ".zip"}
FIT_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"}
FIT_FILE_SUFFIXES = {".css"} | FIT_IMAGE_SUFFIXES
FIT_WILT_DAYS = [3, 7, 14, 30]
FIT_SVG_TAGS = {"svg", "g", "path", "rect", "circle", "ellipse", "line", "polyline", "polygon",
                "title", "desc", "defs", "lineargradient", "radialgradient", "stop"}
_TINT_CACHE: dict[str, Any] = {"key": None, "tints": []}


def fit_tints() -> list[dict[str, str]]:
    """Julie / case tint presets: the one list, in CLASSIC.romfit's manifest."""
    man = BUILTIN_CASES / "CLASSIC.romfit" / "romfit.manifest"
    try:
        key = man.stat().st_mtime_ns
    except OSError:
        return []
    if _TINT_CACHE["key"] != key:
        out: list[dict[str, str]] = []
        try:
            doc = json.loads(man.read_text(encoding="utf-8"))
            for t in doc.get("tints") or []:
                tid = str(t.get("id") or "").strip().lower()
                sw = str(t.get("swatch") or "").strip().lower()
                if FIT_ID_RE.fullmatch(tid) and re.fullmatch(r"#[0-9a-f]{6}", sw):
                    out.append({"id": tid, "swatch": sw})
        except (OSError, ValueError, AttributeError):
            out = []
        _TINT_CACHE.update(key=key, tints=out)
    return list(_TINT_CACHE["tints"])


def cases_root() -> Path:
    """Installed .romfit packs. Sibling of skins_root()."""
    env = os.environ.get("DECK_HOST_CASES", "").strip()
    if env:
        p = Path(env).expanduser()
    else:
        local = os.environ.get("LOCALAPPDATA") or os.environ.get("HOME") or ""
        p = Path(local) / "DeckHost" / "cases" if local else BUILTIN_CASES
    p.mkdir(parents=True, exist_ok=True)
    return p


def _fit_manifest(folder: Path) -> dict[str, Any] | None:
    try:
        man = json.loads((folder / "romfit.manifest").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(man, dict):
        return None
    code = str(man.get("code") or "").strip()
    name = str(man.get("name") or "").strip()
    if not SKIN_CODE_RE.fullmatch(code) or not SKIN_NAME_RE.fullmatch(name):
        return None
    types = [t for t in (man.get("types") or []) if isinstance(t, dict) and FIT_ID_RE.fullmatch(str(t.get("id") or ""))]
    looks = [x for x in (man.get("looks") or []) if isinstance(x, dict) and FIT_ID_RE.fullmatch(str(x.get("id") or ""))]
    glyphs = man.get("glyphs") if isinstance(man.get("glyphs"), dict) else {}
    return {**man, "code": code, "name": name, "types": types, "looks": looks, "glyphs": glyphs}


def fit_list() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for root, builtin in ((BUILTIN_CASES, True), (cases_root(), False)):
        if not root.is_dir():
            continue
        for d in sorted(root.iterdir()):
            if not (d.is_dir() and d.name.lower().endswith(".romfit")):
                continue
            man = _fit_manifest(d)
            if man is None or man["code"] in seen:
                continue
            seen.add(man["code"])
            out.append({**man, "builtin": builtin, "_dir": d})
    return out


def fit_index() -> dict[str, Any]:
    """types: id -> (pack, type); looks: 'code/look' -> (pack, look). First pack wins a type id."""
    types: dict[str, Any] = {}
    looks: dict[str, Any] = {}
    for pack in fit_list():
        for t in pack["types"]:
            types.setdefault(str(t["id"]), (pack, t))
        for lk in pack["looks"]:
            looks[f"{pack['code']}/{lk['id']}"] = (pack, lk)
    return {"types": types, "looks": looks}


def fit_public() -> dict[str, Any]:
    idx = fit_index()
    packs = []
    for pack in fit_list():
        packs.append({
            "code": pack["code"], "name": pack["name"], "maker": str(pack.get("maker") or ""),
            "version": pack.get("version") or 1, "builtin": pack["builtin"],
            "types": [str(t["id"]) for t in pack["types"]],
            "looks": [f"{pack['code']}/{x['id']}" for x in pack["looks"]],
        })
    types = {}
    for tid, (pack, t) in idx["types"].items():
        dl = str(t.get("default_look") or "")
        types[tid] = {
            "pack": pack["code"], "name": str(t.get("name") or tid),
            "markup": "cart" if tid in FIT_CART_TYPES else "fit",
            "decay_default": bool(t.get("decay_default")),
            "default_look": f"{pack['code']}/{dl}" if dl else "",
            "wilt_days": pack.get("wilt_days") or FIT_WILT_DAYS,
        }
    looks = {}
    for key, (pack, lk) in idx["looks"].items():
        prev = str(lk.get("preview") or "")
        looks[key] = {
            "type": str(lk.get("type") or ""), "name": str(lk.get("name") or lk["id"]),
            "only_roms": [str(r) for r in (lk.get("only_roms") or [])],
            "class": fit_look_class(key),
            "preview": f"/cases/{pack['code']}/{prev}" if prev else "",
        }
    glyphs = {}
    for pack in fit_list():
        for rid, rel in (pack.get("glyphs") or {}).items():
            rid_s, rel_s = str(rid), str(rel)
            if rid_s in glyphs:
                continue
            if re.fullmatch(r"[A-Za-z0-9._-]{1,64}", rid_s) and re.fullmatch(r"[A-Za-z0-9._/-]{1,128}\.(svg|png|webp)", rel_s):
                glyphs[rid_s] = f"/cases/{pack['code']}/{rel_s}"
    return {"ok": True, "packs": packs, "types": types, "looks": looks, "tints": fit_tints(), "glyphs": glyphs}


def fit_look_class(key: str) -> str:
    return "rf-look-" + re.sub(r"[^a-z0-9-]", "-", key.lower())


def _tint_ok(raw: Any) -> str:
    low = str(raw or "").strip().lower()
    if low in {t["id"] for t in fit_tints()}:
        return low
    if low.startswith("#") and len(low) in (4, 7, 9) and all(c in "0123456789abcdef#" for c in low):
        return low
    return ""


def resolve_case(rom: dict[str, Any], rid: str, shell: str, idx: dict[str, Any]) -> dict[str, Any]:
    """New case fields with fallback to case_shell / julie_tint. Unset fields change nothing."""
    ctype = str(rom.get("case_type") or "").strip().lower()
    if ctype not in idx["types"]:
        ctype = shell
    look = str(rom.get("case_look") or "").strip()
    if look:
        hit = idx["looks"].get(look)
        only = [str(r) for r in ((hit[1].get("only_roms") or []) if hit else [])]
        if not hit or str(hit[1].get("type") or "") != ctype or (only and rid not in only):
            look = ""
    if not look and ctype in idx["types"]:
        pack, t = idx["types"][ctype]
        dl = str(t.get("default_look") or "")
        if dl and f"{pack['code']}/{dl}" in idx["looks"]:
            look = f"{pack['code']}/{dl}"
    decay = rom.get("case_decay")
    if not isinstance(decay, bool):
        decay = bool(idx["types"][ctype][1].get("decay_default")) if ctype in idx["types"] else False
    return {
        "case_type": ctype,
        "case_look": look,
        "case_look_class": fit_look_class(look) if look else "",
        "case_tint": _tint_ok(rom.get("case_tint")),
        "case_decay": decay,
        "daily": rom.get("daily") is True,
    }


def _svg_safe(raw: bytes) -> bool:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return False
    low = text.lower()
    if "<!" in low.replace("<!--", "") or "<?xml-stylesheet" in low or "javascript:" in low or "url(" in low:
        return False
    import xml.etree.ElementTree as ET
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return False
    for el in root.iter():
        tag = el.tag.rsplit("}", 1)[-1].lower()
        if tag not in FIT_SVG_TAGS:
            return False
        for k in el.attrib:
            name = k.rsplit("}", 1)[-1].lower()
            if name.startswith("on") or name in ("href", "style") or name.endswith("href"):
                return False
    return True


def _fit_check(folder: Path) -> str:
    """'' when the unpacked fit is only css/images + romfit.manifest, else why not."""
    man = _fit_manifest(folder)
    if man is None:
        return "romfit.manifest missing or bad (needs code <maker>.<abc> and a name without spaces)"
    if not man["types"] and not man["looks"]:
        return "romfit.manifest lists no types or looks"
    base = folder.resolve()
    refs = [str(man.get("base") or "")] + [str(t.get("css") or "") for t in man["types"]]
    refs += [str(x.get("css") or "") for x in man["looks"]] + [str(x.get("preview") or "") for x in man["looks"]]
    refs += [str(v) for v in man["glyphs"].values()]
    for ref in [r for r in refs if r]:
        f = (base / ref).resolve()
        if not str(f).startswith(str(base) + os.sep) or not f.is_file():
            return f"romfit.manifest points at a missing file: {ref}"
    for f in folder.rglob("*"):
        if f.is_dir():
            continue
        rel = f.relative_to(folder).as_posix()
        if rel == "romfit.manifest":
            continue
        suf = f.suffix.lower()
        if suf not in FIT_FILE_SUFFIXES:
            return f"not allowed in a romfit: {rel}"
        if suf == ".css":
            css = f.read_text(encoding="utf-8", errors="replace")
            if re.search(r"@import|url\(\s*['\"]?\s*(?:[a-z]+:|//)|expression\(|behavior\s*:", css, re.I):
                return f"{rel} reaches outside the romfit (@import or remote url)"
        if suf == ".svg" and not _svg_safe(f.read_bytes()):
            return f"{rel} is not a plain svg (no scripts, links, styles or entities)"
    return ""


def install_fit(src: Path) -> dict[str, Any]:
    """Seat a .romfit (zip) in DeckHost\\cases. Copies; the source file is left alone."""
    src = src.expanduser().resolve()
    if not src.exists():
        return {"ok": False, "error": f"not found: {src}"}
    if not (src.is_file() and src.suffix.lower() in FIT_ARCHIVE_SUFFIXES):
        return {"ok": False, "error": "choose a .romfit case pack"}
    if not zipfile.is_zipfile(src):
        return {"ok": False, "error": "not a .romfit (expected a zip payload)"}
    tmp = Path(tempfile.mkdtemp(prefix="deck-fit-"))
    try:
        with zipfile.ZipFile(src) as zf:
            _safe_zip_extract(zf, tmp)
        folder = tmp
        if not (folder / "romfit.manifest").is_file():
            kids = [p for p in tmp.iterdir() if p.is_dir() and not p.name.startswith(".")]
            files = [p for p in tmp.iterdir() if p.is_file()]
            if len(kids) == 1 and not files:
                folder = kids[0]
        why = _fit_check(folder)
        if why:
            return {"ok": False, "error": why}
        man = _fit_manifest(folder) or {}
        if any(p["code"] == man["code"] for p in fit_list()):
            return {"ok": False, "error": f"a romfit with code {man['code']} is already installed"}
        root = cases_root()
        dest = root / f"{man['name']}.romfit"
        n = 2
        while dest.exists():
            dest = root / f"{man['name']}-{n}.romfit"
            n += 1
            if n > 80:
                return {"ok": False, "error": "too many copies of that romfit"}
        shutil.copytree(folder, dest)
        return {"ok": True, "code": man["code"], "name": man["name"], "folder": str(dest),
                "message": f"installed romfit {man['name']}"}
    except (OSError, zipfile.BadZipFile, ValueError, RuntimeError) as e:
        return {"ok": False, "error": str(e)}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _fit_css_file(pack: dict[str, Any], rel: str, look_class: str = "") -> str:
    if not rel:
        return ""
    base = pack["_dir"].resolve()
    f = (base / rel).resolve()
    if not str(f).startswith(str(base) + os.sep) or not f.is_file():
        return ""
    css = f.read_text(encoding="utf-8", errors="replace")
    here = f"/cases/{pack['code']}/"
    folder = Path(rel).parent.as_posix()
    prefix = here + ("" if folder in ("", ".") else folder + "/")
    css = re.sub(r"url\(\s*(['\"]?)(?![a-z]+:|/)([^)'\"]+)\1\s*\)",
                 lambda m: f'url("{prefix}{m.group(2).strip()}")', css, flags=re.I)
    if look_class:
        css = css.replace(".LOOK", "." + look_class)
    return f"/* {pack['code']} · {rel} */\n{css}\n"


def fit_css(types: list[str], looks: list[str]) -> str:
    idx = fit_index()
    parts: list[str] = []
    done_base: set[str] = set()
    want_looks: list[str] = [lk for lk in looks if lk in idx["looks"]]
    glyph_packs = False
    classic = next((p for p in fit_list() if p["code"] == "cc.cls"), None)
    if classic and types:  # shared bits (daily drop, cart patina) ride with every fit sheet
        done_base.add(classic["code"])
        parts.append(_fit_css_file(classic, str(classic.get("base") or "")))
    for tid in types:
        hit = idx["types"].get(tid)
        if not hit:
            continue
        pack, t = hit
        if pack["code"] not in done_base:
            done_base.add(pack["code"])
            parts.append(_fit_css_file(pack, str(pack.get("base") or "")))
        if tid not in FIT_CART_TYPES:  # cart paint ships as /rom-cart-face.css
            parts.append(_fit_css_file(pack, str(t.get("css") or "")))
        dl = str(t.get("default_look") or "")
        if dl and f"{pack['code']}/{dl}" not in want_looks:
            want_looks.append(f"{pack['code']}/{dl}")
        glyph_packs = glyph_packs or bool(t.get("glyphs"))
    for key in want_looks:
        hit = idx["looks"].get(key)
        if hit and str(hit[1].get("type") or "") in types:
            parts.append(_fit_css_file(hit[0], str(hit[1].get("css") or ""), fit_look_class(key)))
    if glyph_packs:
        rules = []
        for pack in fit_list():
            for rid, rel in pack["glyphs"].items():
                if re.fullmatch(r"[A-Za-z0-9._-]{1,64}", str(rid)) and re.fullmatch(r"[A-Za-z0-9._/-]{1,128}\.(svg|png|webp)", str(rel)):
                    rules.append(f'.rf-case[data-rom="{rid}"] .rf-glyph{{background-image:url("/cases/{pack["code"]}/{rel}");color:transparent}}')
        parts.append("/* glyphs */\n" + "\n".join(rules) + "\n")
    return "".join(p for p in parts if p)


# ---------- usage.json (last launched, for decaying cases) ----------
def usage_path() -> Path:
    return primary_shelf() / "usage.json"


def _now_iso() -> str:
    import datetime as _dt
    return _dt.datetime.now().astimezone().isoformat(timespec="seconds")


def _seed_usage() -> dict[str, Any]:
    """Once: guess last use from each rom's desk-server.log date. Never blocks."""
    import datetime as _dt
    roms: dict[str, Any] = {}
    dirs: dict[str, list[Path]] = {}
    try:
        recipes = load_json(LAUNCHES).get("recipes") or {}
        for rom in read_catalog().get("roms") or []:
            rid = str(rom.get("id") or "")
            cand: list[Path] = []
            addr = str(rom.get("address") or "").strip()
            if addr and not addr.startswith("ALICE_BOX"):
                p = Path(addr)
                cand.append(p if p.is_absolute() else ALICE / addr)
            rs = str((recipes.get(rid) or {}).get("run_script") or "")
            if rs:
                cand.append((ALICE / rs).parent)
            dirs[rid] = cand
        for folder, man in iter_seated():
            dirs.setdefault(slugify(str(man.get("id") or folder.name)), []).append(folder)
    except Exception:
        pass
    for rid, cands in dirs.items():
        best = 0.0
        for d in cands:
            try:
                if not d.is_dir():
                    continue
                for pat in ("desk-server.log", "*/desk-server.log", "*/*/desk-server.log"):
                    for f in d.glob(pat):
                        best = max(best, f.stat().st_mtime)
            except OSError:
                continue
        if best:
            roms[rid] = {"last": _dt.datetime.fromtimestamp(best).astimezone().isoformat(timespec="seconds"),
                         "opens": 0, "seeded": True}
    return {"v": 1, "seeded": _now_iso(), "roms": roms}


def _write_usage(doc: dict[str, Any]) -> None:
    path = usage_path()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def load_usage() -> dict[str, Any]:
    path = usage_path()
    if not path.is_file():
        doc = _seed_usage()
        try:
            _write_usage(doc)
        except OSError:
            pass
        return doc
    doc = load_json(path)
    if not isinstance(doc.get("roms"), dict):
        doc["roms"] = {}
    return doc


def touch_usage(rid: str) -> None:
    """Launching waters a rom: last = now, opens + 1. Failures are ignored."""
    try:
        rid = slugify(str(rid or ""))
        if not rid:
            return
        doc = load_usage()
        row = doc["roms"].get(rid) if isinstance(doc["roms"].get(rid), dict) else {}
        doc["roms"][rid] = {"last": _now_iso(), "opens": int(row.get("opens") or 0) + 1}
        _write_usage(doc)
    except Exception:
        pass


def usage_last(doc: dict[str, Any], rid: str) -> str:
    row = (doc.get("roms") or {}).get(rid)
    return str(row.get("last") or "") if isinstance(row, dict) else ""


def serve_fit(handler: Any, path: str, query: str) -> bool:
    """GET /cases/list | /cases/usage | /cases/fit.css | /cases/romfit-load.js | /cases/<code>/<file>."""
    from urllib.parse import parse_qs
    if path == "/cases/list":
        handler._font_bytes(200, "application/json; charset=utf-8", json.dumps(fit_public(), ensure_ascii=False).encode("utf-8"))
        return True
    if path == "/cases/usage":
        doc = load_usage()
        out = {rid: usage_last(doc, rid) for rid in (doc.get("roms") or {})}
        handler._font_bytes(200, "application/json; charset=utf-8", json.dumps({"ok": True, "last": out}).encode("utf-8"))
        return True
    if path == "/cases/fit.css":
        q = parse_qs(query or "")
        types = [t for t in ",".join(q.get("types", [])).split(",") if FIT_ID_RE.fullmatch(t)][:32]
        looks = [x for x in ",".join(q.get("looks", [])).split(",") if re.fullmatch(r"[a-z0-9]+\.[a-z0-9]{3}/[a-z0-9-]{1,32}", x)][:128]
        handler._font_bytes(200, "text/css; charset=utf-8", fit_css(types, looks).encode("utf-8"))
        return True
    f: Path | None = None
    if path == "/cases/romfit-load.js":
        f = BUILTIN_CASES / "romfit-load.js"
    else:
        m = re.fullmatch(r"/cases/([a-z0-9]+\.[a-z0-9]{3})/((?:[A-Za-z0-9._-]+/)*[A-Za-z0-9._-]+)", path)
        if not m:
            return False
        pack = next((p for p in fit_list() if p["code"] == m.group(1)), None)
        if pack is None:
            handler.send_error(404, "romfit")
            return True
        base = pack["_dir"].resolve()
        f = (base / m.group(2)).resolve()
        if not str(f).startswith(str(base) + os.sep) or f.suffix.lower() not in FIT_FILE_SUFFIXES:
            handler.send_error(404, "romfit file")
            return True
        if f.is_file() and f.suffix.lower() == ".svg" and not _svg_safe(f.read_bytes()):
            handler.send_error(404, "romfit svg")
            return True
    if f is None or not f.is_file():
        handler.send_error(404, "romfit file")
        return True
    suf = f.suffix.lower()
    kind = ("text/javascript; charset=utf-8" if suf == ".js" else "text/css; charset=utf-8" if suf == ".css"
            else "image/svg+xml" if suf == ".svg" else (mimetypes.guess_type(f.name)[0] or "application/octet-stream"))
    handler._font_bytes(200, kind, f.read_bytes())
    return True


# Launching waters a rom (usage.json). Wraps the launcher and Surface launch path.
_launch_rom_core = launch_rom


# sleep-fix: the Surface page's "Surface stopped" screen asks this launcher to start Surface again, because
# Surface cannot answer for itself while it is down. Loopback only; CORS for the Surface page's own origin only.
SURFACE_DIR = Path(__file__).resolve().parents[3] / "rom-surface"  # same folder _surface_port() reads
_SURFACE_START_LOCK = threading.Lock()


def surface_recipe(root: Path | None = None) -> dict[str, Any]:
    """Surface's own recipe: its port as Surface reads it (config.local.json over config.json, then rom.manifest)
    and `python server.py` from its folder (rom.manifest has no spawn line for Surface)."""
    root = Path(root or SURFACE_DIR)
    port = 0
    for name in ("config.local.json", "config.json", "rom.manifest"):
        try:
            port = int((load_json(root / name) or {}).get("port") or 0)
        except (OSError, TypeError, ValueError, AttributeError):
            port = 0
        if port:
            break
    port = port or 43177
    return {"port": port, "spawn": [sys.executable, "server.py"], "cwd": root,
            "health": f"http://127.0.0.1:{port}/api/health", "title": "ROM Surface Desk"}


def surface_start(root: Path | None = None) -> dict[str, Any]:
    """Start Surface if it is down, through the shared rom_restart.restart(). Does nothing when it already answers."""
    rec = surface_recipe(root)
    with _SURFACE_START_LOCK:
        try:
            urllib.request.urlopen(rec["health"], timeout=2)
            return {"ok": True, "already": True, "port": rec["port"], "message": "Surface is already running"}
        except Exception:
            pass
        shell = str(SURFACE_DIR.parent / "shell")
        if shell not in sys.path:
            sys.path.insert(0, shell)
        import rom_restart  # noqa: PLC0415  shared real "Restart server" (ROM_DECK/shell)
        held = sorted(rom_restart.listeners(rec["port"]))
        if held:  # something still owns the port (a busy Surface?): never kill it from here
            return {"ok": False, "port": rec["port"], "held_by": held,
                    "message": f"port {rec['port']} is still held by pid {', '.join(map(str, held))}; left alone"}
        env = {k: v for k, v in os.environ.items() if not k.startswith("SURFACE_")}  # a plain fresh Surface
        res = rom_restart.restart(rec["port"], rec["spawn"], rec["cwd"], rec["health"], title=rec["title"], env=env)
        res.pop("proc", None)
        res["port"] = rec["port"]
        return res


def launch_rom(rid: str) -> dict[str, Any]:
    res = _launch_rom_core(rid)
    if res.get("ok"):
        touch_usage(rid)
    return res


def css_family(stack: list[Any]) -> str:
    parts: list[str] = []
    for token in stack:
        text = str(token).strip()
        if not text:
            continue
        if text in BARE_FAMILY:
            parts.append(text)
        else:
            parts.append('"' + text.replace('"', "") + '"')
    return ", ".join(parts)


def font_book_public() -> dict[str, Any] | None:
    path = fonts_root() / "fonts.json"
    if not path.is_file():
        return None
    reg = load_json(path)
    rows = reg.get("fonts") if isinstance(reg, dict) else None
    if not isinstance(rows, list):
        rows = []
    base = f"http://{HOST}:{PORT}"
    fonts: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        slug = str(row.get("slug") or "").strip().lower()
        if not slug:
            continue
        stack = row.get("stack") if isinstance(row.get("stack"), list) else []
        css = str(row.get("css") or "").strip() or css_family(stack)
        item: dict[str, Any] = {
            "slug": slug,
            "family": row.get("family") or "",
            "stack": stack,
            "css": css,
            "license": row.get("license"),
            "source": row.get("source") or "",
            "label": row.get("label") or row.get("family") or slug,
            "group": row.get("group") or "Type",
        }
        if row.get("alias_of"):
            item["alias_of"] = row["alias_of"]
        files = row.get("files") if isinstance(row.get("files"), list) else []
        primary: dict[str, Any] | None = None
        for face in files:
            if not isinstance(face, dict):
                continue
            style = face.get("style") or "normal"
            try:
                weight_n = int(face.get("weight") or 400)
            except (TypeError, ValueError):
                weight_n = 0
            if weight_n == 400 and style == "normal":
                primary = face
                break
        if primary is None:
            for face in files:
                if isinstance(face, dict) and face.get("path"):
                    primary = face
                    break
        if primary and primary.get("path"):
            name = Path(str(primary["path"]).replace("\\", "/")).name
            if FONT_SLUG.match(slug) and FONT_NAME.match(name):
                item["url"] = f"{base}/fonts/file/{slug}/{name}"
        fonts.append(item)
    return {"fonts": fonts}


def font_file_path(slug: str, name: str) -> Path | None:
    if not FONT_SLUG.match(slug) or not FONT_NAME.match(name):
        return None
    if Path(name).suffix.lower() not in FONT_TYPES:
        return None
    root = (fonts_root() / "files" / slug).resolve()
    path = (root / name).resolve()
    try:
        path.relative_to(root)
    except (OSError, ValueError):
        return None
    if not path.is_file():
        return None
    return path


def serve_font(handler: Any, path: str) -> bool:
    """Deck font routes. CORS is on because carts load these from other ports."""
    if path == "/fonts/fonts.css":
        sheet = fonts_root() / "fonts.css"
        try:
            raw = sheet.read_bytes()
        except OSError:
            handler._font_bytes(404, "text/css; charset=utf-8", b"")
            return True
        handler._font_bytes(200, "text/css; charset=utf-8", raw)
        return True
    if path == "/fonts/book.json":
        book = font_book_public()
        if book is None:
            handler._font_bytes(404, "application/json; charset=utf-8", b'{"fonts":[]}')
            return True
        raw = json.dumps(book, ensure_ascii=False).encode("utf-8")
        handler._font_bytes(200, "application/json; charset=utf-8", raw)
        return True
    if path.startswith("/fonts/file/"):
        parts = path.split("/")
        found = font_file_path(parts[3], parts[4]) if len(parts) == 5 else None
        if found is None:
            handler._font_bytes(404, "font/ttf", b"")
            return True
        try:
            raw = found.read_bytes()
        except OSError:
            handler._font_bytes(404, "font/ttf", b"")
            return True
        kind = FONT_TYPES.get(found.suffix.lower(), "application/octet-stream")
        handler._font_bytes(200, kind, raw)
        return True
    return False


# ---------- shared-resources drawers ----------
# One pool for every rom: GET /mypi/<drawer>/<path>, read-only. Drawer folders are the
# keys under "drawers:" in names.yaml inside the shared-resources folder;
# nothing else is served. The folder itself is named by mypi.yaml at the pocket root.
def _shared_root() -> Path:
    """The shared .mypi folder: MYPI_ROOT, else a parent .mypi above the repo (ROM DECK inside a
    wider Pocket ROMs tree, honouring the root: line of that tree's mypi.yaml), else the repo's
    own .mypi (a standalone clone)."""
    env = os.environ.get("MYPI_ROOT", "").strip()
    if env:
        return Path(os.path.expandvars(os.path.expanduser(env))).resolve()
    for p in DECK_ROOT.parents:
        cand = p / ".mypi"
        cfg = p / "mypi.yaml"
        if not cand.is_dir() and not cfg.is_file():
            continue
        raw = ""
        if cfg.is_file():
            for line in cfg.read_text(encoding="utf-8").splitlines():
                t = line.split("#", 1)[0].strip()
                if t.startswith("root:"):
                    raw = t.split(":", 1)[1].strip().strip("'").strip('"')
                    break
        if raw:
            root = Path(os.path.expandvars(os.path.expanduser(raw)))
            if not root.is_absolute():
                root = (cfg.parent / root).resolve()
            return root
        if cand.is_dir():
            return cand.resolve()
    return (DECK_ROOT / ".mypi").resolve()


MYPI = _shared_root()
MYPI_PART = re.compile(r"[A-Za-z0-9 ._!-]+")


def mypi_drawers() -> set[str]:
    try:
        lines = (MYPI / "names.yaml").read_text(encoding="utf-8").splitlines()
    except OSError:
        return set()
    keys: set[str] = set()
    inside = False
    for line in lines:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line[:1].isspace():
            inside = line.split(":", 1)[0].strip() == "drawers"
            continue
        if inside and ":" in line:
            keys.add(line.split(":", 1)[0].strip().strip("'\""))
    return keys


def serve_mypi(handler: Any, path: str) -> bool:
    from urllib.parse import unquote
    parts = unquote(path).split("/")[2:]
    if len(parts) < 2 or parts[0] not in mypi_drawers() or not all(
        MYPI_PART.fullmatch(x) and x not in (".", "..") for x in parts
    ):
        handler._font_bytes(404, "text/plain; charset=utf-8", b"")
        return True
    root = (MYPI / parts[0]).resolve()
    target = root.joinpath(*parts[1:]).resolve()
    try:
        target.relative_to(root)
        raw = target.read_bytes() if target.is_file() else None
    except (OSError, ValueError):
        raw = None
    if raw is None:
        handler._font_bytes(404, "text/plain; charset=utf-8", b"")
        return True
    kind = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
    if kind.startswith("text/") or kind in ("application/javascript", "application/json"):
        kind += "; charset=utf-8"
    handler._font_bytes(200, kind, raw)
    return True


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def log_message(self, fmt: str, *args: Any) -> None:
        if getattr(self, "path", "") == "/skins/rev":  # the desk asks every second; keep the log readable
            return
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def _json(self, code: int, obj: Any) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        if self.path.startswith(("/skins/", "/cases/")):
            self.send_header("Access-Control-Allow-Origin", "*")  # roms on other ports read/set the skin
        elif self.path.startswith("/api/surface/start"):  # sleep-fix: only the Surface page on this computer
            origin = f"http://127.0.0.1:{surface_recipe()['port']}"
            if self.headers.get("Origin") == origin:
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
        self.end_headers()
        self.wfile.write(raw)

    def _font_bytes(self, code: int, kind: str, raw: bytes) -> None:
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(raw)

    def _read_json(self) -> dict[str, Any]:
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0:
            return {}
        return json.loads(self.rfile.read(n).decode("utf-8"))

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/health":
            self._json(
                200,
                {
                    "ok": True,
                    "sku": "cc.lch",
                    "service": "rom-launcher",
                },
            )
            return
        if path == "/api/tiles":
            tiles = merge_tiles()
            for t in tiles:
                if t.get("port"):
                    t["warm"] = health_up(int(t["port"]))
                else:
                    t["warm"] = False
            self._json(200, {"ok": True, "tiles": tiles})
            return
        # Shared cart face CSS (ROM Cat is editor of truth; Launcher only hosts a copy path)
        if path == "/rom-cart-face.css":
            face = cart_face_css()
            if face is None:
                self.send_error(404, "rom-cart-face.css missing")
                return
            raw = face.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/css; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)
            return
        if path.startswith("/mypi/") and serve_mypi(self, path):
            return
        if path.startswith("/cases/") and serve_fit(self, path, urlparse(self.path).query):
            return
        if path.startswith("/skins/spell/") and _spell is not None and _spell.try_serve(self, path):
            return
        if path.startswith("/skins/") and not path.endswith(".dsc") and serve_skin(self, path):
            return
        if path.startswith("/skins/") and path.endswith(".dsc"):
            name = path.rsplit("/", 1)[-1]
            if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,80}\.dsc", name):
                self.send_error(404, "skin")
                return
            skin = ROOT / "skins" / name
            if not skin.is_file():
                self.send_error(404, "skin missing")
                return
            raw = skin.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/css; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)
            return
        if serve_font(self, path):
            return
        return super().do_GET()

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/launch":
            payload = self._read_json()
            rid = (payload.get("id") or "").strip()
            if not rid:
                self._json(400, {"ok": False, "error": "id required"})
                return
            result = launch_rom(rid)
            self._json(200 if result.get("ok") else 400, result)
            return
        if path == "/api/surface/start":  # sleep-fix: the Surface page's Restart button (this computer only)
            n = int(self.headers.get("Content-Length") or 0)
            if n > 0:
                self.rfile.read(n)
            if self.client_address[0] not in ("127.0.0.1", "::1"):
                self._json(403, {"ok": False, "error": "this computer only"})
                return
            res = surface_start()
            self._json(200 if res.get("ok") else 500, res)
            return
        if path == "/api/unstick":
            # Kill zombie ROM server.py / stuck ports (not this launcher)
            result = unstick_rom_servers()
            self._json(200, result)
            return
        if path == "/skins/reload":
            self._read_json()
            if self.client_address[0] not in ("127.0.0.1", "::1"):
                self._json(403, {"ok": False, "error": "local only"})
                return
            self._json(200, {"ok": True, "rev": skin_rev_bump()})
            return
        if path == "/skins/active":
            payload = self._read_json()
            result = skin_set(str(payload.get("code") or "").strip())
            self._json(200 if result.get("ok") else 400, result)
            return
        if path == "/cases/install":
            payload = self._read_json()
            raw = str(payload.get("path") or "").strip()
            result = install_fit(Path(raw)) if raw else {"ok": False, "error": "path required"}
            self._json(200 if result.get("ok") else 400, result)
            return
        if path == "/skins/install":
            payload = self._read_json()
            raw = str(payload.get("path") or "").strip()
            result = install_skin(Path(raw)) if raw else {"ok": False, "error": "path required"}
            self._json(200 if result.get("ok") else 400, result)
            return
        if path == "/api/install":
            payload = self._read_json()
            raw = (payload.get("path") or payload.get("zip") or "").strip()
            if not raw:
                self._json(400, {"ok": False, "error": "path required"})
                return
            result = install_cart(Path(raw))
            self._json(200 if result.get("ok") else 400, result)
            return
        if path == "/api/toggle":
            # optional: toggle launcher_show in catalog
            payload = self._read_json()
            rid = (payload.get("id") or "").strip()
            show = bool(payload.get("launcher_show"))
            if not rid:
                self._json(400, {"ok": False, "error": "id required"})
                return
            cat = read_catalog()
            roms = cat.get("roms") or []
            found = False
            for i, r in enumerate(roms):
                if r.get("id") == rid:
                    roms[i] = {**r, "launcher_show": show}
                    found = True
                    break
            if not found:
                self._json(404, {"ok": False, "error": "rom not in catalog"})
                return
            cat["roms"] = roms
            save_catalog(cat)
            self._json(200, {"ok": True, "tiles": merge_tiles()})
            return
        self._json(404, {"ok": False, "error": "not found"})


def main() -> int:
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    print(
        f"ROM Launcher · cc.lch · http://{HOST}:{PORT}/",
        flush=True,
    )
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstop", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
