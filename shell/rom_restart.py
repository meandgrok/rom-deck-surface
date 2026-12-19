"""
rom_restart - one real "Restart server" for every rom (desk, Deck Host, pockets).

Finds whatever is actually listening on the rom's port, tree-kills it, waits
until the port is free, relaunches the rom's own recipe from its root, waits
for health and checks the new process is the one listening.

Only runs when someone clicks restart. Never on window close.
stdlib only.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

HOST = "127.0.0.1"
_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _argv(spawn: Any) -> list[str]:
    if isinstance(spawn, list):
        return [str(x) for x in spawn]
    s = str(spawn or "").strip()
    if not s:
        return []
    return [p.strip('"') for p in shlex.split(s, posix=(os.name != "nt"))]


def recipe_from_root(root: Path) -> dict[str, Any] | None:
    """port / spawn / cwd / health from rom.manifest at the rom's root."""
    p = Path(root) / "rom.manifest"
    try:
        man = json.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    if not isinstance(man, dict):
        return None
    argv = _argv(man.get("spawn"))
    try:
        port = int(man.get("port") or 0)
    except (TypeError, ValueError):
        port = 0
    if not argv or not port:
        return None
    health = str(man.get("health") or "").strip() or f"http://{HOST}:{port}/"
    return {"port": port, "spawn": argv, "cwd": Path(root), "health": health,
            "title": str(man.get("title") or Path(root).name)}


def _owners_lsof(port: int) -> set[int] | None:
    """lsof: PIDs listening on port; None when lsof is missing or did not run."""
    try:
        r = subprocess.run(["lsof", "-t", f"-iTCP:{port}", "-sTCP:LISTEN"],
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode not in (0, 1):  # 1 = nothing matched
        return None
    return {int(x) for x in r.stdout.split() if x.isdigit()}


def _owners_ss(port: int) -> set[int] | None:
    """ss -ltnpH: same answer where lsof is not installed; None when ss is missing or did not run."""
    try:
        r = subprocess.run(["ss", "-ltnpH"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    pids: set[int] = set()
    for line in r.stdout.splitlines():
        cols = line.split()
        if len(cols) >= 4 and cols[3].rsplit(":", 1)[-1] == str(port):
            pids.update(int(m) for m in re.findall(r"pid=(\d+)", line))
    return pids


def _owners_proc(port: int, proc: str = "/proc") -> set[int] | None:
    """No tools at all: listening socket inodes from /proc/net/tcp(6), matched to /proc/<pid>/fd links."""
    inodes: set[str] = set()
    seen = False
    for name in ("tcp", "tcp6"):
        try:
            lines = Path(proc, "net", name).read_text().splitlines()[1:]
        except OSError:
            continue
        seen = True
        for line in lines:
            cols = line.split()
            if len(cols) > 9 and cols[3] == "0A" and cols[1].rsplit(":", 1)[-1].upper() == f"{port:04X}":
                inodes.add(cols[9])
    if not seen:
        return None
    pids: set[int] = set()
    if not inodes:
        return pids
    try:
        entries = [e for e in os.listdir(proc) if e.isdigit()]
    except OSError:
        return None
    for e in entries:
        fd_dir = Path(proc, e, "fd")
        try:
            fds = list(fd_dir.iterdir())
        except OSError:
            continue  # another user's process, or gone
        for fd in fds:
            try:
                link = os.readlink(fd)
                if link.startswith("socket:[") and link[8:-1] in inodes:
                    pids.add(int(e))
                    break
            except OSError:
                continue
    return pids


def listeners_known(port: int) -> tuple[set[int], bool]:
    """(PIDs listening on the port, whether this computer could answer at all).
    Linux tries lsof, then ss, then /proc; the first one that finds a listener wins. known is False only
    when none of them could run, so "nobody is listening" and "could not look" are never mixed up."""
    if sys.platform != "win32":
        known = False
        for look in (_owners_lsof, _owners_ss, _owners_proc):
            got = look(port)
            if got is None:
                continue
            known = True
            if got:
                return got, True
        return set(), known
    return listeners(port), True


def listeners(port: int) -> set[int]:
    """PIDs listening on the port (Linux: lsof, ss, /proc; Windows: Get-NetTCPConnection, netstat fallback)."""
    pids: set[int] = set()
    if sys.platform != "win32":
        return listeners_known(port)[0]
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             f"Get-NetTCPConnection -State Listen -LocalPort {port} -ErrorAction SilentlyContinue"
             " | % {{ $_.OwningProcess }}"],
            capture_output=True, text=True, timeout=15, creationflags=_NOWIN).stdout
        pids = {int(x) for x in out.split() if x.isdigit() and int(x) > 0}
        if pids:
            return pids
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        out = subprocess.run(["netstat", "-ano", "-p", "tcp"], capture_output=True,
                             text=True, timeout=15, creationflags=_NOWIN).stdout
    except (OSError, subprocess.SubprocessError):
        return pids
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 5 and "LISTENING" in line and parts[1].endswith(f":{port}") and parts[-1].isdigit():
            if int(parts[-1]) > 0:
                pids.add(int(parts[-1]))
    return pids


def _kill_tree(pid: int) -> None:
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                           timeout=15, creationflags=_NOWIN)
        else:
            os.kill(pid, 15)
    except (OSError, subprocess.SubprocessError):
        pass


