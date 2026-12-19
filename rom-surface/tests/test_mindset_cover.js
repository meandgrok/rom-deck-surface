/* mindset-cover 20261120: readiness, timeout, dismiss, quiet period, and seed. */
"use strict";
const fs = require("fs");
const path = require("path");
const assert = require("assert");

const coverPath = path.join(__dirname, "..", "rom", "mindset-cover.js");
const surfaceIdx = path.join(__dirname, "..", "rom", "index.html");
const surfaceApp = path.join(__dirname, "..", "rom", "app.js");
const profilesJs = path.join(__dirname, "..", "rom", "profiles.js");
const profilesCss = path.join(__dirname, "..", "rom", "profiles.css");
const embedJs = path.join(__dirname, "..", "rom", "desk-embed.js");
const serverPy = path.join(__dirname, "..", "server.py");

const idx = fs.readFileSync(surfaceIdx, "utf8");
const appJs = fs.readFileSync(surfaceApp, "utf8");
const profiles = fs.readFileSync(profilesJs, "utf8");
const css = fs.readFileSync(profilesCss, "utf8");
const embed = fs.readFileSync(embedJs, "utf8");
const server = fs.readFileSync(serverPy, "utf8");

assert.ok(idx.indexOf("id=\"srfMindsetCover\"") < 0, "cover markup stays off");
assert.ok(idx.indexOf("mindset-cover.js") < 0, "cover script stays off");
assert.ok(idx.indexOf("profiles.js?v=20261209-polish1") >= 0, "profiles.js cache bust");
assert.ok(idx.indexOf("profiles.css?v=20261209-polish1") >= 0, "profiles.css cache bust");
assert.ok(idx.indexOf("app.js?v=20261213-cabhead") >= 0, "app.js cache bust");
assert.ok(idx.indexOf("cc.srf.mindset-cover") >= 0, "cover-off still clears the leftover seed key");
assert.ok(css.indexOf("srf-cover-failsafe") >= 0, "css failsafe also in profiles.css");


assert.ok(css.indexOf("#srfMindsetCover") >= 0, "cover css");
assert.ok(css.indexOf("prefers-reduced-motion") >= 0, "reduced motion");
assert.ok(css.indexOf("z-index: 200000") >= 0, "cover sits above desk chrome");

// cover-off 20261121: mindset switches now show the mindset veil instead of the cover.
assert.ok(profiles.indexOf("SRF_MINDSET_COVER") < 0, "cover-off: switchTo no longer calls the cover");
assert.ok(profiles.indexOf("SRF_MINDSET_VEIL") >= 0, "switchTo calls the veil");
assert.ok(profiles.indexOf("V.begin(") >= 0, "veil begins before switch");
assert.ok(profiles.indexOf("V.fail") >= 0, "veil fails on failed switch");
assert.ok(/location\.reload\(\)/.test(profiles), "reload still follows a good switch");

assert.ok(appJs.indexOf("srf:layout-known") >= 0, "app announces layout-known");
assert.ok(appJs.indexOf("srf:layout-ready") >= 0, "app announces layout-ready");
assert.ok(appJs.indexOf("deskBootDone") >= 0, "boot done after reopen");

assert.ok(embed.indexOf("announceMindsetReady") >= 0, "embed announces ready");
assert.ok(embed.indexOf("\"mindset-ready\"") >= 0, "mindset-ready type");
assert.ok(embed.indexOf("afterPaintReady") >= 0, "embed waits for paint");
assert.ok(embed.indexOf("document.fonts") >= 0, "embed waits for fonts");
assert.ok(embed.indexOf("requestAnimationFrame") >= 0, "embed waits 2 rAFs");
assert.ok(server.indexOf("v=20261210-dictate") >= 0, "embed cache bust");
assert.ok(server.indexOf("v=20261120-mindset-cover\"") < 0, "old embed bust retired");

const api = require(coverPath);
assert.strictEqual(api.KEY, "cc.srf.mindset-cover");
assert.strictEqual(api.DEBUG_KEY, "cc.srf.cover-debug");
assert.strictEqual(api.TIMEOUT_MS, 8000);
assert.strictEqual(api.FADE_IN_MS, 120);
assert.strictEqual(api.FADE_OUT_MS, 200);
assert.strictEqual(api.SETTLE_FRAMES, 2);
assert.strictEqual(api.QUIET_MS, 250);

function memStore(init) {
  var data = Object.assign({}, init || {});
  return {
    getItem: function (k) { return Object.prototype.hasOwnProperty.call(data, k) ? data[k] : null; },
    setItem: function (k, v) { data[k] = String(v); },
    removeItem: function (k) { delete data[k]; },
    _data: data
  };
}

