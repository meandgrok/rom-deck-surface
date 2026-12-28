"""Tests for disk-persisted Mira Terminal session logs."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
import sys

SURFACE = Path(__file__).resolve().parents[1]
if str(SURFACE) not in sys.path:
    sys.path.insert(0, str(SURFACE))

import mira_sessions


class MiraSessionsTest(unittest.TestCase):
    def test_append_list_and_read_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            code, res = mira_sessions.append_entries(
                data,
                "2026-12-28_120000_abcd",
                [
                    {"at": 1700000001000, "message": "Saved notes.rosedoc", "source": "roseDOC", "kind": "success", "type": "toast"},
                    {"at": 1700000005000, "message": "Renamed cell", "source": "roseCELL", "kind": "info", "type": "toast"},
                ],
                started_at=1700000000000,
            )
            self.assertEqual(code, 200)
            self.assertTrue(res["ok"])
            self.assertEqual(res["count"], 2)

            # Duplicate within 1.5s is deduped
            code2, res2 = mira_sessions.append_entries(
                data,
                "2026-12-28_120000_abcd",
                [{"at": 1700000005500, "message": "Renamed cell", "source": "roseCELL", "kind": "info", "type": "toast"}],
            )
            self.assertEqual(code2, 200)
            self.assertEqual(res2["count"], 2)

            # Second newer session sorts first
            mira_sessions.append_entries(
                data,
                "2026-12-28_130000_ef01",
                [{"at": 1700000090000, "message": "Updated SPOT", "source": "callSPOT", "kind": "success", "type": "toast"}],
                started_at=1700000080000,
            )
            listed = mira_sessions.list_sessions(data)
            self.assertEqual([s["id"] for s in listed], ["2026-12-28_130000_ef01", "2026-12-28_120000_abcd"])
            self.assertEqual(listed[0]["preview"], "Updated SPOT")
            self.assertEqual(listed[1]["count"], 2)

            sess = mira_sessions.read_session(data, "2026-12-28_120000_abcd")
            self.assertIsNotNone(sess)
            self.assertEqual(len(sess["entries"]), 2)
            self.assertEqual(sess["entries"][0]["source"], "roseDOC")

    def test_rejects_bad_session_ids(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            for bad in ("", "../escape", "a/b", "abc", "bad id!"):
                code, res = mira_sessions.append_entries(data, bad, [{"message": "hi"}])
                self.assertEqual(code, 400)
                self.assertFalse(res["ok"])
                self.assertIsNone(mira_sessions.read_session(data, bad))


if __name__ == "__main__":
    unittest.main()
