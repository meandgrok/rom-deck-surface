"""grokCHAT opening-page setting, retained window, and desk empty state."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "rom-surface"))

import grokchat_settings
import test_host_batch_ui as _fixture

_Base = _fixture.DesktopBatch
del _fixture

CHAT = "https://grok.com/bot/example-bot"
INVALID = [
    "http://grok.com/", "https://example.com/", "https://grok.com.example.com/",
    "https://example.com/grok.com", "https://user@grok.com/", "https://grok.com:8443/",
    "javascript:alert(1)", "file:///tmp/a", "//grok.com/", "https://grok.com\\@example.com/",
    "https://grok.com/a b", 42, None,
]


class StoredSetting(unittest.TestCase):
    def test_default_and_invalid_saved_values(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            self.assertEqual(grokchat_settings.read(d)["effective"], "https://grok.com/")
            for value in INVALID:
                with self.subTest(value=value):
                    grokchat_settings.path_for(d).write_text(json.dumps({"url": value}))
                    self.assertEqual(grokchat_settings.read(d)["effective"], "https://grok.com/")
            grokchat_settings.path_for(d).write_text("not json")
            self.assertEqual(grokchat_settings.read(d)["url"], "")
            self.assertEqual(grokchat_settings.write(d, CHAT)[0], 200)
            self.assertEqual(grokchat_settings.read(d)["url"], CHAT)


class GrokChatStart(_Base):
    def setUp(self):
        super().setUp()
        self.http("/api/settings/grokchat", {"url": ""})
        self.addCleanup(lambda: self.http("/api/settings/grokchat", {"url": ""}))

    def cli(self, *args):
        r = subprocess.run([sys.executable, str(self.host / "tools" / "drive.py"), "--json",
                            "--url", self.base, "--as", "Test", *args],
                           capture_output=True, text=True, timeout=20,
                           env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        return r.returncode, json.loads(r.stdout)

    def open_grok(self):
        self.page.locator("#dockGrok").click()
        self.wait(lambda: "cc.grk" in self.windows(), "grokCHAT")

    def url(self, wid="cc.grk"):
        return self.page.evaluate("(id) => RosewoodDesk.wins[id] && RosewoodDesk.wins[id].pageUrl", wid)

    def close(self, wid="cc.grk"):
        self.page.locator(f'.rws-win[data-rom="{wid}"] .rw-win-ctrl[data-act="close"]').click()
        self.wait(lambda: wid not in self.windows(), "window closed")

    def settings(self):
        self.page.locator('[data-act="settings"]').first.evaluate("e => e.click()")
        self.page.locator("#settings").wait_for(state="visible")

    def test_default_and_last_page_preserved(self):
        self.desk()
        self.assertEqual(self.http("/api/settings/grokchat")[1]["effective"], "https://grok.com/")
        self.open_grok()
        self.assertEqual(self.url(), "https://grok.com/")
        self.desk({"cc.grk": {"x": 20, "y": 20, "w": 560, "h": 600, "open": True,
                              "url": "https://grok.com/previous"}})
        self.wait(lambda: self.url() == "https://grok.com/previous", "previous page")

    def test_save_validate_persist_and_reset_in_settings(self):
        self.desk()
        self.settings()
        field = self.page.locator("#setGrokStart")
        self.assertEqual(field.input_value(), "")
        field.fill("https://example.com/")
        self.page.locator("#setGrokSave").click()
        self.assertIn("https://grok.com/", self.page.locator("#setGrokMsg").inner_text())
        self.assertEqual(self.http("/api/settings/grokchat")[1]["url"], "")
        # Done also saves a pasted address.
        field.fill(CHAT)
        self.page.locator("#settings .srf-ask-row button").click()
        self.page.locator("#settings").wait_for(state="hidden")
        self.assertEqual(json.loads((self.tmp / "data" / "grokchat-settings.json").read_text())["url"], CHAT)

        self.desk({"cc.grk": {"x": 20, "y": 20, "w": 560, "h": 600, "open": True,
                              "url": "https://grok.com/"}})
        self.wait(lambda: self.url() == CHAT, "saved page overrides remembered page")
        self.settings()
        self.assertEqual(self.page.locator("#setGrokStart").input_value(), CHAT)
        self.page.locator("#setGrokReset").click()
        self.wait(lambda: self.http("/api/settings/grokchat")[1]["url"] == "", "reset")
        self.page.locator("#settings .srf-ask-row button").click()
        self.close()
        self.open_grok()
        self.assertEqual(self.url(), "https://grok.com/")

    def test_drive_and_validation(self):
        self.desk()
        code, res = self.cli("set-grokchat", CHAT)
        self.assertEqual(code, 0, res)
        self.assertEqual(self.cli("grokchat")[1]["url"], CHAT)
        for value in INVALID:
            with self.subTest(value=value):
                self.assertEqual(self.http("/api/settings/grokchat", {"url": value})[0], 400)
        code, res = self.cli("set-grokchat", "https://example.com/")
        self.assertNotEqual(code, 0)
        self.assertEqual(self.cli("grokchat")[1]["url"], CHAT)
        self.open_grok()
        self.wait(lambda: self.url() == CHAT, "Drive setting reaches desk")

        req = urllib.request.Request(self.base + "/api/settings/grokchat",
              data=json.dumps({"url": ""}).encode(),
              headers={"Content-Type": "application/json", "Origin": "https://example.com"})
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(req, timeout=10)
        self.assertEqual(cm.exception.code, 403)

        self.assertEqual(self.cli("reset-grokchat")[0], 0)
        self.assertEqual(self.cli("grokchat")[1]["url"], "")

    def test_close_hides_and_reopens_same_window(self):
        self.http("/api/settings/grokchat", {"url": CHAT})
        self.desk()
        self.open_grok()
        self.page.evaluate("""() => {
          const w = RosewoodDesk.wins['cc.grk'];
          window.__kept = w.el;
          RosewoodWeb.navigate('cc.grk', 'https://grok.com/bot/example-bot?next=1');
        }""")
        self.close()
        state = self.page.evaluate("""() => ({
          connected: window.__kept.isConnected, hidden: window.__kept.hidden,
          dock: !!document.querySelector('#dockPills [data-rom="cc.grk"].is-open')
        })""")
        self.assertEqual(state, {"connected": True, "hidden": True, "dock": False})
        self.wait(lambda: not self.http("/api/layout")[1]["windows"].get("cc.grk", {"open": True})["open"], "closed layout")

        self.open_grok()
        self.assertTrue(self.page.evaluate("() => window.__kept === RosewoodDesk.wins['cc.grk'].el && !window.__kept.hidden"))
        self.assertEqual(self.url(), "https://grok.com/bot/example-bot?next=1")

        self.drive("minimize", "grokCHAT")
        self.wait(lambda: self.windows()["cc.grk"]["hidden"], "minimized")
        self.drive("restore", "grokCHAT")
        self.wait(lambda: not self.windows()["cc.grk"]["hidden"], "restored")
        self.assertTrue(self.page.evaluate("() => window.__kept === RosewoodDesk.wins['cc.grk'].el"))

        self.drive("close", "grokCHAT")
        self.wait(lambda: "cc.grk" not in self.windows(), "Drive close")
        self.cli("set-grokchat", "https://grok.com/another")
        self.page.wait_for_timeout(300)
        self.drive("open", "grokCHAT")
        self.wait(lambda: self.url() == "https://grok.com/another", "changed starting page")

        for cls in (".rws-reload", ".rws-zout", ".rws-zoom", ".rws-zin", ".rws-pop"):
            self.assertEqual(self.page.locator(f'.rws-grok {cls}').count(), 1)

    def test_web_windows_hide_empty_desk(self):
        for wid in ("cc.grk", "cc.web"):
            with self.subTest(wid=wid):
                self.desk()
                self.assertFalse(self.page.locator("#hello").evaluate("e => e.hidden"))
                self.page.evaluate("(id) => RosewoodWeb.open(id)", wid)
                self.assertTrue(self.page.locator("#hello").evaluate("e => e.hidden"))
                self.assertEqual(self.page.locator(f'#dockPills [data-rom="{wid}"].is-open').count(), 1)
                if wid == "cc.grk":
                    self.assertTrue(self.dock_on())
                self.close(wid)
                self.assertFalse(self.page.locator("#hello").evaluate("e => e.hidden"))

    def test_electron_webview_starts_at_saved_page(self):
        self.http("/api/settings/grokchat", {"url": CHAT})
        self.desk()
        self.ctx.add_init_script("window.rosewoodShell = {isElectron: true, grokUrl: 'https://grok.com/fallback'};")
        self.page.reload()
        self.page.wait_for_function("() => window.RosewoodDesk && RosewoodDesk.layoutReady && RosewoodDesk.layoutReady()")
        self.open_grok()
        self.assertEqual(self.page.locator("webview").get_attribute("src"), CHAT)
        self.page.evaluate("() => { window.__view = document.querySelector('webview'); }")
        self.close()
        self.open_grok()
        self.assertTrue(self.page.evaluate("() => window.__view === document.querySelector('webview')"))


# Reuse the scratch-host fixture without collecting the original test methods twice.
for _name in dir(_Base):
    if _name.startswith("test_") and _name not in GrokChatStart.__dict__:
        setattr(GrokChatStart, _name, None)

if __name__ == "__main__":
    unittest.main()

del _Base