function el(tag, attrs) {
  var node = {
    tagName: tag.toUpperCase(),
    attrs: Object.assign({}, attrs || {}),
    hidden: false,
    style: { display: "", background: "", color: "", setProperty: function (k, v) { this[k] = v; } },
    classList: { _c: {}, add: function (x) { this._c[x] = true; }, remove: function (x) { delete this._c[x]; }, toggle: function (x, on) { if (on) this._c[x] = true; else delete this._c[x]; }, contains: function (x) { return !!this._c[x]; } },
    children: [],
    parentElement: null,
    contentWindow: null,
    contentDocument: null,
    getAttribute: function (k) {
      if (k === "hidden") return this.hidden || Object.prototype.hasOwnProperty.call(this.attrs, "hidden") ? "" : null;
      return this.attrs[k] == null ? null : String(this.attrs[k]);
    },
    setAttribute: function (k, v) {
      if (k === "hidden") { this.hidden = true; this.attrs.hidden = ""; return; }
      this.attrs[k] = String(v);
    },
    removeAttribute: function (k) {
      if (k === "hidden") { this.hidden = false; }
      delete this.attrs[k];
    },
    hasAttribute: function (k) {
      if (k === "hidden") return this.hidden || Object.prototype.hasOwnProperty.call(this.attrs, "hidden");
      return Object.prototype.hasOwnProperty.call(this.attrs, k);
    }
  };
  if (attrs && attrs.hidden != null) node.hidden = true;
  return node;
}

function clock() {
  var t = 0, id = 0, jobs = [];
  return {
    now: function () { return t; },
    setTimeout: function (fn, ms) {
      id += 1;
      jobs.push({ id: id, at: t + (ms || 0), fn: fn });
      return id;
    },
    clearTimeout: function (handle) {
      jobs = jobs.filter(function (j) { return j.id !== handle; });
    },
    raf: function (fn) {
      id += 1;
      jobs.push({ id: id, at: t, fn: fn, raf: true });
      return id;
    },
    flushRaf: function () {
      var due = jobs.filter(function (j) { return j.raf && j.at <= t; });
      jobs = jobs.filter(function (j) { return !(j.raf && j.at <= t); });
      due.forEach(function (j) { j.fn(); });
    },
    advance: function (ms) {
      t += ms;
      var due = jobs.filter(function (j) { return !j.raf && j.at <= t; });
      jobs = jobs.filter(function (j) { return j.raf || j.at > t; });
      due.sort(function (a, b) { return a.at - b.at; });
      due.forEach(function (j) { j.fn(); });
    }
  };
}

function makeCover(extra) {
  var cover = el("div", { id: "srfMindsetCover", hidden: "" });
  cover.hidden = true;
  var nameEl = el("p", { id: "srfCoverName" });
  Object.defineProperty(nameEl, "textContent", {
    get: function () { return this._t || ""; },
    set: function (v) { this._t = String(v); },
    configurable: true
  });
  var events = [];
  var clk = clock();
  var store = memStore();
  var opts = Object.assign({
    cover: cover,
    nameEl: nameEl,
    storage: store,
    now: clk.now,
    setTimeout: clk.setTimeout,
    clearTimeout: clk.clearTimeout,
    raf: clk.raf,
    reduced: false,
    skipFonts: true,
    sheetsReady: function () { return true; },
    listFrames: function () { return []; },
    detectEmbed: function () { return false; },
    hooks: { onEvent: function (type, extra) { events.push({ type: type, extra: extra }); } }
  }, extra || {});
  if (!opts.storage) opts.storage = store;
  var apiC = api.create(opts);
  return { api: apiC, cover: cover, nameEl: nameEl, events: events, clock: clk, store: opts.storage };
}

function lift(c) {
  c.clock.advance(c.api.QUIET_MS);
  c.clock.flushRaf();
  c.clock.flushRaf();
}

function primed(c, expected) {
  c.api.markFontsReady();
  c.api.markLayoutKnown(expected == null ? 0 : expected);
  c.api.markLayoutReady(expected == null ? 0 : expected);
}

// seed helpers
var s = memStore();
api.writeSeed(s, { id: "demo-host", name: "Demo desk" });
assert.deepStrictEqual(api.readSeed(s), { id: "demo-host", name: "Demo desk", bg: "", ink: "", accent: "", boot: false });
api.clearSeed(s);
assert.strictEqual(api.readSeed(s), null);

