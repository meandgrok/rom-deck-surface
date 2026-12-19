/* mindset-cover 20261120: hide skin/rom flash while a desk (or first load) settles. */
(function (root) {
  "use strict";
  var KEY = "cc.srf.mindset-cover";
  var DEBUG_KEY = "cc.srf.cover-debug";
  var TIMEOUT_MS = 8000;
  var FADE_IN_MS = 120;
  var FADE_OUT_MS = 200;
  var SETTLE_FRAMES = 2;
  var QUIET_MS = 250;

  function prefersReduced(win) {
    try {
      return !!(win && win.matchMedia && win.matchMedia("(prefers-reduced-motion: reduce)").matches);
    } catch (e) { return false; }
  }

  function debugEnabled(win, store) {
    try {
      if (store && store.getItem && store.getItem(DEBUG_KEY) === "1") return true;
    } catch (e) {}
    try {
      return !!(win && win.localStorage && win.localStorage.getItem(DEBUG_KEY) === "1");
    } catch (e2) { return false; }
  }

  function readSeed(store) {
    if (!store || !store.getItem) return null;
    try {
      var d = JSON.parse(store.getItem(KEY) || "null");
      if (!d || typeof d !== "object") return null;
      return {
        id: String(d.id || ""),
        name: String(d.name || ""),
        bg: String(d.bg || ""),
        ink: String(d.ink || ""),
        accent: String(d.accent || ""),
        boot: !!d.boot
      };
    } catch (e) { return null; }
  }

  function writeSeed(store, info) {
    if (!store || !store.setItem) return;
    try { store.setItem(KEY, JSON.stringify(info || {})); } catch (e) {}
  }

  function clearSeed(store) {
    if (!store || !store.removeItem) return;
    try { store.removeItem(KEY); } catch (e) {}
  }

  function isVisibleFrame(frame) {
    if (!frame) return false;
    var n = frame;
    while (n) {
      if (n.hidden) return false;
      if (n.getAttribute && n.getAttribute("hidden") !== null) return false;
      if (n.style && n.style.display === "none") return false;
      n = n.parentElement;
    }
    var src = frame.getAttribute ? frame.getAttribute("src") : (frame.src || "");
    return !!(src && String(src).trim());
  }

  function hasEmbed(frame) {
    try {
      var w = frame.contentWindow;
      if (!w) return false;
      return !!w.__DESK_EMBED;
    } catch (e) {
      return null;
    }
  }

  function defaultListFrames(doc) {
    if (!doc || !doc.querySelectorAll) return [];
    var out = [], i, list, cab;
    list = doc.querySelectorAll("#world .srf-win iframe");
    for (i = 0; i < list.length; i++) out.push(list[i]);
    cab = doc.querySelector("#cabdock iframe");
    if (cab) out.push(cab);
    return out;
  }

  function readComputedColors(doc) {
    try {
      var view = doc.defaultView || doc.parentWindow;
      var cs = view.getComputedStyle(doc.documentElement);
      function v(name) { return (cs.getPropertyValue(name) || "").trim(); }
      return {
        bg: v("--srf-desk") || v("--dex-role-desk") || "",
        ink: v("--srf-ink") || v("--dex-ink") || "",
        accent: v("--srf-accent") || v("--srf-gold") || v("--dex-gold") || ""
      };
    } catch (e) { return { bg: "", ink: "", accent: "" }; }
  }

  function stylesheetNodes(doc) {
    if (!doc || !doc.querySelectorAll) return [];
    return doc.querySelectorAll("link[rel='stylesheet'], link[rel~='stylesheet']");
  }

  function sheetIsReady(link) {
    if (!link) return true;
    if (link.hasAttribute && link.hasAttribute("data-dsc-wait")) return false;
    var href = "";
    try { href = (link.getAttribute && link.getAttribute("href")) || link.href || ""; } catch (e) { href = ""; }
    if (!href) return true;
    try {
      if (link.sheet) {
        try { void link.sheet.cssRules; return true; } catch (err) {
          if (err && (err.name === "SecurityError" || err.code === 18)) return true;
          return false;
        }
      }
    } catch (e) { return false; }
    if (link._srfSheetDone) return true;
    return false;
  }

  function allStyleSheetsReady(doc) {
    var list = stylesheetNodes(doc), i;
    for (i = 0; i < list.length; i++) {
      if (!sheetIsReady(list[i])) return false;
    }
    return true;
  }

  function fontsAreReady(doc) {
    try {
      var fonts = doc && doc.fonts;
      if (!fonts) return true;
      return fonts.status !== "loading";
    } catch (e) { return true; }
  }

  function isSkinApplied(doc) {
    if (!doc || !doc.documentElement) return false;
    var de = doc.documentElement;
    var pick = de.getAttribute("data-dsc-pick") || "";
    var theme = de.getAttribute("data-theme") || "";
    var native = (pick === "native" || theme === "native");
    if (!native && !de.getAttribute("data-dsc-skin")) return false;
    if (!allStyleSheetsReady(doc)) return false;
    if (de.getAttribute("data-dsc-tints") && !de.getAttribute("data-dsc-tint")) return false;
    return true;
  }

  function createCover(opts) {
    opts = opts || {};
    var doc = opts.document;
    var win = opts.window;
    var store = opts.storage;
    var now = opts.now || function () { return Date.now(); };
    var setTimeoutFn = opts.setTimeout || function (fn, ms) { return setTimeout(fn, ms); };
    var clearTimeoutFn = opts.clearTimeout || function (id) { return clearTimeout(id); };
    var raf = opts.raf || function (fn) {
      if (typeof requestAnimationFrame === "function") return requestAnimationFrame(fn);
      return setTimeoutFn(fn, 16);
    };
    var reduced = opts.reduced;
    if (reduced === undefined) reduced = prefersReduced(win);
    var timeoutMs = opts.timeoutMs != null ? opts.timeoutMs : TIMEOUT_MS;
    var fadeInMs = opts.fadeInMs != null ? opts.fadeInMs : FADE_IN_MS;
    var fadeOutMs = opts.fadeOutMs != null ? opts.fadeOutMs : FADE_OUT_MS;
    var settleFrames = opts.settleFrames != null ? opts.settleFrames : SETTLE_FRAMES;
    var quietMs = opts.quietMs != null ? opts.quietMs : QUIET_MS;
    var listFrames = opts.listFrames;
    var detectEmbed = opts.detectEmbed || hasEmbed;
    var hooks = opts.hooks || {};
    var debug = opts.debug;
    if (debug === undefined) debug = debugEnabled(win, store);
    var t0 = now();
    var timeline = [];

    var el = opts.cover || (doc && doc.getElementById && doc.getElementById("srfMindsetCover"));
    var nameEl = opts.nameEl || (doc && doc.getElementById && doc.getElementById("srfCoverName"));
    var state = {
      phase: "idle",
      skinReady: false,
      fontsReady: false,
      sheetsReady: opts.sheetsReady === true,
      layoutKnown: false,
      layoutReady: false,
      expectedFrames: 0,
      frames: Object.create(null),
      shown: false,
      info: null,
      timer: null,
      fadeTimer: null,
      quietTimer: null,
      settleLeft: 0,
      locked: false,
      reason: "",
      lastActivity: 0,
      lastActivityWhy: "",
      lastSkinKey: ""
    };
    var frameSeq = 0;

    function emit(type, extra) {
      if (typeof hooks.onEvent === "function") hooks.onEvent(type, extra || {});
    }

    function log(msg, extra) {
      var rec = { t: now() - t0, msg: msg };
      if (extra !== undefined) rec.extra = extra;
      timeline.push(rec);
      if (!debug) return;
      try {
        if (typeof console !== "undefined" && console.log) {
          if (extra !== undefined) console.log("[srf-cover +" + rec.t + "ms] " + msg, extra);
          else console.log("[srf-cover +" + rec.t + "ms] " + msg);
        }
      } catch (e) {}
    }

    function clearHtmlBg() {
      try {
        if (doc && doc.documentElement && doc.documentElement.style) {
          doc.documentElement.style.background = "";
        }
      } catch (e) {}
    }

    function paint(info) {
      info = info || {};
      state.info = info;
      if (nameEl) {
        nameEl.textContent = info.name || (info.boot ? "Opening desk\u2026" : "Loading desk\u2026");
      }
      if (el) {
        if (info.bg) el.style.background = info.bg;
        if (info.ink) el.style.color = info.ink;
        if (info.accent && el.style.setProperty) el.style.setProperty("--srf-cover-accent", info.accent);
        el.setAttribute("aria-busy", "true");
        el.removeAttribute("hidden");
        if (el.classList) el.classList.toggle("is-reduced", !!reduced);
      }
      if (info.bg && doc && doc.documentElement && doc.documentElement.style) {
        doc.documentElement.style.background = info.bg;
      }
      emit("paint", info);
    }

    function clearTimer() {
      if (state.timer) { clearTimeoutFn(state.timer); state.timer = null; }
      if (state.fadeTimer) { clearTimeoutFn(state.fadeTimer); state.fadeTimer = null; }
      if (state.quietTimer) { clearTimeoutFn(state.quietTimer); state.quietTimer = null; }
    }

    function armTimeout() {
      if (state.timer) clearTimeoutFn(state.timer);
      state.timer = setTimeoutFn(function () {
        state.timer = null;
        log("timeout", { timeoutMs: timeoutMs });
        dismiss("timeout");
      }, timeoutMs);
    }

    function finishHide() {
      if (el) {
        el.setAttribute("hidden", "");
        if (el.classList) {
          el.classList.remove("is-out");
          el.classList.remove("is-pre");
        }
      }
      clearHtmlBg();
      state.shown = false;
      state.phase = "idle";
      log("hidden", { reason: state.reason });
      emit("hidden", { reason: state.reason });
    }

    function hide(reason, mode) {
      if (state.phase === "out" && state.locked) return;
      clearTimer();
      state.locked = true;
      state.reason = reason || "";
      state.phase = "out";
      clearSeed(store);
      if (el) {
        el.setAttribute("aria-busy", "false");
        if (el.classList) el.classList.add("is-out");
      }
      log("hide", { reason: reason, mode: mode, reduced: reduced });
      emit("hide", { reason: reason, mode: mode, reduced: reduced });
      if (mode === "instant" || reduced || !el) {
        finishHide();
      } else {
        state.fadeTimer = setTimeoutFn(finishHide, fadeOutMs);
      }
    }

    function framesReady() {
      var ids = Object.keys(state.frames);
      for (var i = 0; i < ids.length; i++) {
        if (!state.frames[ids[i]].ready) return false;
      }
      return true;
    }

    function visibleTracked() {
      return Object.keys(state.frames).length;
    }

    function framesSatisfied() {
      if (!state.layoutKnown) return false;
      if (!framesReady()) return false;
      if (!state.layoutReady && visibleTracked() < state.expectedFrames) return false;
      return true;
    }

    function sheetsOk() {
      if (typeof opts.sheetsReady === "function") return !!opts.sheetsReady();
      if (opts.sheetsReady === true) return !!state.sheetsReady;
      return allStyleSheetsReady(doc);
    }

    function fontsOk() {
      if (opts.skipFonts) return true;
      if (!state.fontsReady) return false;
      if (doc && opts.sheetsReady == null && opts.skipFonts !== true) return fontsAreReady(doc);
      return true;
    }

    function quietOk() {
      if (quietMs <= 0) return true;
      return (now() - state.lastActivity) >= quietMs;
    }

    function allReady() {
      return !!(state.skinReady && fontsOk() && sheetsOk() && framesSatisfied() && quietOk());
    }

    function dismiss(reason) {
      if (state.phase === "out" && state.locked) return;
      hide(reason, reduced ? "instant" : "fade");
    }

    function settle() {
      if (state.phase !== "waiting" || state.locked) return;
      if (!allReady()) return;
      state.phase = "settling";
      state.settleLeft = settleFrames;
      log("settle", { frames: settleFrames });
      emit("settle", { frames: settleFrames });
      function tick() {
        if (state.phase !== "settling" || state.locked) return;
        if (!allReady()) {
          state.phase = "waiting";
          log("settle-cancel", { why: "not-ready" });
          return;
        }
        state.settleLeft -= 1;
        if (state.settleLeft > 0) { raf(tick); return; }
        dismiss("ready");
      }
      if (settleFrames <= 0) dismiss("ready");
      else raf(tick);
    }

    function check() {
      if (state.phase === "settling") {
        if (!allReady()) {
          state.phase = "waiting";
          log("settle-cancel", { why: "activity" });
        } else return;
      }
      if (state.phase !== "waiting" || state.locked) return;
      if (allReady()) settle();
    }

    function armQuiet() {
      if (state.quietTimer) clearTimeoutFn(state.quietTimer);
      if (quietMs <= 0 || state.locked) return;
      state.quietTimer = setTimeoutFn(function () {
        state.quietTimer = null;
        check();
      }, quietMs);
    }

    function noteActivity(why) {
      if (state.locked && state.phase === "out") return;
      state.lastActivity = now();
      state.lastActivityWhy = why || "";
      log("event", why || "");
      if (state.phase === "settling") {
        state.phase = "waiting";
        log("settle-cancel", { why: why || "event" });
      }
      armQuiet();
      check();
    }

    function frameLoaded(rec) {
      if (!rec || rec.ready) return;
      rec.loaded = true;
      if (!rec.needsAck) {
        rec.ready = true;
        noteActivity("iframe-ready");
      } else if (rec.frame) {
        var embed = detectEmbed(rec.frame);
        if (embed === false) {
          rec.needsAck = false;
          rec.ready = true;
          noteActivity("iframe-ready");
        } else {
          noteActivity("iframe-load");
        }
      } else {
        noteActivity("iframe-load");
      }
    }

    function wireExistingLoad(rec) {
      var frame = rec.frame;
      if (!frame) return;
      try {
        var src = frame.getAttribute ? frame.getAttribute("src") : frame.src;
        if (!src) return;
        if (frame.contentDocument && frame.contentDocument.readyState === "complete") frameLoaded(rec);
      } catch (e) {}
    }

    function ensureRec(frame) {
      if (!frame) return null;
      var id = frame.getAttribute ? frame.getAttribute("data-cover-id") : frame["data-cover-id"];
      if (!id) {
        frameSeq += 1;
        id = "f" + frameSeq;
        if (frame.setAttribute) frame.setAttribute("data-cover-id", id);
        else frame["data-cover-id"] = id;
      }
      if (!state.frames[id]) {
        var embed = detectEmbed(frame);
        var rec = { ready: false, needsAck: embed !== false, frame: frame, loaded: false };
        state.frames[id] = rec;
        noteActivity("iframe-add");
        wireExistingLoad(rec);
      }
      return state.frames[id];
    }

    function scanFrames() {
      if (state.locked || state.phase === "out") return;
      var list = listFrames ? listFrames() : defaultListFrames(doc);
      var seen = Object.create(null);
      var i, f, rec, id;
      for (i = 0; i < list.length; i++) {
        f = list[i];
        if (!isVisibleFrame(f)) continue;
        rec = ensureRec(f);
        if (!rec) continue;
        id = f.getAttribute ? f.getAttribute("data-cover-id") : f["data-cover-id"];
        seen[id] = true;
      }
      Object.keys(state.frames).forEach(function (fid) {
        if (!seen[fid] && !state.frames[fid].ready) {
          state.frames[fid].ready = true;
          noteActivity("iframe-gone");
        }
      });
      check();
    }

    function onFrameLoad(frame) {
      if (state.locked && state.phase === "out") return;
      if (frame && isVisibleFrame(frame)) ensureRec(frame);
      else scanFrames();
      var id = frame && (frame.getAttribute ? frame.getAttribute("data-cover-id") : frame["data-cover-id"]);
      var rec = id && state.frames[id];
      if (rec) frameLoaded(rec);
    }

    function ackFrom(ev) {
      var src = ev && ev.source;
      var d = ev && ev.data;
      var ids = Object.keys(state.frames);
      var i, rec, rom;
      for (i = 0; i < ids.length; i++) {
        rec = state.frames[ids[i]];
        if (rec.ready) continue;
        if (src && rec.frame && rec.frame.contentWindow === src) return rec;
        rom = d && (d.rom || d.id);
        if (rom && rec.frame) {
          var winId = rec.frame.getAttribute && rec.frame.getAttribute("data-rom");
          if (winId && winId === rom) return rec;
        }
      }
      return null;
    }

    function onMessage(ev) {
      var d = ev && ev.data;
      if (!d || d.t !== "mindset-ready") return;
      if (d.desk && d.desk !== "cc.srf") return;
      if (state.locked && state.phase === "out") return;
      var rec = ackFrom(ev);
      if (!rec) {
        scanFrames();
        rec = ackFrom(ev);
      }
      if (rec && !rec.ready) {
        rec.ready = true;
        rec.loaded = true;
        noteActivity("mindset-ready");
      }
      check();
    }

    function markSkinPending() {
      if (!state.skinReady) return;
      state.skinReady = false;
      log("skin-pending");
      noteActivity("skin-pending");
    }

    function markSkinReady(css) {
      var first = !state.skinReady;
      var key = "on";
      if (css && typeof css === "object") key = String(css.bg || "") + "|" + String(css.ink || "") + "|" + String(css.accent || "");
      state.skinReady = true;
      if (css && el) {
        if (css.bg) {
          el.style.background = css.bg;
          if (doc && doc.documentElement && doc.documentElement.style) doc.documentElement.style.background = css.bg;
        }
        if (css.ink) el.style.color = css.ink;
        if (css.accent && el.style.setProperty) el.style.setProperty("--srf-cover-accent", css.accent);
      }
      if (!first && key === state.lastSkinKey) {
        check();
        return;
      }
      state.lastSkinKey = key;
      log(first ? "skin-ready" : "skin-update", css || {});
      emit("skin", css || {});
      noteActivity("skin");
    }

    function markFontsReady() {
      if (!state.fontsReady) log("fonts-ready");
      state.fontsReady = true;
      noteActivity("fonts");
    }

    function markFontsLoading() {
      if (state.fontsReady) log("fonts-reload");
      state.fontsReady = false;
      noteActivity("fonts-loading");
    }

    function markSheetsReady() {
      state.sheetsReady = true;
      noteActivity("sheets");
    }

    function markLayoutKnown(n) {
      state.layoutKnown = true;
      if (n != null && isFinite(+n)) state.expectedFrames = Math.max(0, +n);
      log("layout-known", { expected: state.expectedFrames });
      noteActivity("layout-known");
    }

    function markLayoutReady(n) {
      state.layoutKnown = true;
      state.layoutReady = true;
      if (n != null && isFinite(+n)) state.expectedFrames = Math.max(0, +n);
      log("layout-ready", { expected: state.expectedFrames });
      noteActivity("layout-ready");
    }

    function show(info, mode) {
      paint(info);
      state.shown = true;
      state.phase = "waiting";
      if (el && el.classList) {
        el.classList.remove("is-out");
        if (mode !== "fade" || reduced) el.classList.remove("is-pre");
      }
      emit("show", { mode: mode, reduced: reduced });
    }

    function begin(info) {
      info = info || {};
      state.locked = false;
      state.skinReady = false;
      state.lastSkinKey = "";
      state.fontsReady = !!opts.skipFonts;
      state.sheetsReady = opts.sheetsReady === true ? false : state.sheetsReady;
      if (opts.sheetsReady === true) state.sheetsReady = false;
      state.layoutKnown = false;
      state.layoutReady = false;
      state.expectedFrames = 0;
      state.frames = Object.create(null);
      writeSeed(store, info);
      var wasHidden = !state.shown || (el && (el.hasAttribute && el.hasAttribute("hidden")));
      if (el) {
        if (el.classList) el.classList.remove("is-out");
        el.removeAttribute("hidden");
      }
      log("begin", info);
      if (wasHidden && !reduced && el && el.classList) {
        el.classList.add("is-pre");
        paint(info);
        state.shown = true;
        state.phase = "waiting";
        raf(function () {
          raf(function () {
            if (el && el.classList && state.phase === "waiting") el.classList.remove("is-pre");
          });
        });
        emit("show", { mode: "fade", reduced: reduced });
      } else {
        show(info, "instant");
      }
      noteActivity("begin");
      emit("begin", info);
    }

    function abort(msg) {
      clearSeed(store);
      log("abort", msg || "");
      hide("abort", reduced ? "instant" : "fade");
      emit("abort", { message: msg || "" });
    }

    function startWait(info) {
      var seed = info || readSeed(store) || { boot: true };
      if (!seed.name) seed.name = seed.boot ? "Opening desk\u2026" : "Loading desk\u2026";
      state.locked = false;
      state.skinReady = false;
      state.lastSkinKey = "";
      state.fontsReady = !!opts.skipFonts;
      state.sheetsReady = opts.sheetsReady === true ? false : !!opts.sheetsReady;
      if (opts.sheetsReady === true) state.sheetsReady = false;
      if (typeof opts.sheetsReady === "function") state.sheetsReady = false;
      state.layoutKnown = false;
      state.layoutReady = false;
      state.expectedFrames = 0;
      state.frames = Object.create(null);
      if (el && el.classList) el.classList.remove("is-pre");
      show(seed, "instant");
      log("wait", seed);
      armTimeout();
      noteActivity("start");
      scanFrames();
      emit("wait", seed);
      check();
    }

    return {
      KEY: KEY,
      begin: begin,
      abort: abort,
      startWait: startWait,
      dismiss: dismiss,
      markSkinReady: markSkinReady,
      markSkinPending: markSkinPending,
      markFontsReady: markFontsReady,
      markFontsLoading: markFontsLoading,
      markSheetsReady: markSheetsReady,
      markLayoutKnown: markLayoutKnown,
      markLayoutReady: markLayoutReady,
      noteActivity: noteActivity,
      onMessage: onMessage,
      onFrameLoad: onFrameLoad,
      scanFrames: scanFrames,
      isSkinReady: function () { return state.skinReady; },
      allReady: allReady,
      state: state,
      paint: paint,
      timeline: function () { return timeline.slice(); },
      TIMEOUT_MS: timeoutMs,
      FADE_IN_MS: fadeInMs,
      FADE_OUT_MS: fadeOutMs,
      QUIET_MS: quietMs
    };
  }

  var api = {
    KEY: KEY,
    DEBUG_KEY: DEBUG_KEY,
    TIMEOUT_MS: TIMEOUT_MS,
    FADE_IN_MS: FADE_IN_MS,
    FADE_OUT_MS: FADE_OUT_MS,
    SETTLE_FRAMES: SETTLE_FRAMES,
    QUIET_MS: QUIET_MS,
    create: createCover,
    readSeed: readSeed,
    writeSeed: writeSeed,
    clearSeed: clearSeed,
    isVisibleFrame: isVisibleFrame,
    hasEmbed: hasEmbed,
    isSkinApplied: isSkinApplied,
    sheetIsReady: sheetIsReady,
    allStyleSheetsReady: allStyleSheetsReady,
    fontsAreReady: fontsAreReady,
    readComputedColors: readComputedColors,
    prefersReduced: prefersReduced,
    debugEnabled: debugEnabled
  };

  if (root) root.SRF_MINDSET_COVER = api;

  if (typeof document !== "undefined" && document.getElementById && document.getElementById("srfMindsetCover") && !root.__srfCoverBooted) {
    root.__srfCoverBooted = true;
    var store = null;
    try { store = window.sessionStorage; } catch (e) { store = null; }
    if (!store) store = { getItem: function () { return null; }, setItem: function () {}, removeItem: function () {} };
    var loc = null;
    try { loc = window.localStorage; } catch (e2) { loc = null; }
    var cover = createCover({ document: document, window: window, storage: store, debug: debugEnabled(window, loc) });
    ["begin", "abort", "startWait", "dismiss", "markSkinReady", "markSkinPending", "markFontsReady", "markFontsLoading", "markSheetsReady", "markLayoutKnown", "markLayoutReady", "noteActivity", "onMessage", "onFrameLoad", "scanFrames", "paint", "timeline"].forEach(function (k) {
      api[k] = cover[k];
    });
    api.state = cover.state;
    api.isSkinReady = cover.isSkinReady;
    api.allReady = cover.allReady;

    function checkSkin() {
      if (isSkinApplied(document)) cover.markSkinReady(readComputedColors(document));
      else cover.markSkinPending();
    }

    function hookSheet(link) {
      if (!link || link._srfSheetWired) return;
      link._srfSheetWired = true;
      function done() {
        link._srfSheetDone = true;
        cover.noteActivity("sheet");
        checkSkin();
      }
      if (sheetIsReady(link)) { link._srfSheetDone = true; return; }
      link.addEventListener("load", done);
      link.addEventListener("error", done);
    }
    function hookAllSheets() {
      var list = stylesheetNodes(document), i;
      for (i = 0; i < list.length; i++) hookSheet(list[i]);
    }
    function dismissCover(reason) {
      try { cover.dismiss(reason); } catch (err) {}
    }
    function coverIsUp() {
      var el = document.getElementById("srfMindsetCover");
      if (cover.state && cover.state.shown) return true;
      if (!el || el.hidden) return false;
      if (el.hasAttribute && el.hasAttribute("hidden")) return false;
      return true;
    }
    var coverEl = document.getElementById("srfMindsetCover");
    document.addEventListener("keydown", function (e) {
      var key = e.key || e.keyIdentifier || "";
      var isEsc = key === "Escape" || key === "Esc" || e.keyCode === 27 || e.which === 27;
      if (!isEsc || !coverIsUp()) return;
      e.preventDefault();
      dismissCover("escape");
    }, true);
    if (coverEl) coverEl.addEventListener("click", function () { dismissCover("click"); });

    try {
      hookAllSheets();
      if (typeof MutationObserver !== "undefined") {
        var headObs = new MutationObserver(function () {
          hookAllSheets();
          checkSkin();
        });
        if (document.head) headObs.observe(document.head, { childList: true, subtree: true, attributes: true, attributeFilter: ["href", "rel", "data-dsc-wait"] });
        var mo = new MutationObserver(checkSkin);
        if (document.documentElement) {
          mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-dsc-skin", "data-dsc-tint", "data-dsc-tints", "data-dsc-pick", "data-theme"] });
        }
      }
      document.addEventListener("dsc:tint", function () { checkSkin(); cover.noteActivity("dsc:tint"); });
      document.addEventListener("dsc:change", function () { checkSkin(); cover.noteActivity("dsc:change"); });
      document.addEventListener("load", function (e) {
        var tgt = e.target;
        if (tgt && tgt.tagName === "LINK") { hookSheet(tgt); cover.noteActivity("sheet-load"); checkSkin(); }
        if (tgt && tgt.id && String(tgt.id).indexOf("dsc-") === 0) checkSkin();
        if (tgt && tgt.tagName === "IFRAME") cover.onFrameLoad(tgt);
      }, true);
      var skinPoll = setInterval(function () { checkSkin(); hookAllSheets(); }, 50);
      setTimeout(function () { clearInterval(skinPoll); }, TIMEOUT_MS + 200);

      try {
        if (document.fonts) {
          var fonts = document.fonts;
          function fontsTick() {
            try {
              if (fonts.status === "loading") cover.markFontsLoading();
              else cover.markFontsReady();
            } catch (fe) { cover.markFontsReady(); }
          }
          if (fonts.ready && fonts.ready.then) fonts.ready.then(fontsTick, fontsTick);
          if (fonts.addEventListener) {
            fonts.addEventListener("loading", function () { cover.markFontsLoading(); });
            fonts.addEventListener("loadingdone", fontsTick);
          }
          fontsTick();
        } else {
          cover.markFontsReady();
        }
      } catch (fe2) {
        try { cover.markFontsReady(); } catch (fe3) {}
      }

      document.addEventListener("srf:layout-known", function (e) {
        var n = e && e.detail ? e.detail.expected : 0;
        cover.markLayoutKnown(n);
      });
      document.addEventListener("srf:layout-ready", function (e) {
        var n = e && e.detail ? e.detail.expected : 0;
        cover.markLayoutReady(n);
      });

      window.addEventListener("message", function (e) { cover.onMessage(e); });
      if (typeof MutationObserver !== "undefined") {
        var rootObs = new MutationObserver(function () { cover.scanFrames(); });
        var startObs = function () {
          var world = document.getElementById("world");
          var cab = document.getElementById("cabdock");
          if (world) rootObs.observe(world, { childList: true, subtree: true, attributes: true, attributeFilter: ["src", "hidden", "style"] });
          if (cab) rootObs.observe(cab, { childList: true, subtree: true, attributes: true, attributeFilter: ["src", "hidden", "style"] });
        };
        if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", startObs);
        else startObs();
      }
    } catch (bootErr) {
      try { if (typeof console !== "undefined" && console.error) console.error("[srf-cover] boot failed", bootErr); } catch (e) {}
    }

    try {
      var seed = (typeof window !== "undefined" && window.__srfCoverSeed) || readSeed(store);
      cover.startWait(seed || { boot: true });
      checkSkin();
      hookAllSheets();
    } catch (waitErr) {
      try { if (typeof console !== "undefined" && console.error) console.error("[srf-cover] startWait failed", waitErr); } catch (e) {}
      setTimeout(function () { dismissCover("boot-error"); }, TIMEOUT_MS);
    }
  }

  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : typeof global !== "undefined" ? global : this);
