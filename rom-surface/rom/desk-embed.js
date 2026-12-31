/* ROM Surface Desk · cc.srf · desk embed shim
 * Loaded inside a rom iframe on the desk (injected by the desk server).
 * Stands in for pywebview's api so the SAME shell/caption.js the launcher
 * injects can run here; its window actions are posted to the parent desk.
 */
/* lan-p1: a rom seated under /rom/<id>/ (LAN desk) keeps its root paths ("/api/...")
 * inside that prefix, so fetch / XHR / EventSource / window.open / history stay with this rom. */
(function () {
  "use strict";
  var m = /^\/rom\/[^/]+/.exec(location.pathname);
  if (!m || window.__romFix) return;
  var P = m[0];
  function fix(u) {
    // ARS-21: also prefix relative "api/..." so a missing trailing slash on
    // /rom/<id> cannot send fetches to the desk (or the wrong rom).
    if (typeof u !== "string") {
      try {
        if (typeof Request !== "undefined" && u instanceof Request) {
          var nu = fix(u.url);
          return nu === u.url ? u : new Request(nu, u);
        }
      } catch (e) {}
      return u;
    }
    if (!u || u.charAt(0) === "#" || u.charAt(0) === "?" || u.slice(0, 2) === "//" ||
        u.charAt(0) === "." || /^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(u)) return u;
    if (u.charAt(0) !== "/") u = "/" + u;
    return u.charAt(1) !== "/" &&
      u.indexOf(P + "/") !== 0 && u !== P && u.indexOf("/__desk/") !== 0 &&
      u.indexOf("/skins/") !== 0 &&
      u.indexOf("/mypi/") !== 0 ? P + u : u;
  }
  window.__romFix = fix;
  var f = window.fetch;
  if (f) window.fetch = function (u, o) { return f.call(this, fix(u), o); };
  var xo = XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open = function (meth, u) {
    var a = Array.prototype.slice.call(arguments); a[1] = fix(u); return xo.apply(this, a);
  };
  if (window.EventSource) {
    var ES = window.EventSource;
    window.EventSource = function (u, o) { return new ES(fix(u), o); };
    window.EventSource.prototype = ES.prototype;
  }
  ["pushState", "replaceState"].forEach(function (k) {
    var h = history[k];
    history[k] = function (st, t, u) { return h.call(history, st, t, u == null ? u : fix(String(u))); };
  });
})();
(function () {
  "use strict";
  if (window.__DESK_EMBED) return;
  if (window.parent === window) return; // only when seated on the desk
  // embednest 20261120: a page framed inside a seated rom (mira.ide's preview page) is not a desk window.
  // Its parent rom already wears the shim; running it again here painted a second caption bar and the
  // 8px desk scrollbar inside the rom's own frame. Desk windows and the cab dock are direct children of
  // the desk page, whose window never has __DESK_EMBED (cross-origin desk = access throws = seated).
  try { if (window.parent.__DESK_EMBED) return; } catch (e) {}
  var me = document.currentScript;
  var src = new URL(me && me.src ? me.src : location.href);
  var DESK = src.origin;
  var FIX = window.__romFix || function (u) { return u; }; // lan-p1
  var ID = src.searchParams.get("id") || "";
  var TITLE = src.searchParams.get("title") || "";
  var H = parseInt(src.searchParams.get("h") || "36", 10) || 36;
  var seedMindset = "";
  try { seedMindset = new URLSearchParams(location.search).get("mindset") || ""; } catch (e) {}
  window.__DESK_EMBED = { desk: DESK, id: ID, mindset: seedMindset };
  document.documentElement.setAttribute("data-rosewood-hosted", "true");
  var pinchLock = false;

  function post(t, o) {
    o = o || {};
    o.desk = "cc.srf"; o.t = t; o.id = ID;
    try { window.parent.postMessage(o, DESK); } catch (e) {}
  }
  // for the rom's own code: __DESK_EMBED.post("active", { path }) tells the desk (and its
  // cab dock) which file the rom has open
  window.__DESK_EMBED.post = post;

  // Rosewood OS toasts: a seated ROM asks the desk, which paints one standard toast.
  function hostToast(message, o) {
    if (message && typeof message === "object") { o = message; message = o.message; }
    if (typeof o === "string") o = { kind: o };
    o = o || {};
    post("toast", { message: String(message == null ? "" : message).slice(0, 280), kind: String(o.kind || "info") });
  }
  function hostLog(message, o) {
    o = o || {};
    post("log", { message: String(message == null ? "" : message).slice(0, 280), kind: String(o.kind || "info") });
  }
  window.RosewoodToast = { show: hostToast, hosted: true };
  window.RosewoodLog = { add: hostLog, hosted: true };
  document.addEventListener("rosewood:toast", function (e) { if (e.detail) hostToast(e.detail); });
  document.addEventListener("rosewood:log", function (e) { if (e.detail) hostLog(e.detail.message, e.detail); });

  // dictation: remember the last text field focused in this rom (clicking the desk's mic blurs it),
  // then type the desk's words at its caret. Inputs, textareas and contenteditable; nested frames are out of reach.
  var dictField = null, dictRange = null;
  function editable(el) {
    if (!el || !el.tagName) return false;
    if (el.isContentEditable) return true;
    if (el.tagName === "TEXTAREA") return !el.readOnly && !el.disabled;
    if (el.tagName !== "INPUT" || el.readOnly || el.disabled) return false;
    return /^(text|search|url|email|tel|)$/i.test(el.type || "");
  }
  document.addEventListener("focusin", function (e) { if (editable(e.target)) { dictField = e.target; dictRange = null; } }, true);
  document.addEventListener("selectionchange", function () {
    var s = window.getSelection && window.getSelection();
    if (dictField && dictField.isContentEditable && s && s.rangeCount && dictField.contains(s.anchorNode)) dictRange = s.getRangeAt(0).cloneRange();
  });
  function typeDictation(text) {
    // the field with focus right now wins (it also counts when a rom focused it from code and no focusin reached us);
    // else the last one focused here (clicking the desk's mic can pull focus off it)
    var el = editable(document.activeElement) ? document.activeElement : dictField;
    if (el !== dictField) dictRange = null;
    if (!text || !el || !el.isConnected || !editable(el)) return false;
    try { el.focus({ preventScroll: true }); } catch (e) { el.focus(); }
    if (el.isContentEditable) {
      var s = window.getSelection();
      if (dictRange && s) { s.removeAllRanges(); s.addRange(dictRange); }
      var before = dictRange ? String(dictRange.startContainer.textContent || "").slice(0, dictRange.startOffset) : "";
      var t = (before && !/\s$/.test(before) ? " " : "") + text;
      var ok = false; try { ok = document.execCommand("insertText", false, t); } catch (e) {}
      return ok;
    }
    var a = el.selectionStart == null ? el.value.length : el.selectionStart;
    var b = el.selectionEnd == null ? a : el.selectionEnd;
    var pre = el.value.slice(0, a);
    var txt = (pre && !/\s$/.test(pre) ? " " : "") + text;
    try { el.setSelectionRange(a, b); } catch (e) {}
    var was = el.value, done = false;
    try { done = document.execCommand("insertText", false, txt); } catch (e) {}
    if (!done || el.value === was) {
      el.setRangeText(txt, a, b, "end");
      el.dispatchEvent(new Event("input", { bubbles: true }));
    }
    return true;
  }

  var maxed = false;
  // deskstyle-p1: only the caption's color tokens, only safe-looking values; our own keys only
  var dsKeys = [];
  function deskStyle(vars) {
    var root = document.documentElement;
    dsKeys.forEach(function (k) { root.style.removeProperty(k); });
    dsKeys = [];
    if (!vars || typeof vars !== "object") return;
    Object.keys(vars).forEach(function (k) {
      var v = String(vars[k] || "");
      if (!/^--dex-(cap-bg|cap-ink|cap-rule|font)$/.test(k) || !/^[#a-z0-9(),.%\s"'-]{1,120}$/i.test(v)) return;
      root.style.setProperty(k, v); dsKeys.push(k);
    });
  }
  window.addEventListener("message", function (e) {
    if (e.origin !== DESK || e.source !== window.parent) return;
    var d = e.data || {};
    if (d.desk !== "cc.srf") return;
    if (d.t === "query-dirty") {
      // Drive close: answer for this rom from its own unsaved-work signals. dirty:true when any
      // signal says unsaved; dirty:false only when a signal says clean, or when no editable field
      // holds anything typed. Otherwise no answer, and the desk decides.
      // Only clearly identified search/filter boxes are skipped: type=search, role=searchbox, or an
      // explicit opt-out (data-drive-ignore / data-dirty-ignore). Plain text inputs always count
      // when they hold something other than their starting value.
      var dirty = null;
      try {
        var flag = window.__rosewoodDirty;
        if (typeof flag === "function") flag = flag.call(window);
        var nodes = [document.documentElement, document.body];
        var says = function (v) { return nodes.some(function (n) { return n && n.dataset && n.dataset.dirty === v; }) || !!document.querySelector('[data-dirty="' + v + '"]'); };
        var skip = function (el) {
          var type = String(el.getAttribute("type") || "").toLowerCase();
          if (el.tagName === "INPUT" && type === "search") return true;
          if (String(el.getAttribute("role") || "").toLowerCase() === "searchbox") return true;
          return el.hasAttribute("data-drive-ignore") || el.hasAttribute("data-dirty-ignore");
        };
        var edited = function (el) {
          if (el.tagName === "INPUT") {
            var type = String(el.getAttribute("type") || "text").toLowerCase();
            if (type === "checkbox" || type === "radio") return el.checked !== el.defaultChecked;
            if (type === "file") return !!(el.files && el.files.length);
            if (type === "button" || type === "submit" || type === "reset" || type === "image" || type === "hidden") return false;
            return String(el.value) !== String(el.defaultValue);
          }
          if (el.tagName === "TEXTAREA") return String(el.value) !== String(el.defaultValue);
          if (el.tagName === "SELECT") {
            var opts = el.options, def = -1;
            for (var i = 0; i < opts.length; i++) if (opts[i].defaultSelected) { def = i; break; }
            if (el.multiple) {
              for (var k = 0; k < opts.length; k++) if (opts[k].selected !== opts[k].defaultSelected) return true;
              return false;
            }
            return el.selectedIndex !== (def < 0 ? 0 : def);
          }
          return String(el.textContent || "").trim() !== "";
        };
        var typed = false;
        var fields = document.querySelectorAll("input, textarea, select, [contenteditable=''], [contenteditable='true'], [contenteditable='plaintext-only']");
        for (var j = 0; j < fields.length; j++) {
          var el = fields[j];
          if (el.disabled || el.readOnly || skip(el)) continue;
          if (edited(el)) { typed = true; break; }
        }
        if (flag === true || says("true")) dirty = true;
        else if (flag === false || says("false")) dirty = false;
        else if (typed) dirty = null; // something is typed and no signal says it is saved: let the desk refuse
        else dirty = false;
      } catch (err) { dirty = null; }
      if (dirty !== null) {
        try { window.parent.postMessage({ desk: "cc.srf", t: "dirty-state", query_id: d.query_id, dirty: dirty, autosave: document.documentElement.dataset.autosave === "true", title: document.title || "" }, DESK); } catch (err) {}
      }
      return;
    }
    if (d.t === "sel") selOn = !!d.on; // groups-p1: right-click a selected rom = desk menu
    else if (d.t === "state") maxed = !!d.max;
    else if (d.t === "hand-result") {
      try { window.dispatchEvent(new CustomEvent("desk-hand", { detail: d })); } catch (err) {}
    }
    else if (d.t === "away") document.body.classList.toggle("is-away", !!d.on);
    else if (d.t === "skin") { // skins-p1 / ARS-241: Rosewood OS owns per-ROM Dress-up overrides
      if (d.skin) {
        if (d.override) {
          window.__rwSkinOverride = d.skin;
          if (window.__dsc && typeof window.__dsc.paint === "function") window.__dsc.paint(d.skin);
        } else {
          window.__rwSkinOverride = null;
          if (window.__dsc) {
            if (typeof window.__dsc.pick === "function" && window.__dsc.choice && window.__dsc.choice() !== "system") {
              try { window.__dsc.pick("system"); } catch (err) {}
            }
            window.__dsc.apply(d.skin);
          }
        }
      }
      skinApplied = true;
      announceMindsetReady();
    }
    else if (d.t === "open-help-booklet") {
      var bk = String(d.booklet || "");
      window.__ROSEWOOD_PENDING_BOOKLET = bk;
      try { window.dispatchEvent(new CustomEvent("rosewood-open-help", { detail: { booklet: bk } })); } catch (err) {}
    }
    else if (d.t === "sheets") { // livesheet: a skin file was saved, re-read the sheets in place
      if (window.__dsc && window.__dsc.reloadSheets) window.__dsc.reloadSheets();
    }
    else if (d.t === "deskstyle") deskStyle(d.vars); // deskstyle-p1: title-bar colors from this mindset's desk style
    else if (d.t === "mindset") { // DBX_MINDSET 20261120
      var mid = String(d.id || "");
      if (window.__DESK_EMBED.mindset !== mid) {
        window.__DESK_EMBED.mindset = mid;
        try { window.dispatchEvent(new CustomEvent("desk-mindset", { detail: { id: mid } })); } catch (err) {}
      }
      announceMindsetReady();
    }
    else if (d.t === "wz") { paintWz(d.wz); }
    else if (d.t === "title" && typeof d.title === "string" && d.title) {
      TITLE = d.title;
      window.__DECK_CAPTION_TITLE = TITLE;
      var capLab = document.querySelector("#deck-host-caption .dh-cap-title");
      if (capLab) capLab.textContent = TITLE;
    }
    else if (d.t === "lock") {
      try { window.dispatchEvent(new CustomEvent("desk-lock", { detail: { mode: d.mode || "" } })); } catch (err) {}
    }
    else if (d.t === "pinch-lock") pinchLock = !!d.on;
    else if (d.t === "dictate") post("dictate-result", { ok: typeDictation(String(d.text || "")) });
  });

  // Desk profile skin (not the launcher's active.json). Retries until dsc-load has exposed __dsc.
  // mindset-cover 20261120: after the mindset and skin are on, tell the desk this seat is ready.
  // cover2: wait for the injected skin sheets and fonts (then 2 rAFs) — apply() only starts the load.
  var skinApplied = false;
  var pullDone = false;
  var readyPosted = "";
  var readyArmed = "";
  var skinTries = 0;
  var paintWaiters = [];
  var paintScheduled = false;
  var paintGaveUp = false;
  function paintNowReady() {
    var links = document.querySelectorAll("link[rel='stylesheet'], link[rel~='stylesheet']");
    for (var i = 0; i < links.length; i++) {
      var el = links[i];
      if (el.hasAttribute("data-dsc-wait")) return false;
      if (!(el.getAttribute("href") || el.href)) continue;
      if (el.sheet) {
        try { void el.sheet.cssRules; } catch (err) {
          if (!(err && (err.name === "SecurityError" || err.code === 18))) return false;
        }
      } else if (el.getAttribute("data-srf-sheet") !== "done") {
        if (!el.getAttribute("data-srf-sheet-wired")) {
          el.setAttribute("data-srf-sheet-wired", "1");
          el.addEventListener("load", function () { this.setAttribute("data-srf-sheet", "done"); flushPaintWait(); }, { once: true });
          el.addEventListener("error", function () { this.setAttribute("data-srf-sheet", "done"); flushPaintWait(); }, { once: true });
        }
        return false;
      }
    }
    try { if (document.fonts && document.fonts.status === "loading") return false; } catch (e) {}
    return true;
  }
  function afterPaintReady(fn) {
    paintWaiters.push(fn);
    flushPaintWait();
  }
  function flushPaintWait() {
    if (paintScheduled) return;
    paintScheduled = true;
    // 20261121: retry on a macrotask. fonts.ready.then + a still-loading sheet
    // (while fonts.ready was already settled) spun a microtask loop and froze
    // the desk — cover stuck, then no roms and no clickable menus.
    function retry() {
      paintScheduled = false;
      if (typeof setTimeout === "function") setTimeout(function () { flushPaintWait(); }, 50);
      else flushPaintWait();
    }
    function fire() {
      paintScheduled = false;
      if (!paintGaveUp && !paintNowReady()) {
        retry();
        return;
      }
      var fns = paintWaiters.splice(0, paintWaiters.length);
      for (var i = 0; i < fns.length; i++) try { fns[i](); } catch (e) {}
    }
    function go() {
      if (!paintGaveUp && !paintNowReady()) {
        retry();
        return;
      }
      var n = 2;
      function raf() {
        if (!paintGaveUp && !paintNowReady()) { retry(); return; }
        if (--n > 0) {
          if (typeof requestAnimationFrame === "function") requestAnimationFrame(raf);
          else setTimeout(raf, 16);
          return;
        }
        fire();
      }
      raf();
    }
    go();
  }
  setTimeout(function () { paintGaveUp = true; flushPaintWait(); }, 4000);
  try {
    if (document.fonts && document.fonts.addEventListener) {
      document.fonts.addEventListener("loading", function () { flushPaintWait(); });
      document.fonts.addEventListener("loadingdone", function () { flushPaintWait(); });
    }
  } catch (e) {}
  if (typeof MutationObserver !== "undefined" && document.head) {
    new MutationObserver(function () { flushPaintWait(); }).observe(document.head, { childList: true, subtree: true, attributes: true, attributeFilter: ["href", "rel", "data-dsc-wait"] });
  }
  function announceMindsetReady() {
    if (!skinApplied && !pullDone) return;
    var mid = String((window.__DESK_EMBED && window.__DESK_EMBED.mindset) || seedMindset || "");
    var key = mid + ":" + (skinApplied ? "on" : "none");
    if (readyPosted === key || readyArmed === key) return;
    readyArmed = key;
    afterPaintReady(function () {
      if (readyPosted === key) return;
      readyPosted = key;
      post("mindset-ready", { mindset: mid, rom: ID });
    });
  }
  function pullSkin() {
    fetch(DESK + "/skins/active", { cache: "no-store" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        if (d && d.skin && window.__dsc) {
          window.__dsc.apply(d.skin);
          skinApplied = true;
        }
        if (window.__dsc || skinTries > 20) {
          pullDone = true;
          announceMindsetReady();
        }
      })
      .catch(function () {
        if (window.__dsc || skinTries > 20) {
          pullDone = true;
          announceMindsetReady();
        }
      });
  }
  pullSkin();
  if (!window.__dsc || !skinApplied) {
    var skinTimer = setInterval(function () {
      skinTries += 1;
      pullSkin();
      if (skinApplied) clearInterval(skinTimer);
      else if (skinTries > 20) { pullDone = true; clearInterval(skinTimer); announceMindsetReady(); }
    }, 50);
  }

  var lastMax = 0;
  var api = {
    minimize: function () { post("min"); },
    toggle_maximize: function () {
      // DBL_FIX 20261015: caption.js and this shim both answer a title-bar double-click;
      // one toggle per gesture, so a second call inside 350 ms is the same gesture.
      var now = Date.now();
      if (now - lastMax < 350) {
        return Promise.resolve((maxed ? "maximized" : "standard") + ":" + innerWidth + "x" + innerHeight);
      }
      lastMax = now;
      post("max");
      maxed = !maxed;
      return Promise.resolve((maxed ? "maximized" : "standard") + ":" + innerWidth + "x" + innerHeight);
    },
    close: function () { post("close"); },
    reload: function () { location.reload(); },
    hard_refresh: function () {
      // real restart: the desk kills the rom's listener, relaunches it, then every desk window reloads
      return fetch(DESK + "/api/rom/" + encodeURIComponent(ID) + "/restart", { method: "POST" })
        .then(function (r) { return r.json(); })
        .then(function (d) {
          if (d && d.ok) { stamp = d.stamp; location.reload(); }
          else hostToast("Restart failed: " + ((d && d.message) || "no answer"), "error");
        })
        .catch(function () { hostToast("Restart failed: the desk did not answer", "error"); });
    },
    open_deck: function () { post("deck"); },
    home: function () { post("deck"); },
    // pop-outs become desk windows; with no url (Ctrl+N) it stays "open in its own window"
    new_window: function (url, width, height, minW, minH, title, house) {
      if (!url) { post("own"); return "ok"; }
      return popout(url, width, height, title, house) ? "ok" : "err: pop-out refused";
    },
    go: function (p) { location.assign(FIX(p)); },
    // the desk window owns the native folder dialog; a seated rom does not
    open_rom: function (rom, path) {
      post("open-rom", { rom: String(rom || ""), path: String(path || "") });
    },
    pick_folder: function () {
      return new Promise(function (resolve) {
        var token = Math.random().toString(36).slice(2);
        var timer = setTimeout(function () {
          window.removeEventListener("message", onMsg);
          resolve("");
        }, 180000);
        function onMsg(e) {
          if (e.origin !== DESK || e.source !== window.parent) return;
          var d = e.data || {};
          if (d.desk !== "cc.srf" || d.t !== "picked" || d.token !== token) return;
          clearTimeout(timer);
          window.removeEventListener("message", onMsg);
          resolve(String(d.path || ""));
        }
        window.addEventListener("message", onMsg);
        post("pick", { kind: "folder", token: token });
      });
    }
    // no resize(): the desk's own grip resizes the window
  };
  window.pywebview = { api: api, __desk: true };

  // a restart from any window of this rom bumps its stamp; every open window reloads
  var stamp = null;
  setInterval(function () {
    fetch(DESK + "/api/rom/" + encodeURIComponent(ID) + "/stamp", { cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        var s = (d && d.stamp) || 0;
        if (stamp === null) stamp = s;
        else if (s !== stamp) { stamp = s; location.reload(); }
      })
      .catch(function () {});
  }, 3000);

  function popout(url, width, height, title, key) {
    var u;
    try { u = new URL(FIX(String(url)), location.href); } catch (e) { return false; }
    if (u.origin !== location.origin) return false; // only this rom's own pages
    post("popout", { url: u.href, w: +width || 0, h: +height || 0, title: String(title || ""), key: String(key || "") });
    return true;
  }
  // same-rom window.open(...) also lands on the desk; outside links keep the browser's way
  var nativeOpen = window.open;
  window.open = function (url, name, features) {
    var u;
    try { u = new URL(FIX(String(url || "")), location.href); } catch (e) { u = null; }
    if (u && u.origin === location.origin) {
      var f = String(features || ""), mw = /width=(\d+)/.exec(f), mh = /height=(\d+)/.exec(f);
      popout(u.href, mw ? +mw[1] : 0, mh ? +mh[1] : 0, "", String(name || ""));
      return { closed: false, focus: function () {}, close: function () {}, postMessage: function () {} };
    }
    return nativeOpen.apply(window, arguments);
  };

  var selOn = false;
  document.addEventListener("contextmenu", function (e) {
    // the rom's title bar (the part you drag, not its buttons): the desk opens that rom's menu
    var t = e.target;
    if (t && t.closest && t.closest(DRAG) && !t.closest(NOT)) {
      e.preventDefault();
      post("title-ctx", { cx: e.clientX, cy: e.clientY, iw: innerWidth, ih: innerHeight });
      return;
    }
    if (t && t.closest && (t.closest("input, textarea, select") || t.isContentEditable)) return; // cc.spl: a text field keeps its own menu, even in a selection
    if (!selOn) return;
    e.preventDefault();
    post("ctx", { cx: e.clientX, cy: e.clientY, iw: innerWidth, ih: innerHeight });
  }, true);

  // ---- drag (pywebview does this natively in the launcher) ----
  // ARS-21: iPad Safari fires pointercancel when an iframe window moves or it
  // thinks a scroll started. touch-action:none, non-passive touch listeners,
  // and ending a touch drag on touchend (not pointercancel) keep the move going.
  // Touch travel uses screenX; movementX is often 0 on iOS. Mouse still uses
  // movementX so the desk does not shake when the window catches the cursor.
  var DRAG = "[data-deck-drag], .pywebview-drag-region, .dh-cap-drag, #deck-host-caption";
  var NOT = "button, a, input, select, textarea, [contenteditable], [data-deck-menu], [data-act], [data-deck-window-controls], #deck-host-menu";
  function bindPtr(el, type, fn) {
    el.addEventListener(type, fn, { capture: true, passive: false });
  }
  function dropPtr(el, type, fn) {
    el.removeEventListener(type, fn, { capture: true, passive: false });
    el.removeEventListener(type, fn, true);
  }
  function evPoint(ev) {
    var t = ev;
    if (ev.changedTouches && ev.changedTouches.length) t = ev.changedTouches[0];
    else if (ev.touches && ev.touches.length) t = ev.touches[0];
    return { clientX: t.clientX, clientY: t.clientY, screenX: t.screenX, screenY: t.screenY,
      movementX: ev.movementX, movementY: ev.movementY };
  }
  function evOurs(ev, pid) {
    if (ev.type.indexOf("touch") === 0) return true;
    return ev.pointerId === pid;
  }
  document.addEventListener("pointerdown", function () { post("dismiss-pointer"); }, true);
  document.addEventListener("pointerdown", function (e) {
    var pinning = !!(document.body.classList.contains("is-pin") && e.target.closest && e.target.closest("img"));
    if (!pinning) post("focus", (e.shiftKey || e.ctrlKey) && e.button === 0 ? { mod: 1 } : null);
    if ((e.button !== 0 && e.pointerType === "mouse") || !e.target.closest) return;
    if (!e.target.closest(DRAG) || e.target.closest(NOT)) return;
    e.preventDefault();
    var el = e.target, pid = e.pointerId, moved = false, ended = false;
    var pt0 = evPoint(e);
    var sx = pt0.screenX, sy = pt0.screenY, ox = pt0.clientX, oy = pt0.clientY;
    var accX = 0, accY = 0, unit = 1, ready = false, useScreen = e.pointerType !== "mouse";
    try { el.setPointerCapture(pid); } catch (_) {}
    // movementX is how far the pointer traveled, not where it sits inside the frame.
    // clientX jumps backward once the window catches the cursor, and that jump is
    // what made the desk shake. Hold the first few pixels so the scale can be read
    // before the window has moved.
    post("drag-start", { cx: ox, cy: oy, iw: window.innerWidth, ih: window.innerHeight });
    function travel(ev) {
      var p = evPoint(ev);
      accX += p.movementX || 0;
      accY += p.movementY || 0;
      var cdx = p.clientX - ox, cdy = p.clientY - oy;
      var md = Math.hypot(accX, accY), cd = Math.hypot(cdx, cdy);
      var sd = Math.hypot((p.screenX || 0) - sx, (p.screenY || 0) - sy);
      if (!ready) {
        if (md < 6 && cd < 6 && sd < 6) return;
        ready = true;
        if (md >= 1 && cd >= 1) {
          var u = cd / md;
          if (u > 0.2 && u < 5) unit = u;
        } else if (md < 1) useScreen = true;
      }
      moved = true;
      var msg = { cx: p.clientX, cy: p.clientY, iw: window.innerWidth, ih: window.innerHeight };
      if (useScreen) { msg.dx = p.screenX - sx; msg.dy = p.screenY - sy; }
      else { msg.mx = accX * unit; msg.my = accY * unit; }
      post("drag", msg);
    }
    function mv(ev) {
      if (!evOurs(ev, pid)) return;
      if (ev.cancelable) ev.preventDefault();
      travel(ev);
    }
    function finish(ev) {
      if (ended) return;
      if (ev && ev.type.indexOf("pointer") === 0 && ev.pointerId !== pid) return;
      if (ev && ev.type === "pointercancel" && e.pointerType !== "mouse") return;
      ended = true;
      dropPtr(window, "pointermove", mv);
      dropPtr(window, "pointerup", finish);
      dropPtr(window, "pointercancel", finish);
      dropPtr(window, "touchmove", mv);
      dropPtr(window, "touchend", finish);
      dropPtr(window, "touchcancel", finish);
      post("drag-end", { moved: moved });
      if (pinning && !moved) post("focus");
    }
    bindPtr(window, "pointermove", mv);
    bindPtr(window, "pointerup", finish);
    bindPtr(window, "pointercancel", finish);
    bindPtr(window, "touchmove", mv);
    bindPtr(window, "touchend", finish);
    bindPtr(window, "touchcancel", finish);
  }, { capture: true, passive: false });

  // a [data-hand] picture or page can be carried onto another rom (the desk does the crossing)
  var HAND_MAX = 8 * 1024 * 1024;
  var DOC_MAX = 4 * 1024 * 1024;
  function readHand(el) {
    var url = el.currentSrc || el.src || "";
    if (!url) return Promise.reject(new Error("no image"));
    return fetch(url).then(function (r) {
      if (!r.ok) throw new Error("could not read the image");
      var len = +(r.headers.get("Content-Length") || 0);
      if (len > HAND_MAX) throw new Error("that image is too large to drop");
      return r.blob();
    }).then(function (blob) {
      if (!blob || blob.size > HAND_MAX) throw new Error("that image is too large to drop");
      return new Promise(function (resolve, reject) {
        var reader = new FileReader();
        reader.onload = function () { resolve(String(reader.result || "")); };
        reader.onerror = function () { reject(new Error("could not read the image")); };
        reader.readAsDataURL(blob);
      });
    });
  }
  function readDoc(el) {
    var url = el.getAttribute("data-hand-url") || "";
    if (!url) return Promise.reject(new Error("no page"));
    return fetch(url, { cache: "no-store" }).then(function (r) {
      return r.json().catch(function () { return { ok: false, error: "could not read that page" }; });
    }).then(function (j) {
      if (!j || !j.ok) throw new Error((j && j.error) || "could not read that page");
      var n = String(j.page || "").length + String(j.body || "").length + String(j.meta || "").length + String(j.tags_yaml || "").length + String(j.notes || "").length;
      if (n > DOC_MAX) throw new Error("that page is too large to drop");
      return j;
    });
  }
  document.addEventListener("pointerdown", function (e) {
    if ((e.button !== 0 && e.pointerType === "mouse") || !e.target.closest) return;
    var el = e.target.closest("[data-hand]");
    if (!el) return;
    var kind = el.getAttribute("data-hand");
    if (kind !== "image" && kind !== "doc" && kind !== "color") return;
    if (kind === "image") {
      if (e.target.closest(NOT) || document.body.classList.contains("is-pin")) return;
    } else if (kind === "color") {
      if (e.target.closest("button.drop, input, select, textarea")) return;
    } else if (e.target.closest("button.pop, input, select, textarea, [contenteditable]")) return;
    var name = el.getAttribute("data-hand-name") || el.alt || (kind === "doc" ? "page" : "image");
    var from = el.getAttribute("data-hand-path") || "";
    var pid = e.pointerId, started = false, reading = null, ended = false;
    var pt0 = evPoint(e), sx = pt0.clientX, sy = pt0.clientY;
    function where(ev) {
      var p = evPoint(ev);
      return { cx: p.clientX, cy: p.clientY, iw: window.innerWidth, ih: window.innerHeight };
    }
    function mv(ev) {
      if (!evOurs(ev, pid)) return;
      if (ev.cancelable) ev.preventDefault();
      var p = evPoint(ev);
      if (!started) {
        if (Math.hypot(p.clientX - sx, p.clientY - sy) < 6) return;
        started = true;
        try { el.setPointerCapture(pid); } catch (_) {}
        reading = kind === "doc" ? readDoc(el) : kind === "color" ? Promise.resolve(el.getAttribute("data-hand-hex") || "") : readHand(el);
        post("hand-start", Object.assign({ kind: kind, name: name }, where(ev)));
      }
      post("hand", where(ev));
    }
    function up(ev) {
      if (ended) return;
      if (ev && ev.type.indexOf("pointer") === 0 && ev.pointerId !== pid) return;
      if (ev && ev.type === "pointercancel" && e.pointerType !== "mouse") return;
      ended = true;
      dropPtr(window, "pointermove", mv);
      dropPtr(window, "pointerup", up);
      dropPtr(window, "pointercancel", up);
      dropPtr(window, "touchmove", mv);
      dropPtr(window, "touchend", up);
      dropPtr(window, "touchcancel", up);
      if (!started) return;
      window.addEventListener("click", function stop(click) {
        click.preventDefault();
        click.stopPropagation();
        window.removeEventListener("click", stop, true);
      }, true);
      var at = where(ev);
      var fail = kind === "doc" ? "could not read that page" : kind === "color" ? "that color did not come across" : "could not read the image";
      (reading || Promise.reject(new Error(fail))).then(function (payload) {
        if (kind === "color") {
          post("hand-end", Object.assign({ kind: "color", name: name, hex: String(payload || "") }, at));
          return;
        }
        if (kind === "doc") {
          post("hand-end", Object.assign({
            kind: "doc",
            name: payload.name || name,
            title: payload.title || name,
            body: payload.body || "",
            tags: payload.tags || "",
            rosedoc: !!payload.rosedoc,
            page: payload.page || "",
            meta: payload.meta || "",
            tags_yaml: payload.tags_yaml || "",
            notes: payload.notes || ""
          }, at));
          return;
        }
        post("hand-end", Object.assign({ kind: "image", name: name, src: payload, path: from }, at));
      }).catch(function (err) {
        post("hand-end", Object.assign({ kind: kind, name: name, error: (err && err.message) || fail }, at));
      });
    }
    bindPtr(window, "pointermove", mv);
    bindPtr(window, "pointerup", up);
    bindPtr(window, "pointercancel", up);
    bindPtr(window, "touchmove", mv);
    bindPtr(window, "touchend", up);
    bindPtr(window, "touchcancel", up);
  }, { capture: true, passive: false });
  document.addEventListener("dblclick", function (e) {
    if (!e.target.closest || !e.target.closest(DRAG) || e.target.closest(NOT)) return;
    api.toggle_maximize();
  }, true);
  window.addEventListener("focus", function () {
    if (document.body.classList.contains("is-pin") && document.body.classList.contains("is-away")) return;
    post("focus");
  });
  window.addEventListener("desk-layer", function (e) {
    var mode = e.detail && e.detail.mode;
    post("layer", { mode: mode === "bg" || mode === "pin" ? mode : "" });
  });
  window.addEventListener("desk-fit", function (e) {
    var fit = e.detail && e.detail.fit;
    if (fit === "center" || fit === "fill" || fit === "stretch" || fit === "tile") post("fit", { fit: fit });
  });
  window.addEventListener("desk-wake", function () { post("focus"); });
  // a popped file rests without its frame once the window is no longer the one in hand
  if (/\/pop\.html$/i.test(location.pathname)) {
    window.addEventListener("blur", function () {
      setTimeout(function () { if (!document.hasFocus()) post("rest"); }, 0);
    });
  }
  // the desk can't see wheel/keys inside the iframe, so this frame forwards them (zoomrework 20261119):
  //   plain scroll stays in this rom (and never chains out to the desk);
  //   Shift+scroll = zoom the desk around the cursor; Ctrl+scroll / pinch = scale this window.
  // Ctrl+wheel never reaches the browser, so the rom itself is never page-zoomed.
  (function () {
    var st = document.createElement("style");
    st.setAttribute("data-srf-wheel", "1");
    st.textContent = "html,body{overscroll-behavior:contain;height:100%;min-height:100%;box-sizing:border-box}html[data-rosewood-hosted=\"true\"] [data-rw-standalone-header],html[data-rosewood-hosted=\"true\"] #deck-host-caption{display:none!important}"
      + "[data-deck-drag],.pywebview-drag-region,.dh-cap-drag,#deck-host-caption,[data-hand]{touch-action:none;-webkit-user-select:none;user-select:none}";
    (document.head || document.documentElement).appendChild(st);
    // ARS-21: iOS iframes often compute height:100% as 0, which collapses a
    // flex main (DATBOX bins live there). Pin the seat to the iframe's pixels.
    function fillSeat() {
      var h = window.innerHeight, w = window.innerWidth;
      if (!(h > 0) || !(w > 0)) return;
      var rs = document.documentElement.style, bs = document.body && document.body.style;
      rs.height = h + "px";
      rs.minHeight = h + "px";
      if (bs) { bs.height = h + "px"; bs.minHeight = h + "px"; }
    }
    fillSeat();
    window.addEventListener("resize", fillSeat);
    window.addEventListener("pageshow", fillSeat);
    if (window.visualViewport) visualViewport.addEventListener("resize", fillSeat);
  })();
  function at(e) { return { cx: e.clientX, cy: e.clientY, iw: window.innerWidth, ih: window.innerHeight }; }
  window.addEventListener("wheel", function (e) {
    var ctrl = e.ctrlKey || e.metaKey;
    if (!ctrl && !e.shiftKey) return;
    e.preventDefault(); e.stopImmediatePropagation();
    if (ctrl) post("wheel", Object.assign({ dy: e.deltaY, mode: e.deltaMode }, at(e)));
    else post("desk-zoom", Object.assign({ dx: e.deltaX, dy: e.deltaY, mode: e.deltaMode }, at(e)));
  }, { capture: true, passive: false });
  // ipadzoom 20261121: two-or-more touches are forwarded so the desk can pinch-zoom
  // and pan the world, even when the fingers start in this iframe. One touch is
  // left alone (rom clicks, caption drag). Trackpad Ctrl+wheel / gesture pinch
  // still posts "wheel" and scales this window, as before.
  var touchActive = 0;
  function touchPts(ev) {
    var out = [], list = ev.touches || [], i, t;
    for (i = 0; i < list.length; i++) {
      t = list[i];
      out.push({ id: t.identifier, cx: t.clientX, cy: t.clientY, iw: window.innerWidth, ih: window.innerHeight });
    }
    return out;
  }
  function onDeskTouch(ev) {
    touchActive = ev.touches ? ev.touches.length : 0;
    var many = touchActive >= 2 || pinchLock;
    if (many && ev.cancelable) ev.preventDefault();
    if (many || ev.type === "touchstart" || ev.type === "touchend" || ev.type === "touchcancel") {
      post("fingers", { ev: ev.type, pts: touchPts(ev) });
    }
  }
  document.addEventListener("touchstart", onDeskTouch, { capture: true, passive: false });
  document.addEventListener("touchmove", onDeskTouch, { capture: true, passive: false });
  document.addEventListener("touchend", onDeskTouch, { capture: true, passive: false });
  document.addEventListener("touchcancel", onDeskTouch, { capture: true, passive: false });
  var gestS = 1;
  window.addEventListener("gesturestart", function (e) {
    e.preventDefault();
    gestS = e.scale || 1;
  }, { capture: true, passive: false });
  window.addEventListener("gesturechange", function (e) {
    e.preventDefault();
    // a finger pinch is the desk's; a trackpad pinch still scales this window
    if (pinchLock || touchActive >= 2) return;
    var s = e.scale || 1, k = s / (gestS || 1);
    gestS = s;
    post("wheel", Object.assign({ k: k }, at(e)));
  }, { capture: true, passive: false });
  window.addEventListener("gestureend", function (e) { e.preventDefault(); }, { capture: true, passive: false });
  window.addEventListener("keydown", function (e) {
    if (e.key === "F11") { e.preventDefault(); e.stopImmediatePropagation(); post("takeover"); }
    else if (e.key === "Escape") post("esc");
    var ctrl = e.ctrlKey || e.metaKey;
    if (ctrl && !e.altKey && (e.code === "Backquote" || e.key === "~" || e.key === "\u0060")) {
      e.preventDefault(); e.stopImmediatePropagation(); post("terminal"); return;
    }
    if (ctrl && (e.key === "0" || e.code === "Digit0" || e.code === "Numpad0")) {
      e.preventDefault(); e.stopImmediatePropagation(); post("wz-reset");
    } else if (ctrl && (e.key === "=" || e.key === "+" || e.code === "Equal" || e.code === "NumpadAdd")) {
      e.preventDefault(); e.stopImmediatePropagation(); post("wz-by", { delta: 0.1 });
    } else if (ctrl && (e.key === "-" || e.key === "_" || e.code === "Minus" || e.code === "NumpadSubtract")) {
      e.preventDefault(); e.stopImmediatePropagation(); post("wz-by", { delta: -0.1 });
    }
  }, true);

  var wzLab = null, lastWz = 1;
  function paintWz(z) {
    lastWz = (z == null ? 1 : +z) || 1;
    if (!wzLab) wzLab = document.querySelector("#deck-host-caption .dh-cap-zoom");
    if (wzLab) {
      wzLab.textContent = Math.round(lastWz * 100) + "%";
      wzLab.dataset.tip = "Window zoom \u00b7 click for 100% \u00b7 pinch / Ctrl+scroll or Ctrl+plus/minus";
    }
  }
  function wireWinZoomCaption() {
    var cap = document.getElementById("deck-host-caption");
    if (!cap || cap.__srfWz) return !!cap;
    cap.__srfWz = true;
    wzLab = cap.querySelector(".dh-cap-zoom");
    if (wzLab) {
      wzLab.addEventListener("click", function (e) {
        e.preventDefault();
        e.stopPropagation();
        e.stopImmediatePropagation();
        post("wz-reset");
      }, true);
    }
    var slot = cap.querySelector("[data-deck-window-controls]") || cap.querySelector(".dh-cap-btns");
    if (slot && !slot.querySelector("[data-srf-take]")) {
      var b = document.createElement("button");
      b.type = "button";
      b.className = "dh-cap-btn";
      b.setAttribute("data-srf-take", "1");
      b.dataset.tip = "Take over the screen (F11 \u00b7 Esc to leave)";
      b.textContent = "\u26f6";
      b.addEventListener("click", function (e) {
        e.preventDefault();
        e.stopPropagation();
        post("takeover");
      });
      slot.insertBefore(b, slot.firstChild);
    }
    if (window.deckHostZoom) try { window.deckHostZoom(1); } catch (err) {}
    paintWz(lastWz);
    return true;
  }

  // A small restart in the rom's own header (its window controls: the launcher caption or the rom's integrated
  // header). The big footer Restart on the desk window is only for a rom that stopped answering. A rom that
  // repaints its header gets the button back on the next check.
  function wireRestartButton() {
    var slot = document.querySelector("[data-deck-window-controls]") || document.querySelector(".dh-cap-btns");
    if (!slot || slot.querySelector("[data-srf-restart]")) return;
    var rb = document.createElement("button");
    rb.type = "button";
    rb.className = "dh-cap-btn";
    rb.setAttribute("data-srf-restart", "1");
    rb.dataset.tip = "Restart this rom";
    rb.setAttribute("aria-label", "Restart this rom");
    rb.textContent = "\u21bb";
    rb.addEventListener("click", function (e) {
      e.preventDefault();
      e.stopPropagation();
      post("restart");
    });
    slot.insertBefore(rb, slot.firstChild);
  }

  // ---- Option 1 (ARS-241): Rosewood OS owns the single .rw-win-bar on .srf-win; retire legacy caption.js inside hosted iframes ----
  function seat() {
    if (document.documentElement.getAttribute("data-rosewood-hosted") === "true") return;
    window.__DECK_CAPTION_TITLE = TITLE || document.title || "rom";
    window.__DECK_CAPTION_H = H;
    var s = document.createElement("script");
    s.src = DESK + "/__desk/caption.js";
    s.onload = function () {
      if (TITLE) {
        var capLab = document.querySelector("#deck-host-caption .dh-cap-title");
        if (capLab) capLab.textContent = TITLE;
      }
      if (!wireWinZoomCaption()) setTimeout(wireWinZoomCaption, 0);
    };
    var tries = 0, timer = setInterval(function () {
      tries += 1;
      if (wireWinZoomCaption() || tries > 40) clearInterval(timer);
    }, 50);
    (document.head || document.documentElement).appendChild(s);
    setInterval(wireRestartButton, 1000);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", seat);
  else seat();
  post("hello");
  // ARS-241: ask the desk for this ROM's effective skin once the loader exists, so a
  // per-ROM Dress-up override is not lost if the iframe load message raced ahead.
  (function askSkin(tries) {
    if (window.__dsc) { post("dsc:ready"); return; }
    if (tries > 40) { post("dsc:ready"); return; }
    setTimeout(function () { askSkin(tries + 1); }, 50);
  })(0);
})();
