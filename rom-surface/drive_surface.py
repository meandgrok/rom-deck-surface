"""Rosewood OS host Drive-with-Grok surface (cc.srf).

Loopback-only state, ROM/manual discovery, deterministic phrase parser,
unsaved-edits close guardrail, and Mira Terminal audit logging.
"""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

import mira_sessions

HOST_ALIASES = {"host", "surface", "rosewood", "rom-surface", "cc.srf", "cc-srf", "ccsrf"}
SIDECAB_ALIASES = {"sidecab", "cc.cab", "cc-cab", "cccab", "cab"}

_LOCK = threading.Lock()
_LIVE: dict[str, Any] = {
    "windows": {},
    "docked": {"sidecab": {"open": True, "side": "right", "pop": False}, "find": {"open": False}},
    "selection": {"rom": "", "item": "", "path": ""},
    "viewport": {"w": 0, "h": 0},
    "session_id": "",
    "updated_at": 0.0,
}
_DIRTY: dict[str, dict[str, Any]] = {}
_PENDING: dict[str, dict[str, Any]] = {}


def reset_state() -> None:
    """Clear in-memory drive state (used by tests)."""
    with _LOCK:
        _LIVE["windows"] = {}
        _LIVE["docked"] = {"sidecab": {"open": True, "side": "right", "pop": False}, "find": {"open": False}}
        _LIVE["selection"] = {"rom": "", "item": "", "path": ""}
        _LIVE["viewport"] = {"w": 0, "h": 0}
        _LIVE["session_id"] = ""
        _LIVE["updated_at"] = 0.0
        _DIRTY.clear()
        _PENDING.clear()


def _compact(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(s or "").lower())


def _safe_actor(raw: Any) -> str:
    s = re.sub(r"\s+", " ", str(raw or "Grok")).strip()[:36]
    return s or "Grok"


def _clean_dirty_entry(dirty: bool, reason: Any = "") -> dict[str, Any]:
    r = re.sub(r"\s+", " ", str(reason or "")).strip()[:200]
    return {"dirty": bool(dirty), "reason": r or ("unsaved edits" if dirty else "")}


def document_label(win: dict[str, Any]) -> str:
    title = " ".join(str(win.get("document_title") or "").split())[:200]
    if title:
        return title
    item = str(win.get("item") or "").replace(chr(92), "/").rstrip("/")
    return item.split("/")[-1][:200] if item else ""


def dirty_reason_for(win: dict[str, Any], entry: dict[str, Any] | None = None) -> str:
    label = document_label(win)
    reason = "unsaved edits" + (f" in {label}" if label else "")
    if entry and entry.get("source") == "caller":
        note = str(entry.get("caller_note") or "")
        reason += " [marked dirty by caller" + (f": {note}" if note else "") + "]"
    return reason


def set_dirty(rom_id: str, dirty: bool, reason: str = "") -> dict[str, Any]:
    """Record a caller-supplied lock. Only the live window supplies the document name."""
    rid = str(rom_id or "").strip()
    note = " ".join(str(reason or "").split())[:200]
    with _LOCK:
        win = _LIVE["windows"].get(rid)
        live = win if isinstance(win, dict) else {}
        if dirty:
            entry: dict[str, Any] = {"dirty": True, "reason": "", "source": "caller", "caller_note": note}
            entry["reason"] = dirty_reason_for(live, entry)
            _DIRTY[rid] = entry
        else:
            _DIRTY.pop(rid, None)
            entry = {"dirty": False, "reason": ""}
        if isinstance(win, dict):
            win["caller_dirty"] = bool(dirty)
            win["dirty"] = bool(dirty) or bool(win.get("rom_dirty"))
            win["dirty_reason"] = dirty_reason_for(win, entry if dirty else None) if win["dirty"] else ""
            result = dict(entry)
            result["dirty"] = win["dirty"]
            result["reason"] = win["dirty_reason"]
            return {"id": rid, **result}
    return {"id": rid, **entry}


def get_dirty(rom_id: str) -> dict[str, Any]:
    rid = str(rom_id or "").strip()
    with _LOCK:
        win = _LIVE["windows"].get(rid)
        if rid in _DIRTY and _DIRTY[rid].get("dirty"):
            entry = dict(_DIRTY[rid])
            if isinstance(win, dict):
                entry["reason"] = dirty_reason_for(win, entry)
            return entry
        if isinstance(win, dict) and win.get("dirty"):
            return _clean_dirty_entry(True, dirty_reason_for(win))
    return {"dirty": False, "reason": ""}