// isVisibleFrame
var iframe = el("iframe", { src: "/rom/cc.dbx/" });
var win = el("section", {});
iframe.parentElement = win;
assert.strictEqual(api.isVisibleFrame(iframe), true, "visible src");
win.hidden = true;
assert.strictEqual(api.isVisibleFrame(iframe), false, "hidden window skipped");
win.hidden = false;
iframe.setAttribute("src", "");
assert.strictEqual(api.isVisibleFrame(iframe), false, "empty src skipped");

// isSkinApplied waits for stylesheets and the real skin, not DEX_DARK
var waiting = { hasAttribute: function () { return true; }, getAttribute: function () { return "tokens.css"; }, href: "tokens.css", sheet: null };
var loaded = { hasAttribute: function () { return false; }, getAttribute: function () { return "tokens.css"; }, href: "tokens.css", sheet: { cssRules: [] } };
var de = { attrs: { "data-theme": "DEX_DARK" }, getAttribute: function (k) { return this.attrs[k] || null; }, setAttribute: function (k, v) { this.attrs[k] = v; } };
var links = [];
var doc = { documentElement: de, querySelectorAll: function () { return links; }, getElementById: function () { return null; } };
assert.strictEqual(api.isSkinApplied(doc), false, "DEX_DARK is not a final skin");
de.attrs["data-dsc-skin"] = "elle.phx";
links = [waiting];
assert.strictEqual(api.isSkinApplied(doc), false, "skin attr is not enough while a sheet waits");
links = [loaded];
assert.strictEqual(api.isSkinApplied(doc), true, "skin + loaded sheets");
de.attrs["data-dsc-tints"] = "green red amber blue";
assert.strictEqual(api.isSkinApplied(doc), false, "tints listed but none applied");
de.attrs["data-dsc-tint"] = "amber";
assert.strictEqual(api.isSkinApplied(doc), true, "final tint applied");
de.attrs = { "data-theme": "native" };
links = [loaded];
assert.strictEqual(api.isSkinApplied(doc), true, "native is applied once sheets are in");

assert.strictEqual(api.sheetIsReady(waiting), false);
assert.strictEqual(api.sheetIsReady(loaded), true);
assert.strictEqual(api.fontsAreReady({ fonts: { status: "loading" } }), false);
assert.strictEqual(api.fontsAreReady({ fonts: { status: "loaded" } }), true);
assert.strictEqual(api.fontsAreReady({}), true);

// startWait covers first load instantly; zero frames must NOT lift before layout
var c = makeCover();
c.api.startWait({ boot: true, name: "Opening desk\u2026" });
assert.strictEqual(c.cover.hidden, false, "first load cover is up");
assert.strictEqual(c.cover.getAttribute("aria-busy"), "true");
assert.strictEqual(c.nameEl.textContent, "Opening desk\u2026");
assert.strictEqual(c.api.state.phase, "waiting");
c.api.markSkinReady();
c.api.markFontsReady();
c.clock.advance(250);
c.clock.flushRaf();
c.clock.flushRaf();
assert.strictEqual(c.api.state.phase, "waiting", "skin without layout does not lift (windows may still appear)");
assert.strictEqual(c.api.allReady(), false, "not ready before layout-known");

// 8s timeout dismisses
c.clock.advance(8000 - 250);
assert.strictEqual(c.api.state.reason, "timeout");
c.clock.advance(200);
assert.strictEqual(c.cover.hidden, true, "hidden after fade");
assert.strictEqual(c.store.getItem(api.KEY), null, "seed cleared on dismiss");

// reduced motion: timeout hides instantly
c = makeCover({ reduced: true });
c.api.startWait({ boot: true });
c.clock.advance(8000);
assert.strictEqual(c.cover.hidden, true, "reduced motion hides at once");
assert.strictEqual(c.api.state.phase, "idle");

// Esc / click dismiss
c = makeCover();
c.api.startWait({ boot: true });
c.api.dismiss("escape");
c.clock.advance(200);
assert.strictEqual(c.api.state.reason, "escape");
assert.strictEqual(c.cover.hidden, true);

c = makeCover();
c.api.startWait({ boot: true });
c.api.dismiss("click");
c.clock.advance(200);
assert.strictEqual(c.api.state.reason, "click");

// begin writes seed and fades in (two rAFs drop is-pre)
c = makeCover();
c.api.begin({ id: "demo-night", name: "Detective" });
assert.ok(c.cover.classList.contains("is-pre"), "fade-in starts pre");
assert.strictEqual(JSON.parse(c.store.getItem(api.KEY)).name, "Detective");
c.clock.flushRaf();
assert.ok(c.cover.classList.contains("is-pre"), "still pre after one rAF");
c.clock.flushRaf();
assert.ok(!c.cover.classList.contains("is-pre"), "fade-in after two rAFs");
assert.strictEqual(c.nameEl.textContent, "Detective");

