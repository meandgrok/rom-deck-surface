"""Start Menu and Store close on an outside click or Escape."""
from __future__ import annotations

import unittest

import test_host_batch_ui as batch


class OutsideDismissUI(unittest.TestCase):
    setUpClass = batch.DesktopBatch.__dict__["setUpClass"]
    http = batch.DesktopBatch.__dict__["http"]
    setUp = batch.DesktopBatch.setUp
    close_context = batch.DesktopBatch.close_context
    desk = batch.DesktopBatch.desk

    def setUp(self):
        batch.DesktopBatch.setUp(self)
        self.desk()
        self.dialogs = []
        self.page.on("dialog", lambda d: (self.dialogs.append(d.message), d.dismiss()))
        self.page.wait_for_function("() => window.RosewoodStore && window.RosewoodDismiss")

    def tearDown(self):
        self.assertEqual(self.dialogs, [])

    def start_open(self):
        return self.page.locator("#dockMenu").is_visible()

    def store_open(self):
        return self.page.evaluate("() => document.getElementById('romStore').open")

    def test_start_menu_closes_outside_and_with_escape(self):
        p = self.page
        p.click("#dockBurger")
        self.assertTrue(self.start_open())
        p.click("#bmSearch")
        self.assertTrue(self.start_open())
        # Clicking inside the dock, but outside the Start Menu, closes it.
        p.click("#dockSearchToggle")
        self.assertFalse(self.start_open())

        p.click("#dockBurger")
        self.assertTrue(self.start_open())
        p.click("#dockBurger")
        self.assertFalse(self.start_open())

        p.click("#dockBurger")
        p.mouse.click(1400, 100)
        self.assertFalse(self.start_open())

        p.click("#dockBurger")
        p.keyboard.press("Escape")
        self.assertFalse(self.start_open())
        self.assertEqual(p.evaluate("() => document.activeElement.id"), "dockBurger")

        # The Mindsets submenu opens outside the Start Menu panel but belongs to it.
        p.click("#dockBurger")
        p.click("#bmMindsetBtn")
        p.locator(".srf-who-menu").first.wait_for(state="visible")
        p.locator(".srf-who-menu").first.dispatch_event("pointerdown")
        self.assertTrue(self.start_open())
        p.keyboard.press("Escape")
        self.assertEqual(p.locator(".srf-who-menu").count(), 0)
        self.assertTrue(self.start_open())
        p.keyboard.press("Escape")
        self.assertFalse(self.start_open())

    def test_start_menu_closes_when_clicking_inside_a_rom(self):
        p = self.page
        p.evaluate("() => RosewoodDesk.openRom('cc.sml')")
        p.locator(".srf-win iframe, iframe").filter(has=p.locator("html"))
        p.wait_for_function("""() => Array.from(document.querySelectorAll('iframe')).some(f =>
            f.getAttribute('src') && f.getAttribute('src').includes('cc.sml'))""")
        f = p.frame_locator('iframe[src*="cc.sml"]')
        f.locator("h1").wait_for()
        p.click("#dockBurger")
        self.assertTrue(self.start_open())
        f.locator("h1").click()
        p.wait_for_function("() => document.getElementById('dockMenu').hidden")

    def test_store_closes_outside_and_with_escape(self):
        p = self.page
        p.click("#dockBurger")
        p.click("#bmStoreBtn")
        p.locator("#romStore[open]").wait_for()
        p.wait_for_timeout(200)
        self.assertTrue(self.store_open())
        self.assertFalse(self.start_open())

        p.locator("#romStore .rw-win").click(position={"x": 30, "y": 100})
        self.assertTrue(self.store_open())

        # Dragging from inside to outside keeps the Store open.
        box = p.locator("#romStore .rw-win").bounding_box()
        p.mouse.move(box["x"] + 30, box["y"] + 100)
        p.mouse.down()
        p.mouse.move(5, 100)
        p.mouse.up()
        self.assertTrue(self.store_open())

        p.mouse.click(5, 100)
        p.wait_for_function("() => !document.getElementById('romStore').open")

        p.click("#dockBurger")
        p.click("#bmStoreBtn")
        p.locator("#romStore[open]").wait_for()
        p.keyboard.press("Escape")
        p.wait_for_function("() => !document.getElementById('romStore').open")


    def test_store_features_different_published_roms(self):
        p = self.page
        roms = [
            {"id": "cc.spt", "title": "SPOT", "latest": "1.0.0", "visibility": "public",
             "download_url": "https://example.invalid/spot.rom", "status": "get"},
            {"id": "test.one", "title": "onePUBLISHED", "latest": "1.0.0", "visibility": "public",
             "asset_path": "/tmp/one.rom", "status": "get"},
            {"id": "test.two", "title": "twoPUBLISHED", "latest": "1.0.0", "visibility": "public",
             "download_url": "https://example.invalid/two.rom", "status": "get"},
            {"id": "test.local", "title": "localONLY", "latest": "", "visibility": "local", "status": "get"},
            {"id": "test.draft", "title": "draftROM", "latest": "", "visibility": "public",
             "download_url": "https://example.invalid/draft.rom", "status": "get"},
            {"id": "test.private", "title": "privateROM", "latest": "1.0.0", "visibility": "private",
             "download_url": "https://example.invalid/private.rom", "status": "get"},
        ]
        p.route("**/api/store*", lambda route: route.fulfill(json={"ok": True, "roms": roms}))
        seen = []
        for _ in range(12):
            with p.expect_response(lambda r: "/api/store" in r.url):
                p.evaluate("() => RosewoodStore.open()")
            p.wait_for_timeout(80)
            chosen = p.locator("#romStore .hero .hero-link").get_attribute("data-product")
            seen.append(chosen)
            p.evaluate("() => RosewoodStore.render()")
            self.assertEqual(p.locator("#romStore .hero .hero-link").get_attribute("data-product"), chosen)
            p.keyboard.press("Escape")
            p.wait_for_function("() => !document.getElementById('romStore').open")
        self.assertTrue(set(seen) <= {"cc.spt", "test.one", "test.two"}, seen)
        self.assertEqual(set(seen), {"cc.spt", "test.one", "test.two"}, seen)
        for a, b in zip(seen, seen[1:]):
            self.assertNotEqual(a, b)

        roms[:] = [roms[1]]
        p.evaluate("() => RosewoodStore.open()")
        p.wait_for_function("() => RosewoodStore.state.roms.length === 1")
        self.assertEqual(p.locator("#romStore .hero .hero-link").get_attribute("data-product"), "test.one")
        p.keyboard.press("Escape")

        roms[:] = [{"id": "test.local", "title": "localONLY", "visibility": "local", "status": "get"}]
        p.evaluate("() => RosewoodStore.open()")
        p.wait_for_function("() => RosewoodStore.state.roms[0].id === 'test.local'")
        self.assertEqual(p.locator("#romStore .hero").count(), 0)

    def test_skipped_shell_migration_shows_full_restart_notice(self):
        p = self.page

        def health(route):
            response = route.fetch()
            body = response.json()
            body["shell_restart_required"] = True
            route.fulfill(response=response, json=body)

        p.route("**/api/health", health)
        p.reload()
        warning = p.locator("#rosewoodRestartWarning")
        warning.wait_for(state="visible")
        self.assertIn("Rosewood needs a full restart to finish updating", warning.inner_text())
        self.assertIn("start it again from your desktop", warning.inner_text())

if __name__ == "__main__":
    unittest.main()