def update_live_state(payload: dict[str, Any]) -> dict[str, Any]:
    """Ingest a live desk state snapshot posted by app.js."""
    if not isinstance(payload, dict):
        return snapshot_live_state()
    with _LOCK:
        raw_wins = payload.get("windows")
        if isinstance(raw_wins, dict):
            cleaned: dict[str, dict[str, Any]] = {}
            for wid, w in raw_wins.items():
                if not isinstance(w, dict):
                    continue
                k = str(wid)
                dirty_flag = bool(w.get("dirty"))
                rom_dirty = dirty_flag
                caller = _DIRTY.get(k) if k in _DIRTY and _DIRTY[k].get("dirty") else None
                if caller:
                    dirty_flag = True
                dirty_reason = dirty_reason_for(w, caller) if dirty_flag else ""
                cleaned[k] = {
                    "id": k,
                    "rom": str(w.get("rom") or k),
                    "name": str(w.get("name") or k),
                    "item": str(w.get("item") or ""),
                    "document_title": str(w.get("document_title") or "")[:200],
                    "rom_dirty": rom_dirty,
                    "caller_dirty": bool(caller),
                    "x": round(float(w.get("x") or 0), 1),
                    "y": round(float(w.get("y") or 0), 1),
                    "w": round(float(w.get("w") or 0), 1),
                    "h": round(float(w.get("h") or 0), 1),
                    "z": int(w.get("z") or 0),
                    "wz": round(float(w.get("wz") or 1), 3),
                    "focused": bool(w.get("focused")),
                    "fullscreen": bool(w.get("fullscreen")),
                    "maximized": bool(w.get("maximized")),
                    "minimized": bool(w.get("minimized")),
                    "dirty": dirty_flag,
                    "dirty_reason": dirty_reason if dirty_flag else "",
                }
            # Drop dirty overrides for windows that are no longer open
            for stale in [k for k in list(_DIRTY.keys()) if k not in cleaned]:
                if not _DIRTY[stale].get("sticky"):
                    _DIRTY.pop(stale, None)
            _LIVE["windows"] = cleaned
        docked = payload.get("docked")
        if isinstance(docked, dict):
            sc = docked.get("sidecab") if isinstance(docked.get("sidecab"), dict) else {}
            fd = docked.get("find") if isinstance(docked.get("find"), dict) else {}
            _LIVE["docked"] = {
                "sidecab": {
                    "open": bool(sc.get("open", True)),
                    "side": "left" if sc.get("side") == "left" else "right",
                    "pop": bool(sc.get("pop", False)),
                },
                "find": {"open": bool(fd.get("open", False))},
            }
        sel = payload.get("selection")
        if isinstance(sel, dict):
            _LIVE["selection"] = {
                "rom": str(sel.get("rom") or ""),
                "item": str(sel.get("item") or sel.get("path") or ""),
                "path": str(sel.get("path") or sel.get("item") or ""),
            }
        vp = payload.get("viewport")
        if isinstance(vp, dict):
            _LIVE["viewport"] = {"w": int(vp.get("w") or 0), "h": int(vp.get("h") or 0)}
        sid = str(payload.get("session_id") or "").strip()
        if sid and mira_sessions.valid_session_id(sid):
            _LIVE["session_id"] = sid
        _LIVE["updated_at"] = time.time()
    return snapshot_live_state()


def snapshot_live_state() -> dict[str, Any]:
    with _LOCK:
        return {
            "windows": {k: dict(v) for k, v in _LIVE["windows"].items()},
            "docked": {
                "sidecab": dict(_LIVE["docked"]["sidecab"]),
                "find": dict(_LIVE["docked"]["find"]),
            },
            "selection": dict(_LIVE["selection"]),
            "viewport": dict(_LIVE["viewport"]),
            "session_id": _LIVE["session_id"],
            "updated_at": _LIVE["updated_at"],
        }


def register_pending(cmd_id: str) -> threading.Event:
    ev = threading.Event()
    with _LOCK:
        _PENDING[cmd_id] = {"event": ev, "result": None}
    return ev


