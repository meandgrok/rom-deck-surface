#!/usr/bin/env python3
"""Read-only CLR CAT favorites helper used by Surface /api/colorpick/favorites.

Scratch files only — never her real safe_box/favorites.json.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import colorpick_favs as F  # noqa: E402


class Favs(unittest.TestCase):
    def test_missing_file_is_empty(self):
        doc = F.read_clr_favorites(Path(tempfile.mkdtemp()) / "nope.json")
        self.assertEqual(doc["colors"], [])
        self.assertEqual(doc["schema"], "dcc-clr-favorites.v1")

    def test_reads_scratch_doc(self):
        folder = Path(tempfile.mkdtemp())
        path = folder / "favorites.json"
        path.write_text(json.dumps({
            "schema": "dcc-clr-favorites.v1",
            "sku": "CO.DCC-002-CLR",
            "colors": [{"id": "ab", "name": "Test", "hex": "#AABBCC", "r": 170, "g": 187, "b": 204, "a": 1, "tags": []}],
        }) + "\n", encoding="utf-8")
        doc = F.read_clr_favorites(path)
        self.assertEqual(len(doc["colors"]), 1)
        self.assertEqual(doc["colors"][0]["hex"], "#AABBCC")

    def test_bad_json_is_empty(self):
        path = Path(tempfile.mkdtemp()) / "favorites.json"
        path.write_text("{nope", encoding="utf-8")
        self.assertEqual(F.read_clr_favorites(path)["colors"], [])


if __name__ == "__main__":
    unittest.main()
