"""Skin install accepts the official .dsc pack shapes.

Covers three cases the installer used to reject:
  1. roms/_all.css (skin-wide extras every rom wears)
  2. inline data:image/... URIs in CSS (remote http(s):// and // URLs stay blocked)
  3. font license text files (fonts/*.txt, LICENSE*, OFL*)

Run: python -m unittest discover -s rom-surface/tests -p "test_skin_install_packs.py"
"""
from __future__ import annotations

import importlib.util
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "rom-launcher" / "prod" / "launch_sys" / "server.py"
spec = importlib.util.spec_from_file_location("launch_server_skin_install_test", SRC)
L = importlib.util.module_from_spec(spec)
spec.loader.exec_module(L)

MANIFEST = {"code": "abc.tst", "name": "TEST_PACK", "version": 1, "scheme": "light"}
SVG = "url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 4 4'%3E%3C/svg%3E\")"


def make_pack(folder: Path, extra: dict[str, bytes] | None = None, tokens: str = ":root { --dex-bg: #fff; }\n") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "dsc.manifest").write_text(json.dumps(MANIFEST), encoding="utf-8")
    (folder / "tokens.css").write_text(tokens, encoding="utf-8")
    for rel, data in (extra or {}).items():
        p = folder / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    return folder


def zip_pack(folder: Path, out: Path) -> Path:
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(folder.rglob("*")):
            if f.is_file():
                zf.write(f, f.relative_to(folder).as_posix())
    return out


class SkinInstallPacks(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="skin-install-")
        self.base = Path(self.tmp.name)
        self.old_env = os.environ.get("DECK_HOST_SKINS")
        os.environ["DECK_HOST_SKINS"] = str(self.base / "installed")

    def tearDown(self) -> None:
        if self.old_env is None:
            os.environ.pop("DECK_HOST_SKINS", None)
        else:
            os.environ["DECK_HOST_SKINS"] = self.old_env
        self.tmp.cleanup()

    def test_roms_all_css_allowed(self) -> None:
        pack = make_pack(self.base / "a", {"roms/_all.css": b":root { --dex-ink: #111; }\n",
                                          "roms/cc.dbx.css": b""})
        self.assertEqual(L._skin_check(pack), "")
        bad = make_pack(self.base / "a2", {"roms/not a code.css": b""})
        self.assertIn("roms/", L._skin_check(bad))

    def test_inline_data_image_allowed_remote_blocked(self) -> None:
        pack = make_pack(self.base / "b", tokens=":root { --star: " + SVG + "; }\n")
        self.assertEqual(L._skin_check(pack), "")
        for bad_css in (
            ':root { background: url("https://example.com/x.png"); }\n',
            ':root { background: url(http://example.com/x.png); }\n',
            ':root { background: url(//example.com/x.png); }\n',
            ':root { background: url("data:text/html,<b>x</b>"); }\n',
            '@import "other.css";\n',
        ):
            bad = make_pack(self.base / "b_bad", tokens=bad_css)
            self.assertIn("reaches outside", L._skin_check(bad), bad_css)

    def test_font_license_text_allowed(self) -> None:
        pack = make_pack(self.base / "c", {
            "fonts/Demo-Regular.woff2": b"wOF2",
            "fonts/OFL-Demo.txt": b"SIL Open Font License",
            "fonts/notes.txt": b"font notes",
            "LICENSE.txt": b"license",
        })
        self.assertEqual(L._skin_check(pack), "")
        bad = make_pack(self.base / "c2", {"readme.txt": b"nope"})
        self.assertIn("not allowed", L._skin_check(bad))
        bad2 = make_pack(self.base / "c3", {"fonts/script.js": b""})
        self.assertIn("not allowed", L._skin_check(bad2))

    def test_install_full_pack_shape(self) -> None:
        pack = make_pack(self.base / "d", {
            "roms/_all.css": b":root { --dex-ink: #111; }\n",
            "fonts/Demo-Regular.woff2": b"wOF2",
            "fonts/OFL-Demo.txt": b"SIL Open Font License",
        }, tokens=":root { --star: " + SVG + "; }\n")
        res = L.install_skin(zip_pack(pack, self.base / "TEST_PACK.dsc"))
        self.assertTrue(res.get("ok"), res)
        dest = self.base / "installed" / "TEST_PACK.dsc"
        self.assertTrue((dest / "roms" / "_all.css").is_file())
        self.assertTrue((dest / "fonts" / "OFL-Demo.txt").is_file())


if __name__ == "__main__":
    unittest.main()
