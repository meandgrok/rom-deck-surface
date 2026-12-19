"""Per-mindset colorway overrides for skins that have them (mindset-tint 20261120).

A skin like PHOSPHOR TERMINAL (elle.phx) lists colorways in its own CSS. The
choice of which colorway a desk wears is an override layered over that default,
stored per mindset in data/tints.json. It is never written to the skin files,
tokens.css, active.json, layout.json, or account.yaml (profile skin values stay
as they are). A color change in one mindset stays in that mindset.
"""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any

# same shape as dsc-load v8 / accounts profile ids / skin codes
_WHO = re.compile(r"^[a-z0-9][a-z0-9-]{0,23}$")
_SKIN = re.compile(r"^[a-z0-9]+\.[a-z0-9]{3}$")
_TINT = re.compile(r"^[a-z0-9-]{1,24}$")

_DATA: Path = Path(__file__).resolve().parent / "data"
_LOCK = threading.RLock()  # re-entrant: set_tint/migrate hold it while _write also takes it
STORE = "tints.json"


def configure(data_dir: Path) -> None:
    global _DATA
    _DATA = Path(data_dir)


def store_path() -> Path:
    return _DATA / STORE


def clean_who(raw: str) -> str:
    s = re.sub(r"[^a-z0-9-]+", "-", str(raw or "").strip().lower()).strip("-")[:24]
    return s if _WHO.fullmatch(s) else ""


def clean_skin(raw: str) -> str:
    s = str(raw or "").strip().lower()
    return s if _SKIN.fullmatch(s) else ""


def clean_tint(raw: str) -> str:
    s = str(raw or "").strip().lower()
    return s if _TINT.fullmatch(s) else ""


def _key(account: str, profile: str) -> str:
    a, p = clean_who(account), clean_who(profile)
    return f"{a}:{p}" if a and p else ""


def _blank() -> dict[str, Any]:
    return {"v": 1, "migrated": False, "profiles": {}}


def load() -> dict[str, Any]:
    path = store_path()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return _blank()
    if not isinstance(raw, dict):
        return _blank()
    profiles = raw.get("profiles") if isinstance(raw.get("profiles"), dict) else {}
    out: dict[str, dict[str, str]] = {}
    for who, tints in profiles.items():
        if not isinstance(who, str) or ":" not in who or not isinstance(tints, dict):
            continue
        acct, _, prof = who.partition(":")
        key = _key(acct, prof)
        if not key:
            continue
        cleaned = {clean_skin(c): clean_tint(t) for c, t in tints.items()}
        cleaned = {c: t for c, t in cleaned.items() if c and t}
        if cleaned:
            out[key] = cleaned
    return {"v": 1, "migrated": bool(raw.get("migrated")), "profiles": out}


def _write(doc: dict[str, Any]) -> None:
    path = store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps({"v": 1, "migrated": bool(doc.get("migrated")),
                       "profiles": doc.get("profiles") or {}}, indent=2) + "\n"
    tmp = path.with_name(path.name + ".tmp")
    with _LOCK:
        tmp.write_text(text, encoding="utf-8", newline="\n")  # utf-8, no BOM
        tmp.replace(path)


def get(account: str, profile: str, code: str) -> str:
    key, skin = _key(account, profile), clean_skin(code)
    if not key or not skin:
        return ""
    return str((load()["profiles"].get(key) or {}).get(skin) or "")


def all_for(account: str, profile: str) -> dict[str, str]:
    key = _key(account, profile)
    if not key:
        return {}
    return dict(load()["profiles"].get(key) or {})


