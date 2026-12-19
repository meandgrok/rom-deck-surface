#!/usr/bin/env python3
"""Unit tests for deskstyle.py: the sanitizer, rendering, per-profile files and guest policy.
Scratch folders only; never touches her real data/styles."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import deskstyle as D  # noqa: E402


class Sanitizer(unittest.TestCase):
    def ok(self, text):
        tok, err = D.sanitize(text)
        return tok, err

    def test_keeps_whitelisted_colors(self):
        tok, err = self.ok(":root { --srf-accent: #FF00AA; --srf-text: rgb(10, 20, 30); --srf-muted: hsl(200, 10%, 60%); --srf-desk-bg: navy; }")
        self.assertEqual(err, [])
        self.assertEqual(tok, {"--srf-accent": "#ff00aa", "--srf-text": "rgb(10, 20, 30)",
                               "--srf-muted": "hsl(200, 10%, 60%)", "--srf-desk-bg": "navy"})

    def test_alpha_colors(self):
        tok, err = self.ok(":root{--srf-selection: rgba(1,2,3,.5); --srf-frame: #11223380; --srf-focus: rgb(1 2 3 / 40%)}")
        self.assertEqual(err, [])
        self.assertEqual(tok["--srf-selection"], "rgba(1, 2, 3, 0.5)")
        self.assertEqual(tok["--srf-frame"], "#11223380")
        self.assertEqual(tok["--srf-focus"], "rgba(1, 2, 3, 40%)")

    def test_rejects_unknown_and_positions(self):
        tok, err = self.ok(":root {\n  left: 10px;\n  --srf-win-x: 40px;\n  --srf-accent: #123;\n  width: 100px;\n}")
        self.assertEqual(tok, {"--srf-accent": "#123"})
        self.assertEqual([e["line"] for e in err], [2, 3, 5])

    def test_strips_dangerous_values(self):
        bad = ["url(http://x/a.png)", "url(data:image/png;base64,AAAA)", "expression(alert(1))", "javascript:alert(1)",
               "var(--x)", "calc(1px + 2px)", "red !important", "</style><script>", "\\66 ff"]
        for v in bad:
            tok, err = self.ok(":root { --srf-accent: " + v + " }")
            self.assertNotIn("--srf-accent", tok, v)
            self.assertTrue(err, v)

    def test_breakout_is_just_another_ignored_block(self):
        tok, err = self.ok(":root { --srf-accent: #fff;}body{color:red} }")
        self.assertEqual(tok, {"--srf-accent": "#fff"})
        self.assertEqual(len(err), 2)  # body{} and the stray }

    def test_strips_imports_and_other_selectors(self):
        text = "@import url(x.css);\nbody { --srf-accent: red; }\n.srf-win { left: 0 }\n@media screen { :root { --srf-text: red } }\n:root { --srf-muted: #999; }"
        tok, err = self.ok(text)
        self.assertEqual(tok, {"--srf-muted": "#999"})
        self.assertEqual([e["line"] for e in err], [1, 2, 3, 4])

    def test_bad_line_never_poisons_the_rest(self):
        tok, err = self.ok(":root {\n  --srf-accent: notacolor;\n  --srf-text: #eee;\n  --srf-font: Wingdings;\n  --srf-font: georgia;\n}")
        self.assertEqual(tok, {"--srf-text": "#eee", "--srf-font": "Georgia"})
        self.assertEqual([e["line"] for e in err], [2, 4])

    def test_ranges(self):
        tok, err = self.ok(":root{--srf-radius: 6; --srf-frame-radius: 99px; --srf-bg-opacity: 40%; --srf-bg-size: 2px; --srf-bg-angle: 135deg; --srf-bg-weight: 1.5px}")
        self.assertEqual(tok["--srf-radius"], "6px")
        self.assertEqual(tok["--srf-bg-opacity"], "0.4")
        self.assertEqual(tok["--srf-bg-angle"], "135deg")
        self.assertEqual(tok["--srf-bg-weight"], "1.5px")
        self.assertNotIn("--srf-frame-radius", tok)
        self.assertNotIn("--srf-bg-size", tok)
        self.assertEqual(len(err), 2)

    def test_background_types(self):
        for t in D.BG_TYPES:
            self.assertEqual(self.ok(":root{--srf-bg-type:%s}" % t)[0], {"--srf-bg-type": t})
        self.assertTrue(self.ok(":root{--srf-bg-type: image}")[1])

    def test_gradient_grammar(self):
        tok, err = self.ok(":root { --srf-bg-gradient: linear-gradient(120deg, #111 0%, hsl(200, 50%, 40%) 50%, navy 100%); }")
        self.assertEqual(err, [])
        self.assertEqual(tok, {"--srf-bg-type": "gradient", "--srf-bg-shape": "linear", "--srf-bg-angle": "120deg",
                               "--srf-bg-stop-1": "#111", "--srf-bg-stop-2": "hsl(200, 50%, 40%)", "--srf-bg-stop-3": "navy"})
        tok, err = self.ok(":root { --srf-bg-gradient: radial-gradient(circle, #000, #fff); }")
        self.assertEqual(tok["--srf-bg-shape"], "radial")
        for bad in ("linear-gradient(#000)", "linear-gradient(#1, #2, #3, #4)", "conic-gradient(red, blue)",
                    "linear-gradient(red, url(x))", "repeating-linear-gradient(red, blue)"):
            self.assertTrue(self.ok(":root{--srf-bg-gradient:%s}" % bad)[1], bad)

    def test_comments_keep_line_numbers(self):
        tok, err = self.ok("/* one\n two */\n:root {\n  --srf-text: nope;\n}")
        self.assertEqual(err[0]["line"], 4)

    def test_size_cap_and_non_text(self):
        self.assertTrue(D.sanitize("a" * (D.MAX_TEXT + 1))[1])
        self.assertTrue(D.sanitize(None)[1])
        self.assertTrue(D.sanitize({"x": 1})[1])

    def test_render_is_clean_and_reparses(self):
        tok, _ = self.ok(":root{--srf-bg-type:dots;--srf-accent:#abc;--srf-font:consolas}")
        text = D.render(tok, "Rose<script>")
        self.assertNotIn("<", text)
        self.assertEqual(D.sanitize(text), (tok, []))
        self.assertLess(text.index("--srf-accent"), text.index("/* background"))
        self.assertGreater(text.index("--srf-bg-type"), text.index("/* background"))
        self.assertEqual(D.css_values(tok)["--srf-font"], D.FONTS["Consolas"])

    def test_every_token_is_design_only(self):
        for name, kind, _, _ in D.TOKENS:
            self.assertTrue(name.startswith("--srf-"))
            self.assertIn(kind, ("color", "radius", "font", "opacity", "length", "weight", "angle", "bgtype", "shape"))
            for word in ("left", "top", "width", "height", "pos", "-x", "-y", "margin", "padding", "zoom"):
                self.assertNotIn(word, name.replace("--srf-", "").split("-") if word.isalpha() else name, name)


class Files(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        D.configure(Path(self.tmp.name) / "data")

    def tearDown(self):
        self.tmp.cleanup()

    def test_per_profile_save_load_reset(self):
        a, _, _ = D.save("host", ":root{--srf-accent:#111}", "Studio")
        b, _, _ = D.save("demo-host", ":root{--srf-accent:#222; --srf-bg-type: checker}", "Demo desk")
        self.assertEqual(D.load("host"), {"--srf-accent": "#111"})
        self.assertEqual(D.load("demo-host"), b)
        self.assertEqual(D.load("someone-else"), {})
        p = D.style_path("host")
        raw = p.read_bytes()
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"), "no BOM")
        self.assertNotIn(b"\r\n", raw)
        D.reset("host")
        self.assertFalse(p.exists())
        self.assertEqual(D.load("demo-host"), b)
        self.assertEqual(list(p.parent.glob("*.bak")) + list(p.parent.glob("*.tmp")), [])

    def test_save_drops_bad_lines_and_empty_deletes(self):
        tok, err, text = D.save("host", ":root{--srf-accent:#111; left:1px}\nbody{}")
        self.assertEqual(tok, {"--srf-accent": "#111"})
        self.assertEqual(len(err), 2)
        on_disk = D.style_path("host").read_text(encoding="utf-8")
        self.assertEqual(on_disk, text)
        self.assertNotIn("left", on_disk)
        D.save("host", "/* nothing */")
        self.assertFalse(D.style_path("host").exists())

    def test_hand_edited_file_is_rechecked_on_read(self):
        p = D.style_path("host")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(":root{--srf-accent:#123; --srf-text: url(x)}\nbody{background:red}", encoding="utf-8")
        self.assertEqual(D.load("host"), {"--srf-accent": "#123"})

    def test_profile_names_cannot_escape(self):
        for evil in ("../../x", "..\\..\\x", "a/b", "C:\\x", ""):
            p = D.style_path(evil).resolve()
            self.assertEqual(p.parent, (Path(self.tmp.name) / "data" / "styles").resolve(), evil)

    def test_guest_policy_default_allowed(self):
        self.assertTrue(D.guest_allowed("qa-guest"))
        D.set_guest_allowed("qa-guest", False)
        self.assertFalse(D.guest_allowed("qa-guest"))
        self.assertTrue(D.guest_allowed("other"))
        D.set_guest_allowed("qa-guest", True)
        self.assertTrue(D.guest_allowed("qa-guest"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
