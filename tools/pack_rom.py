#!/usr/bin/env python3
"""pack_rom.py - Deterministic Cartridge (.rom + .sha256) packer.

Packs a clean git commit of a Pocket ROM repository into a reproducible .rom
(zip) archive and .rom.sha256 sidecar, embedding rom-package.json (rom_format: 1).

Fails closed on:
  - dirty git working tree (including untracked files)
  - any file inside data_paths or matching blocked hygiene patterns
  - symlinks or unsafe paths
  - content-scanner hygiene findings (personal emails, paths, secrets)

Usage:
    python3 pack_rom.py <repo_dir> --out <out_dir> [--version <ver>] [--repo <owner/name>] \
        [--data-path store/ --data-path cache/] [--changelog "..."]
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import posixpath
import re
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any

# Optional clean_export module (set CLEAN_EXPORT_DIR env var or place on PYTHONPATH).
# Falls back to built-in standalone hygiene rules when run outside the export box.
_ce_dir = os.environ.get("CLEAN_EXPORT_DIR", "").strip()
if _ce_dir and _ce_dir not in sys.path:
    sys.path.insert(0, _ce_dir)
try:
    import clean_export as _clean_export  # type: ignore
except ImportError:
    _clean_export = None

FIXED_ZIP_TIME = (2020, 1, 1, 0, 0, 0)
ROM_FORMAT = 1
RESERVED_NAMES = {"rom-package.json", ".rom-installed.json"}
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

_FALLBACK_MAX_SCAN_BYTES = 5 * 1024 * 1024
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
_FALLBACK_SECRET_PATTERNS = [
    (re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"), "private key block"),
    (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}\b"), "GitHub token"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{30,}\b"), "GitHub fine-grained PAT"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{24,}\b"), "API secret key"),
    (re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{16,}\b"), "Slack token"),
    (re.compile(r"(?i)C:\\Users\\theda\\"), "personal Windows user path"),
]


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


def _scan_bytes(data: bytes, rel: str) -> list[tuple[str, int, str]]:
    if _clean_export is not None:
        max_b = getattr(_clean_export, "MAX_SCAN_BYTES", _FALLBACK_MAX_SCAN_BYTES)
        sample = data[:max_b] if len(data) > max_b else data
        text = _clean_export.decode_text(sample)
        if text is None:
            return []
        return list(_clean_export.scan_text(text, rel))
    sample = data[:_FALLBACK_MAX_SCAN_BYTES] if len(data) > _FALLBACK_MAX_SCAN_BYTES else data
    if b"\x00" in sample:
        return []
    try:
        text = sample.decode("utf-8")
    except UnicodeDecodeError:
        return []
    hits: list[tuple[str, int, str]] = []
    for ln, line in enumerate(text.splitlines(), start=1):
        for rx, label in _FALLBACK_SECRET_PATTERNS:
            if rx.search(line):
                hits.append((rel, ln, label))
    return hits


class PackError(RuntimeError):
    """Raised when packing fails closed."""


def _git(repo: Path, *args: str, binary: bool = False) -> bytes | str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise PackError(f"git {' '.join(args)} failed: {err}")
    return proc.stdout if binary else proc.stdout.decode("utf-8", errors="replace")


def normalize_data_paths(raw_paths: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in raw_paths:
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
            prefix = dp_cf
            if rel_cf.startswith(prefix) or rel_cf == prefix.rstrip("/"):
                return dp
        else:
            if rel_cf == dp_cf or rel_cf.startswith(dp_cf + "/"):
                return dp
    return None


def validate_rel_path(rel: str) -> None:
    if not rel or "\x00" in rel or "\\" in rel:
        raise PackError(f"Invalid path in tree: {rel!r}")
    if rel.startswith("/") or re.match(r"^[A-Za-z]:", rel):
        raise PackError(f"Absolute or drive-qualified path rejected: {rel!r}")
    parts = rel.split("/")
    for part in parts:
        if part in ("", ".", ".."):
            raise PackError(f"Unsafe path segment in {rel!r}")


def detect_repo_slug(repo: Path) -> str:
    try:
        url = str(_git(repo, "remote", "get-url", "origin")).strip()
    except PackError:
        return repo.name
    m = re.search(r"github\.com[:/]([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?$", url)
    if m:
        return m.group(1)
    return repo.name


def infer_default_data_paths(manifest: dict[str, Any], rom_id: str) -> list[str]:
    if isinstance(manifest.get("data_paths"), list) and manifest["data_paths"]:
        return normalize_data_paths([str(x) for x in manifest["data_paths"]])
    if rom_id == "elle.evb":
        return ["store/", "cache/"]
    return ["store/", "data/", "cache/"]


def deterministic_zip_info(arcname: str, is_exec: bool = False) -> zipfile.ZipInfo:
    zi = zipfile.ZipInfo(filename=arcname, date_time=FIXED_ZIP_TIME)
    zi.compress_type = zipfile.ZIP_DEFLATED
    zi.create_system = 3  # Unix
    mode = 0o100755 if is_exec else 0o100644
    zi.external_attr = (mode & 0xFFFF) << 16
    return zi


def pack_rom(
    repo_dir: Path,
    out_dir: Path,
    *,
    commit_ref: str = "HEAD",
    version: str | None = None,
    repo_slug: str | None = None,
    data_paths: list[str] | None = None,
    changelog: str | None = None,
    rom_id_override: str | None = None,
) -> dict[str, Any]:
    repo_dir = Path(repo_dir).resolve()
    out_dir = Path(out_dir).resolve()

    if not (repo_dir / ".git").exists():
        raise PackError(f"Not a git repository: {repo_dir}")

    # 1. Fail closed on dirty working tree (including untracked files)
    status = str(_git(repo_dir, "status", "--porcelain", "--untracked-files=all")).strip()
    if status:
        raise PackError(f"Refusing to pack dirty git tree ({repo_dir}):\n{status}")

    # 2. Resolve exact commit SHA and deterministic commit date (UTC)
    commit_sha = str(_git(repo_dir, "rev-parse", f"{commit_ref}^{{commit}}")).strip()
    short_sha = commit_sha[:7]
    env_utc = dict(os.environ)
    env_utc["TZ"] = "UTC"
    date_proc = subprocess.run(
        ["git", "-C", str(repo_dir), "show", "-s", "--format=%cd", "--date=format-local:%Y.%m.%d", commit_sha],
        capture_output=True,
        check=True,
        env=env_utc,
    )
    commit_date = date_proc.stdout.decode("utf-8").strip()

    if not version:
        version = f"{commit_date}-{short_sha}"
    if not repo_slug:
        repo_slug = detect_repo_slug(repo_dir)
    if changelog is None:
        changelog = str(_git(repo_dir, "show", "-s", "--format=%s", commit_sha)).strip()

    # 3. Read all entries directly from the git tree (never from working dir)
    raw_tree = _git(repo_dir, "ls-tree", "-r", "-z", commit_sha, binary=True)
    assert isinstance(raw_tree, bytes)
    tree_entries: list[tuple[str, str, str]] = []  # (mode, oid, relpath)
    for rec in raw_tree.split(b"\x00"):
        if not rec:
            continue
        meta, path_b = rec.split(b"\t", 1)
        parts = meta.decode("ascii").split(" ")
        mode, kind, oid = parts[0], parts[1], parts[2]
        rel = path_b.decode("utf-8")
        if mode == "120000":
            raise PackError(f"Symlink in git tree rejected: {rel}")
        if kind != "blob":
            raise PackError(f"Non-blob entry ({kind}) in git tree rejected: {rel}")
        validate_rel_path(rel)
        tree_entries.append((mode, oid, rel))

    tree_entries.sort(key=lambda item: item[2])
    by_path = {rel: (mode, oid) for mode, oid, rel in tree_entries}

    if "rom.manifest" not in by_path:
        raise PackError("Repository commit is missing rom.manifest at root")

    # 4. Parse rom.manifest
    raw_manifest = _git(repo_dir, "cat-file", "blob", by_path["rom.manifest"][1], binary=True)
    assert isinstance(raw_manifest, bytes)
    try:
        manifest_obj = json.loads(raw_manifest.decode("utf-8-sig"))
    except ValueError as exc:
        raise PackError(f"Invalid JSON in rom.manifest: {exc}") from exc
    if not isinstance(manifest_obj, dict):
        raise PackError("rom.manifest must be a JSON object")

    rom_id = str(rom_id_override or manifest_obj.get("sku") or manifest_obj.get("id") or "").strip()
    if not rom_id or not ID_RE.fullmatch(rom_id):
        raise PackError(f"Invalid or missing ROM id/sku in rom.manifest: {rom_id!r}")

    eff_data_paths = normalize_data_paths(data_paths) if data_paths else infer_default_data_paths(manifest_obj, rom_id)

    # Enrich packaged rom.manifest deterministically (without touching repo on disk)
    packaged_manifest = dict(manifest_obj)
    packaged_manifest["rom_format"] = ROM_FORMAT
    packaged_manifest["version"] = version
    packaged_manifest["repo"] = repo_slug
    packaged_manifest_bytes = (json.dumps(packaged_manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8")

    # 5. Hygiene & data_paths gate (fail closed)
    payloads: list[tuple[str, bytes, bool]] = []  # (rel, data, is_exec)
    hygiene_findings: list[tuple[str, int, str]] = []

    for mode, oid, rel in tree_entries:
        if rel in RESERVED_NAMES:
            raise PackError(f"Reserved package file must not be tracked in repo: {rel}")

        # Fail closed if any tracked file sits inside data_paths
        dp_hit = is_under_data_paths(rel, eff_data_paths)
        if dp_hit is not None:
            raise PackError(f"Tracked file {rel!r} falls inside data_paths ({dp_hit!r}); refusing to pack")

        # Check blocked dirs and file names/globs
        parts = rel.split("/")
        for dname in parts[:-1]:
            reason = _blocked_dir_reason(dname)
            if reason:
                raise PackError(f"Tracked file {rel!r} failed hygiene gate: {reason}")
        fname_reason = _blocked_file_reason(parts[-1])
        if fname_reason:
            raise PackError(f"Tracked file {rel!r} failed hygiene gate: {fname_reason}")

        if rel == "rom.manifest":
            data = packaged_manifest_bytes
        else:
            blob = _git(repo_dir, "cat-file", "blob", oid, binary=True)
            assert isinstance(blob, bytes)
            data = blob

        hygiene_findings.extend(_scan_bytes(data, rel))

        is_exec = mode == "100755"
        payloads.append((rel, data, is_exec))

    if hygiene_findings:
        lines = [f"  {lbl}:{ln}: {rule}" for lbl, ln, rule in hygiene_findings[:25]]
        raise PackError("Hygiene content scan failed (fail-closed):\n" + "\n".join(lines))

    # 6. Build files SHA256 map and rom-package.json
    files_map: dict[str, str] = {}
    for rel, data, _ in payloads:
        files_map[rel] = hashlib.sha256(data).hexdigest()

    package_meta = {
        "rom_format": ROM_FORMAT,
        "id": rom_id,
        "repo": repo_slug,
        "version": version,
        "commit": commit_sha,
        "data_paths": eff_data_paths,
        "files": files_map,
        "changelog": changelog,
    }
    package_meta_bytes = (json.dumps(package_meta, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")

    # Combine all entries and sort deterministically
    all_entries: list[tuple[str, bytes, bool]] = list(payloads) + [("rom-package.json", package_meta_bytes, False)]
    all_entries.sort(key=lambda item: item[0])

    # 7. Write deterministic .rom and .rom.sha256 atomically
    out_dir.mkdir(parents=True, exist_ok=True)
    slug = repo_slug.split("/")[-1]
    rom_name = f"{slug}-{version}.rom"
    rom_path = out_dir / rom_name
    sha_path = out_dir / f"{rom_name}.sha256"
    tmp_rom = out_dir / f".{rom_name}.tmp.{os.getpid()}"
    tmp_sha = out_dir / f".{rom_name}.sha256.tmp.{os.getpid()}"

    try:
        with zipfile.ZipFile(tmp_rom, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
            for arcname, data, is_exec in all_entries:
                zi = deterministic_zip_info(arcname, is_exec=is_exec)
                zf.writestr(zi, data)
        rom_bytes = tmp_rom.read_bytes()
        rom_sha256 = hashlib.sha256(rom_bytes).hexdigest()
        tmp_sha.write_text(f"{rom_sha256}  {rom_name}\n", encoding="utf-8", newline="\n")
        os.replace(tmp_rom, rom_path)
        os.replace(tmp_sha, sha_path)
    finally:
        for t in (tmp_rom, tmp_sha):
            if t.exists():
                try:
                    t.unlink()
                except OSError:
                    pass

    return {
        "ok": True,
        "id": rom_id,
        "repo": repo_slug,
        "version": version,
        "commit": commit_sha,
        "rom_path": str(rom_path),
        "sha256_path": str(sha_path),
        "sha256": rom_sha256,
        "file_count": len(files_map),
        "size_bytes": len(rom_bytes),
        "data_paths": eff_data_paths,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Deterministic Pocket ROM (.rom) packer")
    ap.add_argument("repo_dir", help="Path to clean git repository of the ROM")
    ap.add_argument("--out", required=True, help="Output directory for .rom and .sha256")
    ap.add_argument("--commit", default="HEAD", help="Git ref/commit to pack (default: HEAD)")
    ap.add_argument("--version", default=None, help="Version string (default: YYYY.MM.DD-<short7>)")
    ap.add_argument("--repo", dest="repo_slug", default=None, help="Repo slug e.g. meandgrok/ems-voynich-bench")
    ap.add_argument("--id", dest="rom_id", default=None, help="Override ROM id/sku")
    ap.add_argument("--data-path", action="append", default=[], help="Data path (repeatable, e.g. --data-path store/)")
    ap.add_argument("--changelog", default=None, help="Plain-English changelog string")
    args = ap.parse_args(argv)

    try:
        res = pack_rom(
            Path(args.repo_dir),
            Path(args.out),
            commit_ref=args.commit,
            version=args.version,
            repo_slug=args.repo_slug,
            data_paths=args.data_path or None,
            changelog=args.changelog,
            rom_id_override=args.rom_id,
        )
    except PackError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
