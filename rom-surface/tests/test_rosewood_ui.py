"""Rosewood OS chrome: no native tooltips or dialogs, locked CTA tokens in both core skins."""
import re
import unittest
from pathlib import Path

SURFACE = Path(__file__).resolve().parents[1]
ROM = SURFACE / "rom"
SKINS = SURFACE.parent / "skins"


class RosewoodUi(unittest.TestCase):
    def test_no_native_tooltips_or_dialogs(self) -> None:
        for f in [ROM / "index.html", *ROM.glob("*.js")]:
            src = f.read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"<[a-z]+[^>]*\stitle=\"", src), f.name)
            code = "\n".join(ln for ln in src.splitlines() if not ln.strip().startswith(("//", "*", "/*")))
            self.assertIsNone(re.search(r"(?<![\w.])(?:window\.)?(?:alert|confirm|prompt)\(", code), f.name)

    def test_locked_cta_tokens(self) -> None:
        want = {
            "DEX_DARK": ("linear-gradient(180deg, rgba(201, 165, 102, 0.34) 0%, rgba(164, 130, 74, 0.22) 100%)", "#F5E6C8"),
            "DEX_LIGHT": ("linear-gradient(180deg, #7C6238 0%, #6F5732 100%)", "#FAF6EE"),
        }
        for skin, (bg, ink) in want.items():
            css = (SKINS / f"{skin}.dsc" / "tokens.css").read_text(encoding="utf-8")
            self.assertIn(f"--dex-role-cta-bg: {bg};", css)
            self.assertIn(f"--dex-role-cta-ink: {ink};", css)
            for k in ("bg-hover", "border", "inset"):
                self.assertIn(f"--dex-role-cta-{k}:", css)
            self.assertIn("--dex-role-toast:", css)


if __name__ == "__main__":
    unittest.main()
