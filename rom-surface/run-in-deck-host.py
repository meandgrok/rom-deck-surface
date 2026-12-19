#!/usr/bin/env python3
"""ROM Surface Desk · cc.srf · opens full screen in the Deck Host.

SURFACE_FULLSCREEN=0 opens maximized instead (still desk mode).
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

PROD = Path(__file__).resolve().parent
SYS = PROD / "."
# rom-surface -> ROM_DECK; the deck host lives in ROM_DECK/shell
DECK = PROD.parent / "shell" / "deck_host.py"
PORT = os.environ.get("SURFACE_PORT", "43177")
URL = f"http://127.0.0.1:{PORT}/"
HEALTH = f"http://127.0.0.1:{PORT}/api/health"


def main() -> int:
    if not (SYS / "server.py").is_file():
        print("server missing", file=sys.stderr)
        return 1
    if not DECK.is_file():
        print(f"Deck Host missing: {DECK}", file=sys.stderr)
        return 1
    width = os.environ.get("SURFACE_WIDTH", "1440")
    height = os.environ.get("SURFACE_HEIGHT", "900")
    env = dict(os.environ)
    full = os.environ.get("SURFACE_FULLSCREEN", "1").strip().lower() not in ("0", "false", "no", "off")
    if full:
        env["DECK_HOST_FULLSCREEN"] = "1"  # deck_host.py's own full-screen take-over
    cmd = [
        sys.executable,
        str(DECK),
        "--title",
        "ROM SURFACE",
        "--profile",
        "desk",
        "--window-mode",
        "maximized",
        "--width",
        str(width),
        "--height",
        str(height),
        "--url",
        URL,
        "--health",
        HEALTH,
        "--health-timeout",
        "20",
        "--spawn",
        f"{sys.executable} server.py",
        "--spawn-cwd",
        str(SYS),
    ]
    print(f"ROM Surface Desk · cc.srf · Deck Host {'fullscreen' if full else 'maximized'}")
    return subprocess.call(cmd, env=env)


if __name__ == "__main__":
    raise SystemExit(main())
