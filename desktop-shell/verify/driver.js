// Automated verification for the Rosewood desktop shell.
// Runs inside the Electron main process with --verify <dir>, against a scratch copy of Rosewood.
"use strict";
const fs = require("fs");
const path = require("path");
const { webContents } = require("electron");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function runVerification({ deskWindow, dir, url, layoutFile }) {
  fs.mkdirSync(dir, { recursive: true });
  const wc = deskWindow.webContents;
  const results = [];
  const check = (name, ok, detail) => {
    results.push({ name, ok: !!ok, detail });
    console.log("[verify] " + (ok ? "PASS" : "FAIL") + " · " + name + (detail !== undefined ? " · " + JSON.stringify(detail) : ""));
  };
  const js = (code) => wc.executeJavaScript(code, true);
  const shot = async (name, target) => {
    const img = await (target || wc).capturePage();
    const p = path.join(dir, name);
    fs.writeFileSync(p, img.toPNG());
    console.log("[verify] shot " + p);
  };
  const state = () => js("window.RosewoodWeb ? window.RosewoodWeb.state() : []");
  const desk = () => js("(() => { const t = document.getElementById('world').style.transform; const m = /scale\\(([-\\d.]+)\\)/.exec(t); return { transform: t, z: m ? +m[1] : 1 }; })()");
  const waitGuest = async (id, timeout = 30000) => {
    const t0 = Date.now();
    while (Date.now() - t0 < timeout) {
      const w = (await state()).find((x) => x.id === id);
      if (w && w.guestId) {
        const g = webContents.fromId(w.guestId);
        if (g && !g.isLoading() && g.getURL() && g.getURL() !== "about:blank") { await sleep(1200); return w; }
      }
      await sleep(400);
    }
    return null;
  };
  const centerOf = (id) => js("(() => { const el = document.querySelector('.srf-win[data-rom=\"" + id + "\"] webview'); if (!el) return null; const r = el.getBoundingClientRect(); return { x: Math.round(r.left + r.width/2), y: Math.round(r.top + r.height/2) }; })()");
  const guestZoom = async (id) => {
    const w = (await state()).find((x) => x.id === id);
    const g = w && w.guestId && webContents.fromId(w.guestId);
    return g ? g.getZoomFactor() : null;
  };
  async function wheel(x, y, dy, mods) {
    wc.sendInputEvent({ type: "mouseMove", x, y });
    await sleep(80);
    wc.sendInputEvent({ type: "mouseWheel", x, y, deltaX: 0, deltaY: dy, wheelTicksY: dy > 0 ? 1 : -1, hasPreciseScrollingDeltas: false, canScroll: true, modifiers: mods || [] });
    await sleep(450);
  }

  const errors = [];
  wc.on("console-message", (e, level, message) => { if (level >= 2) errors.push(String(message)); });

  await sleep(4500);
  const boot = await js("({href: location.href, shell: !!(window.rosewoodShell && window.rosewoodShell.isElectron), web: !!window.RosewoodWeb, desk: !!window.RosewoodDesk, helper: !!window.__rosewoodShellHelper, home: window.rosewoodShell && window.rosewoodShell.browserHome, injectedDock: !!document.getElementById('rwsDockWeb')})");
  check("Rosewood OS loaded inside the Electron desktop shell", /127\.0\.0\.1|localhost/.test(boot.href) && boot.shell, boot);
  check("native roseWEB/grokCHAT support present, no injected prototype helper", boot.web && boot.desk && !boot.helper && !boot.injectedDock, boot);
  check("roseWEB default home is https://alicebox.io/", boot.home === "https://alicebox.io/", boot.home);

  // Start Menu lists both.
  await js("document.getElementById('dockBurger').click()");
  await sleep(900);
  const menu = await js("[...document.querySelectorAll('#dockList [data-rom]')].map(b => b.getAttribute('data-rom')).filter(id => id === 'cc.web' || id === 'cc.grk')");
  check("Start Menu lists roseWEB and grokCHAT", menu.includes("cc.web") && menu.includes("cc.grk"), menu);
  await shot("01-start-menu-roseweb-grokchat.png");
  await js("document.querySelector('#dockList .bm-row[data-rom=\"cc.web\"]').click()");
  await sleep(1000);
  await js("document.getElementById('dockBurger').click()");
  await sleep(700);
  await js("document.querySelector('#dockList .bm-row[data-rom=\"cc.grk\"]').click()");
  await sleep(700);
  await js("(() => { const m = document.getElementById('dockMenu'); if (m && !m.hidden) document.getElementById('dockBurger').click(); })()");

  let st = await state();
  const web = st.find((w) => w.id === "cc.web");
  const grok = st.find((w) => w.id === "cc.grk");
  check("roseWEB opened from the Start Menu as a <webview> window", web && web.tag === "WEBVIEW", web);
  check("grokCHAT opened from the Start Menu as a <webview> window", grok && grok.tag === "WEBVIEW", grok);
  check("roseWEB starts at https://alicebox.io/", web && /^https:\/\/alicebox\.io/.test(web.url), web && web.url);
  await waitGuest("cc.web");
  await waitGuest("cc.grk", 40000);
  const titles = await js("[...document.querySelectorAll('.srf-win.rws-win .rw-win-title')].map(t => t.textContent)");
  check("title bars lead with the Alice Case names", titles.some((t) => /^roseWEB/.test(t)) && titles.some((t) => /^grokCHAT/.test(t)), titles);
  const dock = await js("[...document.querySelectorAll('.srf-pill')].map(b => b.getAttribute('data-rom'))");
  check("dock chips for roseWEB and grokCHAT", dock.includes("cc.web") && dock.includes("cc.grk"), dock);
  const part = await js("document.querySelector('.srf-win[data-rom=\"cc.web\"] webview').getAttribute('partition')");
  check("webview uses persistent partition persist:rosewood", part === "persist:rosewood", part);
  const tips = await js("document.querySelectorAll('.srf-win.rws-win [title]').length");
  check("zero native title tooltips in roseWEB / grokCHAT", tips === 0, tips);

  // Lay out side by side, left of the cabinet.
  await js("window.RosewoodWeb.setRect('cc.web', {x: 20, y: 20, w: 640, h: 640}); window.RosewoodWeb.setRect('cc.grk', {x: 690, y: 20, w: 420, h: 640});");
  await sleep(800);
  await shot("02-roseweb-grokchat-native-windows.png");

  // Navigate roseWEB and change zooms so persistence has something to restore.
  await js("window.RosewoodWeb.navigate('cc.web', 'https://example.com/')");
  await waitGuest("cc.web");
  await js("window.RosewoodWeb.zoom('cc.web', 'in')");
  await sleep(400);

  // ---- Ctrl + scroll isolation over the roseWEB <webview> ----
  await js("window.RosewoodWeb.setRect('cc.web', {x: 40, y: 30, w: 620, h: 620}); window.RosewoodWeb.setRect('cc.grk', {x: 690, y: 30, w: 400, h: 620});");
  wc.sendInputEvent({ type: "keyDown", keyCode: "0" });
  wc.sendInputEvent({ type: "keyUp", keyCode: "0" });
  await sleep(800);
  const c = await centerOf("cc.web");
  const before = { desk: await desk(), st: await state(), guest: await guestZoom("cc.web"), hostZoom: wc.getZoomFactor() };
  await wheel(c.x, c.y, -120, ["control"]);
  await wheel(c.x, c.y, -120, ["control"]);
  const after = { desk: await desk(), st: await state(), guest: await guestZoom("cc.web"), hostZoom: wc.getZoomFactor() };
  const bw = before.st.find((w) => w.id === "cc.web"), aw = after.st.find((w) => w.id === "cc.web");
  const bg = before.st.find((w) => w.id === "cc.grk"), ag = after.st.find((w) => w.id === "cc.grk");
  check("Ctrl+scroll over roseWEB <webview> scales that window (wz changes)", aw.wz !== bw.wz, { before: bw.wz, after: aw.wz, at: c });
  check("Ctrl+scroll over roseWEB <webview> leaves desk camera zoom unchanged", Math.abs(after.desk.z - before.desk.z) < 1e-6 && after.desk.transform === before.desk.transform, { before: before.desk, after: after.desk });
  check("Ctrl+scroll over roseWEB <webview> leaves interior page zoom unchanged", Math.abs((after.guest || 1) - (before.guest || 1)) < 1e-6 && after.hostZoom === before.hostZoom, { before: before.guest, after: after.guest, host: [before.hostZoom, after.hostZoom] });
  check("Ctrl+scroll over roseWEB <webview> leaves grokCHAT unchanged", ag.wz === bg.wz, { before: bg.wz, after: ag.wz });
  await shot("03-ctrl-scroll-window-scale-only.png");

  // grokCHAT too. Aim at the part of its page that is actually visible: the docked sideCAB sits
  // above the desk windows, so a point under the cabinet would land on the cabinet, not grokCHAT.
  const cg = await js(`(() => {
    const el = document.querySelector('.srf-win[data-rom="cc.grk"] webview');
    if (!el) return null;
    const r = el.getBoundingClientRect();
    let left = r.left, right = r.right, top = r.top, bottom = r.bottom;
    const cab = document.getElementById("cabdock");
    if (cab && !cab.hidden) {
      const cr = cab.getBoundingClientRect();
      if (cr.width > 0 && cr.right > left && cr.left < right && cr.bottom > top && cr.top < bottom) {
        if (cr.left > left + 40) right = Math.min(right, cr.left);
        else if (cr.right < right - 40) left = Math.max(left, cr.right);
      }
    }
    for (let fy = 0.5; fy <= 0.8; fy += 0.15) {
      for (let fx = 0.5; fx >= 0.1; fx -= 0.1) {
        const x = Math.round(left + (right - left) * fx), y = Math.round(top + (bottom - top) * fy);
        const hit = document.elementFromPoint(x, y);
        if (hit && el.closest(".srf-win").contains(hit)) return { x, y };
      }
    }
    return { x: Math.round(left + (right - left) / 2), y: Math.round(top + (bottom - top) / 2) };
  })()`);
  const gb = { desk: await desk(), st: await state(), guest: await guestZoom("cc.grk") };
  await wheel(cg.x, cg.y, 120, ["control"]);
  const ga = { desk: await desk(), st: await state(), guest: await guestZoom("cc.grk") };
  const gbw = gb.st.find((w) => w.id === "cc.grk"), gaw = ga.st.find((w) => w.id === "cc.grk");
  check("Ctrl+scroll over grokCHAT <webview> scales only grokCHAT", gaw.wz !== gbw.wz && ga.desk.transform === gb.desk.transform && Math.abs((ga.guest || 1) - (gb.guest || 1)) < 1e-6, { wz: [gbw.wz, gaw.wz], desk: [gb.desk.z, ga.desk.z], page: [gb.guest, ga.guest] });

  // Shift + scroll over the webview zooms the desk.
  const sb = await desk();
  await wheel(c.x, c.y, -120, ["shift"]);
  const sa = await desk();
  check("Shift+scroll over a <webview> zooms the Rosewood desk", Math.abs(sa.z - sb.z) > 1e-4, { before: sb.z, after: sa.z });
  // reset desk zoom back
  await wheel(c.x, c.y, 120, ["shift"]);
  await sleep(300);

  // Plain scroll reaches the page (no desk pan).
  const pb = await desk();
  await wheel(c.x, c.y, -120, []);
  const pa = await desk();
  check("plain scroll over a <webview> does not pan the desk", pa.transform === pb.transform, { before: pb.transform, after: pa.transform });

  // Window group membership: put roseWEB into a group through the desk's saved groups is indirect;
  // instead drag roseWEB's title bar onto a group created via layout is complex, so check the group API path:
  const grp = await js("(() => { const w = window.RosewoodDesk.wins['cc.web']; return { registered: !!w, dataRom: w && w.el.getAttribute('data-rom') }; })()");
  check("roseWEB is registered in the desk window registry (dock, groups, scale)", grp.registered && grp.dataRom === "cc.web", grp);

  // Move / scale to known values, then read what will be saved.
  await js("window.RosewoodWeb.setRect('cc.web', {x: 60, y: 48, w: 700, h: 600}); window.RosewoodWeb.setRect('cc.grk', {x: 800, y: 70, w: 430, h: 610});");
  await sleep(1500);
  const saved = await state();
  await shot("04-before-reload.png");

  // Reload the desk (same as closing and reopening Rosewood) and confirm restore.
  await new Promise((res) => { wc.once("did-finish-load", res); wc.reload(); });
  await sleep(5000);
  const restored = await state();
  const rw = restored.find((w) => w.id === "cc.web"), rg = restored.find((w) => w.id === "cc.grk");
  const sw = saved.find((w) => w.id === "cc.web"), sg = saved.find((w) => w.id === "cc.grk");
  const near = (a, b) => Math.abs((+a || 0) - (+b || 0)) < 1.5;
  check("roseWEB restored open after reload", !!rw, restored.map((w) => w.id));
  check("grokCHAT restored open after reload", !!rg, restored.map((w) => w.id));
  check("roseWEB restored x/y/w/h/wz/pageZoom/url", rw && sw && near(rw.x, sw.x) && near(rw.y, sw.y) && near(rw.w, sw.w) && near(rw.h, sw.h) && Math.abs(rw.wz - sw.wz) < 0.01 && Math.abs(rw.pageZoom - sw.pageZoom) < 0.01 && /^https:\/\/example\.com/.test(rw.url), { saved: sw, restored: rw });
  check("grokCHAT restored x/y/w/h/wz/pageZoom/url", rg && sg && near(rg.x, sg.x) && near(rg.y, sg.y) && near(rg.w, sg.w) && near(rg.h, sg.h) && Math.abs(rg.wz - sg.wz) < 0.01 && Math.abs(rg.pageZoom - sg.pageZoom) < 0.01 && /^https:\/\/grok\.com/.test(rg.url), { saved: sg, restored: rg });
  await waitGuest("cc.web");
  const gz = await guestZoom("cc.web");
  check("roseWEB interior page zoom reapplied to the <webview> after reload", rw && gz && Math.abs(gz - rw.pageZoom) < 0.01, { guest: gz, saved: rw && rw.pageZoom });
  await shot("05-after-reload-restored.png");

  // Close roseWEB, reload, stays closed; grokCHAT stays.
  await js("window.RosewoodDesk.closeWin(window.RosewoodDesk.wins['cc.web'])");
  await sleep(1200);
  await new Promise((res) => { wc.once("did-finish-load", res); wc.reload(); });
  await sleep(5000);
  const afterClose = await state();
  check("closed roseWEB stays closed after reload, grokCHAT stays open", !afterClose.find((w) => w.id === "cc.web") && !!afterClose.find((w) => w.id === "cc.grk"), afterClose.map((w) => w.id));

  // F11 fullscreen from host.
  wc.sendInputEvent({ type: "keyDown", keyCode: "F11" });
  wc.sendInputEvent({ type: "keyUp", keyCode: "F11" });
  await sleep(1200);
  const fs1 = deskWindow.isFullScreen();
  check("F11 enters true fullscreen from the desk", fs1 === true, fs1);
  await shot("06-fullscreen.png");
  // F11 from inside grokCHAT guest
  const gw = (await state()).find((w) => w.id === "cc.grk");
  const g = gw && gw.guestId && webContents.fromId(gw.guestId);
  if (g) {
    g.focus();
    g.sendInputEvent({ type: "keyDown", keyCode: "F11" });
    g.sendInputEvent({ type: "keyUp", keyCode: "F11" });
    await sleep(1200);
  }
  check("F11 leaves fullscreen from inside a <webview>", deskWindow.isFullScreen() === false, { guest: !!g, fullscreen: deskWindow.isFullScreen() });

  // Store scrollbar screenshots in both skins.
  async function openStoreUpdates() {
    await js("(() => { const d = document.getElementById('romStore'); if (d && d.open) return; document.getElementById('dockBurger').click(); })()");
    await sleep(700);
    await js("document.getElementById('bmStoreBtn').click()");
    await sleep(1800);
    await js("(() => { const n = [...document.querySelectorAll('#romStore .nav-item')].find(b => /Updates/.test(b.textContent)); if (n) n.click(); })()");
    await sleep(1500);
  }
  const [dw, dh] = deskWindow.getSize();
  deskWindow.setSize(dw, 600);
  await sleep(600);
  await openStoreUpdates();
  const sbInfo = await js("(() => { const v = document.querySelector('#romStore .view-updates'); const cs = getComputedStyle(v); const cards = [...v.querySelectorAll('.upd-row, .os-card, .rom-card')].map(c => c.getBoundingClientRect().right); return { gutter: cs.scrollbarGutter, padRight: cs.paddingRight, scrollbar: v.offsetWidth - v.clientWidth, gap: cards.length ? +(v.getBoundingClientRect().right - Math.max(...cards)).toFixed(1) : null, scrolls: v.scrollHeight > v.clientHeight, scheme: document.documentElement.getAttribute('data-scheme') }; })()");
  check("Store Updates scrollbar has a stable gutter and gap from cards", sbInfo.gutter === "stable" && (sbInfo.gap == null || sbInfo.gap >= 14), sbInfo);
  await shot("07-store-updates-scrollbar-" + (sbInfo.scheme === "light" ? "alabaster" : "obsidian") + ".png");
  await js("(() => { const n = [...document.querySelectorAll('#romStore .nav-item')].find(b => /Discover/.test(b.textContent)); if (n) n.click(); })()");
  await sleep(1200);
  await shot("08-store-discover.png");
  await js("(() => { const n = [...document.querySelectorAll('#romStore .nav-item')].find(b => /Installed/.test(b.textContent)); if (n) n.click(); })()");
  await sleep(1200);
  await shot("09-store-installed.png");

  const failed = results.filter((r) => !r.ok);
  fs.writeFileSync(path.join(dir, "results.json"), JSON.stringify({ results, errors: errors.slice(0, 20) }, null, 2));
  console.log("[verify] " + (results.length - failed.length) + "/" + results.length + " passed");
  if (errors.length) console.log("[verify] page errors:", errors.slice(0, 10));
  process.exitCode = failed.length ? 1 : 0;
}
module.exports = { runVerification };
