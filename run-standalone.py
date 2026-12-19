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

    env = dict(os.environ, SURFACE_PORT=PORT, PYTHONDONTWRITEBYTECODE="1")
    children: list[subprocess.Popen] = []
    launcher = None
    if LAUNCHER.is_file() and not launcher_up():
        launcher = subprocess.Popen([sys.executable, str(LAUNCHER)], cwd=str(LAUNCHER.parent), env=env)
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

    while proc.poll() is None and not _stop.is_set():
        time.sleep(0.1)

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