def _descendants(root: int) -> set[int]:
    """root and every process under it (Windows: Win32_Process parents)."""
    found = {root}
    if sys.platform != "win32":
        return found
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-CimInstance Win32_Process | % { \"$($_.ProcessId) $($_.ParentProcessId)\" }"],
            capture_output=True, text=True, timeout=20, creationflags=_NOWIN).stdout
    except (OSError, subprocess.SubprocessError):
        return found
    kids: dict[int, list[int]] = {}
    for ln in out.splitlines():
        a = ln.split()
        if len(a) == 2 and a[0].isdigit() and a[1].isdigit():
            kids.setdefault(int(a[1]), []).append(int(a[0]))
    todo = [root]
    while todo:
        for c in kids.get(todo.pop(), []):
            if c not in found:
                found.add(c)
                todo.append(c)
    return found


def _up(url: str) -> bool:
    try:
        urllib.request.urlopen(url, timeout=0.8)
        return True
    except urllib.error.HTTPError:
        return True
    except Exception:
        return False


def restart(port: int, spawn: Any, cwd: Path | str, health: str | None = None,
            title: str = "rom", free_timeout: float = 5.0,
            health_timeout: float = 20.0, env: dict[str, str] | None = None) -> dict[str, Any]:
    """Kill the real listener(s), wait for a free port, relaunch, verify.
    Returns {ok, old_pids, new_pid, message} (+ "proc": the Popen)."""
    port = int(port)
    cwd = Path(cwd)
    argv = _argv(spawn)
    health = health or f"http://{HOST}:{port}/"
    res: dict[str, Any] = {"ok": False, "old_pids": [], "new_pid": None, "message": ""}
    if not argv or not cwd.is_dir():
        res["message"] = f"{title}: no launch recipe (spawn/cwd) to restart from"
        return res
    found, known = listeners_known(port)
    if not known:  # nothing here can say who owns the port: say so plainly rather than guess and kill nothing
        res["reason"] = "no-port-owner"
        res["message"] = f"Couldn't find which program owns port {port} on this computer"
        return res
    old = sorted(found)
    res["old_pids"] = old
    for pid in old:
        _kill_tree(pid)
    deadline = time.time() + free_timeout
    while listeners(port):
        if time.time() > deadline:
            res["message"] = (f"{title}: port {port} is still held by pid "
                              f"{', '.join(map(str, sorted(listeners(port))))} after {free_timeout:.0f}s; not restarted")
            return res
        time.sleep(0.25)
    log_path = cwd / "desk-server.log"
    try:
        log_f: Any = open(log_path, "a", encoding="utf-8", errors="replace")
        log_f.write(f"\n--- restart {title} {time.strftime('%Y-%m-%d %H:%M:%S')} ---\n"
                    f"killed={old}\nargv={argv!r}\ncwd={cwd}\n")
        log_f.flush()
    except OSError:
        log_f = subprocess.DEVNULL
    kw: dict[str, Any] = {"cwd": str(cwd), "stdout": log_f, "stderr": subprocess.STDOUT}
    if env is not None:  # the desk passes MYPI_ROOT / FIND_LIB so a restarted rom finds the shared .mypi like a fresh start
        kw["env"] = env
    if sys.platform == "win32":
        kw["creationflags"] = _NOWIN | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        kw["start_new_session"] = True
    try:
        proc = subprocess.Popen(argv, **kw)
    except Exception as e:
        res["message"] = f"{title}: relaunch failed: {e}"
        return res
    proc._deck_log = log_f  # type: ignore[attr-defined]
    res["proc"] = proc
    res["new_pid"] = proc.pid
    deadline = time.time() + health_timeout
    while not _up(health):
        if proc.poll() is not None:
            res["message"] = f"{title}: new server exited (code {proc.returncode}); see {log_path}"
            return res
        if time.time() > deadline:
            res["message"] = f"{title}: new server did not answer {health} within {health_timeout:.0f}s"
            return res
        time.sleep(0.2)
    now, known_now = listeners_known(port)
    if not known_now:
        res["reason"] = "no-port-owner"
        res["message"] = f"{title}: Couldn't find which program owns port {port} on this computer, so the new server could not be checked"
        return res
    mine = now & _descendants(proc.pid)
    if not mine:
        res["message"] = (f"{title}: port {port} answers but the listener ({sorted(now)}) "
                          f"is not the new server (pid {proc.pid})")
        return res
    res["ok"] = True
    res["new_pid"] = min(mine)
    res["message"] = f"{title} restarted on port {port} (old {old or 'none'} -> new {res['new_pid']})"
    return res
