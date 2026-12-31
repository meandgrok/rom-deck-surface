#!/usr/bin/env python3
"""rom_install.py - Data-safe Cartridge (.rom) installer and in-place updater.

Algorithm (never calls shutil.rmtree on the ROM folder, never creates slug-2 copies):
  1. Verify .rom against .sha256 sidecar.
  2. Inspect every zip entry: reject symlinks, absolute paths, drive letters, '..',
     duplicate entries, zip bombs, and any entry inside data_paths or blocked patterns.
  3. Parse rom-package.json (rom_format == 1) and verify EVERY archive file matches
     its declared SHA256 and no unmanifested files exist.
  4. Stop this ROM's running server cleanly. Use the port declared by the incoming ROM;
   keep an automatically assigned port only when the ROM declares none.
  5. Back up existing code files (from previous .rom-installed.json or non-data files on adopt)
     into <library>/_backups/<id>-<old_ver>-<timestamp>.zip.
  6. Overlay new code files atomically (temp file in destination dir + os.replace).
  7. Delete ONLY stale code files present in previous .rom-installed.json and absent from
     new rom-package.json — NEVER delete anything under data_paths.
  8. Write new .rom-installed.json atomically.
  9. On ANY error during steps 6-8, roll back cleanly from the backup zip so previous
     code and .rom-installed.json are restored and data_paths stay untouched.
 10. If the ROM server was running before step 4 and auto_restart is True, restart it
     cleanly from its rom.manifest (detached, logs redirected) and verify it comes back up.
"""
from __future__ import annotations

import argparse
import ast
import fnmatch
import hashlib
import json
import os
import posixpath
import re
import shlex
import signal
import socket
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Optional clean_export module (set CLEAN_EXPORT_DIR env var or place on PYTHONPATH).
# Falls back to built-in standalone blocked-path rules when run standalone.
_ce_dir = os.environ.get("CLEAN_EXPORT_DIR", "").strip()
if _ce_dir and _ce_dir not in sys.path:
    sys.path.insert(0, _ce_dir)
try:
    import clean_export as _clean_export  # type: ignore
except ImportError:
    _clean_export = None

ROM_FORMAT = 1
MAX_ZIP_ENTRIES = 20000
MAX_UNCOMPRESSED_BYTES = 512 * 1024 * 1024
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

_FALLBACK_BLOCKED_DIRS = {
    ".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv", "env",
    "dist", "build", ".next", ".cache", "store", "data", "safe_box", "backups",
    "_backups", "_bak", "logs", "tmp", "temp", "user data", "browser_profile", "profile",
    "playwright", "chromium", "cache", "cookies",
}
_FALLBACK_BLOCKED_FILE_NAMES = {
    ".env", "tokens.json", "credentials.json", "secrets.json", "thumbs.db", ".ds_store",
    "agents.md", "run-lan.bat", "review.md",
}
_FALLBACK_BLOCKED_FILE_GLOBS = [
    ".env.*", "*.local", "*.pem", "*.key", "*.p12", "*.pfx",
    "*.db", "*.sqlite", "*.sqlite3", "*.bak", "*.orig", "*.log", "*.pid", "*.swp",
    "~local*", "*~local*",
]


class InstallError(RuntimeError):
    """Raised when verification or installation fails."""

    def __init__(self, message: str, *, rolled_back: bool = False) -> None:
        super().__init__(message)
        self.rolled_back = rolled_back