// failed switch aborts and clears seed
c.api.abort("couldn't switch");
c.clock.advance(200);
assert.strictEqual(c.api.state.reason, "abort");
assert.strictEqual(c.store.getItem(api.KEY), null);
assert.strictEqual(c.cover.hidden, true);

// empty desk: layout ready + skin + quiet + 2 rAFs
c = makeCover();
c.api.startWait({ boot: true, name: "Alice" });
c.api.markSkinReady({ bg: "#1a1020", ink: "#eee" });
primed(c, 0);
assert.strictEqual(c.api.state.phase, "waiting", "quiet period still running");
assert.strictEqual(c.cover.style.background, "#1a1020", "cover takes target colors");
c.clock.advance(249);
assert.strictEqual(c.api.state.phase, "waiting", "249ms is not yet quiet");
c.clock.advance(1);
assert.strictEqual(c.api.state.phase, "settling");
c.clock.flushRaf();
assert.strictEqual(c.api.state.phase, "settling", "needs two frames");
c.clock.flushRaf();
assert.strictEqual(c.api.state.reason, "ready");
c.clock.advance(200);
assert.strictEqual(c.cover.hidden, true, "faded out after ready");

// a late stylesheet/skin event during quiet resets the 250ms clock
c = makeCover();
c.api.startWait({ boot: true });
c.api.markSkinReady();
primed(c, 0);
c.clock.advance(200);
c.api.markSkinReady({ bg: "#222" }); // final skin phase
c.clock.advance(200);
assert.strictEqual(c.api.state.phase, "waiting", "quiet restarted after late skin");
c.clock.advance(50);
assert.strictEqual(c.api.state.phase, "settling");
c.clock.flushRaf();
c.clock.flushRaf();
assert.strictEqual(c.api.state.reason, "ready");

// the same skin reported again (poll) must not restart the quiet clock
c = makeCover();
c.api.startWait({ boot: true });
c.api.markSkinReady({ bg: "#102018", ink: "#eee" });
primed(c, 0);
c.clock.advance(200);
c.api.markSkinReady({ bg: "#102018", ink: "#eee" });
c.clock.advance(50);
assert.strictEqual(c.api.state.phase, "settling", "identical skin poll does not reset quiet");
c.clock.flushRaf();
c.clock.flushRaf();
assert.strictEqual(c.api.state.reason, "ready");

// activity during settle cancels and waits again
c = makeCover();
c.api.startWait({ boot: true });
c.api.markSkinReady();
primed(c, 0);
c.clock.advance(250);
assert.strictEqual(c.api.state.phase, "settling");
c.api.noteActivity("sheet");
assert.strictEqual(c.api.state.phase, "waiting", "new stylesheet cancels settle");
c.clock.advance(250);
assert.strictEqual(c.api.state.phase, "settling");
c.clock.flushRaf();
c.clock.flushRaf();
assert.strictEqual(c.api.state.reason, "ready");

// readiness: skin + load (no embed) + layout + quiet
var frames = [];
c = makeCover({
  listFrames: function () { return frames; },
  detectEmbed: function (f) { return !!f._embed; }
});
var plain = el("iframe", { src: "/rom/cc.find/" });
plain.parentElement = el("section", {});
frames.push(plain);
c.api.startWait({ boot: true, name: "Alice" });
c.api.scanFrames();
c.api.onFrameLoad(plain);
assert.strictEqual(c.api.state.frames[plain.getAttribute("data-cover-id")].ready, true, "no-embed ready on load");
c.api.markSkinReady({ bg: "#1a1020", ink: "#eee" });
primed(c, 1);
lift(c);
assert.strictEqual(c.api.state.reason, "ready");
c.clock.advance(200);
assert.strictEqual(c.cover.hidden, true);

// desk-embed frame waits for mindset-ready, not just load
frames = [];
c = makeCover({
  listFrames: function () { return frames; },
  detectEmbed: function (f) { return !!f._embed; }
});
var seated = el("iframe", { src: "/rom/cc.dbx/?mindset=guest" });
seated.parentElement = el("section", {});
seated._embed = true;
seated.contentWindow = { __DESK_EMBED: { mindset: "guest" } };
frames.push(seated);
c.api.startWait({ id: "guest", name: "Guest" });
c.api.markSkinReady();
primed(c, 1);
c.api.scanFrames();
c.api.onFrameLoad(seated);
lift(c);
assert.strictEqual(c.api.allReady(), false, "embed frame is not ready on load alone");
assert.strictEqual(c.api.state.phase, "waiting");
c.api.onMessage({ data: { desk: "cc.srf", t: "mindset-ready", id: "cc.dbx", mindset: "guest" }, source: seated.contentWindow });
assert.strictEqual(c.api.state.phase, "waiting", "ack restarts quiet");
lift(c);
assert.strictEqual(c.api.state.reason, "ready");

