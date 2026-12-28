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


    def test_mira_polish_sweep(self) -> None:
        idx = (ROM / "index.html").read_text(encoding="utf-8")
        ui_js = (ROM / "rosewood-ui.js").read_text(encoding="utf-8")
        ui_css = (ROM / "rosewood-ui.css").read_text(encoding="utf-8")
        app_js = (ROM / "app.js").read_text(encoding="utf-8")
        app_css = (ROM / "app.css").read_text(encoding="utf-8")

        # Backwards-K SVG sigil in dock button and Mira Terminal JS
        self.assertIn('M16.5 4.5v15', idx)
        self.assertIn('M16.5 4.5v15', ui_js)
        self.assertNotIn('m5 7.5 5 4.5-5 4.5', idx)
        self.assertNotIn('m5 7.5 5 4.5-5 4.5', ui_js)

        # Host listens for rosewood:toast postMessage from seated ROMs
        self.assertIn('d.type === "rosewood:toast"', app_js)

        # Mira Terminal default position clear of Start Menu (bottom-right) and normal stacking below dock/Start Menu
        self.assertIn("right: 22px; left: auto; bottom: 72px; z-index: 2;", ui_css)
        self.assertIn("z-index: 10000;", app_css)
        self.assertIn("rw-term-rz-se", ui_css)

        # Persisted Mira session history UI and endpoint wiring
        self.assertIn("/api/mira/sessions/append", ui_js)
        self.assertIn("/api/mira/sessions", ui_js)

        # Start Menu Store badge + Start dot synced
        self.assertIn("dockStoreBadge", app_js)
        self.assertIn("dockStartDot", app_js)


if __name__ == "__main__":
    unittest.main()