def set_tint(account: str, profile: str, code: str, tint: str) -> tuple[str, str]:
    """Save or clear this mindset's colorway for one skin. Empty tint drops the override.

    Returns (stored_tint, error). error is set and nothing is written on bad input.
    """
    key = _key(account, profile)
    skin = clean_skin(code)
    if not key:
        return "", "bad mindset"
    if not skin:
        return "", "bad skin"
    raw = "" if tint is None else str(tint).strip().lower()
    if raw in ("", "follow"):
        want = ""
    else:
        want = clean_tint(raw)
        if not want:
            return "", "bad colorway"
    with _LOCK:
        doc = load()
        profiles: dict[str, dict[str, str]] = dict(doc["profiles"])
        mine = dict(profiles.get(key) or {})
        if want:
            mine[skin] = want
        else:
            mine.pop(skin, None)
        if mine:
            profiles[key] = mine
        else:
            profiles.pop(key, None)
        doc["profiles"] = profiles
        # setting a color marks the store as in use; migrate will not clobber it
        if want:
            doc["migrated"] = True
        _write(doc)
    return want, ""


def migrated() -> bool:
    return bool(load().get("migrated"))


def migrate(legacy: dict[str, str], identities: list[tuple[str, str]]) -> dict[str, Any]:
    """On first run, give every existing mindset the color each desk shows today.

    `legacy` is the old origin-wide map {skin_code: tint} from localStorage
    (dsc-tint:<skin>). Identities already holding a tint for that skin are left
    alone. Later calls do not overwrite anyone who has already picked a color.
    """
    seeds: dict[str, str] = {}
    if isinstance(legacy, dict):
        for code, tint in legacy.items():
            skin, t = clean_skin(str(code)), clean_tint(str(tint))
            if skin and t:
                seeds[skin] = t
    people: list[str] = []
    for item in identities or []:
        if not isinstance(item, (list, tuple)) or len(item) < 2:
            continue
        key = _key(str(item[0]), str(item[1]))
        if key and key not in people:
            people.append(key)
    with _LOCK:
        doc = load()
        profiles: dict[str, dict[str, str]] = dict(doc["profiles"])
        seeded = 0
        for key in people:
            mine = dict(profiles.get(key) or {})
            changed = False
            for skin, t in seeds.items():
                if skin not in mine:
                    mine[skin] = t
                    changed = True
                    seeded += 1
            if changed:
                profiles[key] = mine
        doc["profiles"] = profiles
        doc["migrated"] = True
        _write(doc)
    return {"ok": True, "migrated": True, "seeded": seeded, "profiles": len(people)}


def attach(skin: dict[str, Any] | None, account: str, profile: str) -> dict[str, Any] | None:
    """Copy a public skin card and add this mindset's tint ("" if none saved).

    The `tint` key is always present so dsc-load treats the desk as having spoken
    (noteDeskTint) instead of leaving a stale window pick in charge.
    """
    if not skin or not isinstance(skin, dict):
        return skin
    out = dict(skin)
    out["tint"] = get(account, profile, str(out.get("code") or ""))
    return out



_TINTS_LIST = re.compile(r"--dex-tints\s*:\s*([^;}\n]+)")
_TINTS_LABEL = re.compile(r"--dex-tint-label\s*:\s*(\"(?:[^\"]*)\"|'(?:[^']*)'|[^;}\n]+)")


def declared(css: str) -> dict[str, Any]:
    """Read a skin's colorways from its tokens.css text. Never writes the skin file.

    A skin lists them as  :root { --dex-tints: green red amber blue; --dex-tint-label: "Phosphor"; }
    The first name is the default. Empty or unreadable CSS returns empty lists.
    """
    list_out: list[str] = []
    m = _TINTS_LIST.search(css or "")
    if m:
        for part in re.split(r"[\s,]+", m.group(1).strip()):
            t = clean_tint(part)
            if t and t not in list_out:
                list_out.append(t)
    label = ""
    n = _TINTS_LABEL.search(css or "")
    if n:
        label = n.group(1).strip().strip("\"'")
    return {"tints": list_out, "tintLabel": label}


def enrich(skin: dict[str, Any] | None, tokens_css: str = "") -> dict[str, Any] | None:
    """Copy a skin card and add the colorways declared in its tokens.css (if any)."""
    if not skin or not isinstance(skin, dict):
        return skin
    out = dict(skin)
    dec = declared(tokens_css)
    if dec["tints"]:
        out["tints"] = dec["tints"]
        if dec["tintLabel"]:
            out["tintLabel"] = dec["tintLabel"]
    return out
