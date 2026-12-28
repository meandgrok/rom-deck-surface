"""Disk-persisted session logs for Mira Terminal (Rosewood OS).

Each browser session writes its timestamped changelog entries to
<DATA>/mira-sessions/<session_id>.json so earlier sessions remain
browsable inside Mira Terminal after reloads and restarts.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any

SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,64}$")
MAX_ENTRIES_PER_SESSION = 500
MAX_SESSIONS = 60
VALID_KINDS = {"info", "success", "warn", "error", "busy", "rec"}


def sessions_dir(data_dir: Path) -> Path:
    d = Path(data_dir) / "mira-sessions"
    d.mkdir(parents=True, exist_ok=True)
    return d


def valid_session_id(session_id: Any) -> str:
    s = str(session_id or "").strip()
    return s if SESSION_ID_RE.match(s) else ""


def _clean_text(val: Any, limit: int = 280) -> str:
    return re.sub(r"\s+", " ", str("" if val is None else val)).strip()[:limit]


def _normalize_entry(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    msg = _clean_text(raw.get("message"), 280)
    if not msg:
        return None
    try:
        at = int(raw.get("at") or int(time.time() * 1000))
    except (TypeError, ValueError):
        at = int(time.time() * 1000)
    kind = str(raw.get("kind") or "info").strip().lower()
    if kind not in VALID_KINDS:
        kind = "info"
    source = _clean_text(raw.get("source") or "Rosewood OS", 48) or "Rosewood OS"
    etype = _clean_text(raw.get("type") or "action", 24) or "action"
    return {"at": at, "message": msg, "source": source, "kind": kind, "type": etype}


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    tmp = path.with_suffix(f".tmp.{os.getpid()}.{time.time_ns()}")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, path)


def _prune_old_sessions(sdir: Path) -> None:
    files = sorted(
        (p for p in sdir.glob("*.json") if p.is_file()),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for old in files[MAX_SESSIONS:]:
        try:
            old.unlink()
        except OSError:
            pass


def read_session(data_dir: Path, session_id: str) -> dict[str, Any] | None:
    sid = valid_session_id(session_id)
    if not sid:
        return None
    path = sessions_dir(data_dir) / f"{sid}.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    entries = data.get("entries")
    if not isinstance(entries, list):
        entries = []
    return {
        "id": sid,
        "started_at": int(data.get("started_at") or 0),
        "updated_at": int(data.get("updated_at") or 0),
        "entries": entries,
    }


def append_entries(
    data_dir: Path,
    session_id: str,
    raw_entries: list[Any],
    started_at: int | None = None,
) -> tuple[int, dict[str, Any]]:
    sid = valid_session_id(session_id)
    if not sid:
        return 400, {"ok": False, "error": "invalid session id"}
    cleaned = [e for e in (_normalize_entry(r) for r in (raw_entries or [])) if e]
    if not cleaned:
        return 400, {"ok": False, "error": "no valid entries"}
    sdir = sessions_dir(data_dir)
    path = sdir / f"{sid}.json"
    existing = read_session(data_dir, sid)
    now_ms = int(time.time() * 1000)
    if existing:
        entries = list(existing["entries"])
        s_start = existing["started_at"] or (int(started_at) if started_at else cleaned[0]["at"])
    else:
        entries = []
        s_start = int(started_at) if started_at else cleaned[0]["at"]
    for item in cleaned:
        if entries:
            last = entries[-1]
            if (
                last.get("message") == item["message"]
                and last.get("source") == item["source"]
                and abs(int(item["at"]) - int(last.get("at") or 0)) < 1500
            ):
                continue
        entries.append(item)
    if len(entries) > MAX_ENTRIES_PER_SESSION:
        entries = entries[-MAX_ENTRIES_PER_SESSION:]
    updated_at = max(now_ms, int(entries[-1]["at"]) if entries else now_ms)
    payload = {
        "id": sid,
        "started_at": s_start,
        "updated_at": updated_at,
        "entries": entries,
    }
    _atomic_write_json(path, payload)
    _prune_old_sessions(sdir)
    return 200, {"ok": True, "id": sid, "count": len(entries), "updated_at": updated_at}


def list_sessions(data_dir: Path, limit: int = 40) -> list[dict[str, Any]]:
    sdir = sessions_dir(data_dir)
    out: list[dict[str, Any]] = []
    for path in sdir.glob("*.json"):
        if not path.is_file():
            continue
        sid = valid_session_id(path.stem)
        if not sid:
            continue
        sess = read_session(data_dir, sid)
        if not sess or not sess["entries"]:
            continue
        entries = sess["entries"]
        last = entries[-1]
        out.append({
            "id": sid,
            "started_at": sess["started_at"] or int(entries[0].get("at") or 0),
            "updated_at": sess["updated_at"] or int(last.get("at") or 0),
            "count": len(entries),
            "preview": _clean_text(last.get("message"), 96),
            "last_source": _clean_text(last.get("source") or "Rosewood OS", 48),
        })
    out.sort(key=lambda x: (x["updated_at"], x["started_at"], x["id"]), reverse=True)
    return out[: max(1, min(int(limit or 40), MAX_SESSIONS))]
