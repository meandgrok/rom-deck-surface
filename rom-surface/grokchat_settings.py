"""Per-install grokCHAT opening page. Stored with host data, never in shipped code."""
from __future__ import annotations

import json
import re
import tempfile
import threading
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

DEFAULT = "https://grok.com/"
ERROR = "Enter an https://grok.com/ address, or leave this empty to use the default."
_LOCK = threading.RLock()
_PREFIX = re.compile(r"^https://grok\.com(?::443)?(?:[/?#]|$)", re.IGNORECASE)


def valid_url(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    s = value.strip()
    if not s or len(s) > 2048 or not _PREFIX.match(s):
        return ""
    if any(ord(c) <= 32 or ord(c) == 127 for c in s) or "\\" in s:
        return ""
    try:
        p = urlsplit(s)
        if p.scheme.lower() != "https" or p.hostname != "grok.com":
            return ""
        if p.username is not None or p.password is not None or p.port not in (None, 443):
            return ""
    except ValueError:
        return ""
    return s


def path_for(data_dir: Path) -> Path:
    return Path(data_dir) / "grokchat-settings.json"


def read(data_dir: Path, editable: bool = True) -> dict[str, Any]:
    with _LOCK:
        try:
            doc = json.loads(path_for(data_dir).read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            doc = {}
    saved = valid_url(doc.get("url")) if isinstance(doc, dict) else ""
    return {"ok": True, "url": saved, "effective": saved or DEFAULT, "default": DEFAULT, "editable": editable}


def hidden() -> dict[str, Any]:
    """Guests get the public default and never learn the owner's saved address."""
    return {"ok": True, "url": "", "effective": DEFAULT, "default": DEFAULT, "editable": False}


def write(data_dir: Path, value: Any) -> tuple[int, dict[str, Any]]:
    if not isinstance(value, str):
        return 400, {"ok": False, "error": ERROR}
    saved = valid_url(value)
    if value.strip() and not saved:
        return 400, {"ok": False, "error": ERROR}
    path = path_for(data_dir)
    tmp = ""
    try:
        with _LOCK:
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n", dir=str(path.parent),
                                             prefix=".grokchat-", suffix=".tmp", delete=False) as f:
                tmp = f.name
                json.dump({"url": saved}, f, indent=2)
                f.write("\n")
            Path(tmp).replace(path)
            tmp = ""
    except OSError:
        if tmp:
            try:
                Path(tmp).unlink()
            except OSError:
                pass
        return 500, {"ok": False, "error": "Couldn't save the grokCHAT opening page. Please try again."}
    return 200, read(data_dir)
