#!/usr/bin/env python3
"""ROM DECK standalone launcher: starts the ROM Launcher and the ROM Surface, then opens the desk.

    python run-standalone.py            # start and open http://127.0.0.1:43177/
    python run-standalone.py --no-open  # start without opening a browser

Set SURFACE_PORT to use a different port. Press Ctrl+C, or send SIGTERM, to stop.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SERVER = ROOT / "rom-surface" / "server.py"
LAUNCHER = ROOT / "rom-launcher" / "prod" / "launch_sys" / "server.py"
LAUNCHER_PORT = 43170  # the Surface relays /skins/, /fonts/ and /mypi/ here
PORT = os.environ.get("SURFACE_PORT", "43177")
URL = f"http://127.0.0.1:{PORT}/"

_stop = threading.Event()


def healthy() -> bool:
    try:
        with urllib.request.urlopen(URL, timeout=1.0) as resp:
            return resp.status == 200
    except Exception:
        return False


def launcher_up() -> bool:
    import socket
    try:
        socket.create_connection(("127.0.0.1", LAUNCHER_PORT), timeout=0.3).close()
        return True
    except OSError:
        return False


def main() -> int:
    if not SERVER.is_file():
        print(f"server missing: {SERVER}", file=sys.stderr)
        return 1
    open_browser = "--no-open" not in sys.argv[1:]
    if healthy():
        print(f"ROM DECK is already running at {URL}")
        if open_browser:
            webbrowser.open(URL)
        return 0

    def request_stop(signum, frame):
        # Only set a flag here; the main loop stops the child server.
        _stop.set()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)

    restart_code = 75
    env = dict(os.environ, SURFACE_PORT=PORT, PYTHONDONTWRITEBYTECODE="1", ROSEWOOD_SUPERVISOR="standalone")
    launcher_env = dict(env)
    launcher_env.pop("ROSEWOOD_SUPERVISOR", None)
    children: list[subprocess.Popen] = []
    launcher = None
    if LAUNCHER.is_file() and not launcher_up():
        launcher = subprocess.Popen([sys.executable, str(LAUNCHER)], cwd=str(LAUNCHER.parent), env=launcher_env)
        children.append(launcher)
        for _ in range(100):
            if launcher_up() or launcher.poll() is not None:
                break
            time.sleep(0.1)
    proc = subprocess.Popen([sys.executable, str(SERVER)], cwd=str(SERVER.parent), env=env)
    children.append(proc)
    print(f"ROM DECK on {URL} (loopback only; launcher on 127.0.0.1:{LAUNCHER_PORT}). Press Ctrl+C to stop.", flush=True)
    if open_browser:
        def opener() -> None:
            for _ in range(100):
                if healthy():
                    webbrowser.open(URL)
                    return
                if proc.poll() is not None or _stop.is_set():
                    return
                time.sleep(0.2)
        threading.Thread(target=opener, daemon=True).start()

    def stop_child(child: subprocess.Popen) -> None:
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()

    supervisor_file = Path(__file__).resolve()
    supervisor_bytes = supervisor_file.read_bytes()

    while True:
        while proc.poll() is None and not _stop.is_set():
            time.sleep(0.1)
        if _stop.is_set() or proc.returncode != restart_code:
            break
        # The Surface asked for a full restart. Keep ownership of both child processes.
        print("Restarting Rosewood…", flush=True)
        if launcher is not None:
            stop_child(launcher)
            children.remove(launcher)
            launcher = None
        children.remove(proc)
        env["ROSEWOOD_RESTARTED"] = "1"
        try:
            new_supervisor = supervisor_file.read_bytes()
        except OSError:
            new_supervisor = supervisor_bytes
        if new_supervisor != supervisor_bytes:
            try:
                compile(new_supervisor, str(supervisor_file), "exec")
                argv = [sys.executable, str(supervisor_file), "--no-open"]
                super_env = dict(os.environ, SURFACE_PORT=PORT, ROSEWOOD_RESTARTED="1")
                if os.name != "nt":
                    os.execve(sys.executable, argv, super_env)
                # Windows exec starts a separate process; wait for it so run.bat keeps its console.
                replacement = subprocess.Popen(argv, cwd=str(ROOT), env=super_env)
                try:
                    while replacement.poll() is None and not _stop.is_set():
                        time.sleep(0.1)
                    if _stop.is_set() and replacement.poll() is None:
                        stop_child(replacement)
                        return 0
                    return replacement.returncode or 0
                finally:
                    if replacement.poll() is None:
                        stop_child(replacement)
            except (OSError, SyntaxError, ValueError):
                supervisor_bytes = new_supervisor
        try:
            if LAUNCHER.is_file() and not launcher_up():
                launcher = subprocess.Popen([sys.executable, str(LAUNCHER)], cwd=str(LAUNCHER.parent), env=launcher_env)
                children.append(launcher)
                for _ in range(100):
                    if launcher_up() or launcher.poll() is not None or _stop.is_set():
                        break
                    time.sleep(0.1)
            proc = subprocess.Popen([sys.executable, str(SERVER)], cwd=str(SERVER.parent), env=env)
            children.append(proc)
        except OSError as exc:
            print(f"Rosewood could not restart: {exc}", file=sys.stderr, flush=True)
            for child in children:
                stop_child(child)
            return 1

    if _stop.is_set():
        for child in children:
            if child.poll() is None:
                child.terminate()
        deadline = time.time() + 2
        for child in children:
            try:
                child.wait(timeout=max(0.1, deadline - time.time()))
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        print("\nROM DECK stopped.", flush=True)
        return 0
    for child in children:
        if child is not proc and child.poll() is None:
            child.terminate()
    return proc.returncode or 0


if __name__ == "__main__":
    raise SystemExit(main())
