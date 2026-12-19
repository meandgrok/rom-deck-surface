/* ROM Surface Desk · cc.srf · mindset veil
 * Switching a mindset reloads the desk, and every rom reloads with it. One veil covers the whole Surface
 * from the click until the new desk is ready, so the roms never show a blank page before their styles arrive.
 *
 * The veil ALWAYS lifts: a hard cap (CAP_MS) and a pure-CSS failsafe (app.css) both lift it, whatever a rom does.
 * Nothing here waits on a promise or a message listener: the desk is asked (host.pending) on a timer, so a rom
 * that never answers, or an answer that came before anyone listened, cannot hold the veil.
 */
(function (root) {
  "use strict";

  var KEY = "cc.srf.mindset-veil";
  var CAP_MS = 4500;     // hard cap: the veil is gone by here, ready or not
  var POLL_MS = 120;
  var OUT_MS = 300;      // fade-out (app.css srf-veil-out)
  var SEED_MAX_MS = 20000;

  function safeColor(v) {
    v = String(v == null ? "" : v).trim();
    return /^[#a-z0-9(),.%\s-]{1,60}$/i.test(v) && v.toLowerCase().indexOf("url") < 0 ? v : "";
  }

  function prefersReduced(win) {
    try { return !!(win && win.matchMedia && win.matchMedia("(prefers-reduced-motion: reduce)").matches); }
    catch (e) { return false; }
  }

  function create(o) {
    o = o || {};
    var doc = o.document, win = o.window;
    var store = o.storage || null;
    var now = o.now || function () { return Date.now(); };
    var setT = o.setTimeout || function (f, ms) { return setTimeout(f, ms); };
    var clearT = o.clearTimeout || function (id) { clearTimeout(id); };
    var setI = o.setInterval || function (f, ms) { return setInterval(f, ms); };
    var clearI = o.clearInterval || function (id) { clearInterval(id); };
    var capMs = o.capMs != null ? o.capMs : CAP_MS;
    var pollMs = o.pollMs != null ? o.pollMs : POLL_MS;
    var outMs = o.outMs != null ? o.outMs : OUT_MS;
    var reduced = o.reduced;
    if (reduced === undefined) reduced = prefersReduced(win);
    var html = doc && doc.documentElement;

    var host = null;           // { layoutReady(): bool, pending(): number } from app.js
    var phase = "idle";        // idle | leaving (old desk, waiting on the switch) | arriving (new desk) | out
    var auto = false;          // no color chosen for this mindset: follow the new skin's desk color
    var capT = 0, pollI = 0, outT = 0;
    var lastReason = "";

    function readSeed() {
      try {
        var d = JSON.parse(store.getItem(KEY) || "null");
        if (!d || typeof d !== "object") return null;
        if (!(now() - (+d.t || 0) < SEED_MAX_MS)) return null;   // old seed: ignore it
        return { bg: safeColor(d.bg), auto: !!d.auto };
      } catch (e) { return null; }
    }
    function writeSeed(info) {
      try { store.setItem(KEY, JSON.stringify({ bg: info.bg, auto: !!info.auto, t: now() })); } catch (e) {}
    }
    function clearSeed() { try { store.removeItem(KEY); } catch (e) {} }

    function clearTimers() {
      if (capT) { clearT(capT); capT = 0; }
      if (pollI) { clearI(pollI); pollI = 0; }
      if (outT) { clearT(outT); outT = 0; }
    }

    function paintUp(bg, arrived) {
      if (!html) return;
      html.classList.remove("srf-veil-out");
      if (arrived) html.classList.add("srf-veil-arrived");
      else html.classList.remove("srf-veil-arrived");
      html.classList.add("srf-veiling");
      if (bg) html.style.setProperty("--srf-veil-bg", bg);
      else html.style.removeProperty("--srf-veil-bg");
    }

    function finish() {
      outT = 0;
      if (html) {
        html.classList.remove("srf-veiling", "srf-veil-out", "srf-veil-arrived");
        html.style.removeProperty("--srf-veil-bg");
      }
      phase = "idle";
      try {
        if (doc && doc.dispatchEvent && typeof CustomEvent === "function") {
          doc.dispatchEvent(new CustomEvent("srf:veil-lifted", { detail: { reason: lastReason } }));
        }
      } catch (e) {}
    }

    // keepSeed: the old desk gave up waiting for the switch; the new desk may still arrive and wants its veil
    function lift(reason, keepSeed) {
      if (phase === "idle" || phase === "out") return false;
      clearTimers();
      lastReason = reason || "";
      phase = "out";
      if (!keepSeed) clearSeed();
      if (reduced || !html) { finish(); return true; }
      html.classList.add("srf-veil-out");
      outT = setT(finish, outMs);
      return true;
    }

    // a skin that is being painted (or the native look) sets its desk color: the veil follows it
    function followSkin() {
      if (!auto || !html || !win || !win.getComputedStyle) return;
      var pick = html.getAttribute("data-dsc-skin") || html.getAttribute("data-dsc-pick") === "native";
      if (!pick || doc.querySelector("link[data-dsc-wait]")) return;
      var c = safeColor(win.getComputedStyle(html).getPropertyValue("--srf-desk"));
      if (c) html.style.setProperty("--srf-veil-bg", c);
    }

    function ready() {
      if (!host) return false;
      try { return !!host.layoutReady() && host.pending() === 0; } catch (e) { return false; }
    }

    function tick() {
      if (phase !== "arriving") return;
      try { followSkin(); } catch (e) {}
      if (ready()) lift("ready");
    }

    function startArriving() {
      phase = "arriving";
      capT = setT(function () { capT = 0; lift("timeout"); }, capMs);
      pollI = setI(tick, pollMs);
    }

    return {
      // the old desk: a mindset switch was asked for. bg is the veil color, auto = "follow the skin".
      begin: function (info) {
        info = info || {};
        clearTimers();
        var bg = safeColor(info.bg);
        auto = !!info.auto;
        writeSeed({ bg: bg, auto: auto });
        paintUp(bg, phase === "leaving" || phase === "arriving");
        phase = "leaving";
        capT = setT(function () { capT = 0; lift("timeout", true); }, capMs);
        return true;
      },
      // the switch was refused or the desk did not answer
      fail: function () { return phase === "leaving" ? lift("abort") : false; },
      // the new desk, first thing: a fresh seed means a switch just happened
      arrive: function () {
        var seed = readSeed();
        if (!seed) { clearSeed(); return false; }
        auto = seed.auto;
        clearTimers();
        paintUp(seed.bg, true);
        startArriving();
        return true;
      },
      // app.js: tells the veil how to ask the desk whether every window is settled
      attach: function (h) { host = h || null; if (phase === "arriving") tick(); },
      poke: function () { tick(); },
      lift: lift,
      isUp: function () { return phase !== "idle"; },
      phase: function () { return phase; },
      KEY: KEY
    };
  }

  var api = { create: create, KEY: KEY, CAP_MS: CAP_MS, SEED_MAX_MS: SEED_MAX_MS, safeColor: safeColor };
  if (typeof module !== "undefined" && module.exports) module.exports = api;

  if (typeof document !== "undefined" && root && root.document === document) {
    var store = null;
    try { store = root.sessionStorage; } catch (e) { store = null; }
    var veil = create({ document: document, window: root, storage: store || { getItem: function () { return null; }, setItem: function () {}, removeItem: function () {} } });
    root.SRF_MINDSET_VEIL = veil;
    try { veil.arrive(); } catch (e2) {}
  }
})(typeof window !== "undefined" ? window : (typeof global !== "undefined" ? global : this));