def complete_pending(cmd_id: str, result: dict[str, Any]) -> bool:
    if isinstance(result.get("state"), dict):
        update_live_state(result["state"])
    with _LOCK:
        slot = _PENDING.get(cmd_id)
        if not slot:
            return False
        slot["result"] = result
        slot["event"].set()
        return True


def wait_pending(cmd_id: str, ev: threading.Event, timeout: float = 2.0) -> dict[str, Any] | None:
    ev.wait(timeout)
    with _LOCK:
        slot = _PENDING.pop(cmd_id, None)
    return slot["result"] if slot else None


def new_cmd_id() -> str:
    return uuid.uuid4().hex[:12]


def drive_request_allowed(headers: Any, port: int) -> tuple[bool, str]:
    """Accept only the desk's own browser origin, or a local CLI sending no Origin."""
    def authorities(values: list[str]) -> str | None:
        return values[0] if len(values) == 1 else None

    def parse(value: str, origin: bool = False) -> tuple[str, int] | None:
        if not value or value != value.strip():
            return None
        pattern = r"(?:http://)?(\[[0-9a-fA-F:.]+\]|[A-Za-z0-9.-]+)(?::([0-9]{1,5}))?"
        m = re.fullmatch(pattern, value)
        if not m:
            return None
        if origin and not value.lower().startswith("http://"):
            return None
        if not origin and "://" in value:
            return None
        host = m.group(1).lower()
        if host not in ("127.0.0.1", "localhost", "[::1]"):
            return None
        p = int(m.group(2)) if m.group(2) is not None else 80
        if p != int(port):
            return None
        return host, p

    host_value = authorities(list(headers.get_all("Host") or []))
    host = parse(host_value or "")
    if host is None:
        return False, "Drive API requires the desk's loopback Host and port"
    origins = list(headers.get_all("Origin") or [])
    if origins:
        origin_value = authorities(origins)
        origin = parse(origin_value or "", origin=True)
        if origin is None or origin != host:
            return False, "Drive API refused a request from an origin other than this desk"
    fetch_site = str(headers.get("Sec-Fetch-Site") or "").lower()
    if fetch_site in ("cross-site", "same-site"):
        return False, "Drive API refused a cross-origin browser request"
    return True, ""


# ---------- ROM & Drive manual discovery ----------