def normalize_data_paths(raw_paths: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in raw_paths or []:
        p = str(raw).replace("\\", "/").strip()
        while p.startswith("./"):
            p = p[2:]
        p = p.lstrip("/")
        if not p:
            continue
        is_dir = p.endswith("/") or "." not in posixpath.basename(p.rstrip("/"))
        p = p.rstrip("/") + ("/" if is_dir else "")
        key = p.casefold()
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out


def is_under_data_paths(rel: str, data_paths: list[str]) -> str | None:
    rel_cf = rel.casefold()
    for dp in data_paths:
        dp_cf = dp.casefold()
        if dp_cf.endswith("/"):
            if rel_cf.startswith(dp_cf) or rel_cf == dp_cf.rstrip("/"):
                return dp
        else:
            if rel_cf == dp_cf or rel_cf.startswith(dp_cf + "/"):
                return dp
    return None


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _parse_sha256_sidecar(sha_path: Path) -> str:
    try:
        text = sha_path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise InstallError(f"Cannot read sha256 sidecar {sha_path}: {exc}") from exc
    if not text:
        raise InstallError(f"Empty sha256 sidecar: {sha_path}")
    first = text.splitlines()[0].strip().split()[0].lower()
    if not SHA256_RE.fullmatch(first):
        raise InstallError(f"Malformed sha256 sidecar {sha_path}: {first!r}")
    return first


def _validate_zip_member(info: zipfile.ZipInfo) -> str:
    name = info.filename
    mode = (info.external_attr >> 16) & 0o170000
    if stat.S_ISLNK(mode):
        raise InstallError(f"Symlink entry rejected in .rom archive: {name!r}")
    if not name or "\x00" in name or "\\" in name:
        raise InstallError(f"Invalid archive member path: {name!r}")
    if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        raise InstallError(f"Absolute or drive-qualified path rejected: {name!r}")
    clean = name.rstrip("/")
    if not clean:
        raise InstallError(f"Empty archive path rejected: {name!r}")
    for part in clean.split("/"):
        if part in ("", ".", ".."):
            raise InstallError(f"Path traversal or unsafe segment rejected: {name!r}")
    return name


def _blocked_dir_reason(dname: str) -> str | None:
    if _clean_export is not None:
        return _clean_export.blocked_dir_reason(dname)
    if dname.casefold() in _FALLBACK_BLOCKED_DIRS:
        return f"blocked directory {dname!r}"
    return None


def _blocked_file_reason(fname: str) -> str | None:
    if _clean_export is not None:
        return _clean_export.blocked_file_reason(fname)
    low = fname.casefold()
    if low in _FALLBACK_BLOCKED_FILE_NAMES:
        return f"blocked file {fname!r}"
    for pat in _FALLBACK_BLOCKED_FILE_GLOBS:
        if fnmatch.fnmatch(low, pat):
            return f"blocked file pattern {pat!r}"
    return None


def _check_blocked_path(rel: str) -> str | None:
    parts = rel.split("/")
    for dname in parts[:-1]:
        reason = _blocked_dir_reason(dname)
        if reason:
            return reason
    return _blocked_file_reason(parts[-1])


def verify_package(
    rom_path: Path,
    *,
    sha256_path: Path | None = None,
    require_sha256: bool = True,
    extra_data_paths: list[str] | None = None,
) -> tuple[dict[str, Any], dict[str, tuple[bytes, bool]], str]:
    """Verify .rom archive before touching any destination directory.

    Returns (package_meta, file_blobs_with_exec_flag, rom_sha256).
    """
    rom_path = Path(rom_path).resolve()
    if not rom_path.is_file():
        raise InstallError(f"ROM package not found: {rom_path}")

    actual_sha = _sha256_file(rom_path)
    sidecar = Path(sha256_path).resolve() if sha256_path else Path(str(rom_path) + ".sha256")
    if sidecar.is_file():
        expected_sha = _parse_sha256_sidecar(sidecar)
        if actual_sha != expected_sha:
            raise InstallError(
                f"SHA256 mismatch for {rom_path.name}: expected {expected_sha}, got {actual_sha}"
            )
    elif require_sha256:
        raise InstallError(f"Missing required .sha256 sidecar: {sidecar}")

    if not zipfile.is_zipfile(rom_path):
        raise InstallError(f"Not a valid zip/.rom archive: {rom_path}")

    with zipfile.ZipFile(rom_path, "r") as zf:
        infos = zf.infolist()
        if len(infos) > MAX_ZIP_ENTRIES:
            raise InstallError(f"Archive has too many entries ({len(infos)} > {MAX_ZIP_ENTRIES})")

        seen_names: set[str] = set()
        total_uncompressed = 0
        member_infos: dict[str, zipfile.ZipInfo] = {}

        for info in infos:
            name = _validate_zip_member(info)
            if name in seen_names:
                raise InstallError(f"Duplicate archive member rejected: {name!r}")
            seen_names.add(name)
            total_uncompressed += info.file_size
            if total_uncompressed > MAX_UNCOMPRESSED_BYTES:
                raise InstallError("Archive uncompressed size exceeds safety limit")
            if info.is_dir():
                continue
            member_infos[name] = info

        if "rom-package.json" not in member_infos:
            raise InstallError("Archive is missing rom-package.json")

        try:
            meta = json.loads(zf.read("rom-package.json").decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise InstallError(f"Malformed rom-package.json: {exc}") from exc

        if not isinstance(meta, dict):
            raise InstallError("rom-package.json must be a JSON object")
        if meta.get("rom_format") != ROM_FORMAT:
            raise InstallError(f"Unsupported rom_format: {meta.get('rom_format')!r}")

        rom_id = str(meta.get("id") or "").strip()
        if not rom_id or not ID_RE.fullmatch(rom_id):
            raise InstallError(f"Invalid ROM id in rom-package.json: {rom_id!r}")

        version = str(meta.get("version") or "").strip()
        if not version:
            raise InstallError("Missing version in rom-package.json")

        files_decl = meta.get("files")
        if not isinstance(files_decl, dict) or not files_decl:
            raise InstallError("Missing or empty files map in rom-package.json")

        if "rom.manifest" not in files_decl:
            raise InstallError("rom-package.json files map must include rom.manifest")

        pkg_data_paths = normalize_data_paths(meta.get("data_paths") or [])
        protected = normalize_data_paths(pkg_data_paths + (extra_data_paths or []))

        archive_code_names = set(member_infos.keys()) - {"rom-package.json"}
        declared_names = set(files_decl.keys())

        extra_in_zip = archive_code_names - declared_names
        if extra_in_zip:
            raise InstallError(f"Unmanifested files in archive rejected: {sorted(extra_in_zip)[:5]}")
        missing_in_zip = declared_names - archive_code_names
        if missing_in_zip:
            raise InstallError(f"Manifested files missing from archive: {sorted(missing_in_zip)[:5]}")

        blobs: dict[str, tuple[bytes, bool]] = {}
        for rel in sorted(declared_names):
            if rel in ("rom-package.json", ".rom-installed.json"):
                raise InstallError(f"Reserved file cannot appear in files map: {rel!r}")
            dp_hit = is_under_data_paths(rel, protected)
            if dp_hit is not None:
                raise InstallError(f"Archive contains forbidden data_paths entry {rel!r} (matches {dp_hit!r})")
            blocked = _check_blocked_path(rel)
            if blocked:
                raise InstallError(f"Archive contains blocked path {rel!r}: {blocked}")

            exp_hash = str(files_decl[rel]).lower()
            if not SHA256_RE.fullmatch(exp_hash):
                raise InstallError(f"Invalid SHA256 in manifest for {rel!r}: {exp_hash!r}")
            data = zf.read(member_infos[rel])
            got_hash = hashlib.sha256(data).hexdigest()
            if got_hash != exp_hash:
                raise InstallError(f"File hash mismatch for {rel!r}: expected {exp_hash}, got {got_hash}")

            unix_mode = (member_infos[rel].external_attr >> 16) & 0o777
            is_exec = bool(unix_mode & 0o111)
            blobs[rel] = (data, is_exec)

    return meta, blobs, actual_sha


def _port_open(port: int, host: str = "127.0.0.1") -> bool:
    if not port or port <= 0:
        return False
    try:
        with socket.create_connection((host, port), timeout=0.35):
            return True
    except OSError:
        return False


def _pids_listening_on_port(port: int) -> list[int]:
    """Find PIDs listening on TCP port without touching unrelated processes."""
    pids: set[int] = set()
    if os.name == "nt":
        try:
            proc = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, check=False)
            if proc.returncode == 0:
                for line in proc.stdout.splitlines():
                    parts = line.split()
                    if len(parts) >= 5 and parts[3].upper() == "LISTENING" and parts[1].endswith(f":{port}"):
                        if parts[4].isdigit():
                            pids.add(int(parts[4]))
        except OSError:
            pass
        pids.discard(os.getpid())
        return sorted(pids)
    try:
        proc = subprocess.run(["ss", "-ltnp", f"sport = :{port}"], capture_output=True, text=True, check=False)
        if proc.returncode == 0:
            for m in re.finditer(r"pid=(\d+)", proc.stdout):
                pids.add(int(m.group(1)))
    except OSError:
        pass
    if not pids:
        try:
            proc = subprocess.run(["lsof", "-ti", f"TCP:{port}", "-sTCP:LISTEN"], capture_output=True, text=True, check=False)
            if proc.returncode == 0:
                for line in proc.stdout.splitlines():
                    if line.strip().isdigit():
                        pids.add(int(line.strip()))
        except OSError:
            pass
    pids.discard(os.getpid())
    return sorted(pids)


def _pid_cwd(pid: int) -> Path | None:
    """Working folder of a process, or None when it cannot be read."""
    try:
        if os.name == "nt":
            return None
        return Path(os.readlink(f"/proc/{pid}/cwd")).resolve()
    except OSError:
        return None


def _pid_belongs_to_library(pid: int, library_dir: Path | None, rom_dir: Path | None = None) -> bool:
    """True only when the process runs from inside this Rosewood's own roms folder.

    Another Rosewood on the same computer can use the same ROM port; its process must be left alone.
    When the owner cannot be told (no library given, or the folder cannot be read), answer False.
    """
    cwd = _pid_cwd(pid)
    if cwd is None:
        return False
    roots = []
    if library_dir is not None:
        roots.append(Path(library_dir))
    if rom_dir is not None:
        # a dev-folder link lives outside roms/; its own folder still belongs to this Rosewood
        roots.append(Path(rom_dir))
    for root in roots:
        try:
            root = root.resolve()
        except OSError:
            continue
        if cwd == root or root in cwd.parents:
            return True
    return False


def _pid_in_sibling_rom(pid: int, library_dir: Path | None, rom_dir: Path | None) -> bool:
    """True when the process belongs to another ROM in the same library."""
    if library_dir is None or rom_dir is None:
        return False
    cwd = _pid_cwd(pid)
    if cwd is None:
        return False
    try:
        lib = Path(library_dir).resolve()
        own = Path(rom_dir).resolve()
        if cwd == own or own in cwd.parents:
            return False
        if lib not in cwd.parents:
            return False
        cur = cwd
        while cur != lib and lib in cur.parents:
            if (cur / "rom.manifest").is_file():
                return True
            cur = cur.parent
    except OSError:
        return False
    return False


def stop_rom_server(port: int, rom_dir: Path | None = None, timeout: float = 5.0,
                    library_dir: Path | None = None, left_running: list[int] | None = None) -> list[int]:
    """Cleanly stop this Rosewood's own ROM server listening on port.

    rom_dir is the ROM's folder; library_dir is this Rosewood's roms folder (defaults to the
    ROM folder's parent). A process whose working folder is outside that roms folder belongs to
    another Rosewood or program: it is left running and its PID is added to left_running.
    """
    if not port or not _port_open(port):
        return []
    stopped: list[int] = []
    pids = []
    for pid in _pids_listening_on_port(port):
        if _pid_belongs_to_library(pid, library_dir, rom_dir) and not _pid_in_sibling_rom(pid, library_dir, rom_dir):
            pids.append(pid)
        elif left_running is not None and pid not in left_running:
            left_running.append(pid)
    for pid in pids:
        try:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/PID", str(pid), "/T", "/F"],
                    capture_output=True,
                    check=False,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            else:
                os.kill(pid, signal.SIGTERM)
            stopped.append(pid)
        except OSError:
            pass
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and _port_open(port):
        time.sleep(0.1)
    if _port_open(port) and os.name != "nt":
        for pid in _pids_listening_on_port(port):
            if not _pid_belongs_to_library(pid, library_dir, rom_dir) or _pid_in_sibling_rom(pid, library_dir, rom_dir):
                if left_running is not None and pid not in left_running:
                    left_running.append(pid)
                continue
            try:
                os.kill(pid, signal.SIGKILL)
                if pid not in stopped:
                    stopped.append(pid)
            except OSError:
                pass
        time.sleep(0.2)
    return stopped


def _resolve_spawn_argv(spawn: Any, rom_dir: Path) -> list[str]:
    if isinstance(spawn, list):
        argv = [str(x) for x in spawn if str(x)]
    else:
        s = str(spawn or "").strip()
        if not s:
            return []
        argv = [p.strip('"') for p in shlex.split(s, posix=False)]
    if not argv:
        return []
    exe_low = os.path.basename(argv[0]).lower()
    if exe_low in ("python", "python3", "pythonw", "python.exe", "pythonw.exe"):
        if os.name == "nt":
            pyw = Path(sys.executable).with_name("pythonw.exe")
            argv[0] = str(pyw) if pyw.is_file() else sys.executable
        else:
            argv[0] = sys.executable
    if os.name != "nt":
        fixed = [argv[0]]
        for arg in argv[1:]:
            if "\\" in arg and not arg.startswith("-"):
                cand = arg.replace("\\", "/")
                fixed.append(cand)
            else:
                fixed.append(arg)
        argv = fixed
    return argv


def _check_health_url(url: str, timeout: float = 0.8) -> bool:
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 400
    except urllib.error.HTTPError as exc:
        return 200 <= exc.code < 400
    except OSError:
        return False


def start_rom_server(
    rom_dir: Path,
    port: int,
    *,
    logs_dir: Path | None = None,
    rom_id: str | None = None,
    timeout: float = 8.0,
) -> tuple[bool, int | None, str | None]:
    """Start a ROM server detached from its rom.manifest and verify port/health comes up."""
    rom_dir = Path(rom_dir).resolve()
    man_path = rom_dir / "rom.manifest"
    if not man_path.is_file():
        return False, None, f"Missing rom.manifest in {rom_dir}"
    try:
        man = json.loads(man_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        return False, None, f"Cannot parse rom.manifest: {exc}"

    argv = _resolve_spawn_argv(man.get("spawn"), rom_dir)
    if not argv:
        return False, None, "rom.manifest has no spawn command"

    target_port = int(port or man.get("port") or 0)
    health_url = str(man.get("health") or "").strip()
    if health_url and target_port:
        health_url = re.sub(r":\d+(?=/|$)", f":{target_port}", health_url, count=1)

    log_root = Path(logs_dir).resolve() if logs_dir else (rom_dir.parent / "_logs")
    log_root.mkdir(parents=True, exist_ok=True)
    log_name = re.sub(r"[^A-Za-z0-9._-]+", "_", rom_id or rom_dir.name)
    log_path = log_root / f"{log_name}.log"

    popen_kwargs: dict[str, Any] = {
        "cwd": str(rom_dir),
        "stdin": subprocess.DEVNULL,
        "close_fds": True,
    }
    popen_kwargs["env"] = {**os.environ, "ROSEWOOD_ROM_OWNER": "folder:" + str(rom_dir.resolve())}
    if os.name == "nt":
        popen_kwargs["creationflags"] = (
            getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )
    else:
        popen_kwargs["start_new_session"] = True

    try:
        log_fh = open(log_path, "ab")
    except OSError as exc:
        return False, None, f"Cannot open log file {log_path}: {exc}"

    try:
        proc = subprocess.Popen(argv, stdout=log_fh, stderr=subprocess.STDOUT, **popen_kwargs)
    except OSError as exc:
        log_fh.close()
        return False, None, f"Failed to spawn {argv!r}: {exc}"
    finally:
        try:
            log_fh.close()
        except OSError:
            pass

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        rc = proc.poll()
        if rc is not None:
            return False, proc.pid, f"ROM server exited early with code {rc} (see {log_path})"
        if target_port and _port_open(target_port):
            if not health_url or _check_health_url(health_url):
                return True, proc.pid, None
        time.sleep(0.15)

    if target_port and _port_open(target_port):
        return True, proc.pid, None
    return False, proc.pid, f"ROM server did not open port {target_port} within {timeout:.1f}s (see {log_path})"


def _atomic_write_bytes(dest: Path, data: bytes, is_exec: bool = False) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.parent / f".{dest.name}.romtmp.{os.getpid()}"
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        if is_exec and os.name != "nt":
            os.chmod(tmp, 0o755)
        os.replace(tmp, dest)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def _prune_empty_parents(path: Path, stop_at: Path, protected_data_paths: list[str]) -> None:
    cur = path.parent
    stop_res = stop_at.resolve()
    while cur.resolve() != stop_res:
        try:
            rel = cur.resolve().relative_to(stop_res).as_posix()
        except ValueError:
            break
        if is_under_data_paths(rel, protected_data_paths) is not None:
            break
        try:
            cur.rmdir()
        except OSError:
            break
        cur = cur.parent


def read_installed(rom_dir: Path) -> dict[str, Any] | None:
    rec = Path(rom_dir) / ".rom-installed.json"
    if not rec.is_file():
        return None
    try:
        obj = json.loads(rec.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else None
    except (OSError, ValueError):
        return None


def list_installed(library_dir: Path) -> dict[str, dict[str, Any]]:
    library_dir = Path(library_dir)
    out: dict[str, dict[str, Any]] = {}
    if not library_dir.is_dir():
        return out
    for child in sorted(library_dir.iterdir()):
        if not child.is_dir() or child.name.startswith("_"):
            continue
        rec = read_installed(child)
        if rec and rec.get("id"):
            out[str(rec["id"])] = {**rec, "install_dir": str(child)}
        elif (child / "rom.manifest").is_file():
            try:
                man = json.loads((child / "rom.manifest").read_text(encoding="utf-8-sig"))
                rid = str(man.get("sku") or man.get("id") or child.name)
                out[rid] = {
                    "id": rid,
                    "version": str(man.get("version") or "unmanaged"),
                    "port": man.get("port"),
                    "install_dir": str(child),
                    "managed": False,
                }
            except (OSError, ValueError):
                pass
    return out


def _collect_existing_code_files(target_dir: Path, old_installed: dict[str, Any] | None, protected: list[str]) -> list[str]:
    if old_installed and isinstance(old_installed.get("files"), dict):
        return sorted(str(k) for k in old_installed["files"].keys())
    found: list[str] = []
    if not target_dir.is_dir():
        return found
    for root, dirs, files in os.walk(target_dir):
        rel_root = Path(root).relative_to(target_dir).as_posix()
        if rel_root == ".":
            rel_root = ""
        keep_dirs = []
        for d in sorted(dirs):
            drel = f"{rel_root}/{d}" if rel_root else d
            if is_under_data_paths(drel + "/", protected) is None:
                keep_dirs.append(d)
        dirs[:] = keep_dirs
        for f in sorted(files):
            if f == ".rom-installed.json":
                continue
            frel = f"{rel_root}/{f}" if rel_root else f
            if is_under_data_paths(frel, protected) is None:
                found.append(frel)
    return sorted(found)


def _create_backup_zip(
    target_dir: Path,
    backups_dir: Path,
    rom_id: str,
    old_version: str,
    code_files: list[str],
) -> Path:
    backups_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    safe_ver = re.sub(r"[^A-Za-z0-9._-]+", "_", old_version or "pre")
    bak_path = backups_dir / f"{rom_id}-{safe_ver}-{ts}-{os.getpid()}.zip"
    tmp_bak = backups_dir / f".{bak_path.name}.tmp"
    try:
        with zipfile.ZipFile(tmp_bak, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for rel in code_files:
                fp = target_dir / rel
                if fp.is_file() and not fp.is_symlink():
                    zf.write(fp, rel)
            inst_meta = target_dir / ".rom-installed.json"
            if inst_meta.is_file() and not inst_meta.is_symlink():
                zf.write(inst_meta, ".rom-installed.json")
        os.replace(tmp_bak, bak_path)
    finally:
        if tmp_bak.exists():
            try:
                tmp_bak.unlink()
            except OSError:
                pass
    return bak_path


def _rollback_from_backup(
    target_dir: Path,
    backup_zip: Path | None,
    written_files: list[str],
    old_code_set: set[str],
    protected: list[str],
) -> None:
    if target_dir.is_dir():
        for p in target_dir.rglob("*.romtmp.*"):
            if p.is_file():
                try:
                    p.unlink()
                except OSError:
                    pass

    for rel in sorted(set(written_files) - old_code_set, reverse=True):
        if is_under_data_paths(rel, protected) is not None:
            continue
        fp = target_dir / rel
        if fp.is_file():
            try:
                fp.unlink()
            except OSError:
                pass
            _prune_empty_parents(fp, target_dir, protected)

    if backup_zip and backup_zip.is_file():
        with zipfile.ZipFile(backup_zip, "r") as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                rel = info.filename
                if rel != ".rom-installed.json" and is_under_data_paths(rel, protected) is not None:
                    continue
                unix_mode = (info.external_attr >> 16) & 0o777
                _atomic_write_bytes(target_dir / rel, zf.read(info), is_exec=bool(unix_mode & 0o111))



DISPLAY_NAMES = {
    "cc.tfc": "fileCAB", "cc.cab": "sideCAB", "cc.fnd": "fileFIND",
    "cc.rdm": "roseDOC", "cc.sht": "roseCELL", "cc.skb": "roseIMG",
    "cc.dbx": "datBOX", "bb.gtd": "planBIN", "bb.grm": "roadMAP",
    "cc.rom": "romCAT", "rom-cat": "romCAT", "cc.spt": "callSPOT",
    "elle.evb": "emsVOYNICH", "elle.fc2": "firstCOLONY", "smh.kd1": "clueSTUDIO",
    "elle.cty": "casinoTYCOON", "edde.ems": "emsGENESIS", "cc.dry": "roseDIARY",
    "cc.web": "roseWEB", "cc.grk": "grokCHAT", "bb.rqp": "bugBAY",
    "mira.ide": "miraIDE", "cc.clr": "clrCAT", "cc-clr": "clrCAT",
}


def as_port(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    try:
        p = int(value or 0)
    except (TypeError, ValueError):
        return 0
    return p if 0 < p <= 65535 else 0


def rom_display_name(man: dict[str, Any], fallback: str = "") -> str:
    for key in ("id", "sku"):
        v = str(man.get(key) or "")
        if v in DISPLAY_NAMES:
            return DISPLAY_NAMES[v]
    if fallback in DISPLAY_NAMES:
        return DISPLAY_NAMES[fallback]
    return str(man.get("title") or man.get("name") or man.get("id") or fallback or "This ROM")


def rom_aliases(man: dict[str, Any], fallback: str = "") -> set[str]:
    vals = {str(man.get(k)).strip().lower() for k in ("id", "sku") if man.get(k)}
    if fallback:
        vals.add(str(fallback).strip().lower())
    if vals & {"cc.rom", "rom-cat"}:
        vals |= {"cc.rom", "rom-cat"}
    if vals & {"cc.clr", "cc-clr"}:
        vals |= {"cc.clr", "cc-clr"}
    return vals


def _literal_port(node: ast.AST | None, names: dict[str, ast.AST], depth: int = 0) -> int:
    if node is None or depth > 30:
        return 0
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, str)) and not isinstance(node.value, bool):
            s = str(node.value).strip()
            if s.isdigit():
                return as_port(s)
        return 0
    if isinstance(node, ast.Name):
        return _literal_port(names.get(node.id), names, depth + 1) if node.id in names else 0
    if isinstance(node, ast.Call):
        fn = node.func
        fname = fn.attr if isinstance(fn, ast.Attribute) else fn.id if isinstance(fn, ast.Name) else ""
        if fname in ("get", "getenv"):
            # The first argument is the environment variable's name.
            return _literal_port(node.args[1], names, depth + 1) if len(node.args) > 1 else 0
        if fname in ("strip",):
            return _literal_port(fn.value, names, depth + 1) if isinstance(fn, ast.Attribute) else 0
        if node.args:
            return _literal_port(node.args[0], names, depth + 1)
        return 0
    if isinstance(node, ast.BoolOp):
        for v in reversed(node.values):
            p = _literal_port(v, names, depth + 1)
            if p:
                return p
        return 0
    if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute) and node.value.attr == "environ":
        return 0
    return 0


def _ports_in_python(raw: bytes) -> int:
    try:
        text = raw.decode("utf-8-sig")
        tree = ast.parse(text)
    except (UnicodeDecodeError, SyntaxError, ValueError):
        return 0
    names: dict[str, ast.AST] = {}
    declared: list[int] = []
    args: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    names[t.id] = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
            names[node.target.id] = node.value
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = node.func
            if isinstance(fn, ast.Attribute) and fn.attr == "add_argument" and node.args:
                first = node.args[0]
                if isinstance(first, ast.Constant) and first.value == "--port":
                    for kw in node.keywords:
                        if kw.arg == "default":
                            p = _literal_port(kw.value, names)
                            if p:
                                args.append(p)
    for name in ("PORT", "DEFAULT_PORT", "SERVER_PORT", "LISTEN_PORT"):
        if name in names:
            p = _literal_port(names[name], names)
            if p:
                declared.append(p)
                break
    found = set(args or declared)
    if not found:
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and len(node.args) >= 1:
                fn = node.func
                fname = fn.attr if isinstance(fn, ast.Attribute) else fn.id if isinstance(fn, ast.Name) else ""
                if fname in ("bind", "HTTPServer", "ThreadingHTTPServer"):
                    addr = node.args[0]
                    if isinstance(addr, ast.Tuple) and len(addr.elts) == 2:
                        p = _literal_port(addr.elts[1], names)
                        if p:
                            found.add(p)
    return next(iter(found)) if len(found) == 1 else 0


def packaged_server_port(man: dict[str, Any], read_file: Any) -> int:
    """Default port declared by the ROM's own launch command or server; 0 if unknown."""
    try:
        argv = _resolve_spawn_argv(man.get("spawn"), Path("."))
    except ValueError:
        argv = []
    script_name = ""
    for a in argv:
        if a.replace("\\", "/").endswith(".py"):
            script_name = a.replace("\\", "/")
            break
    if not script_name and man.get("run_script"):
        script_name = str(man["run_script"]).replace("\\", "/")
    for i, a in enumerate(argv):
        if a == "--port" and i + 1 < len(argv):
            return as_port(argv[i + 1])
        if a.startswith("--port="):
            return as_port(a.split("=", 1)[1])
    if not script_name or script_name.startswith("/") or ".." in script_name.split("/"):
        return 0
    raw = read_file(script_name)
    if raw is None:
        return 0
    p = _ports_in_python(raw)
    if p:
        return p
    # Wrapper that launches prod/<sys>/server.py.
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return 0
    m = re.search(r'^SYS\s*=\s*PROD\s*/\s*["\']([^"\']+)["\']', text, re.M)
    if m:
        child = posixpath.join(posixpath.dirname(script_name), m.group(1), "server.py")
        if ".." not in child.split("/"):
            sub = read_file(child)
            if sub is not None:
                return _ports_in_python(sub)
    return 0


def installed_server_port(folder: Path, man: dict[str, Any]) -> int:
    folder = Path(folder)

    def read_file(name: str) -> bytes | None:
        p = folder / name
        try:
            if p.is_symlink() or not p.is_file() or p.stat().st_size > 5_000_000:
                return None
            return p.read_bytes()
        except OSError:
            return None

    return packaged_server_port(man, read_file)


def repair_installed_port(folder: Path, running_port: int = 0) -> dict[str, Any]:
    """Make an installed package's manifest agree with its packaged server."""
    folder = Path(folder)
    path = folder / "rom.manifest"
    try:
        man = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    if not isinstance(man, dict):
        return {}
    rec = read_installed(folder)
    if rec and rec.get("port_auto_assigned"):
        return man
    expected = installed_server_port(folder, man) or as_port(running_port)
    if not expected:
        return man
    current = as_port(man.get("port"))
    if current == expected and (not rec or as_port(rec.get("port")) in (0, expected)):
        return man
    if current != expected:
        man["port"] = expected
        _atomic_write_bytes(path, (json.dumps(man, indent=2, ensure_ascii=False) + "\n").encode("utf-8"), False)
    if rec and as_port(rec.get("port")) != expected:
        rec["port"] = expected
        _atomic_write_bytes(folder / ".rom-installed.json",
                            (json.dumps(rec, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8"), False)
    return man


def port_conflict_warnings(library_dirs: list[Path], man: dict[str, Any], target: Path | None = None,
                           extra: list[tuple[Path, dict[str, Any]]] | None = None) -> list[str]:
    port = as_port(man.get("port"))
    if not port:
        return []
    candidates: list[tuple[Path, dict[str, Any]]] = list(extra or [])
    seen_dirs: set[Path] = set()
    for root in library_dirs:
        root = Path(root)
        try:
            children = sorted(root.iterdir())
        except OSError:
            continue
        if root.resolve() in seen_dirs:
            continue
        seen_dirs.add(root.resolve())
        for child in children:
            if not child.is_dir() or child.name.startswith("_") or child.name.startswith("."):
                continue
            try:
                other = json.loads((child / "rom.manifest").read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                continue
            if isinstance(other, dict):
                candidates.append((child, other))
    mine = rom_aliases(man)
    names: list[str] = []
    for child, other in candidates:
        try:
            if target is not None and Path(child).resolve() == Path(target).resolve():
                continue
        except OSError:
            continue
        if mine & rom_aliases(other, "" if other.get("id") or other.get("sku") else Path(child).name):
            continue
        if as_port(other.get("port")) == port:
            n = rom_display_name(other, Path(child).name)
            if n not in names:
                names.append(n)
    own = rom_display_name(man)
    return [f"{own} and {n} both use the same port. Only one of them can run at a time." for n in names]


import shutil
import threading

_DUPLICATE_LOCK = threading.RLock()


def _json_object(path: Path) -> dict[str, Any]:
    try:
        obj = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        return obj if isinstance(obj, dict) else {}
    except (OSError, ValueError):
        return {}


def previous_package_info(folder: Path) -> dict[str, Any] | None:
    """Install record, or the package list retained by an older manual install."""
    rec = read_installed(folder)
    if rec:
        return rec
    pkg = _json_object(Path(folder) / "rom-package.json")
    if pkg and isinstance(pkg.get("files"), dict):
        return pkg
    return None


def _folder_aliases(folder: Path) -> set[str]:
    man = _json_object(Path(folder) / "rom.manifest")
    ident = man.get("id") or man.get("sku")
    if not ident:
        ident = (read_installed(folder) or {}).get("id")
    return {x.lower() for x in rom_aliases({"id": str(ident)})} if ident else set()


def installed_copies(libraries: list[Path], rid: str) -> list[Path]:
    want = {x.lower() for x in rom_aliases({"id": str(rid)})}
    out: list[Path] = []
    seen: set[Path] = set()
    for lib in libraries:
        lib = Path(lib)
        try:
            children = sorted(lib.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue
        for child in children:
            if child.name.startswith((".", "_")) or child.is_symlink() or not child.is_dir():
                continue
            resolved = child.resolve()
            if resolved not in seen and want & _folder_aliases(child):
                seen.add(resolved)
                out.append(child)
    return out


def _installed_version(folder: Path) -> str:
    rec = read_installed(folder) or {}
    man = _json_object(Path(folder) / "rom.manifest")
    pkg = _json_object(Path(folder) / "rom-package.json")
    return str(rec.get("version") or man.get("version") or pkg.get("version") or "")


def _version_key(version: str) -> tuple[int, ...]:
    main = re.split(r"[-+]", str(version or "").lstrip("vV"), maxsplit=1)[0]
    nums = [int(x) for x in re.findall(r"\d+", main)]
    nums = (nums + [0, 0, 0, 0])[:max(4, len(nums))]
    return tuple(nums)


def _copy_user_files(folder: Path) -> list[Path]:
    """Data and user-added files, excluding the code that shipped in this copy."""
    info = previous_package_info(folder) or {}
    known = info.get("files") if isinstance(info.get("files"), dict) else {}
    data_paths = normalize_data_paths([str(x) for x in (info.get("data_paths") or [])] + ["store/", "data/"])
    out: list[Path] = []
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in ("__pycache__", ".git", "node_modules")]
        for name in files:
            p = Path(root) / name
            rel = p.relative_to(folder).as_posix()
            if rel in ("rom.manifest", "rom-package.json", ".rom-installed.json", "desk-server.log"):
                continue
            if rel.endswith(".pyc"):
                continue
            if is_under_data_paths(rel, data_paths) is not None:
                out.append(Path(rel))
            elif known:
                if rel not in known:
                    out.append(Path(rel))
            else:
                suffix = p.suffix.lower()
                if suffix in (".db", ".sqlite", ".sqlite3") or _check_blocked_path(rel) is not None:
                    out.append(Path(rel))
    return out


def _processes_in_copy(folder: Path, include_ports: bool = True) -> set[int]:
    folder = Path(folder).resolve()
    pids: set[int] = set()
    if sys.platform.startswith("linux"):
        for entry in Path("/proc").iterdir():
            if not entry.name.isdigit():
                continue
            pid = int(entry.name)
            if pid in (1, os.getpid()):
                continue
            try:
                cwd = Path(os.readlink(entry / "cwd")).resolve()
                if cwd == folder or folder in cwd.parents:
                    stat_fields = (entry / "stat").read_text().rsplit(")", 1)[1].split()
                    if stat_fields[0] != "Z":
                        pids.add(pid)
            except (OSError, IndexError):
                continue
        # Include only processes that are servers or were launched as ROM servers.
        servers: set[int] = set()
        for port in _copy_ports(folder):
            servers.update(p for p in _pids_listening_on_port(port) if p in pids)
        for pid in pids:
            try:
                args = (Path("/proc") / str(pid) / "cmdline").read_bytes().split(b"\0")
                if any(a.endswith(b".py") and (Path(os.fsdecode(a)).is_absolute() and folder in Path(os.fsdecode(a)).resolve().parents
                       or not Path(os.fsdecode(a)).is_absolute()) for a in args[1:3]):
                    servers.add(pid)
            except (OSError, ValueError):
                pass
        return servers
    for port in _copy_ports(folder):
        for pid in _pids_listening_on_port(port):
            if pid == os.getpid():
                continue
            if os.name == "nt":
                try:
                    out = subprocess.run(
                        ["powershell", "-NoProfile", "-Command",
                         f"(Get-CimInstance Win32_Process -Filter \"ProcessId={int(pid)}\").CommandLine"],
                        capture_output=True, text=True, timeout=10,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
                    if str(folder).lower() + os.sep in out.lower():
                        pids.add(pid)
                except (OSError, subprocess.SubprocessError):
                    pass
    return pids


def _copy_ports(folder: Path) -> set[int]:
    man = _json_object(Path(folder) / "rom.manifest")
    rec = read_installed(folder) or {}
    return {p for p in (as_port(man.get("port")), as_port(rec.get("port")),
                        installed_server_port(Path(folder), man)) if p}


def _stop_copy_processes(copies: list[Path]) -> bool:
    pids: set[int] = set()
    for folder in copies:
        pids |= _processes_in_copy(folder)
    for pid in pids:
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            else:
                os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    deadline = time.monotonic() + 3
    while pids and time.monotonic() < deadline:
        alive: set[int] = set()
        for folder in copies:
            alive |= _processes_in_copy(folder) & pids
        if not alive:
            break
        time.sleep(0.05)
    return bool(pids)


def _same_file(a: Path, b: Path) -> bool:
    if a.is_symlink() or b.is_symlink():
        return a.is_symlink() and b.is_symlink() and os.readlink(a) == os.readlink(b)
    try:
        return a.is_file() and b.is_file() and _sha256_file(a) == _sha256_file(b)
    except OSError:
        return False


def repair_duplicate_installs(libraries: list[Path], rid: str | None = None,
                              auto_restart: bool = True, owner_pids: dict[int, str] | None = None) -> list[dict[str, Any]]:
    """Merge copies of the same installed ROM into the newest copy.

    Other copies are moved, intact, into a hidden recovery folder. Nothing is deleted.
    """
    with _DUPLICATE_LOCK:
        groups: dict[str, str] = {}
        if rid:
            groups[str(rid).lower()] = str(rid)
        else:
            for lib in libraries:
                try:
                    children = sorted(Path(lib).iterdir(), key=lambda p: p.name.lower())
                except OSError:
                    continue
                for child in children:
                    if child.name.startswith((".", "_")) or child.is_symlink() or not child.is_dir():
                        continue
                    aliases = sorted(_folder_aliases(child))
                    if aliases and not any(a in groups for a in aliases):
                        for a in aliases:
                            groups[a] = aliases[0]
        done: set[Path] = set()
        results: list[dict[str, Any]] = []
        for ident in dict.fromkeys(groups.values()):
            copies = installed_copies(libraries, ident)
            if len(copies) < 2 or copies[0].resolve() in done:
                continue
            done.update(c.resolve() for c in copies)

            def rank(folder: Path) -> tuple:
                rec = read_installed(folder) or {}
                try:
                    modified = (folder / "rom.manifest").stat().st_mtime
                except OSError:
                    modified = 0
                return (_version_key(_installed_version(folder)), str(rec.get("installed_at") or ""), modified)

            winner = max(copies, key=rank)
            active = copies[0]
            man = _json_object(winner / "rom.manifest")
            rom_id = str(man.get("id") or man.get("sku") or ident)
            library = winner.parent

            host_owned = False
            was_running = _stop_copy_processes(copies)
            if owner_pids and os.name == "nt":
                for pid, owner in owner_pids.items():
                    if {x.lower() for x in rom_aliases({"id": owner})} & _folder_aliases(winner):
                        r = subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                        host_owned = host_owned or r.returncode == 0
            was_running = was_running or host_owned

            archive_root = library / ".retired-duplicates"
            archive_root.mkdir(parents=True, exist_ok=True)
            import tempfile
            archive = Path(tempfile.mkdtemp(prefix=re.sub(r"[^A-Za-z0-9._-]", "-", rom_id) + "-",
                                            dir=str(archive_root)))

            # The copy the desk was already showing comes first; newer edits win a conflict.
            ordered = [active] + [c for c in copies if c != active]
            chosen: dict[Path, Path] = {}
            conflicts: list[Path] = []
            for folder in ordered:
                for rel in _copy_user_files(folder):
                    src = folder / rel
                    if rel not in chosen:
                        chosen[rel] = src
                        continue
                    prev = chosen[rel]
                    if not _same_file(prev, src):
                        if rel not in conflicts:
                            conflicts.append(rel)
                        try:
                            if src.lstat().st_mtime > prev.lstat().st_mtime:
                                chosen[rel] = src
                        except OSError:
                            pass

            for rel, src in chosen.items():
                dest = winner / rel
                if src == dest or _same_file(src, dest):
                    continue
                # Refuse to write through a symbolic-link directory.
                blocked = False
                for parent in [dest, *dest.parents]:
                    if parent == winner:
                        break
                    if parent.is_symlink() and parent != dest:
                        blocked = True
                if blocked:
                    raise InstallError(f"Could not merge ROM data through a linked folder: {rel.as_posix()}")
                dest.parent.mkdir(parents=True, exist_ok=True)
                if dest.exists() or dest.is_symlink():
                    saved = archive / "_conflicts" / winner.name / rel
                    saved.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(dest), str(saved))
                shutil.copy2(str(src), str(dest), follow_symlinks=False)

            retired: list[str] = []
            for folder in copies:
                if folder == winner:
                    continue
                dest_dir = archive / folder.name
                shutil.move(str(folder), str(dest_dir))
                retired.append(str(dest_dir))

            # Make the remaining copy a normal managed install, like a Store update.
            info = previous_package_info(winner)
            if info and not read_installed(winner):
                paths: list[str] = []
                for archived in [winner, *[Path(p) for p in retired]]:
                    other = previous_package_info(archived) or {}
                    paths.extend(str(x) for x in (other.get("data_paths") or []))
                rec = {
                    "rom_format": ROM_FORMAT,
                    "id": rom_id,
                    "repo": info.get("repo", man.get("repo", "")),
                    "version": _installed_version(winner),
                    "commit": info.get("commit", ""),
                    "data_paths": normalize_data_paths(paths),
                    "files": info.get("files") or {},
                    "changelog": info.get("changelog", ""),
                    "port": as_port(man.get("port")),
                    "backup_path": None,
                    "installed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                }
                _atomic_write_bytes(winner / ".rom-installed.json",
                                    (json.dumps(rec, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8"), False)
            man = repair_installed_port(winner) or man
            port = as_port(man.get("port"))
            restarted_pid = None
            if was_running and auto_restart and port:
                _, restarted_pid, _ = start_rom_server(winner, port, logs_dir=library / "_logs", rom_id=rom_id)
            results.append({"id": rom_id, "folder": str(winner), "version": _installed_version(winner),
                            "port": port, "retired": retired, "archive": str(archive),
                            "was_running": was_running, "restarted_pid": restarted_pid,
                            "conflicts": [p.as_posix() for p in conflicts]})
        return results


def install_rom(
    rom_path: Path,
    library_dir: Path,
    *,
    sha256_path: Path | None = None,
    require_sha256: bool = True,
    backups_dir: Path | None = None,
    fail_after_n_files: int | None = None,
    auto_restart: bool = True,
    restart_timeout: float = 8.0,
) -> dict[str, Any]:
    """Install or update-in-place a .rom package inside library_dir/<rom_id>."""
    rom_path = Path(rom_path).resolve()
    library_dir = Path(library_dir).resolve()
    backups_dir = Path(backups_dir).resolve() if backups_dir else (library_dir / "_backups")

    if fail_after_n_files is None:
        env_fail = os.environ.get("ROM_INSTALL_FAIL_AFTER_N_FILES", "").strip()
        if env_fail.isdigit():
            fail_after_n_files = int(env_fail)

    if not rom_path.is_file():
        raise InstallError(f"ROM package not found: {rom_path}")

    existing_data_paths: list[str] = []
    if zipfile.is_zipfile(rom_path):
        try:
            with zipfile.ZipFile(rom_path, "r") as zf:
                if "rom-package.json" in zf.namelist():
                    peek = json.loads(zf.read("rom-package.json").decode("utf-8"))
                    pid = str(peek.get("id") or "").strip()
                    if pid and ID_RE.fullmatch(pid):
                        candidates = installed_copies([library_dir], pid) or [library_dir / pid]
                        for candidate in candidates:
                            prev = previous_package_info(candidate)
                            if prev and isinstance(prev.get("data_paths"), list):
                                existing_data_paths.extend(str(x) for x in prev["data_paths"])
        except (OSError, ValueError, zipfile.BadZipFile):
            pass

    meta, blobs, rom_sha256 = verify_package(
        rom_path,
        sha256_path=sha256_path,
        require_sha256=require_sha256,
        extra_data_paths=existing_data_paths,
    )

    rom_id = str(meta["id"])
    new_version = str(meta["version"])
    pkg_data_paths = normalize_data_paths(meta.get("data_paths") or [])
    protected = normalize_data_paths(pkg_data_paths + existing_data_paths)

    copies = installed_copies([library_dir], rom_id)
    repaired_duplicates = []
    if len(copies) > 1:
        repaired_duplicates = repair_duplicate_installs([library_dir], rom_id, auto_restart=auto_restart)
        copies = installed_copies([library_dir], rom_id)
    target_dir = copies[0] if copies else library_dir / rom_id
    existed_before = target_dir.is_dir()
    old_installed = previous_package_info(target_dir) if existed_before else None
    old_version = str((old_installed or {}).get("version") or "unmanaged")

    new_manifest_obj = json.loads(blobs["rom.manifest"][0].decode("utf-8-sig"))
    new_port = int(new_manifest_obj.get("port") or 0)
    existing_port = 0
    if (target_dir / "rom.manifest").is_file():
        try:
            old_man = json.loads((target_dir / "rom.manifest").read_text(encoding="utf-8-sig"))
            existing_port = int(old_man.get("port") or 0)
        except (OSError, ValueError):
            existing_port = 0

    auto_assigned = False
    if new_port:
        kept_port = new_port
    elif existing_port:
        # The package declares no port: keep the one the launcher assigned.
        kept_port = existing_port
        auto_assigned = True
        new_manifest_obj["port"] = existing_port
        blobs["rom.manifest"] = (
            (json.dumps(new_manifest_obj, indent=2, ensure_ascii=False) + "\n").encode("utf-8"),
            blobs["rom.manifest"][1],
        )
    else:
        kept_port = 0
        packaged = packaged_server_port(new_manifest_obj, lambda name: blobs[name][0] if name in blobs else None)
        if packaged:
            kept_port = packaged
            new_manifest_obj["port"] = packaged
            blobs["rom.manifest"] = (
                (json.dumps(new_manifest_obj, indent=2, ensure_ascii=False) + "\n").encode("utf-8"),
                blobs["rom.manifest"][1],
            )

    stopped_pids: list[int] = []
    left_running: list[int] = []
    old_server_port = 0
    if existed_before and (target_dir / "rom.manifest").is_file():
        try:
            _old = json.loads((target_dir / "rom.manifest").read_text(encoding="utf-8-sig"))
            if isinstance(_old, dict):
                old_server_port = installed_server_port(target_dir, _old)
        except (OSError, ValueError):
            pass
    for p in sorted({p for p in (existing_port, new_port, old_server_port) if p > 0}):
        stopped_pids.extend(stop_rom_server(p, target_dir, library_dir=library_dir, left_running=left_running))
    was_running = bool(stopped_pids)

    old_code_files = _collect_existing_code_files(target_dir, old_installed, protected) if existed_before else []
    backup_zip: Path | None = None
    if existed_before and (old_code_files or (target_dir / ".rom-installed.json").is_file()):
        backup_zip = _create_backup_zip(target_dir, backups_dir, rom_id, old_version, old_code_files)

    written_files: list[str] = []
    removed_stale: list[str] = []
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        for idx, rel in enumerate(sorted(blobs.keys()), start=1):
            if fail_after_n_files is not None and idx > fail_after_n_files:
                raise RuntimeError(f"Injected failure after {fail_after_n_files} files (rollback test)")
            data, is_exec = blobs[rel]
            _atomic_write_bytes(target_dir / rel, data, is_exec=is_exec)
            written_files.append(rel)

        if old_installed and isinstance(old_installed.get("files"), dict):
            new_set = set(blobs.keys())
            stale = sorted(set(old_installed["files"].keys()) - new_set)
            for rel in stale:
                if is_under_data_paths(rel, protected) is not None:
                    continue
                fp = target_dir / rel
                if fp.is_file() and not fp.is_symlink():
                    fp.unlink()
                    removed_stale.append(rel)
                    _prune_empty_parents(fp, target_dir, protected)

        installed_record = {
            "rom_format": ROM_FORMAT,
            "id": rom_id,
            "repo": meta.get("repo", ""),
            "version": new_version,
            "commit": meta.get("commit", ""),
            "data_paths": protected,
            "files": meta["files"],
            "changelog": meta.get("changelog", ""),
            "port": kept_port,
            **({"port_auto_assigned": True} if auto_assigned else {}),
            "package_sha256": rom_sha256,
            "backup_path": str(backup_zip) if backup_zip else None,
            "installed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        _atomic_write_bytes(
            target_dir / ".rom-installed.json",
            (json.dumps(installed_record, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8"),
        )
    except Exception as exc:
        _rollback_from_backup(target_dir, backup_zip, written_files, set(old_code_files), protected)
        if not existed_before and target_dir.is_dir():
            try:
                target_dir.rmdir()
            except OSError:
                pass
        if was_running and auto_restart and existed_before and kept_port:
            start_rom_server(
                target_dir,
                kept_port,
                logs_dir=library_dir / "_logs",
                rom_id=rom_id,
                timeout=restart_timeout,
            )
        raise InstallError(f"Install/update failed and rolled back cleanly: {exc}", rolled_back=True) from exc

    restarted = False
    restarted_pid: int | None = None
    restart_error: str | None = None
    if was_running and auto_restart and kept_port:
        restarted, restarted_pid, restart_error = start_rom_server(
            target_dir,
            kept_port,
            logs_dir=library_dir / "_logs",
            rom_id=rom_id,
            timeout=restart_timeout,
        )

    result = {
        "ok": True,
        "action": "update" if existed_before else "install",
        "id": rom_id,
        "previous_version": old_version if existed_before else None,
        "version": new_version,
        "port": kept_port,
        "install_dir": str(target_dir),
        "backup_path": str(backup_zip) if backup_zip else None,
        "files_written": len(written_files),
        "stale_files_removed": removed_stale,
        "stopped_pids": stopped_pids,
        "left_running_pids": left_running,
        "restarted": restarted,
        "restarted_pid": restarted_pid,
        "restart_error": restart_error,
        "package_sha256": rom_sha256,
        "changelog": meta.get("changelog", ""),
    }
    if repaired_duplicates:
        result["repaired_duplicates"] = repaired_duplicates
    warnings = port_conflict_warnings([library_dir], new_manifest_obj, target_dir)
    if warnings:
        result["warnings"] = warnings
        result["warning"] = " ".join(warnings)
    if left_running:
        result["note"] = (
            f"Port {kept_port} is in use by a program that does not belong to this Rosewood "
            f"(process {', '.join(str(x) for x in left_running)}), so it was left running. "
            f"The files were installed, but this ROM was not restarted on that port."
        )
    return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Data-safe Pocket ROM (.rom) installer & updater")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_inst = sub.add_parser("install", help="Install or update a .rom package in place")
    p_inst.add_argument("rom_path", help="Path to .rom package")
    p_inst.add_argument("--library", required=True, help="Flat ROM library directory (e.g. surface/roms)")
    p_inst.add_argument("--sha256", default=None, help="Path to .sha256 sidecar (default: <rom_path>.sha256)")
    p_inst.add_argument("--backups-dir", default=None, help="Backup directory (default: <library>/_backups)")
    p_inst.add_argument("--fail-after-n-files", type=int, default=None, help="Test hook: inject failure after N files")
    p_inst.add_argument("--no-restart", action="store_true", default=False, help="Do not auto-restart ROM if it was running")

    p_ver = sub.add_parser("verify", help="Verify a .rom package without installing")
    p_ver.add_argument("rom_path", help="Path to .rom package")
    p_ver.add_argument("--sha256", default=None, help="Path to .sha256 sidecar")

    p_ls = sub.add_parser("list", help="List installed ROMs in a library")
    p_ls.add_argument("--library", required=True, help="Flat ROM library directory")

    args = ap.parse_args(argv)
    try:
        if args.cmd == "install":
            res = install_rom(
                Path(args.rom_path),
                Path(args.library),
                sha256_path=Path(args.sha256) if args.sha256 else None,
                backups_dir=Path(args.backups_dir) if args.backups_dir else None,
                fail_after_n_files=args.fail_after_n_files,
                auto_restart=not args.no_restart,
            )
            print(json.dumps(res, indent=2))
            return 0
        if args.cmd == "verify":
            meta, blobs, sha = verify_package(
                Path(args.rom_path),
                sha256_path=Path(args.sha256) if args.sha256 else None,
            )
            print(json.dumps({
                "ok": True,
                "id": meta["id"],
                "version": meta["version"],
                "files": len(blobs),
                "data_paths": meta.get("data_paths", []),
                "sha256": sha,
            }, indent=2))
            return 0
        if args.cmd == "list":
            print(json.dumps(list_installed(Path(args.library)), indent=2))
            return 0
    except InstallError as exc:
        print(json.dumps({"ok": False, "error": str(exc), "rolled_back": exc.rolled_back}, indent=2), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
