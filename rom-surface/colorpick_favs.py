"""Read-only view of CLR CAT filed colors (dcc-clr-favorites.v1).

Used by Surface GET /api/colorpick/favorites so the desk-style picker
can show Saved swatches even when CLR CAT is not running. Never writes.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

SCHEMA = "dcc-clr-favorites.v1"
SKU = "CO.DCC-002-CLR"


def default_path(here: Path | None = None) -> Path:
    env = os.environ.get("SURFACE_CLR_FAVS", "").strip()
    if env:
        return Path(os.path.expandvars(os.path.expanduser(env)))
    # rom-surface -> ROM_DECK -> Maker_CC / CLR-CAT / prod / safe_box / favorites.json
    root = (here or Path(__file__).resolve().parent).resolve()
    return root.parents[1] / "CLR-CAT" / "prod" / "safe_box" / "favorites.json"


def empty_doc() -> dict[str, Any]:
    return {"schema": SCHEMA, "sku": SKU, "colors": []}


def read_clr_favorites(path: Path | None = None) -> dict[str, Any]:
    """Return a favorites document. Missing or unreadable files yield an empty list."""
    p = Path(path) if path is not None else default_path()
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return empty_doc()
    if not isinstance(doc, dict):
        return empty_doc()
    colors = doc.get("colors")
    if not isinstance(colors, list):
        colors = []
    return {
        "schema": SCHEMA,
        "sku": str(doc.get("sku") or SKU),
        "colors": colors,
    }