def _read_manifest(root: Path) -> dict[str, Any]:
    mp = root / "rom.manifest"
    if not mp.is_file():
        return {}
    try:
        data = json.loads(mp.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _find_manual(root: Path, man: dict[str, Any]) -> tuple[bool, str | None, str | None]:
    """Return (has_manual, manual_kind, manual_path) inside root."""
    try:
        base = root.resolve()
    except OSError:
        return False, None, None

    def _inside(rel: str) -> Path | None:
        if not rel or rel.endswith(".local") or ".local" in Path(rel).name:
            return None
        try:
            cand = (base / rel).resolve()
            cand.relative_to(base)
        except (OSError, ValueError):
            return None
        return cand if cand.is_file() else None

    folders = [""]
    for key in ("rom_dir", "romDir"):
        sub = str(man.get(key) or "").replace(chr(92), "/").strip("/")
        if sub and sub != "." and sub + "/" not in folders:
            folders.append(sub + "/")
    for sub in ("rom/", "prod/", "docs/", "help/"):
        if sub not in folders:
            folders.append(sub)
    # Some ROMs keep their served files in prod/<name>_sys/.
    spawn = man.get("spawn")
    if isinstance(spawn, list):
        for arg in spawn[1:]:
            arg = str(arg).replace(chr(92), "/")
            if arg.endswith(".py") and "/" in arg:
                sub = arg.rsplit("/", 1)[0] + "/"
                if sub not in folders:
                    folders.append(sub)

    def find_drive(folder: str) -> Path | None:
        for fname in ("DRIVE.md", "drive.md"):
            p = _inside(folder + fname)
            if p:
                return p
        return None

    p = find_drive("")
    if p:
        return True, "DRIVE.md", str(p)

    drive_cfg = man.get("drive")
    declared: tuple[bool, str, str] | None = None
    if isinstance(drive_cfg, dict) and drive_cfg.get("manual"):
        rel = str(drive_cfg["manual"]).replace(chr(92), "/")
        p = _inside(rel)
        if p:
            if p.name.lower() != "readme.md":
                declared = (True, p.name, str(p))

    if declared and Path(declared[2]).name.lower() == "drive.md":
        return declared

    for folder in folders[1:]:
        p = find_drive(folder)
        if p:
            return True, "DRIVE.md", str(p)

    # A README may link to the ROM's own manual in another subfolder.
    readme_link = _inside("README.md")
    if readme_link:
        try:
            readme_text = readme_link.read_text(encoding="utf-8", errors="replace")
        except OSError:
            readme_text = ""
        for link in re.findall(r"\]\(([^)\s]*[Dd][Rr][Ii][Vv][Ee]\.md)\)", readme_text):
            if "://" in link:
                continue
            p = _inside(link)
            if p:
                return True, "DRIVE.md", str(p)

    if declared:
        return declared

    readme = _inside("README.md")
    if readme:
        try:
            txt = readme.read_text(encoding="utf-8", errors="replace")
        except OSError:
            txt = ""
        if re.search(r"drive\s+it\s+with\s+grok", txt, re.I):
            return True, "README.md", str(readme)

    return False, None, None


def list_roms(
    tiles: list[dict[str, Any]],
    help_roms: list[tuple[str, Path]],
    host_dir: Path,
    clis: list[dict[str, Any]] | None = None,
    host_version: str = "0.1.0",
) -> list[dict[str, Any]]:
    """Return installed ROMs with SKU, name, version, manual info, and registered CLI."""
    by_id: dict[str, dict[str, Any]] = {}
    cli_by_root: dict[str, str] = {}
    for c in (clis or []):
        try:
            cli_by_root[str(Path(c["root"]).resolve())] = str(c["name"])
        except Exception:
            pass

    tile_by_id: dict[str, dict[str, Any]] = {}
    for t in (tiles or []):
        tid = str(t.get("id") or "").strip()
        if tid:
            tile_by_id[tid] = t

    for title, root in (help_roms or []):
        try:
            r = Path(root).resolve()
        except OSError:
            continue
        man = _read_manifest(r)
        sku = str(man.get("sku") or man.get("id") or r.name).strip()
        rid = str(man.get("id") or sku).strip()
        t = tile_by_id.get(rid) or tile_by_id.get(sku) or {}
        name = str(t.get("name") or t.get("title") or man.get("name") or man.get("title") or title or rid).strip()
        if _compact(rid) in {"cccab", "sidecab"} or _compact(sku) in {"cccab", "sidecab"}:
            name = "sideCAB"
        ver = str(man.get("version") or t.get("version") or "").strip()
        has_m, m_kind, m_path = _find_manual(r, man)
        by_id[rid] = {
            "id": rid,
            "sku": sku,
            "name": name,
            "version": ver,
            "launchable": bool(t.get("launchable", True)),
            "warm": bool(t.get("warm", False)),
            "has_manual": has_m,
            "manual_kind": m_kind,
            "manual_path": m_path,
            "cli": cli_by_root.get(str(r)),
            "root": str(r),
            "docked": _compact(rid) in {"cccab", "sidecab"} or _compact(sku) in {"cccab", "sidecab"},
        }

    # Include any tile that wasn't in help_roms (e.g. web ROMs or launcher-only tiles)
    for tid, t in tile_by_id.items():
        if tid in by_id or tid == "rom-surface":
            continue
        by_id[tid] = {
            "id": tid,
            "sku": str(t.get("sku") or tid),
            "name": str(t.get("name") or t.get("title") or tid),
            "version": str(t.get("version") or ""),
            "launchable": bool(t.get("launchable", True)),
            "warm": bool(t.get("warm", False)),
            "has_manual": False,
            "manual_kind": None,
            "manual_path": None,
            "cli": None,
            "root": "",
            "docked": _compact(tid) in {"cccab", "sidecab"},
        }

    # grokCHAT (cc.grk) and roseWEB (cc.web) are built-in desk windows, not seated cartridges,
    # so they are always listed and can be driven like any ROM.
    for wid, wname in (("cc.grk", "grokCHAT"), ("cc.web", "roseWEB")):
        if wid not in by_id:
            by_id[wid] = {
                "id": wid,
                "sku": wid,
                "name": wname,
                "version": str(host_version or ""),
                "launchable": True,
                "warm": True,
                "has_manual": False,
                "manual_kind": None,
                "manual_path": None,
                "cli": None,
                "root": "",
                "docked": False,
                "desk_window": True,
            }

    # Include the Rosewood host desktop itself (cc.srf)
    host_manual = (Path(host_dir).resolve() / "DRIVE.md")
    has_hm = host_manual.is_file()
    host_entry = {
        "id": "cc.srf",
        "sku": "cc.srf",
        "name": "Rosewood OS",
        "version": str(host_version or ""),
        "launchable": False,
        "warm": True,
        "has_manual": has_hm,
        "manual_kind": "DRIVE.md" if has_hm else None,
        "manual_path": str(host_manual) if has_hm else None,
        "cli": "drive",
        "root": str(Path(host_dir).resolve()),
        "docked": False,
        "host": True,
    }

    roms = sorted(by_id.values(), key=lambda x: x["name"].lower())
    return [host_entry, *roms]


def resolve_rom(query: str, roms: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, str]:
    """Resolve a ROM by id, SKU, slug, or case-insensitive display name."""
    q = str(query or "").strip()
    if not q:
        return None, "rom name or id required"
    ql = q.lower()
    qc = _compact(q)

    if ql in HOST_ALIASES or qc in HOST_ALIASES:
        for r in roms:
            if r.get("host") or r.get("id") == "cc.srf":
                return r, ""

    if ql in SIDECAB_ALIASES or qc in SIDECAB_ALIASES:
        for r in roms:
            if _compact(r.get("id") or "") in {"cccab", "sidecab"} or _compact(r.get("sku") or "") in {"cccab", "sidecab"} or _compact(r.get("name") or "") == "sidecab":
                return r, ""
        # sideCAB is built-in dock even if not in seated folder list
        return {
            "id": "cc.cab", "sku": "cc.cab", "name": "sideCAB", "version": "",
            "launchable": True, "warm": True, "has_manual": False,
            "manual_kind": None, "manual_path": None, "cli": None, "root": "", "docked": True,
        }, ""

    # 1. Exact id / sku / name (case-insensitive)
    for r in roms:
        if ql in (str(r.get("id") or "").lower(), str(r.get("sku") or "").lower(), str(r.get("name") or "").lower()):
            return r, ""

    # 2. Compact match (ignores dots, dashes, spaces)
    compact_hits = [
        r for r in roms
        if qc and qc in (_compact(r.get("id") or ""), _compact(r.get("sku") or ""), _compact(r.get("name") or ""))
    ]
    if len(compact_hits) == 1:
        return compact_hits[0], ""
    if len(compact_hits) > 1:
        names = ", ".join(f"{r['name']} ({r['id']})" for r in compact_hits[:5])
        return None, f"ambiguous rom '{q}': matches {names}"

    # 3. Unambiguous prefix match
    pref_hits = [
        r for r in roms
        if qc and (
            _compact(r.get("name") or "").startswith(qc)
            or _compact(r.get("id") or "").startswith(qc)
            or _compact(r.get("sku") or "").startswith(qc)
        )
    ]
    if len(pref_hits) == 1:
        return pref_hits[0], ""
    if len(pref_hits) > 1:
        names = ", ".join(f"{r['name']} ({r['id']})" for r in pref_hits[:5])
        return None, f"ambiguous rom '{q}': matches {names}"

    return None, f"unknown rom '{q}'"


def read_manual(query: str, roms: list[dict[str, Any]]) -> tuple[int, dict[str, Any]]:
    rom, err = resolve_rom(query, roms)
    if not rom:
        return 404, {"ok": False, "error": err}
    mpath = rom.get("manual_path")
    if not rom.get("has_manual") or not mpath:
        return 404, {
            "ok": False,
            "rom": rom["id"],
            "sku": rom["sku"],
            "name": rom["name"],
            "has_manual": False,
            "error": f"{rom['name']} ({rom['sku']}) does not ship a Drive manual yet",
        }
    p = Path(mpath)
    if not p.is_file():
        return 404, {"ok": False, "rom": rom["id"], "error": "manual file not found on disk"}
    try:
        content = p.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        return 500, {"ok": False, "rom": rom["id"], "error": f"could not read manual: {e}"}
    return 200, {
        "ok": True,
        "rom": rom["id"],
        "sku": rom["sku"],
        "name": rom["name"],
        "version": rom.get("version") or "",
        "manual_kind": rom.get("manual_kind"),
        "manual_path": str(p),
        "content": content,
    }


# ---------- Status builder ----------

def build_status(
    layout_doc: dict[str, Any],
    roms: list[dict[str, Any]],
    port: int,
    sku: str,
    connected_clients: int,
) -> dict[str, Any]:
    live = snapshot_live_state()
    rom_by_id = {r["id"]: r for r in roms}
    windows_list: list[dict[str, Any]] = []

    if connected_clients > 0 and live["updated_at"] > 0:
        for wid, w in live["windows"].items():
            windows_list.append(dict(w))
        docked = live["docked"]
        selection = live["selection"]
    else:
        # Fallback to persistent layout.json + any in-memory dirty flags
        raw_wins = (layout_doc or {}).get("windows") or {}
        for wid, row in raw_wins.items():
            if not isinstance(row, dict) or not row.get("open"):
                continue
            rinfo = rom_by_id.get(wid) or {}
            dinfo = get_dirty(wid)
            windows_list.append({
                "id": wid,
                "rom": rinfo.get("sku") or wid,
                "name": rinfo.get("name") or row.get("title") or wid,
                "item": str(row.get("item") or ""),
                "x": round(float(row.get("x") or 0), 1),
                "y": round(float(row.get("y") or 0), 1),
                "w": round(float(row.get("w") or 0), 1),
                "h": round(float(row.get("h") or 0), 1),
                "z": int(row.get("z") or 0),
                "wz": round(float(row.get("wz") or 1), 3),
                "focused": False,
                "fullscreen": False,
                "maximized": False,
                "minimized": bool(row.get("min")),
                "dirty": dinfo["dirty"],
                "dirty_reason": dinfo["reason"],
            })
        if windows_list:
            top = max(windows_list, key=lambda x: x["z"])
            top["focused"] = True
        cab = ((layout_doc or {}).get("settings") or {}).get("cabdock") or {}
        docked = {
            "sidecab": {
                "open": bool(cab.get("open", True)),
                "side": "left" if cab.get("side") == "left" else "right",
                "pop": bool(cab.get("pop", False)),
            },
            "find": {"open": False},
        }
        selection = live["selection"]

    windows_list.sort(key=lambda x: (not x.get("focused"), -int(x.get("z") or 0), x["name"].lower()))
    return {
        "ok": True,
        "sku": sku,
        "port": port,
        "connected_clients": int(connected_clients),
        "windows": windows_list,
        "docked": docked,
        "selection": selection,
    }


# ---------- Mira Terminal audit log ----------

def log_drive_action(
    data_dir: Path,
    actor: str,
    message: str,
    kind: str = "info",
    broadcast_fn: Callable[[str, str, list[dict[str, Any]]], None] | None = None,
    who: str = "host",
) -> dict[str, Any]:
    who_actor = _safe_actor(actor)
    msg = re.sub(r"\s+", " ", str(message or "")).strip()[:280]
    if not msg:
        return {"ok": False}
    now_ms = int(time.time() * 1000)
    with _LOCK:
        sid = _LIVE.get("session_id") or ""
    if not sid or not mira_sessions.valid_session_id(sid):
        # Reuse today's drive session id so headless calls group neatly
        sid = time.strftime("%Y-%m-%d_drive", time.localtime())
    entry = {
        "at": now_ms,
        "message": msg,
        "source": f"Drive · {who_actor}",
        "kind": kind if kind in ("info", "success", "warn", "error") else "info",
        "type": "action",
    }
    try:
        mira_sessions.append_entries(data_dir, sid, [entry], started_at=now_ms)
    except Exception:
        pass
    if broadcast_fn is not None:
        try:
            broadcast_fn(who, "drive", [{"t": "drive-log", "actor": who_actor, "message": msg, "kind": entry["kind"]}])
        except Exception:
            pass
    return {"ok": True, "session_id": sid, "entry": entry}


# ---------- Deterministic natural-language phrase mapper (no LLM) ----------

def parse_say(phrase: str) -> tuple[dict[str, Any] | None, str]:
    """Map a short natural phrase deterministically to a Drive verb payload."""
    raw = re.sub(r"\s+", " ", str(phrase or "")).strip()
    if not raw:
        return None, "say requires a phrase, e.g. 'full screen datBOX'"
    clean = raw.strip(" .!?")
    low = clean.lower()

    # Exit fullscreen
    if re.match(r"^(?:exit|leave|quit|stop|end)\s+(?:full\s*screen|fullscreen|takeover)$", low) or low in ("unfullscreen", "un-fullscreen", "normal screen"):
        return {"action": "exit-fullscreen"}, ""

    # Fullscreen <rom>
    m = re.match(r"^(?:switch\s+to\s+|switch\s+|go\s+|put\s+|make\s+)?(?:full\s*screen|fullscreen)(?:\s+(?:to|on|for))?\s+(.+)$", clean, re.I)
    if m:
        target = re.sub(r"^(?:to|on)\s+", "", m.group(1).strip(), flags=re.I)
        return {"action": "fullscreen", "rom": target}, ""
    m = re.match(r"^(?:make|put|switch|take)\s+(.+?)\s+(?:full\s*screen|fullscreen)$", clean, re.I)
    if m:
        return {"action": "fullscreen", "rom": m.group(1).strip()}, ""

    # Tile / side-by-side
    m = re.match(r"^(?:put|place|tile|arrange|split|show)\s+(.+?)\s+(?:and|with|beside|next to|\+|,)\s+(.+?)(?:\s+side[\s-]+by[\s-]+side)?$", clean, re.I)
    if m and (re.search(r"side[\s-]+by[\s-]+side|^(?:tile|arrange|split)\b", low)):
        left = m.group(1).strip()
        right = re.sub(r"\s+side[\s-]+by[\s-]+side$", "", m.group(2).strip(), flags=re.I)
        parts = [p.strip() for p in re.split(r"\s*(?:,|\band\b|\+)\s*", f"{left}, {right}", flags=re.I) if p.strip()]
        if len(parts) >= 2:
            return {"action": "tile", "roms": parts}, ""

    # Status
    if low in ("status", "desk status", "what is open", "what's open", "whats open", "show status", "list windows", "open windows"):
        return {"action": "status"}, ""

    # ROMs list
    if low in ("roms", "list roms", "show roms", "installed roms", "what roms are installed", "what is installed"):
        return {"action": "roms"}, ""

    # Manual
    m = re.match(r"^(?:show|read|open|print|get)?\s*(?:the\s+)?manual(?:\s+for)?\s+(.+)$", clean, re.I)
    if m:
        return {"action": "manual", "rom": m.group(1).strip()}, ""
    m = re.match(r"^(?:show|read|open|print|get)\s+(.+?)\s+(?:drive\s+)?manual$", clean, re.I)
    if m:
        return {"action": "manual", "rom": m.group(1).strip()}, ""

    # Open <rom> [at/with <item>]
    m = re.match(r"^(?:open|launch|start)\s+([^\s]+)(?:\s+(?:at|to|with|on)\s+(.+)|\s+(.+))?$", clean, re.I)
    if m:
        rom = m.group(1).strip()
        item = (m.group(2) or m.group(3) or "").strip()
        res: dict[str, Any] = {"action": "open", "rom": rom}
        if item:
            res["item"] = item
        return res, ""

    # Focus / switch to <rom>
    m = re.match(r"^(?:focus|switch\s+to|bring\s+up|show)\s+(.+)$", clean, re.I)
    if m:
        return {"action": "focus", "rom": m.group(1).strip()}, ""

    # Minimize
    m = re.match(r"^(?:minimize|minimise|hide|tuck)\s+(.+)$", clean, re.I)
    if m:
        return {"action": "minimize", "rom": m.group(1).strip()}, ""

    # Restore
    m = re.match(r"^(?:restore|unminimize|unminimise|unhide)\s+(.+)$", clean, re.I)
    if m:
        return {"action": "restore", "rom": m.group(1).strip()}, ""

    # Close
    m = re.match(r"^(force\s+)?close\s+(.+?)(?:\s+--force)?$", clean, re.I)
    if m:
        force = bool(m.group(1)) or "--force" in low
        return {"action": "close", "rom": m.group(2).strip(), "force": force}, ""

    return None, f"could not map phrase '{raw}' to a drive verb; try: status, roms, open <rom>, fullscreen <rom>, exit fullscreen, tile <rom1> and <rom2> side by side, close <rom>"
