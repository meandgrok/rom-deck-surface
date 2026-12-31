"""Settings errors, keyboard saving, legacy desktop shells, and reconnecting after updates."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_grokchat_start as _grok

CHAT = _grok.CHAT


class RestartSettingsUI(_grok.GrokChatStart):
    def saved(self):
        return self.http("/api/settings/grokchat")[1]["url"]

    def done(self):
        self.page.locator("#settings .srf-ask-row button").click()

    def test_failed_done_and_edit_desk_keep_settings_open(self):
        self.desk()
        self.settings()
        field = self.page.locator("#setGrokStart")

        def missing(route):
            if route.request.method == "POST":
                route.fulfill(status=404, content_type="application/json", body='{"ok":false,"error":"not found"}')
            else:
                route.continue_()
        self.page.route("**/api/settings/grokchat", missing)
        field.fill(CHAT)
        self.page.locator("#setGrokSave").click()
        msg = self.page.locator("#setGrokMsg")
        self.wait(lambda: "full restart" in msg.inner_text(), "restart explanation")
        self.done()
        self.page.wait_for_timeout(300)
        self.assertTrue(self.page.locator("#settings").evaluate("e => e.open"))
        self.assertIn("Rosewood needs a full restart to finish updating", msg.inner_text())
        self.assertTrue(self.page.locator("#setGrokRestart").is_visible())

        self.page.locator("#setDeskStyle").click()
        self.page.wait_for_timeout(300)
        self.assertTrue(self.page.locator("#settings").evaluate("e => e.open"))
        self.assertEqual(self.saved(), "")

        self.page.unroute("**/api/settings/grokchat", missing)
        self.page.locator("#setDeskStyle").click()
        self.page.locator("#settings").wait_for(state="hidden")
        self.assertEqual(self.saved(), CHAT)

    def test_tab_saves_and_long_paste_is_rejected(self):
        self.desk()
        self.settings()
        field = self.page.locator("#setGrokStart")
        field.fill(CHAT)
        field.press("Tab")
        self.wait(lambda: self.saved() == CHAT, "Tab saves")

        long = "https://grok.com/" + "a" * 2048
        field.focus()
        field.select_text()
        field.evaluate("""(e, text) => {
          const dt = new DataTransfer(); dt.setData('text/plain', text);
          e.dispatchEvent(new ClipboardEvent('paste', {clipboardData: dt, bubbles: true, cancelable: true}));
        }""", long)
        self.assertEqual(field.input_value(), long)
        self.assertIn("2,048", self.page.locator("#setGrokMsg").inner_text())
        self.done()
        self.page.wait_for_timeout(200)
        self.assertTrue(self.page.locator("#settings").evaluate("e => e.open"))
        self.assertEqual(self.saved(), CHAT)

        for args in (("set-grokchat", "   "), ("set-grokchat",)):
            self.http("/api/settings/grokchat", {"url": CHAT})
            code, res = self.cli(*args)
            self.assertEqual(code, 0, res)
            self.assertEqual(self.saved(), "")

    def test_older_desktop_shell_cannot_override_saved_page(self):
        self.http("/api/settings/grokchat", {"url": CHAT})
        self.desk()
        self.ctx.add_init_script("window.rosewoodShell = {isElectron:true, grokUrl:'https://grok.com/'};")
        self.page.reload()
        self.page.wait_for_function("() => window.RosewoodDesk && RosewoodDesk.layoutReady && RosewoodDesk.layoutReady()")
        # The shell released on Dec 27 exits before hooking the dock if this marker exists.
        self.assertTrue(self.page.evaluate("() => !!(window.__rosewoodShellHelper && window.__rosewoodShellHelper.native)"))
        self.open_grok()
        self.assertEqual(self.page.locator("webview").get_attribute("src"), CHAT)
        self.page.evaluate("() => RosewoodWeb.open('cc.grk')")
        self.assertEqual(self.page.locator("webview").count(), 1)

    def test_restart_waits_for_new_boot_before_reloading(self):
        self.desk()
        before = self.http("/api/health")[1]["boot_id"]
        self.page.evaluate("() => { window.__samePage = true; }")
        state = {"hold": True, "polls": 0}

        def health(route):
            state["polls"] += 1
            if state["hold"]:
                route.fulfill(status=200, content_type="application/json",
                              body=json.dumps({"ok": True, "service": "rom-surface", "boot_id": before,
                                               "restart_required": False, "owner": True}))
            else:
                route.continue_()
        self.page.route("**/api/health", health)
        self.page.evaluate("() => { RosewoodRestart.restart(); }")
        self.page.locator("#rosewoodRestart").wait_for(state="visible")
        self.assertEqual(self.page.locator("#rosewoodRestartTitle").inner_text(), "Restarting Rosewood…")
        def restarted():
            try:
                return self.http("/api/health")[1]["boot_id"] != before
            except OSError:
                return False
        self.wait(restarted, "new server")
        self.page.wait_for_timeout(700)
        self.assertTrue(self.page.evaluate("() => window.__samePage === true"))
        state["hold"] = False
        self.page.wait_for_function("""() => !window.__samePage && window.RosewoodDesk &&
                                      RosewoodDesk.layoutReady && RosewoodDesk.layoutReady()""", timeout=15000)

    def test_failed_restart_is_not_reported_as_success(self):
        self.desk()
        self.page.evaluate("() => { window.__samePage = true; }")
        self.page.route("**/api/surface/restart", lambda route: route.fulfill(
            status=409, content_type="application/json",
            body=json.dumps({"ok": False, "restarting": False, "error": "Could not load the updated server."})))
        self.page.evaluate("() => { RosewoodRestart.restart(); }")
        self.wait(lambda: "has not restarted" in self.page.locator("#rosewoodRestartTitle").inner_text(), "failure")
        self.assertIn("Could not load", self.page.locator("#rosewoodRestartDetail").inner_text())
        self.assertTrue(self.page.evaluate("() => window.__samePage === true"))


for _n in dir(_grok.GrokChatStart):
    if _n.startswith("test_") and _n not in RestartSettingsUI.__dict__:
        setattr(RestartSettingsUI, _n, None)

del _grok


class GuestSettings(unittest.TestCase):
    def test_guest_responses_hide_saved_address(self):
        import tempfile
        from test_host_batch_ui import scratch_host, scratch_env
        driver = textwrap.dedent("""
            import json, sys, threading, urllib.request
            sys.path.insert(0, sys.argv[1])
            import server as S
            S.grokchat_settings.write(S.DATA, "https://grok.com/bot/private-example")
            class H(S.Handler):
                def parse_request(self):
                    ok = super().parse_request()
                    if self.headers.get("X-Test-Guest"):
                        self.role = "guest"
                        self.who = "guest"
                    return ok
                def log_message(self, *a): pass
            httpd = S.ThreadingHTTPServer(("127.0.0.1", 0), H)
            S.DESK_PORT = httpd.server_address[1]
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            out = {}
            for who in ("owner", "guest"):
                for path in ("/api/settings/grokchat", "/api/layout", "/api/drive/grokchat"):
                    r = urllib.request.Request("http://127.0.0.1:%d%s" % (S.DESK_PORT, path))
                    if who == "guest": r.add_header("X-Test-Guest", "1")
                    try:
                        with urllib.request.urlopen(r) as resp:
                            out[who + path] = [resp.status, json.loads(resp.read())]
                    except urllib.error.HTTPError as e:
                        out[who + path] = [e.code, json.loads(e.read())]
            r = urllib.request.Request("http://127.0.0.1:%d/api/surface/restart" % S.DESK_PORT,
                                       data=b"{}", headers={"X-Test-Guest":"1","Content-Type":"application/json"})
            try:
                with urllib.request.urlopen(r) as resp: out["guest restart"] = resp.status
            except urllib.error.HTTPError as e: out["guest restart"] = e.code
            print("RESULT" + json.dumps(out))
            httpd.shutdown()
        """)
        with tempfile.TemporaryDirectory(prefix="srf-guest-") as d:
            tmp = Path(d)
            host = scratch_host(tmp)
            env = scratch_env(tmp, host)
            r = subprocess.run([sys.executable, "-c", driver, str(host / "rom-surface")],
                               env=env, capture_output=True, text=True, timeout=60)
            line = next((x for x in r.stdout.splitlines() if x.startswith("RESULT")), None)
            self.assertIsNotNone(line, r.stdout[-2000:] + r.stderr[-4000:])
            out = json.loads(line[6:])
        for path in ("/api/settings/grokchat", "/api/layout"):
            self.assertIn("private-example", json.dumps(out["owner" + path]))
        for path in ("/api/settings/grokchat", "/api/layout", "/api/drive/grokchat"):
            self.assertNotIn("private-example", json.dumps(out["guest" + path]))
        self.assertEqual(out["guest/api/settings/grokchat"][0], 200)
        self.assertFalse(out["guest/api/settings/grokchat"][1]["editable"])
        self.assertEqual(out["guest restart"], 403)


if __name__ == "__main__":
    unittest.main()
