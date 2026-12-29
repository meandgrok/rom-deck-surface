"""Shared Rosewood folder registry (.mypi/connectors.yaml).

One registry in .mypi for fileCAB, fileFIND, sideCAB, and every ROM:
  - Atomic temp + verify + fsync + replace writes (crash-safe / recovers from interrupted migrations).
  - Migrates legacy fileCAB connectors.yaml / connectors.json without losing names, icons, colours, or stars,
    leaving originals untouched.
  - Seeds My Files and Help, registers existing ROM data where it lives today (e.g. .mypi/decks for datBOX,
    app-data/<ROM>/), and creates & registers .mypi/<ROM name>/ for file-bearing ROMs on install, dev-link,
    and startup.
  - De-duplicates by canonical real path.
  - Skips system folders (.mypi/libs, .mypi/skins, dot/tilde folders, caches).
  - Respects user removals (removed: list of canonical real paths); a removed folder stays removed and its
    files are never touched.
  - Never registers clasped roseDIARY folders or old trashed diary photos.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import time
import shutil
import threading
from pathlib import Path
from typing import Any

SCHEMA = "cc.tfc.connectors.v1"
SKU = "cc.tfc"

SKIP_MYPI_DIRS = {
    "libs",
    "skins",
    "skin-packs",
    "connector-icons",
    "cache",
    "tmp",
    "_trash",
    "_bak",
    "__pycache__",
}

# Pure viewer / host / launcher / browser ROMs that do not own a user-files folder by default
NO_DATA_ROM_IDS = {
    "cc.srf",
    "cc.tfc",
    "cc.cab",
    "cc.fnd",
    "cc.web",
    "cc.cht",
    "cc.cat",
    "cc.spt",
    "rom-surface",
    "filecab",
    "sidecab",
    "filefind",
    "roseweb",
    "grokchat",
    "romcat",
    "callspot",
}

# Known existing legacy folder names inside .mypi/ mapped to ROM Alice Case display name
LEGACY_MYPI_FOLDER_ROM = {
    "decks": "datBOX",
}

_OLD_DIARY_PHOTO = re.compile(r"ph-[0-9a-f]{8}(?:-[0-9]+)?\.(?:png|jpe?g|webp|gif|svg)", re.IGNORECASE)
_LOCK = threading.Lock()


def _yaml():
    try:
        import yaml  # type: ignore
        return yaml
    except ImportError:
        return None


def real_key(raw: str | Path) -> str:
    """Canonical deduplication key based on resolved real path."""
    s = os.path.expandvars(os.path.expanduser(str(raw or "").strip()))
    if not s:
        return ""
    try:
        rp = os.path.realpath(s)
    except OSError:
        rp = os.path.abspath(s)
    return os.path.normcase(rp)


def _clasped_parts(parts) -> bool:
    norm = [str(p).casefold().rstrip(". ") for p in parts]
    for i in range(1, len(norm)):
        if norm[i] == "clasped" and norm[i - 1].endswith(".rosedoc"):
            return True
    for i in range(len(norm) - 3):
        if (
            norm[i] == "_trash"
            and re.fullmatch(r"[0-9]{8}-[0-9]{6}", norm[i + 1])
            and norm[i + 2].endswith(".rosedoc")
            and _OLD_DIARY_PHOTO.fullmatch(norm[i + 3])
        ):
            return True
    return False


def is_clasped_path(raw: str | Path) -> bool:
    s = str(raw or "").strip()
    if not s:
        return False
    try:
        for val in (os.path.expanduser(s), os.path.expandvars(os.path.expanduser(s))):
            p = Path(val).absolute()
            if _clasped_parts(p.parts) or _clasped_parts(Path(os.path.normpath(str(p))).parts):
                return True
            if _clasped_parts(p.resolve().parts):
                return True
    except (OSError, ValueError, RuntimeError):
        return True
    return False


def _dump_yaml(doc: dict[str, Any]) -> str:
    y = _yaml()
    if y is not None:
        return y.safe_dump(doc, allow_unicode=True, sort_keys=False, default_flow_style=False, width=4096)
    # Minimal fallback serializer if PyYAML is not installed: JSON is valid YAML
    # and keeps every field.
    return json.dumps(doc, ensure_ascii=False, indent=2) + "\n"


def _parse_yaml_or_json(text: str) -> dict[str, Any] | None:
    if not text or not text.strip():
        return None
    y = _yaml()
    if y is not None:
        try:
            obj = y.safe_load(text)
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except ValueError:
        pass
    return None


def _keep_rows(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    for r in raw:
        if isinstance(r, dict) and r.get("id") and r.get("path"):
            out.append(dict(r))
    return out


def _keep_removed(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return []
    seen: set[str] = set()
    out: list[str] = []
    for item in raw:
        k = real_key(str(item or ""))
        if k and k not in seen:
            seen.add(k)
            out.append(k)
    return out


def _complete_registry_file(p: Path) -> bool:
    """True only for a registry file that looks completely written: it parses, has a connectors
    list, every row has an id and a path, and it ends with a newline (atomic writes always do)."""
    try:
        text = p.read_text(encoding="utf-8-sig")
    except OSError:
        return False
    if not text.endswith("\n"):
        return False
    doc = _parse_yaml_or_json(text)
    if not isinstance(doc, dict) or not isinstance(doc.get("connectors"), list):
        return False
    return len(_keep_rows(doc.get("connectors"))) == len(doc.get("connectors"))


REMOVED_ROM_PREFIX = "rom:"


def _rom_key(name: Any) -> str:
    return str(name or "").strip().casefold()


def split_removed(raw: Any) -> tuple[list[str], list[str]]:
    """Split the removed: list into (canonical paths, ROM keys).

    A removal is recorded for the exact path and, when the folder belongs to a ROM, for that ROM
    as "rom:<name>". Old readers treat a "rom:" entry as a path that matches no folder, so it is
    harmless to them, and every writer keeps entries it does not recognise.
    """
    paths: list[str] = []
    roms: list[str] = []
    if not isinstance(raw, list):
        return paths, roms
    for item in raw:
        s = str(item or "").strip()
        if not s:
            continue
        if s.casefold().startswith(REMOVED_ROM_PREFIX):
            k = _rom_key(s[len(REMOVED_ROM_PREFIX):])
            if k and k not in roms:
                roms.append(k)
            continue
        k = real_key(s)
        if k and k not in paths:
            paths.append(k)
    return paths, roms


def _join_removed(paths: list[str], roms: list[str]) -> list[str]:
    return list(paths) + [REMOVED_ROM_PREFIX + r for r in roms]


def rom_folder_owner(path: str | Path, mypi_root: Path | None = None, app_data: Path | None = None) -> str:
    """ROM key for a folder that is one of a ROM's own data folders, else ""."""
    try:
        p = Path(real_key(path))
    except (OSError, ValueError):
        return ""
    parent = p.parent
    base = p.name.casefold()
    if not base:
        return ""
    if parent.name.casefold() == ".mypi":
        if base in SKIP_MYPI_DIRS or base == "users":
            return ""
        return _rom_key(LEGACY_MYPI_FOLDER_ROM.get(base, p.name))
    if parent.name.casefold() == "app-data":
        return base
    return ""