// hidden frame is ignored; expected 0 layout settles
frames = [];
c = makeCover({
  listFrames: function () { return frames; },
  detectEmbed: function () { return false; }
});
var hidden = el("iframe", { src: "/rom/cc.tfc/" });
var hiddenHost = el("section", {});
hiddenHost.hidden = true;
hidden.parentElement = hiddenHost;
frames.push(hidden);
c.api.startWait({ boot: true });
c.api.markSkinReady();
c.api.scanFrames();
assert.ok(!Object.keys(c.api.state.frames).length, "hidden iframe not tracked");
primed(c, 0);
lift(c);
assert.strictEqual(c.api.state.reason, "ready");

// expected frames: layout-known with 2, only 1 present, not layout-ready => wait
frames = [];
c = makeCover({
  listFrames: function () { return frames; },
  detectEmbed: function (f) { return !!f._embed; }
});
var a = el("iframe", { src: "/rom/cc.dbx/" });
a.parentElement = el("section", {});
a._embed = true;
a.contentWindow = { __DESK_EMBED: { mindset: "x" } };
frames.push(a);
c.api.startWait({ boot: true });
c.api.scanFrames();
c.api.onFrameLoad(a);
c.api.onMessage({ data: { desk: "cc.srf", t: "mindset-ready", id: "cc.dbx" }, source: a.contentWindow });
c.api.markSkinReady();
c.api.markFontsReady();
c.api.markLayoutKnown(2);
lift(c);
assert.strictEqual(c.api.state.phase, "waiting", "still waiting for the second window");
var b = el("iframe", { src: "/rom/cc.tfc/" });
b.parentElement = el("section", {});
b._embed = true;
b.contentWindow = { __DESK_EMBED: { mindset: "x" } };
frames.push(b);
c.api.scanFrames();
c.api.onFrameLoad(b);
c.api.onMessage({ data: { desk: "cc.srf", t: "mindset-ready", id: "cc.tfc" }, source: b.contentWindow });
c.api.markLayoutReady(2);
lift(c);
assert.strictEqual(c.api.state.reason, "ready", "both windows + layout-ready");

// layout-ready with fewer frames than expected (one failed to open) can still lift
frames = [a];
c = makeCover({
  listFrames: function () { return frames; },
  detectEmbed: function (f) { return !!f._embed; }
});
c.api.startWait({ boot: true });
c.api.scanFrames();
c.api.onFrameLoad(a);
c.api.onMessage({ data: { desk: "cc.srf", t: "mindset-ready" }, source: a.contentWindow });
c.api.markSkinReady();
c.api.markFontsReady();
c.api.markLayoutKnown(2);
c.api.markLayoutReady(2);
lift(c);
assert.strictEqual(c.api.state.reason, "ready", "layout-ready allows a missing frame");

// a removed frame mid-wait counts as ready so the cover cannot stick
frames = [a, b];
c = makeCover({
  listFrames: function () { return frames; },
  detectEmbed: function (f) { return !!f._embed; }
});
c.api.startWait({ boot: true });
c.api.scanFrames();
c.api.onFrameLoad(a);
c.api.onFrameLoad(b);
c.api.markSkinReady();
c.api.markFontsReady();
c.api.markLayoutKnown(2);
assert.strictEqual(c.api.allReady(), false);
frames = [a];
c.api.scanFrames();
c.api.onMessage({ data: { desk: "cc.srf", t: "mindset-ready" }, source: a.contentWindow });
c.api.markLayoutReady(2);
lift(c);
assert.strictEqual(c.api.state.reason, "ready", "gone frame was marked ready");

// begin does not arm the 8s timeout (outgoing page is about to reload)
c = makeCover();
c.api.begin({ id: "guest", name: "Guest" });
c.clock.advance(9000);
assert.strictEqual(c.api.state.phase, "waiting", "begin does not time out before reload");
assert.ok(!c.cover.hidden);

// debug flag
assert.strictEqual(api.debugEnabled(null, memStore({ "cc.srf.cover-debug": "1" })), true);
assert.strictEqual(api.debugEnabled(null, memStore({ "cc.srf.cover-debug": "0" })), false);

console.log("test_mindset_cover: ok");
