"""Fragments: right-click the desk, get a small plain-text block saved as an unsigned .dxe.

Self-contained so it can lift out into its own rom later. The Surface only calls
handle(h, method, path, data, who) from its GET/POST handlers.

Files: .mypi/users/<who>/dextop-files/frag.<yyyymmdd-hhmmss>-<hex4>.dxe/
  who = master (this PC), the LAN guest's name, or anon (LAN, no name).
Pins (which fragments stay on the canvas, and where): data/fragments.json.
"""

from __future__ import annotations

import json
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent


def _find_mypi(deck: Path) -> Path:
    """Shared .mypi: a parent .mypi above the repo first (inside a wider Pocket ROMs tree),
    else the repo's own .mypi (a standalone clone)."""
    for p in deck.parents:
        if (p / ".mypi").is_dir():
            return p / ".mypi"
    return deck / ".mypi"


USERS = _find_mypi(HERE.parent) / "users"  # rom-surface -> ROM_DECK (the repo root)
PINS = HERE / "data" / "fragments.json"
ID_RE = re.compile(r"^frag\.\d{8}-\d{6}-[0-9a-f]{4}$")
LOCK = threading.Lock()
VERSION = "v.bet1.04"


def folder_for(who: str) -> str:
    if who == "host":
        return "master"
    if not who or who == "guest":  # lan_gate.clean_name("") == "guest"
        return "anon"
    return who


def _dir(who: str) -> Path:
    return USERS / folder_for(who) / "dextop-files"


def _env(who: str, fid: str) -> Path:
    return _dir(who) / f"{fid}.dxe"


def _w(p: Path, s: str) -> None:
    p.write_text(s, encoding="utf-8", newline="\n")


def _write(who: str, fid: str, text: str, created: int) -> None:
    env = _env(who, fid)
    env.mkdir(parents=True, exist_ok=True)
    maker = folder_for(who)
    top = f"dx_pip: {fid}\nversion_ctrl: {VERSION}\n"
    _w(env / "header.meta", top + "type_class: storage-unit\n<---\n"
       f"can_edit: yes\nmaker_mark: {maker}\norigin_maker: {maker}\nsigned: no\n---@\n")
    _w(env / "text.mat", top + "type_class: data file\n<---\n" + text + "\n---@ bet1.04\n")
    _w(env / "meta.xbase", top + "type_class: xbase record\n<---\nstore:\n"
       f"  filename: {fid}.dxe\n  maker: {maker}\n  type: plain\n  pip_count: 3\n"
       f"tps:\n  created: {created}\n  last_modified: {int(time.time())}\n"
       "contents:\n  pips:\n    - header.meta\n    - text.mat\n    - meta.xbase\n---@\n")


def _read(who: str, fid: str) -> tuple[str, int] | None:
    env = _env(who, fid)
    try:
        raw = (env / "text.mat").read_text(encoding="utf-8")
        meta = (env / "meta.xbase").read_text(encoding="utf-8")
    except OSError:
        return None
    body = raw.split("<---\n", 1)[-1]
    cut = body.rfind("\n---@")
    m = re.search(r"created: (\d+)", meta)
    return (body[:cut] if cut >= 0 else body), (int(m.group(1)) if m else 0)


def _pins() -> dict[str, Any]:
    try:
        d = json.loads(PINS.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _set_pin(who: str, fid: str, spot: dict[str, float] | None) -> None:
    with LOCK:
        d = _pins()
        mine = d.setdefault(folder_for(who), {})
        if spot is None:
            mine.pop(fid, None)
        else:
            mine[fid] = spot
        PINS.parent.mkdir(parents=True, exist_ok=True)
        _w(PINS, json.dumps(d, indent=1, ensure_ascii=False))


def _num(v: Any) -> float:
    try:
        return round(float(v), 1)
    except (TypeError, ValueError):
        return 0.0


def handle(h: Any, method: str, path: str, data: dict[str, Any], who: str) -> bool:
    """True = answered. Routes: GET /api/frag/list, POST /api/frag/new|save|pin|move."""
    if not path.startswith("/api/frag/"):
        return False
    op = path[len("/api/frag/"):]
    if method == "GET" and op == "list":
        out = []
        for fid, spot in (_pins().get(folder_for(who)) or {}).items():
            got = _read(who, fid) if ID_RE.match(fid) else None
            if got:
                out.append({"id": fid, "text": got[0], "x": spot.get("x", 0), "y": spot.get("y", 0)})
        h._json(200, {"ok": True, "folder": folder_for(who), "frags": out})
        return True
    if method != "POST":
        h._json(405, {"ok": False, "error": "method not allowed"})
        return True
    if op == "new":
        now = time.time()
        fid = "frag." + time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + "-" + secrets.token_hex(2)
        _write(who, fid, "", int(now))
        h._json(200, {"ok": True, "id": fid, "folder": folder_for(who)})
        return True
    fid = str(data.get("id") or "")
    if not ID_RE.match(fid) or not _env(who, fid).is_dir():
        h._json(404, {"ok": False, "error": "no such fragment"})
        return True
    if op == "save":
        got = _read(who, fid)
        _write(who, fid, str(data.get("text") or "").replace("\r\n", "\n"), got[1] if got else int(time.time()))
        h._json(200, {"ok": True, "id": fid})
    elif op == "pin":
        _set_pin(who, fid, {"x": _num(data.get("x")), "y": _num(data.get("y"))} if data.get("pin") else None)
        h._json(200, {"ok": True})
    elif op == "move":
        if fid in (_pins().get(folder_for(who)) or {}):
            _set_pin(who, fid, {"x": _num(data.get("x")), "y": _num(data.get("y"))})
        h._json(200, {"ok": True})
    else:
        h._json(404, {"ok": False, "error": "unknown"})
    return True