def _read_removed_raw(reg_path: Path) -> Any:
    try:
        doc = _parse_yaml_or_json(reg_path.read_text(encoding="utf-8-sig"))
    except OSError:
        return None
    return doc.get("removed") if isinstance(doc, dict) else None


def read_registry(reg_path: Path) -> tuple[list[dict[str, Any]], list[str], dict[str, Any], bool]:
    """Return (rows, removed, header_meta, valid_file)."""
    if not reg_path.is_file():
        return [], [], {"schema": SCHEMA, "sku": SKU}, False
    try:
        text = reg_path.read_text(encoding="utf-8-sig")
    except OSError:
        return [], [], {"schema": SCHEMA, "sku": SKU}, False
    doc = _parse_yaml_or_json(text)
    if not isinstance(doc, dict) or "connectors" not in doc:
        return [], [], {"schema": SCHEMA, "sku": SKU}, False
    rows = _keep_rows(doc.get("connectors"))
    removed = split_removed(doc.get("removed"))[0]
    head = {k: v for k, v in doc.items() if k not in ("connectors", "removed")}
    head.setdefault("schema", SCHEMA)
    head.setdefault("sku", SKU)
    return rows, removed, head, True


def write_registry_atomic(
    reg_path: Path,
    rows: list[dict[str, Any]],
    removed: list[str],
    head: dict[str, Any] | None = None,
) -> None:
    """Atomic temp -> parse verify -> fsync -> replace write."""
    reg_path.parent.mkdir(parents=True, exist_ok=True)
    doc = dict(head or {"schema": SCHEMA, "sku": SKU})
    doc.setdefault("schema", SCHEMA)
    doc.setdefault("sku", SKU)
    doc.pop("connectors", None)
    doc.pop("removed", None)
    if removed:
        doc["removed"] = list(removed)
    doc["connectors"] = list(rows)
    text = _dump_yaml(doc)
    parsed = _parse_yaml_or_json(text)
    if not isinstance(parsed, dict) or len(_keep_rows(parsed.get("connectors"))) != len(rows):
        raise ValueError("folder registry serialization round-trip failed")
    tmp = reg_path.with_name(reg_path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    verify = _parse_yaml_or_json(tmp.read_text(encoding="utf-8"))
    if not isinstance(verify, dict) or len(_keep_rows(verify.get("connectors"))) != len(rows):
        tmp.unlink(missing_ok=True)
        raise ValueError("folder registry written temp file verification failed")
    os.replace(tmp, reg_path)


def copy_verify_folder(src: Path, dst: Path) -> dict[str, Any]:
    """Move-by-copy helper: copies src -> dst, verifies every file's size & sha256, keeps src intact."""
    src = Path(src).resolve()
    dst = Path(dst).resolve()
    if not src.is_dir():
        return {"ok": False, "error": f"source folder not found: {src}"}
    dst.mkdir(parents=True, exist_ok=True)
    copied = 0
    for root, dirs, files in os.walk(src):
        rel_root = Path(root).relative_to(src)
        (dst / rel_root).mkdir(parents=True, exist_ok=True)
        for fn in files:
            sp = Path(root) / fn
            dp = dst / rel_root / fn
            shutil.copy2(sp, dp)
            if sp.stat().st_size != dp.stat().st_size:
                return {"ok": False, "error": f"size mismatch on {rel_root / fn}"}
            sh = hashlib.sha256(sp.read_bytes()).hexdigest()
            dh = hashlib.sha256(dp.read_bytes()).hexdigest()
            if sh != dh:
                return {"ok": False, "error": f"sha256 mismatch on {rel_root / fn}"}
            copied += 1
    return {"ok": True, "copied": copied, "src": str(src), "dst": str(dst), "originals_kept": True}


def _copy_icons_from_legacy(legacy_file: Path, icons_dst: Path) -> None:
    icons_src = legacy_file.parent / "icons"
    if not icons_src.is_dir():
        return
    icons_dst.mkdir(parents=True, exist_ok=True)
    for child in icons_src.iterdir():
        if not child.is_file():
            continue
        target = icons_dst / child.name
        if not target.exists():
            try:
                shutil.copy2(child, target)
            except OSError:
                pass


def _load_legacy_rows(candidates: list[Path]) -> tuple[list[dict[str, Any]], Path | None]:
    for cand in candidates:
        if not cand or not cand.is_file():
            continue
        try:
            text = cand.read_text(encoding="utf-8-sig")
        except OSError:
            continue
        doc = _parse_yaml_or_json(text)
        if not isinstance(doc, dict):
            continue
        rows = _keep_rows(doc.get("connectors"))
        if rows:
            return rows, cand
    return [], None


def _dedupe_rows(rows: list[dict[str, Any]], removed_set: set[str]) -> list[dict[str, Any]]:
    seen_real: set[str] = set()
    seen_ids: set[str] = set()
    out: list[dict[str, Any]] = []
    for r in rows:
        raw_path = str(r.get("path") or "").strip()
        if not raw_path or is_clasped_path(raw_path):
            continue
        rk = real_key(raw_path)
        if not rk or rk in seen_real:
            continue
        row = dict(r)
        cid = str(row.get("id") or "").strip() or secrets.token_hex(4)
        while cid in seen_ids:
            cid = secrets.token_hex(4)
        row["id"] = cid
        seen_ids.add(cid)
        seen_real.add(rk)
        out.append(row)
    return out


def _rom_has_files(rom: dict[str, Any]) -> bool:
    if rom.get("has_files") is False:
        return False
    if str(rom.get("window") or "").strip().lower() == "external":
        return False
    rid = str(rom.get("id") or rom.get("sku") or "").strip().lower()
    title = str(rom.get("title") or "").strip().lower()
    if rid in NO_DATA_ROM_IDS or title in NO_DATA_ROM_IDS:
        return False
    return bool(rom.get("title") or rom.get("data_dir"))


def _safe_folder_name(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*]+', "-", (name or "").strip()).strip(". ")
    return cleaned[:64]



REGISTRY_FORMAT = "shared_registry"
BACKUP_NAME = "connectors-backup.yaml"


def _backup_path(reg_path: Path) -> Path:
    return reg_path.with_name(BACKUP_NAME)


def _read_complete_doc(p: Path) -> dict[str, Any] | None:
    if not _complete_registry_file(p):
        return None
    try:
        return _parse_yaml_or_json(p.read_text(encoding="utf-8-sig"))
    except OSError:
        return None


def _save_backup(reg_path: Path) -> None:
    """Remember the last complete shared list that still carries its removal records."""
    doc = _read_complete_doc(reg_path)
    if doc is None or doc.get(REGISTRY_FORMAT) != 1:
        return
    text = reg_path.read_text(encoding="utf-8-sig")
    backup = _backup_path(reg_path)
    try:
        if backup.is_file() and backup.read_text(encoding="utf-8-sig") == text:
            return
    except OSError:
        pass
    tmp = backup.with_name(backup.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, backup)


def _owner_of(row: dict[str, Any]) -> str:
    return rom_folder_owner(row.get("path") or "") or _rom_key(row.get("rom"))


def _restore_legacy_save(reg_path: Path) -> bool:
    """Restore removal records and metadata dropped by an older writer's save.

    The host and updated ROMs keep shared_registry: 1. Older fileCAB writes only schema,
    sku and connectors. A marked file is authoritative, so an explicit add-back in an
    updated ROM still clears its removal.
    """
    backup = _read_complete_doc(_backup_path(reg_path))
    if backup is None:
        return False
    try:
        before_text = reg_path.read_text(encoding="utf-8-sig")
    except OSError:
        return False
    if not _complete_registry_file(reg_path):
        return False
    cur = _parse_yaml_or_json(before_text)
    if cur is None or cur.get(REGISTRY_FORMAT) == 1:
        return False

    rows = [dict(r) for r in cur["connectors"]]
    old_rows = _keep_rows(backup.get("connectors"))
    old_paths = {real_key(r["path"]): r for r in old_rows}
    now_paths = {real_key(r["path"]) for r in rows}
    now_by_id = {str(r["id"]): r for r in rows}

    rem = [str(x) for x in (backup.get("removed") or []) if x]
    for x in (cur.get("removed") or []) if isinstance(cur.get("removed"), list) else []:
        if x and str(x) not in rem:
            rem.append(str(x))

    def add_rem(x: str) -> None:
        if x and x not in rem:
            rem.append(x)

    # An older fileCAB removes a folder from the list without recording that removal.
    for key, old in old_paths.items():
        if key in now_paths:
            continue
        add_rem(key)
        changed = now_by_id.get(str(old["id"]))
        owner = _owner_of(old)
        if changed is None and owner and str(old.get("name") or "") not in ("My Files", "Help"):
            add_rem(REMOVED_ROM_PREFIX + owner)

    # An explicit add-back in the older app is still the user's choice.
    old_removed_paths, old_removed_roms = split_removed(backup.get("removed"))
    for r in rows:
        key = real_key(r["path"])
        owner = _owner_of(r)
        if key not in old_paths and (key in old_removed_paths or (owner and owner in old_removed_roms)):
            kept: list[str] = []
            for x in rem:
                if x.casefold().startswith(REMOVED_ROM_PREFIX):
                    if owner and _rom_key(x[len(REMOVED_ROM_PREFIX):]) == owner:
                        continue
                else:
                    xk = real_key(x)
                    if xk == key or (owner and rom_folder_owner(x) == owner):
                        continue
                kept.append(x)
            rem = kept
        old = old_paths.get(key)
        if old is not None and old.get("rom") and "rom" not in r:
            r["rom"] = old["rom"]

    head = {k: v for k, v in backup.items() if k not in ("connectors", "removed")}
    head.update({k: v for k, v in cur.items() if k not in ("connectors", "removed")})
    head[REGISTRY_FORMAT] = 1
    # Don't replace a newer write that arrived while this one was being prepared.
    try:
        if reg_path.read_text(encoding="utf-8-sig") != before_text:
            return False
    except OSError:
        return False
    write_registry_atomic(reg_path, rows, rem, head)
    _save_backup(reg_path)
    return True


def protect_registry(reg_path: Path) -> bool:
    """Keep the host's copy current and repair a save by an older ROM while the host runs."""
    with _LOCK:
        if _restore_legacy_save(reg_path):
            return True
        _save_backup(reg_path)
        return False


def watch_registry(reg_path: Path, log: Any = None, interval: float = 0.25) -> threading.Thread:
    def run() -> None:
        last: Any = None
        last_error = ""
        while True:
            time.sleep(interval)
            try:
                def sig(p: Path) -> Any:
                    try:
                        st = p.stat()
                        return (st.st_ino, st.st_mtime_ns, st.st_size)
                    except OSError:
                        return None
                current = (sig(reg_path), sig(_backup_path(reg_path)))
                if current == last:
                    continue
                if protect_registry(reg_path) and log:
                    log("folders: restored removal records and metadata dropped by an older app")
                doc = _read_complete_doc(reg_path)
                # Retry if the file is mid-write; otherwise remember this state.
                if doc is not None and doc.get(REGISTRY_FORMAT) == 1:
                    last = (sig(reg_path), sig(_backup_path(reg_path)))
                last_error = ""
            except Exception as exc:  # noqa: BLE001
                error = f"{type(exc).__name__}: {exc}"
                if log and error != last_error:
                    log(f"folders: registry protection failed: {error}")
                last_error = error

    t = threading.Thread(target=run, daemon=True, name="folder-registry-protection")
    t.start()
    return t


def sync_registry(
    mypi_root: Path,
    my_files: Path | None = None,
    help_dir: Path | None = None,
    app_data: Path | None = None,
    roms: list[dict[str, Any]] | None = None,
    legacy_candidates: list[Path] | None = None,
    include_home_rosewood: bool = True,
) -> dict[str, Any]:
    """Seed, migrate (recovering from interrupted migrations), and register ROM folders."""
    with _LOCK:
        mypi_root = Path(mypi_root).resolve()
        mypi_root.mkdir(parents=True, exist_ok=True)
        reg_path = mypi_root / "connectors.yaml"
        tmp_path = reg_path.with_name(reg_path.name + ".tmp")

        recovered_tmp = False
        if tmp_path.exists():
            # Leftover .tmp from an interrupted write/migration. If the registry itself is
            # missing, empty or truncated but the temp file holds a complete list, the temp
            # file is the newer good copy: put it back instead of throwing it away.
            tmp_valid = _complete_registry_file(tmp_path)
            _, _, _, cur_valid = read_registry(reg_path)
            cur_valid = cur_valid and reg_path.is_file() and reg_path.stat().st_size > 0
            try:
                if tmp_valid and not cur_valid:
                    os.replace(tmp_path, reg_path)
                else:
                    tmp_path.unlink()
                recovered_tmp = True
            except OSError:
                pass

        legacy_restored = _restore_legacy_save(reg_path)
        rows, removed, head, valid = read_registry(reg_path)
        removed_roms: list[str] = split_removed(_read_removed_raw(reg_path))[1] if valid else []
        migrated_from: str | None = None
        problems: list[str] = []
        if reg_path.is_file() and not valid:
            problems.append(f"registry {reg_path} exists but could not be read as a folder list")

        # Migrate from legacy fileCAB connectors if registry does not exist or is invalid/corrupt
        if not valid:
            legacy_rows, src_file = _load_legacy_rows(list(legacy_candidates or []))
            if legacy_rows and src_file is not None:
                rows = legacy_rows
                migrated_from = str(src_file)
                head["migrated_from"] = migrated_from
                _copy_icons_from_legacy(src_file, mypi_root / "connector-icons")

        removed_set = set(removed)

        # Removals recorded for a ROM ("rom:<name>"), plus removals recorded only as a path
        # (older fileCAB/fileFIND) whose folder is one of a ROM's own folders.
        stored_roms = list(removed_roms)
        inferred: list[str] = []
        for rp in removed:
            owner = rom_folder_owner(rp)
            if owner and owner not in inferred:
                inferred.append(owner)
        force_write = False

        def _row_owner(r: dict[str, Any]) -> str:
            return rom_folder_owner(r.get("path") or "") or _rom_key(r.get("rom"))

        def _is_empty(folder: Path) -> bool:
            try:
                return (not folder.is_dir()) or not any(folder.iterdir())
            except OSError:
                return False

        # A ROM stays removed while a removed path still names one of its folders. A stored
        # "rom:" marker whose paths were cleared (added back) ends, unless an empty folder of
        # that ROM is the only thing listed for it.
        active: list[str] = list(inferred)
        for k in stored_roms:
            if k not in active:
                active.append(k)
        removed_roms = active

        if removed_roms:
            kept_rows = []
            for r in rows:
                owner = _row_owner(r)
                if owner and owner in removed_roms and str(r.get("name") or "") not in ("My Files", "Help"):
                    folder = Path(str(r.get("path") or ""))
                    if _is_empty(folder):
                        # Came back by mistake (e.g. an empty .mypi/<ROM> made after .mypi/decks
                        # was removed). Unlist it; the folder stays on disk.
                        rk = real_key(folder)
                        if rk and rk not in removed_set:
                            removed.append(rk)
                            removed_set.add(rk)
                        problems.append(f"{r.get('name')} ({folder}) belongs to removed ROM {owner}; unlisted, files kept")
                        force_write = True
                        continue
                kept_rows.append(r)
            rows = kept_rows
            listed = {_row_owner(r) for r in rows}
            removed_roms = [k for k in removed_roms if k in inferred or k not in listed]

        # Adding a removed ROM folder back: if the folder added is an empty one of that ROM
        # while the folder that holds its files is still removed, point the one entry at the
        # folder with the files. Nothing is moved or deleted.
        restored: list[str] = []
        for k in stored_roms:
            if k in removed_roms:
                continue
            restored.append(k)
        for r in rows if restored else []:
            owner = _row_owner(r)
            if owner not in restored or not _is_empty(Path(str(r.get("path") or ""))):
                continue
            candidates = [Path(rp) for rp in removed if rom_folder_owner(rp) == owner]
            with_files = [c for c in candidates if not _is_empty(c)]
            if len(with_files) == 1:
                target = with_files[0]
                r["path"] = str(target.resolve())
                tk = real_key(target)
                removed = [rp for rp in removed if rp != tk]
                removed_set.discard(tk)
                force_write = True

        rows = _dedupe_rows(rows, removed_set)
        seen_real = {real_key(r["path"]) for r in rows}
        seen_ids = {str(r["id"]) for r in rows}
        by_rom_lower = {
            str(r.get("rom") or r.get("name") or "").strip().lower(): r
            for r in rows
            if (r.get("rom") or r.get("name"))
        }

        added: list[str] = []

        def _register(name: str, folder: Path, *, color: str = "", rom_name: str = "") -> bool:
            if is_clasped_path(folder):
                return False
            rk = real_key(folder)
            if not rk or rk in seen_real or rk in removed_set:
                return False
            owner = rom_folder_owner(folder) or _rom_key(rom_name)
            if owner and owner in removed_roms and name not in ("My Files", "Help"):
                return False
            cid = secrets.token_hex(4)
            while cid in seen_ids:
                cid = secrets.token_hex(4)
            row: dict[str, Any] = {
                "id": cid,
                "name": name,
                "path": str(folder.resolve()),
                "icon": "",
            }
            if color:
                row["color"] = color
            if rom_name:
                row["rom"] = rom_name
            rows.append(row)
            seen_real.add(rk)
            seen_ids.add(cid)
            if rom_name:
                by_rom_lower[rom_name.lower()] = row
            by_rom_lower[name.lower()] = row
            added.append(name)
            return True

        # 1. Seed My Files and Help
        if my_files is not None:
            my_files.mkdir(parents=True, exist_ok=True)
            _register("My Files", my_files, color="#2B8F96")
        if include_home_rosewood:
            home_rw = Path.home() / "Rosewood"
            if home_rw.is_dir():
                _register("Rosewood Files", home_rw, color="#2B8F96")
        if help_dir is not None and help_dir.is_dir():
            _register("Help", help_dir, color="#DFB460")

        # Account records are private. Earlier builds of this update could list this folder
        # automatically; take those automatic entries out without touching the files.
        account_dir = real_key(mypi_root / "users")
        kept_rows = [
            r for r in rows
            if not (real_key(r.get("path") or "") == account_dir
                    and str(r.get("rom") or "").casefold() == "users")
        ]
        if len(kept_rows) != len(rows):
            rows = kept_rows
            force_write = True

        # 2. Register existing data folders already in .mypi/ (skipping libs, skins, system dirs)
        try:
            mypi_children = sorted(mypi_root.iterdir(), key=lambda p: p.name.casefold())
        except OSError:
            mypi_children = []
        for child in mypi_children:
            if not child.is_dir():
                continue
            low = child.name.lower()
            if child.name.startswith((".", "~")) or low in SKIP_MYPI_DIRS or low == "users":
                continue
            rom_label = LEGACY_MYPI_FOLDER_ROM.get(low, child.name)
            _register(rom_label, child, rom_name=rom_label)

        # 3. Register existing Model 2 app-data/<ROM>/ folders where they live today
        if app_data is not None and app_data.is_dir():
            try:
                ad_children = sorted(app_data.iterdir(), key=lambda p: p.name.casefold())
            except OSError:
                ad_children = []
            for child in ad_children:
                if not child.is_dir() or child.name.startswith((".", "~")):
                    continue
                if child.name.lower() in SKIP_MYPI_DIRS:
                    continue
                _register(child.name, child, rom_name=child.name)

        # 4. Ensure & register .mypi/<ROM folder name>/ for each installed or dev-linked ROM with files
        for rom in (roms or []):
            if not isinstance(rom, dict) or not _rom_has_files(rom):
                continue
            title = str(rom.get("title") or "").strip()
            folder_name = _safe_folder_name(str(rom.get("data_dir") or title))
            if not folder_name or folder_name.lower() in SKIP_MYPI_DIRS:
                continue
            # If this ROM already has an existing registered folder (e.g. .mypi/decks for datBOX
            # or app-data/<ROM>/), keep that registered where it is today instead of duplicating.
            if title and title.lower() in by_rom_lower:
                continue
            if folder_name.lower() in by_rom_lower:
                continue
            if folder_name.casefold() == "users":
                continue
            target = mypi_root / folder_name
            legacy_here = [
                mypi_root / lf for lf, rn in LEGACY_MYPI_FOLDER_ROM.items()
                if _rom_key(rn) in (_rom_key(title), _rom_key(folder_name))
            ]
            if not target.exists() and any(lf.is_dir() for lf in legacy_here):
                for lf in legacy_here:
                    if lf.is_dir():
                        _register(title or folder_name, lf, rom_name=title or folder_name)
                continue
            # The user removed this ROM's folder: don't make or list another folder for it.
            if _rom_key(title or folder_name) in removed_roms or _rom_key(folder_name) in removed_roms:
                continue
            # If the user previously removed .mypi/<folder_name>, respect that removal.
            if real_key(target) in removed_set:
                continue
            # A ROM whose files still live in an older folder (datBOX in .mypi/decks) is
            # removed under that older path. Don't bring it back as a new .mypi/<ROM> folder.
            names = {n for n in (title.lower(), folder_name.lower()) if n}
            legacy_removed = any(
                Path(rp).name.lower() in names
                or LEGACY_MYPI_FOLDER_ROM.get(Path(rp).name.lower(), "").lower() in names
                for rp in removed_set
            )
            if legacy_removed:
                continue
            target.mkdir(parents=True, exist_ok=True)
            _register(title or folder_name, target, rom_name=title or folder_name)

        # One ROM, one entry: an empty .mypi/<ROM> or app-data/<ROM> folder is not listed beside
        # another folder of the same ROM that holds its files (e.g. datBOX in .mypi/decks).
        # Only the list changes; folders on disk are left alone.
        owners_with_files = {
            _row_owner(r) for r in rows
            if _row_owner(r) and not _is_empty(Path(str(r.get("path") or "")))
        }
        if owners_with_files:
            kept_rows = []
            for r in rows:
                owner = _row_owner(r)
                if (
                    owner and owner in owners_with_files
                    and str(r.get("name") or "") not in ("My Files", "Help")
                    and _is_empty(Path(str(r.get("path") or "")))
                ):
                    force_write = True
                    continue
                kept_rows.append(r)
            rows = kept_rows

        if head.get(REGISTRY_FORMAT) != 1:
            head[REGISTRY_FORMAT] = 1
            force_write = True
        stored_removed = _join_removed(removed, removed_roms)
        prev_removed_raw = _read_removed_raw(reg_path) if reg_path.is_file() else None
        prev_joined = None
        if isinstance(prev_removed_raw, list):
            pp, pr = split_removed(prev_removed_raw)
            prev_joined = _join_removed(pp, pr)
        markers_changed = (prev_joined or []) != stored_removed
        if not valid or added or migrated_from or recovered_tmp or force_write or markers_changed:
            # An older app may have saved while this sync was running.
            if valid and _read_complete_doc(reg_path) is not None and _backup_path(reg_path).is_file():
                current = _read_complete_doc(reg_path)
                if current is not None and current.get(REGISTRY_FORMAT) != 1:
                    if _restore_legacy_save(reg_path):
                        problems.append("an older app saved the folder list during sync; its save was kept and removal records restored")
                        return {
                            "ok": True, "path": str(reg_path),
                            "count": len(read_registry(reg_path)[0]),
                            "added": [], "migrated_from": migrated_from,
                            "recovered_tmp": recovered_tmp, "problems": problems,
                        }
            write_registry_atomic(reg_path, rows, stored_removed, head)
        try:
            _save_backup(reg_path)
        except OSError as exc:
            problems.append(f"could not keep a copy of the folder list: {exc}")
        if not reg_path.is_file():
            problems.append(f"registry {reg_path} was not written")

        return {
            "ok": True,
            "path": str(reg_path),
            "count": len(rows),
            "added": added,
            "migrated_from": migrated_from,
            "recovered_tmp": recovered_tmp,
            "problems": problems,
            "legacy_restored": legacy_restored,
        }
