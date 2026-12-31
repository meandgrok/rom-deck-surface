/* ROM Surface Desk · cc.srf — infinite canvas + rom windows */
(function () {
  "use strict";
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var vp = $("#viewport"), world = $("#world"), hello = $("#hello");
  var zoomRead = $("#resetView"), whisper = $("#whisper");
  var Z_MIN = 0.15, Z_MAX = 3, GRID = 32;
  var view = { x: 60, y: 40, z: 1 };
  var wins = {};            // id -> {el, x, y, w, h, z, spec}
  var cabActive = {};       // CAB_FOLLOW 20261120: window id -> last path announced to CAB
  var winDirty = {};        // DRIVE_SURFACE: window id -> { dirty: bool, reason: string }
  var winCallerDirty = {};  // DRIVE_SURFACE: separate locks set through POST /api/drive/dirty
  var winDoc = {};          // DRIVE_SURFACE: live document title and file reported by the ROM
  var winItem = {};         // DRIVE_SURFACE: window id -> last opened item/path
  var activeMindset = "";   // DBX_MINDSET 20261120: current Surface profile id, posted to seated roms
  var memory = { view: null, windows: {} };
  var topZ = 10;
  // multi-monitor: ?view=N = this monitor's own pan/zoom (0 = the main one, kept in layout.json)
  var VIEW_N = +((/[?&]view=(\d+)/.exec(location.search) || [])[1] || 0);
  var VIEW_KEY = "cc.srf.view." + VIEW_N;
  // sync-p2: this window's id (to skip our own echoes) + what the server last holds per item
  var CLIENT = Math.random().toString(36).slice(2) + Date.now().toString(36);
  var sentRows = {}, sentDock = "[]", sentSettings = "", sentView = "", gripW = null;
  // span-p1: one window over every monitor; ?span=x,y,w,h;... = each monitor in page px (first = primary)
  var SCREENS = (function () {
    var m = /[?&]span=([\d,;-]+)/.exec(location.search);
    if (!m) return null;
    var r = m[1].split(";").map(function (s) { var a = s.split(",").map(Number); return { x: a[0], y: a[1], w: a[2], h: a[3] }; })
      .filter(function (s) { return s.w > 0 && s.h > 0; });
    return r.length > 1 ? r : null;
  })();
  // groups-p1: titled frames holding roms; members' x/y are inside the frame (unscaled)
  var groups = {}, sentGroups = {}, sel = {}, GBAR = 30, grpDrag = "";
  var seekMute = 0;      // >0: do not pan (boot reopen, or sync from another desk window)
  var pendingSummon = ""; // open this id at the current view centre once it appears

  function api(path, body) {
    var o = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
    return fetch(path, o).then(function (r) { return r.json().catch(function () { return { ok: false, error: "bad reply" }; }); });
  }
  function say(msg) {
    if (window.RosewoodToast) { window.RosewoodToast.status(msg || ""); return; }
    if (whisper) whisper.textContent = msg || "";
  }
  function logAct(msg, source) { if (window.RosewoodLog) window.RosewoodLog.add(msg, { source: source || "Rosewood OS" }); }
  function winName(w) { return (w && (w.displayTitle || (w.spec && (w.spec.title || w.spec.id)))) || "ROM"; }

  // ---------- view ----------
  function paint() {
    world.style.transform = "translate(" + view.x + "px," + view.y + "px) scale(" + view.z + ")";
    var g = GRID * view.z, G = g * 4;
    var dsb = window.__srfDeskBg ? window.__srfDeskBg(view) : null; // deskstyle-p1: this mindset's background
    vp.classList.toggle("has-ds-bg", !!dsb); // srfmenu: her desk style background hides the skin's desk texture
    if (dsb) {
      vp.style.backgroundImage = dsb.image; vp.style.backgroundSize = dsb.size; vp.style.backgroundPosition = dsb.position;
    } else {
    vp.style.backgroundImage =
      "linear-gradient(var(--srf-desk-grid-major) 1px, transparent 1px)," +
      "linear-gradient(90deg, var(--srf-desk-grid-major) 1px, transparent 1px)," +
      "linear-gradient(var(--srf-desk-grid) 1px, transparent 1px)," +
      "linear-gradient(90deg, var(--srf-desk-grid) 1px, transparent 1px)";
    vp.style.backgroundSize = G + "px " + G + "px," + G + "px " + G + "px," + g + "px " + g + "px," + g + "px " + g + "px";
    var p = view.x + "px " + view.y + "px";
    vp.style.backgroundPosition = [p, p, p, p].join(",");
    }
    if (zoomRead) zoomRead.textContent = Math.round(view.z * 100) + "%";
    if (window.__dockZoom) window.__dockZoom();
    if (window.__markCamPins) window.__markCamPins();
    Object.keys(wins).forEach(function (k) { var w = wins[k]; if (w.max) fitMax(w); else place(w); });
    hello.hidden = Object.keys(wins).length > 0;
  }
  window.__srfRepaint = function () { paint(); };
  function zoomAt(cx, cy, nz) {
    nz = Math.max(Z_MIN, Math.min(Z_MAX, nz));
    var wx = (cx - view.x) / view.z, wy = (cy - view.y) / view.z;
    view.z = nz; view.x = cx - wx * nz; view.y = cy - wy * nz;
    paint(); remember();
  }
  function toggleDeskFullscreen() {
    if (SCREENS) return "span"; // already covering every monitor
    var host = window.pywebview && window.pywebview.api;
    if (host && typeof host.toggle_fullscreen === "function") { // deck_host native window, if it ever offers one
      try { host.toggle_fullscreen(); return "native"; } catch (err) {}
    }
    var d = document;
    if (d.fullscreenElement) { d.exitFullscreen().catch(function () {}); return "exit"; }
    var el = d.documentElement;
    if (el.requestFullscreen) { el.requestFullscreen().catch(function (err) { say("full screen refused"); }); return "enter"; }
    return "none";
  }
  // sleep-fix: a way out of full screen. Full screen stays the default; this only leaves it.
  // Rosewood's window is full screen by the window manager (run-surface.sh / wmctrl), which the page cannot
  // leave itself, so Surface's server undoes it there; page full screen (the Fullscreen API) leaves here.
  function wmFull() {
    if (!/^(127\.0\.0\.1|localhost|\[::1\])$/.test(location.hostname)) return false; // a LAN guest's own browser
    return !document.fullscreenElement && !!window.screen && window.innerWidth >= screen.width - 1 && window.innerHeight >= screen.height - 1;
  }
  function isFull() { return !SCREENS && (!!document.fullscreenElement || wmFull()); }
  function leaveFullscreen() {
    if (document.fullscreenElement) { document.exitFullscreen().catch(function () {}); return; }
    api("/api/window/leave-fullscreen", {}).then(function (j) { if (!j.ok) say(j.error || "couldn\u2019t leave full screen"); })
      .catch(function () { say("couldn\u2019t leave full screen"); });
  }
  var fsBtn = $("#dockFullscreen");
  function paintFsBtn() {
    if (!fsBtn) return;
    var on = isFull();
    fsBtn.classList.toggle("is-on", on);
    fsBtn.setAttribute("aria-pressed", on ? "true" : "false");
    fsBtn.dataset.tip = on ? "Exit full screen (F11)" : "Enter full screen (F11)";
  }
  if (fsBtn) fsBtn.addEventListener("click", function () {
    if (isFull()) leaveFullscreen();
    else toggleDeskFullscreen();
  });
  window.addEventListener("resize", paintFsBtn);
  document.addEventListener("fullscreenchange", paintFsBtn);
  paintFsBtn();
  function resetView() { view = { x: 60, y: 40, z: 1 }; paint(); remember(); }
  window.addEventListener("keydown", function (e) {
    if (e.target.closest && e.target.closest("input,textarea")) return;
    if (e.key === "Escape" && taken) { e.preventDefault(); exitTakeover(); return; }
    if (e.key === "Escape" && hideCtx()) return;
    if (e.key === "Escape" && clearSel()) return;
    if (e.key === "Escape" && document.fullscreenElement) { document.exitFullscreen().catch(function () {}); return; }
    // F11 with the desk canvas focused = the whole desk app full screen
    // (F11 inside a rom is forwarded by desk-embed.js and takes over the screen instead)
    if (e.key === "F11") { e.preventDefault(); if (taken) exitTakeover(); else if (isFull()) leaveFullscreen(); else toggleDeskFullscreen(); return; }
    if (e.key === "0" && !e.ctrlKey && !e.metaKey && !taken) resetView();
    var zoomKey = e.ctrlKey || e.metaKey;
    if (zoomKey && !taken) {
      if (e.key === "0" || e.code === "Digit0" || e.code === "Numpad0") { e.preventDefault(); zoomCenter(1); return; }
      if (e.key === "=" || e.key === "+" || e.code === "Equal" || e.code === "NumpadAdd") { e.preventDefault(); zoomBy(1.1, e); return; }
      if (e.key === "-" || e.key === "_" || e.code === "Minus" || e.code === "NumpadSubtract") { e.preventDefault(); zoomBy(1 / 1.1, e); return; }
    }
  });

  // SOC_RECENTER 20261016: belt and braces - the canvas never scrolls itself (pan is view.x/y)
  vp.addEventListener("scroll", function () { if (vp.scrollLeft || vp.scrollTop) { vp.scrollLeft = 0; vp.scrollTop = 0; } });
  // zoomrework 20261119: one wheel scheme for mouse + trackpad (a pinch arrives as Ctrl+wheel)
  //   plain scroll: over a window = that window's own content only; over empty desk = pan
  //   Shift+scroll anywhere = zoom the desk around the cursor
  //   Ctrl+scroll / pinch: over a window = scale that window; over empty desk = zoom the desk
  // Deltas are summed and applied once per frame; zoom steps are exponential and soft-capped
  // (tanh) so tiny pinch deltas track the fingers and a mouse notch stays a sane ~22% step.
  function wheelDelta(e, axis) {
    var v = axis === "x" ? e.deltaX : e.deltaY;
    if (e.deltaMode === 1) v *= 33;
    if (e.deltaMode === 2) v *= (axis === "x" ? vp.clientWidth : vp.clientHeight) || 800;
    return v;
  }
  var PINCH_K = 0.0125, SCROLL_K = 0.006, STEP_CAP = 0.25;
  // log of the zoom factor for one wheel delta (px); down / pinch-in = smaller
  function zoomLog(d, k) { return -STEP_CAP * Math.tanh((+d || 0) * k / STEP_CAP); }
  function modDelta(d, mode) { // a posted delta: lines -> px like wheelDelta
    d = +d || 0;
    if (+mode === 1) d *= 33; else if (+mode === 2) d *= vp.clientHeight || 800;
    return d;
  }
  function shiftDelta(dx, dy) { return Math.abs(dy) >= Math.abs(dx) ? dy : dx; } // Shift+wheel often lands on deltaX
  function overCanvas(t) {
    if (!t || !t.closest) return false;
    if (t.closest("dialog, .srf-ask, .srf-ctx, .srf-pins, input, textarea, select, .bm")) return false;
    return !!t.closest(".srf-viewport");
  }
  function overDeskZoom(t) {
    if (!t || !t.closest) return true;
    if (t.closest("dialog, .srf-ask, .srf-ctx, input, textarea, select, .bm, .srf-drop, .srf-dock-pills, #dockList")) return false;
    return !!t.closest(".srf-viewport, .srf-strip, .srf-dock, .srf-cab-bar, .srf-cab-tab, .srf-win");
  }
  function winOf(t) { // the live rom window under a desk-side target (a sleeping background passes through)
    var el = t && t.closest && t.closest(".srf-win");
    if (!el || (el.classList.contains("is-back") && el.classList.contains("is-away"))) return null;
    var id = el.getAttribute("data-rom");
    return (id && wins[id] && wins[id].el === el) ? wins[id] : null;
  }
  function inGroup(t) { return !!(t && t.closest && t.closest(".srf-grp")); }
  // ---- frame-batched desk pan + zoom ----
  var dq = { dx: 0, dy: 0, log: 0, cx: 0, cy: 0, raf: 0 };
  function deskFrame() {
    dq.raf = 0;
    if (taken) { dq.dx = dq.dy = dq.log = 0; return; }
    if (dq.log) {
      var k = Math.exp(dq.log); dq.log = 0;
      var nz = Math.max(Z_MIN, Math.min(Z_MAX, view.z * k));
      var wx = (dq.cx - view.x) / view.z, wy = (dq.cy - view.y) / view.z;
      view.z = nz; view.x = dq.cx - wx * nz; view.y = dq.cy - wy * nz;
    }
    view.x -= dq.dx; view.y -= dq.dy; dq.dx = dq.dy = 0;
    paint(); remember();
  }
  function deskKick() { if (!dq.raf) dq.raf = requestAnimationFrame(deskFrame); }
  function queueDeskZoom(clientX, clientY, log) {
    if (taken || !log) return;
    var r = vp.getBoundingClientRect();
    dq.cx = clientX == null ? r.width / 2 : clientX - r.left;
    dq.cy = clientY == null ? r.height / 2 : clientY - r.top;
    dq.log += log; deskKick();
  }
  function queueDeskPan(dx, dy) { if (taken) return; dq.dx += dx; dq.dy += dy; deskKick(); }
  function applyDeskZoom(clientX, clientY, k) { // immediate (keys, buttons, Safari gestures)
    if (taken) return;
    var r = vp.getBoundingClientRect();
    var x = clientX == null ? r.width / 2 : clientX - r.left;
    var y = clientY == null ? r.height / 2 : clientY - r.top;
    zoomAt(x, y, view.z * k);
  }
  function zoomBy(k, e) {
    var r = vp.getBoundingClientRect();
    var x = e && e.clientX != null ? e.clientX : r.left + r.width / 2;
    var y = e && e.clientY != null ? e.clientY : r.top + r.height / 2;
    applyDeskZoom(x, y, k);
  }
  // ---- frame-batched window scale, anchored at the cursor ----
  var WZ_MIN = 0.25, WZ_MAX = 4;
  function queueWinZoom(w, clientX, clientY, log) {
    if (!w || taken === w || !log) return;
    var q = w._wq || (w._wq = { log: 0, cx: null, cy: null, raf: 0, settle: 0 });
    q.log += log; q.cx = clientX; q.cy = clientY;
    if (!q.raf) q.raf = requestAnimationFrame(function () { winFrame(w); });
    clearTimeout(q.settle);
    q.settle = setTimeout(function () { q.settle = 0; if (wins[w.spec.id] === w) setWz(w, w.wz); }, 220); // snap near 100% once the gesture rests
  }
  function winFrame(w) {
    var q = w._wq; q.raf = 0;
    if (taken === w || !q.log) { q.log = 0; return; }
    var old = w.wz, nz = Math.max(WZ_MIN, Math.min(WZ_MAX, old * Math.exp(q.log)));
    q.log = 0;
    if (nz === old) return;
    if (!w.max && q.cx != null) {
      var b = worldBox(w), gs = b.s / old, r = vp.getBoundingClientRect();
      var px = (q.cx - r.left - view.x) / view.z, py = (q.cy - r.top - view.y) / view.z; // cursor on the canvas
      var ox = b.g ? b.g.x : 0, oy = b.g ? b.g.y + GBAR : 0;
      var lx = (px - ox) / gs, ly = (py - oy) / gs;                                         // ...in the window's own space
      w.x = lx - (lx - w.x) * nz / old; w.y = ly - (ly - w.y) * nz / old;
    }
    w.wz = Math.round(nz * 1000) / 1000;
    if (!w.el.classList.contains("is-front")) front(w);
    if (w.max) fitMax(w); else place(w);
    pulseZoomHud(w);
    remember();
  }
  window.addEventListener("wheel", function (e) {
    var t = e.target, ctrl = !!(e.ctrlKey || e.metaKey);
    if (ctrl || e.shiftKey) {
      if (!overDeskZoom(t)) { if (ctrl) e.preventDefault(); return; } // menus / inputs keep Shift-scroll; never page-zoom
      e.preventDefault();
      if (taken) return;
      if (ctrl) {
        if (inGroup(t)) return; // the group frame scales itself (its own listener)
        var w = winOf(t);
        if (w) { queueWinZoom(w, e.clientX, e.clientY, zoomLog(wheelDelta(e, "y"), PINCH_K)); return; }
        queueDeskZoom(e.clientX, e.clientY, zoomLog(wheelDelta(e, "y"), PINCH_K));
        return;
      }
      queueDeskZoom(e.clientX, e.clientY, zoomLog(shiftDelta(wheelDelta(e, "x"), wheelDelta(e, "y")), SCROLL_K));
      return;
    }
    if (!overCanvas(t)) return;
    e.preventDefault();
    if (taken || winOf(t)) return; // a window's desk-side bits never pan the desk
    queueDeskPan(wheelDelta(e, "x"), wheelDelta(e, "y"));
  }, { capture: true, passive: false });
  var gestZ = 1, gestW = null;
  // ipadzoom 20261121: two-finger world pinch/pan (declared early so gesture listeners can see it)
  var worldGest = null;
  var worldFingers = {};
  function touchFingerCount() {
    return Object.keys(worldFingers).length;
  }

  window.addEventListener("gesturestart", function (e) {
    e.preventDefault(); // stop Safari page-zoom; the desk has its own
    if (worldGest || touchFingerCount() >= 2) return;
    gestZ = view.z; gestW = winOf(e.target);
    if (gestW) gestW._gz = gestW.wz;
  }, { capture: true, passive: false });
  window.addEventListener("gesturechange", function (e) {
    e.preventDefault();
    if (taken) return;
    // a finger pinch is handled below (world zoom + pan); leave trackpad gestures alone
    if (worldGest || touchFingerCount() >= 2) return;
    if (gestW) { queueWinZoom(gestW, e.clientX, e.clientY, Math.log((e.scale || 1) * gestW._gz / gestW.wz)); return; }
    if (!overDeskZoom(e.target)) return;
    applyDeskZoom(e.clientX, e.clientY, (e.scale || 1) * gestZ / view.z);
  }, { capture: true, passive: false });
  window.addEventListener("gestureend", function (e) { e.preventDefault(); }, { capture: true, passive: false });

  // pan on empty space (pointer events; two-finger pinch via touch pointers)
  var pointers = {}, pan = null, pinch = null;
  vp.addEventListener("pointerdown", function (e) {
    if (e.target !== vp && e.target !== world) return;
    if (e.shiftKey && e.button === 0 && !taken) { e.preventDefault(); marquee(e); return; }
    if (e.button === 0) clearSel();
    Object.keys(wins).forEach(function (k) { restWin(wins[k]); });
    if (taken) return;
    if (e.cancelable) e.preventDefault();
    // ipadzoom: touch on the empty desk joins the world-finger set (pinch over windows
    // uses the same path). Mouse keeps the original pointer pinch / pan below.
    if (e.pointerType !== "mouse") {
      noteWorldFinger("desk:" + e.pointerId, e.clientX, e.clientY, null);
      if (touchFingerCount() === 1) {
        pan = { x: e.clientX, y: e.clientY, vx: view.x, vy: view.y, moved: false };
        vp.classList.add("is-panning");
      }
      try { vp.setPointerCapture(e.pointerId); } catch (err) {}
      return;
    }
    vp.setPointerCapture(e.pointerId);
    pointers[e.pointerId] = { x: e.clientX, y: e.clientY };
    var ids = Object.keys(pointers);
    if (ids.length === 2) {
      var a = pointers[ids[0]], b = pointers[ids[1]];
      pinch = { d: Math.hypot(a.x - b.x, a.y - b.y), z: view.z };
      pan = null;
    } else {
      pan = { x: e.clientX, y: e.clientY, vx: view.x, vy: view.y };
      vp.classList.add("is-panning");
    }
  }, { passive: false });
  vp.addEventListener("pointermove", function (e) {
    if (e.pointerType !== "mouse" && worldFingers["desk:" + e.pointerId]) {
      noteWorldFinger("desk:" + e.pointerId, e.clientX, e.clientY, null);
      if (pan && touchFingerCount() === 1) {
        var pdx = e.clientX - pan.x, pdy = e.clientY - pan.y;
        if (Math.hypot(pdx, pdy) > 6) pan.moved = true;
        view.x = pan.vx + pdx; view.y = pan.vy + pdy; paint();
      }
      return;
    }
    if (!pointers[e.pointerId]) return;
    pointers[e.pointerId] = { x: e.clientX, y: e.clientY };
    var ids = Object.keys(pointers);
    if (pinch && ids.length === 2) {
      var a = pointers[ids[0]], b = pointers[ids[1]], r = vp.getBoundingClientRect();
      var d = Math.hypot(a.x - b.x, a.y - b.y);
      zoomAt((a.x + b.x) / 2 - r.left, (a.y + b.y) / 2 - r.top, pinch.z * d / pinch.d);
    } else if (pan) {
      view.x = pan.vx + (e.clientX - pan.x); view.y = pan.vy + (e.clientY - pan.y); paint();
    }
  }, { passive: false });
  function lift(e) {
    if (e.pointerType !== "mouse") {
      var wasPan = pan;
      var one = worldFingers["desk:" + e.pointerId];
      dropWorldFinger("desk:" + e.pointerId);
      if (wasPan && !wasPan.moved && one) maybeDoubleTap(e.clientX, e.clientY);
      if (pan && touchFingerCount() < 1) { pan = null; vp.classList.remove("is-panning"); remember(); }
      return;
    }
    delete pointers[e.pointerId];
    if (Object.keys(pointers).length < 2) pinch = null;
    if (pan) { pan = null; vp.classList.remove("is-panning"); remember(); }
  }
  vp.addEventListener("pointerup", lift, { passive: false });
  vp.addEventListener("pointercancel", lift, { passive: false });

  // ipadzoom 20261121: two-finger pinch zooms the world even when it starts over a
  // rom window; two-finger pan moves the world with the midpoint. Fingers inside
  // an iframe are posted by desk-embed.js as "fingers". Other iframes are shaded
  // so they cannot swallow the second finger; the source windows stay open so
  // iOS keeps delivering the original touches (same idea as a window drag).
  var lastTap = null;
  function maybeDoubleTap(cx, cy) {
    var now = Date.now();
    if (worldGest) { lastTap = null; return; }
    if (lastTap && now - lastTap.t < 350 && Math.hypot(cx - lastTap.x, cy - lastTap.y) < 32) {
      var r = vp.getBoundingClientRect();
      if (Math.abs(view.z - 1) < 0.08) zoomAt(cx - r.left, cy - r.top, 1.8);
      else zoomAt(cx - r.left, cy - r.top, 1);
      lastTap = null;
      return;
    }
    lastTap = { t: now, x: cx, y: cy };
  }
  function worldFingerSources() {
    var out = [], seen = {};
    Object.keys(worldFingers).forEach(function (k) {
      var w = worldFingers[k].w;
      if (w && w.spec && !seen[w.spec.id]) { seen[w.spec.id] = true; out.push(w); }
    });
    return out;
  }
  function tellPinchLock(on) {
    Object.keys(wins).forEach(function (k) { tell(wins[k], { t: "pinch-lock", on: !!on }); });
    if (cabFrame && cab.url) {
      if (frameCanReceive(cabFrame)) { try { cabFrame.contentWindow.postMessage({ desk: "cc.srf", t: "pinch-lock", on: !!on }, originOf(cabFrame.src || cab.url)); } catch (err) {} }
    }
  }
  function applyWorldFingers() {
    var keys = Object.keys(worldFingers);
    if (keys.length < 2 || taken) {
      if (worldGest) {
        worldGest = null;
        tellPinchLock(false);
        shieldOthers(false);
        remember();
      }
      return;
    }
    var a = worldFingers[keys[0]], b = worldFingers[keys[1]];
    var mx = (a.x + b.x) / 2, my = (a.y + b.y) / 2;
    var dist = Math.hypot(a.x - b.x, a.y - b.y) || 1;
    var r = vp.getBoundingClientRect();
    if (!worldGest) {
      worldGest = { d0: dist, z0: view.z, mx0: mx, my0: my, vx0: view.x, vy0: view.y, rl: r.left, rt: r.top };
      if (pan) { pan = null; vp.classList.remove("is-panning"); }
      lastTap = null;
      tellPinchLock(true);
      shieldOthers(true, worldFingerSources());
      return;
    }
    var g = worldGest;
    var nz = Math.max(Z_MIN, Math.min(Z_MAX, g.z0 * dist / g.d0));
    var wx = (g.mx0 - g.rl - g.vx0) / g.z0;
    var wy = (g.my0 - g.rt - g.vy0) / g.z0;
    view.z = nz;
    view.x = mx - r.left - wx * nz;
    view.y = my - r.top - wy * nz;
    paint();
  }
  function noteWorldFinger(key, x, y, w) {
    if (!key) return;
    worldFingers[key] = { x: x, y: y, w: w || null };
    applyWorldFingers();
  }
  function dropWorldFinger(key) {
    if (!worldFingers[key]) return;
    delete worldFingers[key];
    applyWorldFingers();
  }
  function deskTouchChrome(t) {
    if (!t || !t.closest) return false;
    if (t.closest("dialog, .srf-ask, .srf-ctx, input, textarea, select, .bm, .srf-drop, .srf-dock-pills, #dockList, .srf-dock-zbtn, .srf-dock-pct, #dockZoom, .srf-zoom-reset")) return false;
    return true;
  }
  // touches that land on desk chrome, window shades, or grips (not inside an iframe)
  window.addEventListener("pointerdown", function (e) {
    if (e.pointerType === "mouse" || taken) return;
    if (e.target === vp || e.target === world) return; // empty-desk handler already took this
    if (!deskTouchChrome(e.target)) return;
    noteWorldFinger("desk:" + e.pointerId, e.clientX, e.clientY, winOf(e.target));
  }, { capture: true, passive: false });
  window.addEventListener("pointermove", function (e) {
    if (e.pointerType === "mouse") return;
    if (!worldFingers["desk:" + e.pointerId]) return;
    if (e.cancelable && (worldGest || touchFingerCount() >= 2)) e.preventDefault();
    noteWorldFinger("desk:" + e.pointerId, e.clientX, e.clientY, worldFingers["desk:" + e.pointerId].w);
  }, { capture: true, passive: false });
  function liftDeskFinger(e) {
    if (e.pointerType === "mouse") return;
    if (!worldFingers["desk:" + e.pointerId]) return;
    var f = worldFingers["desk:" + e.pointerId];
    var did = !!worldGest;
    dropWorldFinger("desk:" + e.pointerId);
    if (!did && f && touchFingerCount() === 0) maybeDoubleTap(e.clientX, e.clientY);
  }
  window.addEventListener("pointerup", liftDeskFinger, { capture: true, passive: false });
  window.addEventListener("pointercancel", liftDeskFinger, { capture: true, passive: false });
  document.addEventListener("touchmove", function (e) {
    if (e.touches && e.touches.length >= 2 && e.cancelable) e.preventDefault();
  }, { capture: true, passive: false });

  // ---------- memory (data/layout.json) ----------
  var saveT = 0, locksReady = false;
  function remember() {
    if (typeof syncDriveState === "function") syncDriveState();
    if (taken) return;
    clearTimeout(saveT);
    saveT = setTimeout(function () {
      if (VIEW_N) { try { localStorage.setItem(VIEW_KEY, JSON.stringify({ x: view.x, y: view.y, z: view.z })); } catch (e) {} }
      else memory.view = { x: view.x, y: view.y, z: view.z };
      var locked = [];
      Object.keys(wins).forEach(function (id) {
        var w = wins[id];
        if (w.spec && w.spec.native) return;
        if (w._compactConflict && w._portConflict) { rememberPortPrevious(w); return; }
        var r = w.max || w;
        var layer = w.el.classList.contains("is-pin") || (w.spec && w.spec.layer === "pin") ? "pin"
          : w.el.classList.contains("is-back") || (w.spec && w.spec.layer === "bg") ? "bg" : "";
        if (w.spec.child) {
          if (!layer) { if (memory.windows[id]) memory.windows[id] = Object.assign({}, memory.windows[id], { open: false, layer: "" }); return; }
          var path = popPath(w.spec.url || (w.frame && w.frame.src) || "");
          if (!path) return;
          var fit = (w.spec && w.spec.fit) || "";
          if (["center", "fill", "stretch", "tile"].indexOf(fit) < 0) fit = layer === "bg" ? "fill" : "center";
          memory.windows[id] = {
            x: r.x, y: r.y, w: r.w, h: r.h, z: w.z, wz: w.wz, open: true,
            layer: layer, path: path, title: w.spec.title || "", parent: w.spec.parent || "", chip: w.spec.chip || "",
            fit: fit
          };
          locked.push({
            id: id, path: path, title: w.spec.title || "", parent: w.spec.parent || "", chip: w.spec.chip || "",
            x: r.x, y: r.y, w: r.w, h: r.h, wz: w.wz, layer: layer, fit: fit
          });
          return;
        }
        memory.windows[id] = { x: r.x, y: r.y, w: r.w, h: r.h, z: w.z, wz: w.wz, open: true };
        if (w.spec && w.spec.web) {
          // roseWEB / grokCHAT: last page, interior page zoom, minimized
          memory.windows[id].wz = (w.max && w.max.wz) || w.wz;
          memory.windows[id].url = w.pageUrl || "";
          memory.windows[id].pageZoom = w.pageZoom || 1;
          memory.windows[id].min = !!w.el.hidden;
        }
      });
      if (locksReady) { try { localStorage.setItem("cc.srf.locked", JSON.stringify(locked)); } catch (e) {} }
      memory.dock = pins.slice();
      memory.groups = {};
      Object.keys(groups).forEach(function (g) { memory.groups[g] = groupRow(groups[g]); });
      memory.settings = { edgeScroll: !!settings.edgeScroll, cabdock: cabState() };
      sendOps();
    }, 120);
  }
  // sync-p2: compare ignoring z (stacking is per window) and rounding like the server
  function rowKey(r) {
    if (!r) return "";
    var o = {};
    Object.keys(r).sort().forEach(function (k) {
      var v = r[k];
      if (k === "z" || v === "" || v == null) return;
      if (k === "wz") v = Math.round((+v || 1) * 1000) / 1000;
      else if (k === "x" || k === "y" || k === "w" || k === "h") v = Math.round((+v || 0) * 10) / 10;
      o[k] = v;
    });
    return JSON.stringify(o);
  }
  // send only the items this window changed; the server merges them into layout.json
  function sendOps() {
    var ops = [];
    Object.keys(memory.groups || {}).forEach(function (g) {
      var k = JSON.stringify(memory.groups[g]);
      if (sentGroups[g] !== k) { sentGroups[g] = k; ops.push({ t: "group", id: g, row: memory.groups[g] }); }
    });
    Object.keys(sentGroups).forEach(function (g) {
      if (!(memory.groups || {})[g]) { delete sentGroups[g]; ops.push({ t: "group-del", id: g }); }
    });
    Object.keys(memory.windows).forEach(function (id) {
      var k = rowKey(memory.windows[id]);
      if (sentRows[id] !== k) { sentRows[id] = k; ops.push({ t: "win", id: id, row: memory.windows[id] }); }
    });
    Object.keys(sentRows).forEach(function (id) {
      if (!memory.windows[id]) { delete sentRows[id]; ops.push({ t: "win-del", id: id }); }
    });
    var d = JSON.stringify(pins);
    if (d !== sentDock) { sentDock = d; ops.push({ t: "dock", dock: pins.slice() }); }
    var s = JSON.stringify(memory.settings || {});
    if (s !== sentSettings) { sentSettings = s; ops.push({ t: "settings", settings: memory.settings }); }
    if (!VIEW_N && memory.view) {
      var v = JSON.stringify(memory.view);
      if (v !== sentView) { sentView = v; ops.push({ t: "view", view: memory.view }); }
    }
    if (ops.length) api("/api/layout/op", { src: CLIENT, ops: ops });
  }

  // ---------- rom windows ----------
  function place(w) {
    var b = worldBox(w), G = b.g;
    w.el.style.left = b.x + "px"; w.el.style.top = b.y + "px";
    w.el.style.width = w.w + "px"; w.el.style.height = w.h + "px";
    w.el.style.zIndex = w.z;
    w.el.style.transform = b.s !== 1 ? "scale(" + b.s + ")" : "";
    w.el.classList.toggle("is-folded", !!(G && G.c));
    if (w.chip) {
      w.chip.style.transform = "scale(" + (1 / (view.z * b.s)) + ")";
      var pct = Math.round(w.wz * 100) + "%";
      if (w.pct.textContent !== pct) {
        w.pct.textContent = pct;
        tell(w, { t: "wz", wz: w.wz });
      }
    }
  }
  function setWz(w, wz) {
    if (taken === w) return;
    w.wz = Math.max(0.25, Math.min(4, Math.round(wz * 1000) / 1000));
    if (Math.abs(w.wz - 1) < 0.02) w.wz = 1;
    if (w.max) fitMax(w); else place(w);
    pulseZoomHud(w);
    remember();
  }
  function hudState(w) {
    if (!w._hud) w._hud = { zoom: false, timer: 0 };
    return w._hud;
  }
  function syncZoomHud(w) {
    var h = hudState(w);
    w.el.classList.toggle("is-zoom-hud", !!h.zoom);
  }
  function pulseZoomHud(w) {
    var h = hudState(w);
    if (h.timer) clearTimeout(h.timer);
    h.zoom = true;
    syncZoomHud(w);
    h.timer = setTimeout(function () {
      h.zoom = false;
      h.timer = 0;
      syncZoomHud(w);
    }, 1200);
  }
  function frontWin() {
    var best = null;
    Object.keys(wins).forEach(function (k) { if (!wins[k].el.hidden && (!best || wins[k].z > best.z)) best = wins[k]; });
    return best;
  }
  function isFilePop(w) {
    var u = (w.frame && w.frame.src) || (w.spec && w.spec.url) || "";
    return /\/pop\.html/i.test(u);
  }
  function tellAway(w, on) {
    if (!w || !w.frame || !w.frame.contentWindow) return;
    if (frameCanReceive(w.frame)) { try { w.frame.contentWindow.postMessage({ desk: "cc.srf", t: "away", on: !!on }, originOf(w.frame.src)); } catch (err) {} }
  }
  function restWin(w) {
    if (!isFilePop(w)) return;
    w.el.classList.add("is-away");
    tellAway(w, true);
    if (w.el.classList.contains("is-back")) sinkWin(w);
  }
  function wakeWin(w) {
    if (!w) return;
    w.el.classList.remove("is-away");
    tellAway(w, false);
  }
  function sinkWin(w) {
    var minNormal = Infinity, maxBack = -Infinity;
    Object.keys(wins).forEach(function (k) {
      var o = wins[k];
      if (o === w) return;
      if (o.el.classList.contains("is-back")) maxBack = Math.max(maxBack, o.z);
      else minNormal = Math.min(minNormal, o.z);
    });
    if (minNormal === Infinity) minNormal = topZ || 1;
    var z = maxBack === -Infinity ? minNormal - 1 : maxBack + 1;
    if (z >= minNormal) {
      var bump = z - minNormal + 1;
      Object.keys(wins).forEach(function (k) {
        var o = wins[k];
        if (o === w || o.el.classList.contains("is-back")) return;
        o.z += bump; o.el.style.zIndex = String(o.z);
      });
      topZ += bump;
    }
    w.z = z; w.el.style.zIndex = String(w.z);
  }
  function raisePins(keep) {
    var pins = [];
    Object.keys(wins).forEach(function (k) {
      if (wins[k].el.classList.contains("is-pin")) pins.push(wins[k]);
    });
    pins.sort(function (a, b) { return a.z - b.z; });
    pins.forEach(function (o) {
      if (o === keep) return;
      o.z = ++topZ; o.el.style.zIndex = String(o.z);
    });
    if (keep && keep.el.classList.contains("is-pin")) {
      keep.z = ++topZ; keep.el.style.zIndex = String(keep.z);
    }
  }
  function setLayer(w, mode) {
    mode = mode === "bg" || mode === "pin" ? mode : "";
    if (w.spec) w.spec.layer = mode;
    w.el.classList.toggle("is-back", mode === "bg");
    w.el.classList.toggle("is-pin", mode === "pin");
    if (mode === "bg") { sinkWin(w); restWin(w); }
    else if (mode === "pin") { wakeWin(w); front(w); }
    else front(w);
    remember();
  }
  function front(w) {
    Object.keys(wins).forEach(function (k) {
      if (wins[k] === w) return;
      wins[k].el.classList.remove("is-front");
      restWin(wins[k]);
    });
    w.el.classList.add("is-front");
    if (w.el.classList.contains("is-back") && w.el.classList.contains("is-away")) sinkWin(w);
    else { w.z = ++topZ; w.el.style.zIndex = String(w.z); }
    raisePins(w.el.classList.contains("is-pin") ? w : null);
    if (typeof drawDock === "function") drawDock();
    if (typeof cabFollow === "function") cabFollow(w);
  }
  function busy(on) { document.body.classList.toggle("is-busy", !!on); }
  // Drag shade (ARS-95): while a drag is in progress (body.is-busy) the "warming up" shade covers every other
  // rom window. POCKET_WWW paints that shade opaque (#d4d0c8), so the others went blank. Keep the shade as a
  // pointer shield but make it see-through during a drag. A window that is really cold (.is-cold) keeps its shade.
  (function () {
    var s = document.createElement("style");
    s.id = "srf-drag-shade-clear";
    s.textContent = "body.is-busy .srf-win:not(.is-cold) .srf-win-shade{background:transparent!important;color:transparent!important}";
    document.head.appendChild(s);
  })();
  // ARS-21: while a caption or item drag starts inside a rom iframe, cover
  // every other iframe so they cannot swallow the touch. Leave the source
  // window open so its original touch target keeps the gesture.
  function shieldOthers(on, source) {
    busy(on);
    var keep = {};
    var list = !source ? [] : (source.length && !source.el ? source : [source]);
    var i;
    for (i = 0; i < list.length; i++) {
      if (list[i] && list[i].spec) keep[list[i].spec.id] = true;
    }
    Object.keys(wins).forEach(function (k) {
      wins[k].el.classList.toggle("is-drag-src", !!(on && keep[k]));
    });
  }

  function dragger(handle, w, mode) {
    handle.addEventListener("pointerdown", function (e) {
      if (e.button !== 0) return;
      // A press on a button inside the handle (the Grok launcher's minimize / maximize / close)
      // stays a click: capturing the pointer here would retarget the click to the bar.
      if (e.target !== handle && e.target.closest && e.target.closest("button, input, a, select, textarea")) return;
      e.preventDefault(); e.stopPropagation();
      handle.setPointerCapture(e.pointerId); front(w); busy(true); gripW = w;
      var sx = e.clientX, sy = e.clientY, ox = w.x, oy = w.y, ow = w.w, oh = w.h;
      function mv(ev) {
        var dx = (ev.clientX - sx) / view.z, dy = (ev.clientY - sy) / view.z;
        if (mode === "move") { w.x = ox + dx; w.y = oy + dy; }
        else { w.w = Math.max(280, ow + dx / w.wz); w.h = Math.max(200, oh + dy / w.wz); }
        place(w);
      }
      function up() {
        handle.removeEventListener("pointermove", mv);
        handle.removeEventListener("pointerup", up);
        handle.removeEventListener("pointercancel", up);
        gripW = null; busy(false); remember();
      }
      handle.addEventListener("pointermove", mv);
      handle.addEventListener("pointerup", up);
      handle.addEventListener("pointercancel", up);
    });
  }

  function setFrameSrc(w, url) {
    if (w) w._ready = false;
    if (w && w._veil) w._veil.arm();
    if (w && w.frame) w.frame.src = url;
  }
  // mindset veil (mindset-veil.js): asked on a timer, never waited on. A window is settled once its rom said
  // mindset-ready, or has no desk shim to wait for, or sits in its failed state, or is hidden (a hidden frame
  // gets no animation frames, so it cannot report).
  var layoutDone = false;
  function winSettled(w) {
    if (w._ready || (w.el && w.el.hidden)) return true;
    var b = w.el && $(".srf-win-restart", w.el);
    return !!(b && b.getAttribute("data-state") === "failed");
  }
  function windowsPending() {
    return Object.keys(wins).filter(function (k) { return !winSettled(wins[k]); }).length;
  }
  if (window.SRF_MINDSET_VEIL && window.SRF_MINDSET_VEIL.attach) {
    window.SRF_MINDSET_VEIL.attach({ layoutReady: function () { return layoutDone; }, pending: windowsPending });
  }
  function bindWinVeil(w) {
    var api = window.SRF_WIN_VEIL;
    if (!api || !w || !w.el) return;
    w._veil = api.create({
      onVeil: function () { w.el.classList.add("is-veiled"); },
      onUnveil: function () { w.el.classList.remove("is-veiled"); }
    });
    w._veil.arm();
  }

  function romOwnerId(w) {
    if (!w || !w.spec) return "";
    return String((w.spec.child ? w.spec.parent : w.spec.id) || "");
  }
  // desk-side Restart: lives on the window frame, not inside the iframe, so it still works when the rom is dead
  function setRestartState(w, state, msg) {
    var btn = w && w.el && $(".srf-win-restart", w.el);
    if (btn) {
      btn.disabled = state === "restarting";
      btn.textContent = state === "restarting" ? "restarting\u2026"
        : state === "back" ? "back"
        : state === "failed" ? "failed"
        : "Restart";
      if (state) btn.setAttribute("data-state", state);
      else btn.removeAttribute("data-state");
      if (!state || state === "failed") btn.removeAttribute("data-quiet");
      btn.dataset.tip = msg || (state === "restarting" ? "Restarting this rom\u2026"
        : state === "back" ? "This rom is back"
        : state === "failed" ? (msg || "Restart failed")
        : "Restart this rom");
    }
    if (w && w.el && w.shade) {
      if (state === "restarting") {
        w.el.classList.add("is-cold");
        w.el.classList.remove("is-boot-failed");
        bootSay(w, "restarting\u2026");
      } else if (state === "failed") {
        w.el.classList.add("is-cold");
        bootSay(w, msg || "failed");
      } else if (state === "back") {
        w.el.classList.remove("is-cold");
      }
    }
    if (w && w._restartClear) { clearTimeout(w._restartClear); w._restartClear = 0; }
    if (w && state === "back") {
      w._restartClear = setTimeout(function () { setRestartState(w, ""); }, 2000);
    }
  }
  function reloadOneFrame(w) {
    // cartridge boot: never reload a frame that has not loaded yet (it could paint a 502/504 page);
    // run the boot check again instead
    if (w && w.el && !w._bootLoaded && w.spec && !w.spec.child) { retryBoot(w); return; }
    var raw = "";
    if (w.frame && w.frame.src && w.frame.src !== "about:blank") raw = w.frame.src;
    if (!raw && w.spec) raw = w.spec.url || "";
    if (!raw) return;
    var url = withMindset(raw);
    // same-src assignment can be skipped by the browser; blank first so this iframe actually reloads
    if (w._veil) w._veil.arm();
    if (w.frame) w.frame.src = "about:blank";
    setTimeout(function () { setFrameSrc(w, url); }, 0);
  }
  function restartWin(w, checked) {
    var rid = romOwnerId(w);
    if (!rid || !w || w._restarting) return;
    if (checked !== true && w.spec && wins[w.spec.id] === w) {
      return requestCloseWin(w, null, true);
    }
    w._restarting = true;
    logAct("Restarted " + winName(w), winName(w));
    // a restart from the header on a healthy rom keeps the footer button hidden (the shade shows progress);
    // only a rom that was already failed keeps the big footer one on screen while it comes back
    var fb = w.el && $(".srf-win-restart", w.el);
    if (fb && fb.getAttribute("data-state") !== "failed") fb.setAttribute("data-quiet", "1");
    setRestartState(w, "restarting");
    api("/api/rom/" + encodeURIComponent(rid) + "/restart", {}).then(function (j) {
      if (!j || !j.ok) {
        setRestartState(w, "failed", (j && (j.message || j.error)) || "Restart failed");
        w._restarting = false;
        return;
      }
      // rom_restart already waited until the port answered
      reloadOneFrame(w);
      w._down = false;
      setRestartState(w, "back");
      w._restarting = false;
    }).catch(function () {
      setRestartState(w, "failed", "the desk did not answer");
      w._restarting = false;
    });
  }

  // crash watch: a loaded rom whose server stops answering (3 misses in a row) gets the big footer Restart;
  // when the server answers again the footer button goes away. A healthy rom only has the small header one.
  function watchRom(spec, w) {
    if (!spec.health || w._watch) return;
    var misses = 0;
    w._watch = setInterval(function () {
      if (!wins[spec.id] || wins[spec.id] !== w) { clearInterval(w._watch); w._watch = 0; return; }
      if (w._restarting || w.el.classList.contains("is-away")) return;
      fetch(spec.health, { mode: "no-cors", cache: "no-store" }).then(function () {
        misses = 0;
        if (w._down) { w._down = false; reloadOneFrame(w); setRestartState(w, "back"); }
      }).catch(function () {
        misses += 1;
        if (misses >= 3 && !w._down && !w._restarting) { w._down = true; setRestartState(w, "failed", "the rom server stopped answering. Click Restart"); }
      });
    }, 5000);
  }

  // ---------- cartridge boot screen (cold-launch 504 race) ----------
  // Why the race happened: waitWarm asked spec.health with fetch(..., { mode: "no-cors" }). The health URL sits on
  // the desk proxy's own port, which is already listening while the rom behind it is still booting, and the proxy
  // answers 502 "rom server did not answer". A no-cors fetch resolves for ANY HTTP answer (opaque response), so a
  // 502 counted as "warm" and the iframe was pointed at the proxy, which painted the 502/504 page.
  // Now the desk answers /api/ready?id= only when the rom's window URL replies with a status under 500.
  var BOOT_POLL_MS = 220;
  var BOOT_TIMEOUT_MS = 22000;
  function bootTimeoutMs() {
    // test hook only: ?bootTimeout=<ms> (500..60000) shortens the wait for the timeout state
    try {
      var n = parseInt(new URLSearchParams(location.search).get("bootTimeout") || "", 10);
      if (n >= 500 && n <= 60000) return n;
    } catch (e) {}
    return BOOT_TIMEOUT_MS;
  }
  function bootSay(w, text) {
    if (!w || !w.shade) return;
    var st = $(".srf-boot-status", w.shade);
    if (st) st.textContent = text || "";
    else w.shade.textContent = text || "";
  }
  function bootTile(w) {
    var spec = (w && w.spec) || {};
    if (spec.child) return tileById[spec.parent] || { id: spec.parent, name: spec.title, chip_code: spec.chip };
    return tileById[spec.id] || { id: spec.id, name: spec.title, chip_code: spec.chip };
  }
  function paintBoot(w) {
    if (!w || !w.shade) return;
    var art = $(".srf-boot-art", w.shade), title = $(".srf-boot-title", w.shade);
    if (title) title.textContent = w.displayTitle || "";
    if (!art || art.childNodes.length) return;
    var img = bmIconImg(bootTile(w), 64, "srf-boot-ico");
    if (img) { art.appendChild(img); return; }
    var mono = document.createElement("div");
    mono.className = "srf-boot-mono";
    mono.setAttribute("aria-hidden", "true");
    var name = String(w.displayTitle || (w.spec && w.spec.id) || "?").replace(/[^A-Za-z0-9]/g, "");
    mono.textContent = (name.slice(0, 2) || "?");
    art.appendChild(mono);
  }
  function bootStarting(w, label) {
    if (!w || !w.el) return;
    w.el.classList.add("is-cold");
    w.el.classList.remove("is-boot-failed", "is-boot-fade");
    bootSay(w, label || "Starting\u2026");
  }
  function bootFailed(w) {
    if (!w || !w.el) return;
    w._bootPending = false;
    w.el.classList.add("is-cold", "is-boot-failed");
    w.el.classList.remove("is-boot-fade");
    bootSay(w, "Still starting \u2014 couldn't reach this cartridge yet.");
    var btn = $(".srf-win-restart", w.el);
    if (btn) {
      btn.disabled = false;
      btn.textContent = "failed";
      btn.setAttribute("data-state", "failed");
      btn.removeAttribute("data-quiet");
    }
  }
  // ARS-233: did the frame land on the desk proxy's error page (502/504)? Same-origin frames can be read;
  // a cross-origin frame that cannot be read is treated as a normal page.
  function frameIsErrorPage(w) {
    try {
      var d = w.frame.contentDocument;
      if (!d || !d.body) return false;
      var t = (d.title || "") + " " + (d.body.textContent || "").slice(0, 400);
      return /Error response/i.test(d.title || "") && /50[234]/.test(t) && /rom server did not answer|Gateway|proxy/i.test(t);
    } catch (e) { return false; }
  }
  // ARS-233: the frame loaded, but a proxy 502/504 page also fires load. Ask the desk whether the rom's
  // page is healthy before dropping the opaque boot screen; if not, blank the frame and keep waiting.
  function finishBootCheck(w) {
    var rid = romOwnerId(w) || (w.spec && w.spec.id);
    var gen = w._bootGen;
    fetch("/api/ready?id=" + encodeURIComponent(rid), { cache: "no-store" }).then(function (r) {
      return r.json().catch(function () { return { ready: true }; });
    }).then(function (j) {
      if (!w.el || !w.el.isConnected || w._bootGen !== gen) return;
      if (j && j.ready === false) { holdBootAfterError(w); return; }
      bootReveal(w);
    }).catch(function () { bootReveal(w); });
  }
  function holdBootAfterError(w) {
    w._bootLoaded = false;
    w._bootMounted = false;
    if (w.frame) w.frame.src = "about:blank";
    if (!w.spec || !w.spec.health) { bootFailed(w); return; }
    if (!w._bootStarted) w._bootStarted = Date.now();
    if (Date.now() - w._bootStarted >= bootTimeoutMs()) { bootFailed(w); return; }
    bootStarting(w, "Starting\u2026");
    if (w._bootTimer) clearTimeout(w._bootTimer);
    var gen = w._bootGen;
    w._bootTimer = setTimeout(function () { waitWarm(w.spec, w, gen); }, BOOT_POLL_MS);
  }
  // iframe finished loading the rom: fade the boot screen out, then drop it
  function bootLoaded(w) {
    if (!w || !w.el || !w._bootMounted) return;
    var src = w.frame && w.frame.src;
    if (!src || src === "about:blank") return;
    w._bootMounted = false;
    if (w.spec && w.spec.health && (!w.spec.child || w.spec.id === FIND_WIN)) { finishBootCheck(w); return; }
    if (frameIsErrorPage(w)) { holdBootAfterError(w); return; }
    bootReveal(w);
  }
  function bootReveal(w) {
    if (!w || !w.el) return;
    w._bootLoaded = true;
    var fb = $(".srf-win-restart", w.el);
    if (fb && fb.getAttribute("data-state") === "failed" && !w._down) {
      fb.removeAttribute("data-state"); fb.textContent = "Restart"; fb.disabled = false;
    }
    if (!w.el.classList.contains("is-cold")) return;
    w.el.classList.add("is-boot-fade");
    if (w._bootFade) clearTimeout(w._bootFade);
    w._bootFade = setTimeout(function () {
      w._bootFade = 0;
      w.el.classList.remove("is-cold", "is-boot-fade", "is-boot-failed");
    }, 180);
  }
  function mountBootFrame(w, spec) {
    w._bootPending = false;
    w._bootMounted = true;
    w.el.classList.remove("is-boot-failed");
    setFrameSrc(w, withMindset(spec.url));
    // stays cold (boot screen up) until the iframe fires load
  }
  function bootAlive(spec, w, gen) {
    return w._bootGen === gen && wins[spec.id] === w;
  }
  function bootAgain(spec, w, gen) {
    if (!bootAlive(spec, w, gen)) return;
    if (Date.now() - w._bootStarted >= bootTimeoutMs()) { bootFailed(w); return; }
    w._bootTimer = setTimeout(function () { waitWarm(spec, w, gen); }, BOOT_POLL_MS);
  }
  // n is the boot generation on poll steps; 0 (or omitted) starts a fresh boot
  function waitWarm(spec, w, n) {
    var gen = n || 0;
    if (!gen) {
      gen = w._bootGen = (w._bootGen || 0) + 1;
      if (w._bootTimer) { clearTimeout(w._bootTimer); w._bootTimer = 0; }
      w._bootStarted = Date.now();
      w._bootPending = true;
      bootStarting(w, "Starting\u2026");
    }
    if (!bootAlive(spec, w, gen)) return;
    if (!spec.health) { mountBootFrame(w, spec); return; } // static cart / child pop: ready at once
    var rid = spec.child ? spec.parent : spec.id;
    fetch("/api/ready?id=" + encodeURIComponent(rid), { cache: "no-store" }).then(function (r) {
      return r.json().catch(function () { return { ready: false }; });
    }).then(function (j) {
      if (!bootAlive(spec, w, gen)) return;
      if (j && j.conflict) { showPortConflict(w, j.error); return; }
      if (j && j.ready) {
        mountBootFrame(w, spec);
        watchRom(spec, w);
        return;
      }
      bootAgain(spec, w, gen);
    }).catch(function () { bootAgain(spec, w, gen); });
  }
  // Retry on the boot screen (and Restart on a window that never loaded): ask the desk to open/start the rom
  // again, then run the boot check from the top. Never loads the frame directly.
  function retryBoot(w) {
    if (!w || !w.spec) return;
    var id = romOwnerId(w) || w.spec.id;
    bootStarting(w, "Starting\u2026");
    if (!w.spec.health) { waitWarm(w.spec, w, 0); return; }
    api("/api/open", { id: id }).then(function (j) {
      if (j && j.ok && !j.external) {
        if (j.url) w.spec.url = j.url;
        w.spec.health = j.health || w.spec.health;
      }
      w._down = false;
      waitWarm(w.spec, w, 0);
    }).catch(function () { waitWarm(w.spec, w, 0); });
  }

  // ---------- where a new window opens ----------
  // the part of the canvas you can really see, in viewport px: the viewport less the CAB dock / tab (fixed over its
  // edge) and, spanning monitors, only the primary monitor
  function visiblePx() {
    var r = vp.getBoundingClientRect(), L = 0, T = 0, R = r.width, B = r.height;
    if (SCREENS) {
      var S = SCREENS[0];
      return { L: S.x - r.left, T: S.y - r.top, R: S.x - r.left + S.w, B: S.y - r.top + S.h - 56 };
    }
    [typeof cabEl !== "undefined" ? cabEl : null, typeof cabTab !== "undefined" ? cabTab : null].forEach(function (c) {
      if (!c || c.hidden) return;
      var b = c.getBoundingClientRect();
      if (!b.width || b.right <= r.left || b.left >= r.right) return;
      if (b.left - r.left > r.width / 2) R = Math.min(R, b.left - r.left); // docked on the right
      else L = Math.max(L, b.right - r.left);                              // docked on the left
    });
    return { L: L, T: T, R: R, B: B };
  }
  function visibleDesk() { // the same, in canvas (world) px
    var v = visiblePx();
    return { x0: (v.L - view.x) / view.z, y0: (v.T - view.y) / view.z, x1: (v.R - view.x) / view.z, y1: (v.B - view.y) / view.z };
  }
  // 0 = clear; up to 1 = sits on another visible window (centres within ~40 screen px, or overlap above ~60% of the smaller)
  function crowd(x, y, w, h) {
    var worst = 0;
    Object.keys(wins).forEach(function (k) {
      var o = wins[k];
      if (!o.el || o.el.hidden || o.el.classList.contains("is-away") || o.el.classList.contains("is-back")) return;
      var b = worldBox(o), ow = o.w * b.s, oh = o.h * b.s;
      var ocx = b.x + o.w / 2, ocy = b.y + o.h / 2, ncx = x + w / 2, ncy = y + h / 2;
      if (Math.abs(ocx - ncx) * view.z < 40 && Math.abs(ocy - ncy) * view.z < 40) { worst = 1; return; }
      var ix = Math.max(0, Math.min(ocx + ow / 2, ncx + w / 2) - Math.max(ocx - ow / 2, ncx - w / 2));
      var iy = Math.max(0, Math.min(ocy + oh / 2, ncy + h / 2) - Math.max(ocy - oh / 2, ncy - h / 2));
      var frac = (ix * iy) / (Math.min(ow * oh, w * h) || 1);
      if (frac > 0.6) worst = Math.max(worst, frac);
    });
    return worst;
  }
  // centre on the visible desk; while it would sit on another window, step it down and right (28 screen px), up to 8 steps,
  // always inside the visible desk. If nothing is clear the least crowded spot wins.
  function placeNew(w) {
    var v = visibleDesk(), best = null, k, x, y, c;
    for (k = 0; k <= 8; k++) {
      x = (v.x0 + v.x1) / 2 - w.w / 2 + k * 28 / view.z;
      y = (v.y0 + v.y1) / 2 - w.h / 2 + k * 28 / view.z;
      x = Math.max(v.x0, Math.min(x, v.x1 - w.w)); y = Math.max(v.y0, Math.min(y, v.y1 - w.h));
      if (v.x1 - v.x0 < w.w) x = v.x0; // a window wider/taller than the visible desk keeps its top-left in view
      if (v.y1 - v.y0 < w.h) y = v.y0;
      c = crowd(x, y, w.w, w.h);
      if (!best || c < best.c) best = { x: x, y: y, c: c };
      if (!c) break;
    }
    w.x = best.x; w.y = best.y;
  }

  function spawnWindow(spec) {
    var id = spec.id;
    if (wins[id]) {
      if (pendingSummon === id) { pendingSummon = ""; bringWinHere(wins[id]); }
      else { front(wins[id]); seekWin(wins[id]); }
      return;
    }
    var mem = spec.portConflict ? null : memory.windows[id];
    var r = vp.getBoundingClientRect();
    var w = {
      // normal launch size = the rom's deck-host window (manifest / profile)
      w: spec.width, h: spec.height,
      x: (viewCenter().x - view.x) / view.z - spec.width / 2,
      y: (viewCenter().y - view.y) / view.z - spec.height / 2,
      z: ++topZ, spec: spec, wz: 1
    };
    if (mem && mem.w) { w.x = mem.x; w.y = mem.y; w.w = mem.w; w.h = mem.h; }
    else {
      // A new window never opens larger than the visible desk (less the docked sideCAB).
      var vd = visibleDesk(), vpad = 12 / view.z;
      w.w = Math.max(280, Math.min(w.w, (vd.x1 - vd.x0) - vpad * 2));
      w.h = Math.max(200, Math.min(w.h, (vd.y1 - vd.y0) - vpad * 2));
      // a new window opens centred on the visible desk (current pan + zoom, less the CAB dock); if it would sit on
      // another window it is nudged (placeNew). Saved windows keep their saved place.
      placeNew(w);
    }
    if (mem && +mem.wz) w.wz = Math.max(0.25, Math.min(4, +mem.wz));
    var el = document.createElement("section");
    el.className = "srf-win is-cold is-veiled" + (spec.bare ? " is-bare" : "");
    el.setAttribute("data-rom", id);
    // no desk chrome for min/max/close: the rom wears the launcher's own caption (desk-embed.js + caption.js)
    // Restart sits on this frame so it still works when the iframe is dead
    var barHtml = spec.bare ? '' :
      '<header class="rw-win-bar" data-rw-win-bar="1">' +
        '<button type="button" class="rw-cart-btn" aria-haspopup="menu" aria-expanded="false" data-tip="ROM menu"></button>' +
        '<span class="rw-win-title"></span>' +
        '<span class="rw-win-drag"></span>' +
        '<div class="rw-win-ctrls">' +
          '<button type="button" class="rw-win-ctrl" data-act="min" aria-label="Minimize" data-tip="Minimize">' +
            '<svg viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><line x1="2" y1="6.5" x2="10" y2="6.5"/></svg>' +
          '</button>' +
          '<button type="button" class="rw-win-ctrl" data-act="max" aria-label="Maximize" data-tip="Maximize">' +
            '<svg viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.4"><rect x="2.2" y="2.2" width="7.6" height="7.6" rx="1"/></svg>' +
          '</button>' +
          '<button type="button" class="rw-win-ctrl" data-act="close" aria-label="Close" data-tip="Close">' +
            '<svg viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><line x1="2.5" y1="2.5" x2="9.5" y2="9.5"/><line x1="9.5" y1="2.5" x2="2.5" y2="9.5"/></svg>' +
          '</button>' +
        '</div>' +
      '</header>';
    el.innerHTML =
      barHtml +
      '<iframe aria-label="" allow="clipboard-read; clipboard-write; fullscreen"></iframe>' +
      '<div class="srf-win-veil" aria-hidden="true"></div>' +
      '<div class="srf-win-wake" data-tip="Wake this background"></div>' +
      '<div class="srf-win-shade"><div class="srf-boot" role="status" aria-live="polite">' +
        '<div class="srf-boot-art"></div><div class="srf-boot-title"></div>' +
        '<div class="srf-boot-status">Starting\u2026</div>' +
        '<div class="srf-boot-bar" aria-hidden="true"><i></i></div>' +
        '<button type="button" class="srf-boot-retry">Retry</button>' +
      '</div></div><div class="srf-win-grip" data-tip="resize"></div>' +
      '<div class="srf-win-zoom" aria-hidden="true"><span class="srf-win-zoom-pct"></span></div>' +
      '<button type="button" class="srf-win-restart" data-tip="Restart this rom">Restart</button>';
    w.el = el; w.frame = $("iframe", el); w.shade = $(".srf-win-shade", el);
    if (id === FIND_WIN) dressFindWindow(w, el);
    var dispTitle = spec.child
      ? (spec.title || (tileById[spec.parent] ? bmDisplayName(tileById[spec.parent]) : "") || id)
      : (bmDisplayName(tileById[id] || { id: id, name: spec.title, chip_code: spec.chip }) || spec.title || id);
    w.displayTitle = dispTitle;
    w.frame.setAttribute("aria-label", dispTitle);
    if (!seekMute) logAct("Opened " + dispTitle, dispTitle);
    paintBoot(w);
    wireRwWinBar(w, el);
    var bootRetry = $(".srf-boot-retry", el);
    if (bootRetry) bootRetry.addEventListener("click", function (e) {
      e.stopPropagation(); e.preventDefault();
      front(w);
      retryBoot(w);
    });
    if (spec.layer === "bg" || spec.layer === "pin") {
      el.classList.toggle("is-back", spec.layer === "bg");
      el.classList.toggle("is-pin", spec.layer === "pin");
      if (spec.layer === "bg") el.classList.add("is-away");
    }
    world.appendChild(el);
    wins[id] = w; place(w); front(w); paint(); drawDock();
    // ARS-233: a cold window's boot screen covers the rom's caption, so drag the window by its boot screen.
    w.shade.addEventListener("pointerdown", function (e) {
      if (e.button !== 0 || !el.classList.contains("is-cold") || w.max) return;
      if (e.target.closest && e.target.closest("button")) return;
      e.preventDefault(); e.stopPropagation();
      try { w.shade.setPointerCapture(e.pointerId); } catch (err) {}
      front(w); shieldOthers(true, w);
      var sx = e.clientX, sy = e.clientY, ox = w.x, oy = w.y;
      function mv(ev) {
        w.x = ox + (ev.clientX - sx) / view.z;
        w.y = oy + (ev.clientY - sy) / view.z;
        place(w);
      }
      function up() {
        w.shade.removeEventListener("pointermove", mv);
        w.shade.removeEventListener("pointerup", up);
        w.shade.removeEventListener("pointercancel", up);
        shieldOthers(false); remember();
      }
      w.shade.addEventListener("pointermove", mv);
      w.shade.addEventListener("pointerup", up);
      w.shade.addEventListener("pointercancel", up);
    });
    w.chip = $(".srf-win-zoom", el); w.pct = $(".srf-win-zoom-pct", el);
    // ctrl+wheel / pinch on the window's desk-side bits: handled by the desk's one wheel handler (winOf)
    place(w);
    dragger($(".srf-win-grip", el), w, "size");
    el.addEventListener("pointerdown", function (e) { if (e.shiftKey || e.ctrlKey) setSel(w, !sel[id]); front(w); });
    var wake = $(".srf-win-wake", el);
    if (wake) wake.addEventListener("pointerdown", function (e) {
      e.stopPropagation(); e.preventDefault();
      wakeWin(w); front(w);
    });
    bindWinVeil(w);
    var rst = $(".srf-win-restart", el);
    if (rst) rst.addEventListener("click", function (e) {
      e.stopPropagation(); e.preventDefault();
      front(w);
      restartWin(w);
    });
    w.frame.addEventListener("load", function () {
      if (w._veil) w._veil.onLoad(w.frame.src);
      try { if (w.frame.src !== "about:blank" && !w.frame.contentWindow.__DESK_EMBED) w._ready = true; } catch (err) { w._ready = true; }
      var mode = w.spec && w.spec.layer;
      if (mode === "pin" || mode === "bg") tellLock(w, mode);
      tellSkin(w);
      tellMindset(w);
      tell(w, { t: "wz", wz: w.wz });
      if (w.displayTitle) tell(w, { t: "title", title: w.displayTitle });
      bootLoaded(w);
    });
    if (spec.portConflict) {
      w._compactConflict = true;
      w._portPrevious = memory.windows[id] ? Object.assign({}, memory.windows[id]) : null;
    }
    if (spec.findMissing) showFindMissing(w);
    else if (spec.portConflict) showPortConflict(w, spec.portConflict);
    else waitWarm(spec, w, 0);
    remember();
    if (pendingSummon === id) { pendingSummon = ""; bringWinHere(w); }
    else seekWin(w);
  }

  // ---------- window actions (posted from the rom's caption) ----------

  function frameCanReceive(frame) {
    if (!frame || !frame.contentWindow) return false;
    var src = frame.getAttribute("src") || "";
    if (!src || src === "about:blank") return false;
    try {
      if (frame.contentWindow.location.href === "about:blank") return false;
    } catch (e) { /* cross-origin: the rom document is loaded */ }
    return true;
  }
  function originOf(u) { try { return new URL(u, location.href).origin; } catch (e) { return ""; } }
  // lan-p1: with LAN on every rom sits under /rom/<id>/ on the desk's own origin,
  // so "the same rom" is origin + that prefix, not the origin alone
  function scopeOf(u) {
    try { var x = new URL(u, location.href), m = /^\/rom\/[^/]+/.exec(x.pathname); return x.origin + (m ? m[0] : ""); }
    catch (e) { return ""; }
  }
  function popPath(url) {
    try {
      var u = new URL(url, location.href);
      var path = u.pathname.replace(/^\/rom\/[^/]+/, "") + u.search;
      if (path.indexOf("/pop.html?") !== 0 && path !== "/pop.html") return "";
      if (path.indexOf("\\") >= 0) return "";
      return path;
    } catch (e) { return ""; }
  }
  function tellLock(w, mode) {
    if (!w || !w.frame || !w.frame.contentWindow) return;
    var fit = (w.spec && w.spec.fit) || "";
    if (frameCanReceive(w.frame)) { try { w.frame.contentWindow.postMessage({ desk: "cc.srf", t: "lock", mode: mode || "", fit: fit }, originOf(w.frame.src)); } catch (err) {} }
  }
  function popoutWin(parent, d) {
    var org = scopeOf(parent.frame.src);
    if (!d.url || scopeOf(d.url) !== org) return; // only the rom's own pages
    var base = parent.spec.child ? parent.spec.parent : parent.spec.id;
    var key = String(d.key || "").replace(/[^A-Za-z0-9_-]+/g, "-").slice(0, 48) ||
      String(d.url).replace(/^https?:\/\/[^/]+/, "").replace(/[^A-Za-z0-9_-]+/g, "-").slice(0, 48);
    var id = base + "~" + key;
    if (wins[id]) {
      var next = withMindset(d.url);
      if (wins[id].frame.src !== next) setFrameSrc(wins[id], next);
      wins[id].el.hidden = false;
      front(wins[id]);
      seekWin(wins[id]);
      return;
    }
    var bare = /(?:\?|&)bare=1(?:&|$)/.test(String(d.url || ""));
    spawnWindow({
      id: id, child: true, parent: base, url: d.url, health: "",
      title: d.title || parent.spec.title, chip: parent.spec.chip, bare: bare,
      width: bare ? Math.max(180, d.w || 230) : Math.max(280, d.w || 720),
      height: bare ? Math.max(140, d.h || 176) : Math.max(200, d.h || 780)
    });
    var w = wins[id];
    if (w && !(memory.windows[id] && memory.windows[id].w)) { // open beside the parent
      w.x = parent.x + parent.w * parent.wz + 24; w.y = parent.y; place(w);
    }
  }
  function rememberPortPrevious(w) {
    var id = w.spec.id;
    if (w._portPrevious) memory.windows[id] = Object.assign({}, w._portPrevious, { open: false });
    else delete memory.windows[id];
  }
  function closeWin(w) {
    var id = w.spec.id;
    logAct("Closed " + winName(w), winName(w));
    var keptLive = false;
    if (id === "cc.grk" && w.spec && w.spec.web && window.RosewoodWeb && window.RosewoodWeb.park) {
      if (taken === w) exitTakeover();
      keptLive = window.RosewoodWeb.park(w);
    }
    if (!keptLive) w.el.remove();
    delete wins[id]; delete sel[id]; untray(id);
    if (cabActive) delete cabActive[id];
    if (winDirty) delete winDirty[id];
    delete winCallerDirty[id];
    delete winDoc[id];
    if (winItem) delete winItem[id];
    if (id === CAB_POP) { cab.pop = false; paintCab(); cabReplay(); if (cab.open) respreadTiled(); }
    drawDock();
    // the desk server stops the rom's server if it started it, once no window of that rom
    // (main or pop-out, same origin) is left on the desk
    if (w.spec && w.spec.web) {
      var wr = w.max || w;
      memory.windows[id] = Object.assign({}, memory.windows[id] || {}, { x: wr.x, y: wr.y, w: wr.w, h: wr.h, wz: (w.max && w.max.wz) || w.wz },
        { open: false, min: false, url: w.pageUrl || "", pageZoom: w.pageZoom || 1 });
    } else if (w._compactConflict && w._portConflict) {
      rememberPortPrevious(w);
    } else if (w.frame && !(w.spec && w.spec.native)) {
      var org = scopeOf(w.frame.src), owner = w.spec.child ? w.spec.parent : id;
      var still = Object.keys(wins).some(function (k) { return wins[k].frame && scopeOf(wins[k].frame.src) === org; });
      if (!still && owner) api("/api/release", { id: owner });
      memory.windows[id] = Object.assign({}, memory.windows[id] || {}, w.max ? w.max : { x: w.x, y: w.y, w: w.w, h: w.h }, { open: false });
    }
    if (id === GROK_WIN_ID || id === "cc.grk") paintGrok();
    paint(); remember();
  }
  function tellState(w) {
    if (!w || !w.frame || !w.frame.contentWindow) return;
    if (frameCanReceive(w.frame)) { try { w.frame.contentWindow.postMessage({ desk: "cc.srf", t: "state", max: !!w.max }, originOf(w.frame.src)); } catch (e) {} }
  }
  function cabOnDesk() { // the docked cabinet is in the page and actually painted
    return !!(cabEl && !cabBlocked && cab.open && !cab.pop && !cabEl.hidden && cabEl.getBoundingClientRect().width > 0);
  }
  // screen-space work area inside the viewport, minus the cabinet when it's docked
  function workBox(base) {
    var r = vp.getBoundingClientRect();
    var box = base ? { x: base.x, y: base.y, w: base.w, h: base.h } : { x: 0, y: 0, w: r.width, h: r.height };
    if (!cabOnDesk()) return box;
    var c = cabEl.getBoundingClientRect();
    var left = c.left - r.left, right = c.right - r.left;
    var top = c.top - r.top, bottom = c.bottom - r.top;
    if (right <= box.x || left >= box.x + box.w || bottom <= box.y || top >= box.y + box.h) return box;
    if (cab.side === "left") {
      var cutL = right - box.x;
      if (cutL > 0) { box.x += cutL; box.w -= cutL; }
    } else {
      var cutR = (box.x + box.w) - left;
      if (cutR > 0) box.w -= cutR;
    }
    if (box.w < 0) box.w = 0;
    if (box.h < 0) box.h = 0;
    return box;
  }
  function fitMax(w) { // a maximized window follows desk pan / zoom, and stops at the cabinet
    var box = workBox();
    w.x = (box.x - view.x) / view.z;
    w.y = (box.y - view.y) / view.z;
    w.w = box.w / (view.z * w.wz); w.h = box.h / (view.z * w.wz);
    place(w);
  }
  function fitTaken() {
    if (!taken) return;
    var r = vp.getBoundingClientRect();
    var S = SCREENS ? screenOf(taken) : null; // span: fill only the monitor the rom is mostly on
    var box = S ? workBox({ x: S.x - r.left, y: S.y - r.top, w: S.w, h: S.h }) : workBox();
    taken.x = box.x; taken.y = box.y; taken.w = box.w; taken.h = box.h;
    place(taken);
  }
  function refitFill() {
    Object.keys(wins).forEach(function (k) { if (wins[k].max) fitMax(wins[k]); });
    if (taken) fitTaken();
  }
  // ---------- take over the screen: 100% real scale, others hidden ----------
  var taken = null, takeSaved = null;
  function toggleTakeover(w) { if (taken === w) exitTakeover(); else if (!taken) takeover(w); }
  function takeover(w) {
    document.body.classList.add("is-takeover"); // hides the dock first so the rom gets it all
    takeSaved = { view: { x: view.x, y: view.y, z: view.z }, x: w.x, y: w.y, w: w.w, h: w.h, wz: w.wz, max: w.max };
    taken = w; w.max = null;
    view = { x: 0, y: 0, z: 1 };
    w.wz = 1;
    document.body.classList.add("is-takeover"); w.el.classList.add("is-taken"); w.el.classList.remove("is-max");
    front(w); paint(); fitTaken(); tellState(w);
  }
  function exitTakeover() {
    if (!taken) return;
    var w = taken, s = takeSaved;
    taken = null; takeSaved = null;
    view = { x: s.view.x, y: s.view.y, z: s.view.z };
    w.x = s.x; w.y = s.y; w.w = s.w; w.h = s.h; w.wz = s.wz; w.max = s.max;
    w.el.classList.toggle("is-max", !!w.max);
    document.body.classList.remove("is-takeover"); w.el.classList.remove("is-taken");
    paint(); place(w); tellState(w); remember();
  }
  function toggleMax(w) {
    if (taken === w) { exitTakeover(); return; }
    if (w.max) { w.x = w.max.x; w.y = w.max.y; w.w = w.max.w; w.h = w.max.h; w.max = null; }
    else {
      w.max = { x: w.x, y: w.y, w: w.w, h: w.h };
    }
    w.el.classList.toggle("is-max", !!w.max);
    if (w.max) fitMax(w); else place(w); front(w); tellState(w); remember();
  }
  // minimized windows live in the dock now (dim pill), not a separate tray
  function untray() { drawDock(); }
  function minimize(w) {
    w.el.hidden = true; w.el.classList.remove("is-front");
    var nx = frontWin(); if (nx) front(nx); else drawDock();
  }
  function restore(w) { w.el.hidden = false; front(w); }
  var dragging = null;
  var settings = { edgeScroll: true };
  var edgeRAF = 0;
  var edgePtr = null;
  var EDGE_ZONE = 24;
  function noteEdgePtr(x, y) {
    if (!isFinite(+x) || !isFinite(+y)) return;
    edgePtr = { x: +x, y: +y };
  }
  // EDGE_PAN 20261120: pan only when the pointer presses the desk edge, not the rom chrome
  function edgePushDelta(px, py, vr, zone) {
    zone = zone > 0 ? zone : 24;
    function speed(over) { return over <= 0 ? 0 : Math.min(14, 1.5 + over * 0.28); }
    var dx = 0, dy = 0;
    if (!vr || !isFinite(px) || !isFinite(py)) return { dx: 0, dy: 0 };
    var pastRight = px > vr.right - zone, pastLeft = px < vr.left + zone;
    var pastBottom = py > vr.bottom - zone, pastTop = py < vr.top + zone;
    if (pastRight && !pastLeft) dx = speed(px - (vr.right - zone));
    else if (pastLeft && !pastRight) dx = -speed((vr.left + zone) - px);
    if (pastBottom && !pastTop) dy = speed(py - (vr.bottom - zone));
    else if (pastTop && !pastBottom) dy = -speed((vr.top + zone) - py);
    return { dx: dx, dy: dy };
  }
  function edgePtrFromDrag(w, d) {
    if (!dragging || !d) return;
    if ((isFinite(+d.mx) || isFinite(+d.my)) && isFinite(dragging.px) && isFinite(dragging.py)) {
      noteEdgePtr(dragging.px + (+d.mx || 0) * (dragging.sx || 1), dragging.py + (+d.my || 0) * (dragging.sy || 1));
      return;
    }
    if ((isFinite(+d.dx) || isFinite(+d.dy)) && isFinite(dragging.px) && isFinite(dragging.py)) {
      noteEdgePtr(dragging.px + (+d.dx || 0), dragging.py + (+d.dy || 0));
      return;
    }
    var p = framePoint(w, d);
    if (p) noteEdgePtr(p.x, p.y);
  }
  function pushEdge(w) {
    if (!settings.edgeScroll || !w || w.el.hidden || w.max || taken || !edgePtr) return false;
    var dlt = edgePushDelta(edgePtr.x, edgePtr.y, vp.getBoundingClientRect(), EDGE_ZONE);
    if (!dlt.dx && !dlt.dy) return false;
    view.x -= dlt.dx; view.y -= dlt.dy;
    if (dragging && dragging.w === w) { dragging.x += dlt.dx / view.z; dragging.y += dlt.dy / view.z; }
    w.x += dlt.dx / view.z; w.y += dlt.dy / view.z;
    paint(); place(w);
    return true;
  }
  function edgeTick() {
    edgeRAF = 0;
    if (!dragging || !settings.edgeScroll) return;
    pushEdge(dragging.w);
    edgeRAF = requestAnimationFrame(edgeTick);
  }
  function armEdge() { if (!edgeRAF && settings.edgeScroll) edgeRAF = requestAnimationFrame(edgeTick); }
  function stopEdge() { if (edgeRAF) { cancelAnimationFrame(edgeRAF); edgeRAF = 0; } }
  window.addEventListener("pointermove", function (e) {
    if (!dragging || !settings.edgeScroll) return;
    noteEdgePtr(e.clientX, e.clientY);
  }, true);
  var handing = null;
  var handWait = null;
  function tell(w, msg) {
    if (!w || !w.frame || !w.frame.contentWindow || !frameCanReceive(w.frame)) return;
    try { w.frame.contentWindow.postMessage(Object.assign({ desk: "cc.srf" }, msg), originOf(w.frame.src)); } catch (e) {}
  }
  function frameHolds(w, px, py) {
    var r = (w.frame || w.el).getBoundingClientRect();
    return px >= r.left && py >= r.top && px <= r.right && py <= r.bottom;
  }
  function winAt(px, py, skip) {
    var best = null;
    Object.keys(wins).forEach(function (k) {
      var w = wins[k];
      if (w === skip || w.el.hidden) return;
      if (!frameHolds(w, px, py)) return;
      if (!best || w.z > best.z) best = w;
    });
    return best;
  }
  function handGhost(text, p) {
    var g = document.getElementById("handGhost");
    if (!g) {
      g = document.createElement("div");
      g.id = "handGhost";
      g.className = "srf-hand";
      document.body.appendChild(g);
    }
    g.hidden = false;
    g.textContent = text || "";
    if (p) { g.style.left = p.x + "px"; g.style.top = p.y + "px"; }
  }
  function clearHand() {
    if (handing && handing.hover) tell(handing.hover, { t: "hand-hover", on: false });
    handing = null;
    shieldOthers(false);
    var g = document.getElementById("handGhost");
    if (g) g.hidden = true;
    Object.keys(wins).forEach(function (k) { wins[k].el.classList.remove("is-hand-over"); });
  }
  function handHome(w, kind) {
    if (!w || w.spec.child) return "";
    if (kind === "doc") return w.spec.chip === "mira.ttc" ? "terminal" : "";
    if (kind === "color") return w.spec.chip === "cc.rdm" ? "dress" : "";
    if (w.spec.chip === "edde.ait") return "sheet";
    if (w.spec.chip === "edde.iox") return "bios";
    return "";
  }
  function sheetAt(p, source, kind) {
    if (!p || frameHolds(source, p.x, p.y)) return null;
    var w = winAt(p.x, p.y, source);
    if (!handHome(w, kind || "image")) return null;
    return w;
  }
  function frameLocal(sheet, at) {
    var box = sheet.frame.getBoundingClientRect();
    var iw = sheet.frame.clientWidth || box.width || 1;
    var ih = sheet.frame.clientHeight || box.height || 1;
    return {
      cx: (at.x - box.left) * iw / (box.width || 1),
      cy: (at.y - box.top) * ih / (box.height || 1)
    };
  }
  function handLabel(home, name) {
    if (home === "bios") return "Drop into BIOS";
    if (home === "sheet") return "Drop on ARCH-I-TECH";
    if (home === "terminal") return "Copy into the terminal";
    if (home === "dress") return "Drop on paper or ink";
    return name;
  }
  // pointer from a rom frame -> desk client px via the frame's on-screen rect.
  // Fine for a still window (a hand-off). Do not use it to move that same window:
  // the message arrives after the last jump, so a fresh rect plus a stale client
  // point makes the window chase itself and shake.
  function framePoint(w, d) {
    if (!d || !isFinite(+d.cx) || !(+d.iw > 0) || !(+d.ih > 0)) return null;
    var r = w.frame.getBoundingClientRect();
    return { x: r.left + (+d.cx) * r.width / (+d.iw), y: r.top + (+d.cy) * r.height / (+d.ih) };
  }
  function dragGrab(w, d) {
    var r = w.frame.getBoundingClientRect();
    var iw = +d.iw || w.frame.clientWidth || r.width || 1;
    var ih = +d.ih || w.frame.clientHeight || r.height || 1;
    return {
      w: w, x: w.x, y: w.y,
      cx: +d.cx || 0, cy: +d.cy || 0,
      sx: r.width / iw, sy: r.height / ih
    };
  }
  window.addEventListener("message", function (e) {
    var d = e.data;
    if (!d || typeof d !== "object") return;
    var isRwToast = d.type === "rosewood:toast";
    var isRwLog = d.type === "rosewood:log";
    var isRwDirty = d.type === "rosewood:dirty";
    if (d.desk !== "cc.srf" && !isRwToast && !isRwLog && !isRwDirty) return;
    var w = null;
    Object.keys(wins).forEach(function (k) { if (wins[k].frame && wins[k].frame.contentWindow === e.source) w = wins[k]; });
    if (!w || e.origin !== originOf(w.frame.src)) return; // only our own seated frames
    if (isRwToast) {
      if (window.RosewoodToast) {
        var rMsg = String(d.message || d.text || "");
        var rKind = String(d.kind || (d.bad ? "error" : "info"));
        var rSrc = String(d.source || winName(w) || d.rom || "ROM");
        window.RosewoodToast.show(rMsg, { kind: rKind, source: rSrc });
      }
      return;
    }
    if (isRwLog) {
      if (window.RosewoodLog) {
        var lMsg = String(d.message || d.text || "");
        var lKind = String(d.kind || "info");
        var lSrc = String(d.source || winName(w) || d.rom || "ROM");
        window.RosewoodLog.add(lMsg, { kind: lKind, source: lSrc });
      }
      return;
    }
    if (isRwDirty || d.t === "dirty") {
      if (w && w.spec && w.spec.id) {
        recordDriveDocument(w, d);
        if (d.dirty) winDirty[w.spec.id] = { dirty: true, reason: "unsaved edits" };
        else delete winDirty[w.spec.id];
        if (typeof syncDriveState === "function") syncDriveState();
      }
      return;
    }
    if (d.t === "mindset-ready") { w._ready = true; if (w._veil) w._veil.onReady(); }
    else if (d.t === "toast") { if (window.RosewoodToast) window.RosewoodToast.show(String(d.message || ""), { kind: String(d.kind || "info"), source: winName(w) }); }
    else if (d.t === "log") { if (window.RosewoodLog) window.RosewoodLog.add(String(d.message || ""), { kind: String(d.kind || "info"), source: winName(w) }); }
    else if (d.t === "terminal") { if (window.RosewoodTerminal) window.RosewoodTerminal.toggle(); }
    else if (d.t === "dsc:ready") { tellSkin(w); }
    else if (d.t === "focus") { hideCtx(); if (d.mod) setSel(w, !sel[w.spec.id]); wakeWin(w); front(w); }
    else if (d.t === "title-ctx") { var tp = framePoint(w, d) || { x: 40, y: 40 }; showWinMenu(w, tp.x, tp.y); }
    else if (d.t === "ctx") { var cp = framePoint(w, d) || { x: 40, y: 40 }; if (!sel[w.spec.id]) setSel(w, true); showCtx(cp.x, cp.y, true); }
    else if (d.t === "rest") w.el.classList.add("is-away");
    else if (d.t === "layer") setLayer(w, d.mode);
    else if (d.t === "dictate-result") micResult(w, d);
    else if (d.t === "fit") {
      var fit = String(d.fit || "");
      if (["center", "fill", "stretch", "tile"].indexOf(fit) >= 0 && w.spec) { w.spec.fit = fit; remember(); }
    }
    else if (d.t === "open-rom" && d.rom) {
      var romId = String(d.rom);
      var romPath = String(d.path || "");
      openRom(romId).then(function () { deliverOpen(romId, romPath); });
    }
    else if (d.t === "pick" && d.kind === "folder") {
      var host = pywebview();
      var picker = host && host.pick_folder;
      var got = picker ? Promise.resolve(picker.call(host)).catch(function () { return ""; }) : Promise.resolve("");
      got.then(function (path) {
        try {
          w.frame.contentWindow.postMessage(
            { desk: "cc.srf", t: "picked", token: d.token || "", path: String(path || "").trim() },
            e.origin
          );
        } catch (err) {}
      });
    }
    else if (d.t === "popout") popoutWin(w, d);
    else if (d.t === "active") {
      var activeId = w.spec && w.spec.id;
      if (activeId) {
        delete winItem[activeId];
        if (winDoc[activeId] && winDoc[activeId].item !== String(d.path || "")) delete winDoc[activeId];
      }
      cabRelay(d.path, w);
    }
    else if ((d.t === "drag-start" || d.t === "drag") && taken === w) { /* pinned while taking over */ }
    else if (d.t === "drag-start") {
      front(w);
      shieldOthers(true, w);
      var mvr = movers(w); mvr.forEach(loosen);
      dragging = dragGrab(w, d);
      if (dragging) {
        dragging.w = w;
        dragging.co = mvr.filter(function (o) { return o !== w; }).map(function (o) { return { o: o, x: o.x, y: o.y }; });
        var p0 = framePoint(w, d);
        if (p0) { dragging.px = p0.x; dragging.py = p0.y; noteEdgePtr(p0.x, p0.y); }
      }
      armEdge();
    }
    else if (d.t === "drag" && dragging && dragging.w === w) {
      if (w.max) { // pull a maximized window back to its normal size under the pointer
        w.w = w.max.w; w.h = w.max.h; w.max = null; w.el.classList.remove("is-max"); tellState(w);
      }
      // mx/my are pointer travel in frame css px, scaled once at the grab.
      // The frame's live rect is not part of the sum, so a late message cannot
      // add the previous jump on top of the next one.
      if (dragging.sx > 0 && (isFinite(+d.mx) || isFinite(+d.my))) {
        w.x = dragging.x + (+d.mx || 0) * dragging.sx / view.z;
        w.y = dragging.y + (+d.my || 0) * dragging.sy / view.z;
      } else {
        w.x = dragging.x + (+d.dx || 0) / view.z;
        w.y = dragging.y + (+d.dy || 0) / view.z;
      }
      place(w);
      (dragging.co || []).forEach(function (c) { c.o.x = c.x + (w.x - dragging.x); c.o.y = c.y + (w.y - dragging.y); place(c.o); });
      edgePtrFromDrag(w, d);
      pushEdge(w);
    }
    else if (d.t === "drag-end") {
      shieldOthers(false);
      stopEdge();
      edgePtr = null;
      var done = dragging ? [dragging.w].concat((dragging.co || []).map(function (c) { return c.o; })) : [w];
      dragging = null;
      done.forEach(function (o) { settle(o); });
      remember();
    }
    else if (d.t === "hand-start") {
      shieldOthers(true, w);
      handing = { w: w, name: d.name || (d.kind === "doc" ? "page" : d.kind === "color" ? "color" : "image"), kind: d.kind === "doc" ? "doc" : d.kind === "color" ? "color" : "image", hover: null };
      handGhost(handing.name, framePoint(w, d));
    }
    else if (d.t === "hand" && handing && handing.w === w) {
      var hp = framePoint(w, d);
      handing.p = hp || handing.p;
      var over = sheetAt(handing.p, w, handing.kind);
      Object.keys(wins).forEach(function (k) { wins[k].el.classList.toggle("is-hand-over", wins[k] === over); });
      var home = handHome(over, handing.kind);
      if (handing.hover && handing.hover !== over) tell(handing.hover, { t: "hand-hover", on: false });
      handing.hover = (home === "terminal" || home === "dress") ? over : null;
      if (handing.hover && handing.p) tell(handing.hover, Object.assign({ t: "hand-hover", on: true }, frameLocal(handing.hover, handing.p)));
      handGhost(handLabel(home, handing.name), handing.p);
    }
    else if (d.t === "hand-end" && handing && handing.w === w) {
      var source = w;
      var kind = handing.kind || "image";
      var at = framePoint(w, d) || handing.p;
      var sheet = sheetAt(at, source, kind);
      clearHand();
      if (!at || !frameHolds(source, at.x, at.y)) restWin(source);
      if (d.error) { tell(source, { t: "hand-result", ok: false, error: String(d.error) }); return; }
      if (kind === "color") {
        var hex = String(d.hex || "").trim().toLowerCase();
        if (!sheet || !/^#[0-9a-f]{6}$/.test(hex)) {
          tell(source, { t: "hand-result", ok: false, error: "Let go on the paper or the ink" });
          return;
        }
        var localColor = frameLocal(sheet, at);
        var ackColor = "h" + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
        if (handWait) clearTimeout(handWait.timer);
        handWait = {
          ack: ackColor, source: source,
          timer: setTimeout(function () {
            if (!handWait || handWait.ack !== ackColor) return;
            handWait = null;
            tell(source, { t: "hand-result", ok: false, error: "Let go on the paper or the ink" });
          }, 2500)
        };
        tell(sheet, {
          t: "drop", kind: "color", ack: ackColor, hex: hex,
          name: d.name || hex, cx: localColor.cx, cy: localColor.cy
        });
        return;
      }
      if (kind === "doc") {
        if (!sheet || typeof d.body !== "string") {
          tell(source, { t: "hand-result", ok: false, error: "Let go over a terminal" });
          return;
        }
        var local = frameLocal(sheet, at);
        var ackDoc = "h" + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
        if (handWait) clearTimeout(handWait.timer);
        handWait = {
          ack: ackDoc, source: source,
          timer: setTimeout(function () {
            if (!handWait || handWait.ack !== ackDoc) return;
            handWait = null;
            tell(source, { t: "hand-result", ok: false, error: "The terminal did not take the page" });
          }, 4000)
        };
        tell(sheet, {
          t: "drop", kind: "doc", ack: ackDoc,
          name: d.name || "page",
          title: typeof d.title === "string" ? d.title : (d.name || "page"),
          body: d.body,
          tags: typeof d.tags === "string" ? d.tags : "",
          rosedoc: !!d.rosedoc,
          page: typeof d.page === "string" ? d.page : "",
          meta: typeof d.meta === "string" ? d.meta : "",
          tags_yaml: typeof d.tags_yaml === "string" ? d.tags_yaml : "",
          notes: typeof d.notes === "string" ? d.notes : "",
          cx: local.cx, cy: local.cy
        });
        return;
      }
      if (!sheet || typeof d.src !== "string" || d.src.indexOf("data:image/") !== 0) {
        tell(source, { t: "hand-result", ok: false, error: "Let go over the sheet or the BIOS code" });
        return;
      }
      var localImg = frameLocal(sheet, at);
      var homeImg = handHome(sheet, "image");
      var drop = {
        t: "drop", kind: "image", name: d.name || "image", src: d.src,
        path: typeof d.path === "string" ? d.path : "",
        cx: localImg.cx, cy: localImg.cy
      };
      if (homeImg === "bios") {
        var ack = "h" + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
        if (handWait) clearTimeout(handWait.timer);
        handWait = {
          ack: ack, source: source,
          timer: setTimeout(function () {
            if (!handWait || handWait.ack !== ack) return;
            handWait = null;
            tell(source, { t: "hand-result", ok: false, error: "BIOS did not take the picture" });
          }, 2500)
        };
        drop.ack = ack;
        tell(sheet, drop);
      } else {
        tell(sheet, drop);
        tell(source, { t: "hand-result", ok: true, where: "sheet", name: d.name || "image" });
      }
    }
    else if (d.t === "hand-ack" && handWait && d.ack === handWait.ack) {
      clearTimeout(handWait.timer);
      var srcWait = handWait.source;
      handWait = null;
      if (d.ok) tell(srcWait, { t: "hand-result", ok: true, where: d.where || "bios", name: d.name || "" });
      else tell(srcWait, { t: "hand-result", ok: false, error: d.error || "Drop it on the BIOS code" });
    }
    else if (d.t === "max") toggleMax(w);
    else if (d.t === "fingers") { // ipadzoom: touches inside this rom, in frame css px
      var prefix = w.spec.id + ":";
      Object.keys(worldFingers).forEach(function (k) { if (k.indexOf(prefix) === 0) delete worldFingers[k]; });
      (d.pts || []).forEach(function (p) {
        var pt = framePoint(w, p);
        if (!pt) return;
        worldFingers[prefix + String(p.id)] = { x: pt.x, y: pt.y, w: w };
      });
      applyWorldFingers();
    }
    else if (d.t === "desk-zoom") { // Shift+scroll inside a rom (zoomrework)
      var dzp = framePoint(w, d);
      if (d.k != null) queueDeskZoom(dzp && dzp.x, dzp && dzp.y, Math.log(+d.k || 1));
      else queueDeskZoom(dzp && dzp.x, dzp && dzp.y, zoomLog(shiftDelta(modDelta(d.dx, d.mode), modDelta(d.dy, d.mode)), SCROLL_K));
    }
    else if (d.t === "wheel") { // Ctrl+scroll / pinch inside a rom: scale this window
      var wzp = framePoint(w, d);
      var wlog = d.k != null ? Math.log(+d.k || 1) : zoomLog(modDelta(d.dy, d.mode), PINCH_K);
      queueWinZoom(w, wzp ? wzp.x : null, wzp ? wzp.y : null, wlog);
    }
    else if (d.t === "wz-reset") { front(w); setWz(w, 1); }
    else if (d.t === "wz-by") { front(w); setWz(w, w.wz + (+d.delta || 0)); }
    else if (d.t === "takeover") { front(w); toggleTakeover(w); }
    else if (d.t === "restart") { front(w); restartWin(w); }
    else if (d.t === "esc") { if (taken === w) exitTakeover(); else if (!hideCtx()) clearSel(); }
    else if (d.t === "min") minimize(w);
    else if (d.t === "close") { requestCloseWin(w); }
    else if (d.t === "own") api("/api/own-window", { id: w.spec.id }).then(function (j) { say(j.ok ? "opened in its own window" : j.error); });
    else if (d.t === "deck") say("this desk is the deck");
  });
  // a click into a rom iframe never reaches the desk; the desk loses focus instead
  window.addEventListener("blur", function () {
    setTimeout(function () {
      var a = document.activeElement;
      if (!a || a.tagName !== "IFRAME") return;
      Object.keys(wins).forEach(function (k) { if (wins[k].frame && wins[k].frame === a) front(wins[k]); });
    }, 0);
  });

  function isFileCabId(id, w) {
    var s = String(id || "").toLowerCase();
    var chip = w && w.spec ? String(w.spec.chip || "").toLowerCase() : "";
    return s === "cc.tfc" || chip === "cc.tfc" || s.indexOf("file-cabinet") >= 0 || s.indexOf("filecab") >= 0;
  }
  // Drive "open fileCAB <guide>": a Help booklet name (or help/<booklet>/<guide>) opens that
  // booklet in fileCAB, the same way the cartridge menu's "Open Help booklet" does.
  function helpBookletFor(item) {
    var s = String(item || "").trim().replace(/\\/g, "/").replace(/^\/+/, "");
    var m = /^help\/(.+)$/i.exec(s);
    if (m) s = m[1];
    var first = s.split("/")[0].trim();
    for (var i = 0; i < helpBookletsCache.length; i++) {
      var b = String(helpBookletsCache[i]).trim();
      if (b.toLowerCase() === s.toLowerCase() || b.toLowerCase() === first.toLowerCase()) return b;
    }
    return "";
  }
  function deliverHelpBooklet(id, booklet) {
    var tries = 0;
    (function tick() {
      var w = wins[id];
      if (w && w.frame && (w.frame.getAttribute("src") || "")) {
        tell(w, { t: "open-help-booklet", booklet: booklet });
        setTimeout(function () { if (wins[id] === w) tell(w, { t: "open-help-booklet", booklet: booklet }); }, 900);
        return;
      }
      if (tries++ < 60) setTimeout(tick, 150);
    })();
  }
  function deliverOpen(id, path) {
    if (!path) return;
    var tries = 0;
    function tick() {
      var w = wins[id];
      var src = w && w.frame && (w.frame.getAttribute("src") || "");
      if (!w || !src) {
        if (tries++ < 40) setTimeout(tick, 250);
        return;
      }
      var msg = { desk: "cc.srf", t: "open-path", path: path };
      var origin = originOf(w.frame.src);
      function send() {
        if (frameCanReceive(w.frame)) { try { w.frame.contentWindow.postMessage(msg, origin); } catch (err) {} }
      }
      w.frame.addEventListener("load", send, { once: true });
      send();
    }
    tick();
  }

  // recently launched roms for the block menu, most recent first
  function readRecent() {
    try { var r = JSON.parse(localStorage.getItem("cc.srf.recent") || "[]"); return Array.isArray(r) ? r : []; } catch (e) { return []; }
  }
  function noteRecent(id) {
    if (!id) return;
    var r = readRecent().filter(function (x) { return x !== id; }); r.unshift(id);
    try { localStorage.setItem("cc.srf.recent", JSON.stringify(r.slice(0, 8))); } catch (e) {}
  }
  function showPortConflict(w, message) {
    if (!w || !w.el) return;
    w._portConflict = message;
    w._bootPending = false;
    w._bootMounted = false;
    w._bootLoaded = true;
    if (w._bootTimer) { clearTimeout(w._bootTimer); w._bootTimer = 0; }
    w._bootGen = (w._bootGen || 0) + 1;
    if (w.frame) { w.frame.removeAttribute("src"); w.frame.hidden = true; }
    w.el.classList.remove("is-cold", "is-boot-fade", "is-boot-failed", "is-veiled");
    var box = $(".srf-port-conflict", w.el);
    if (box) box.remove();
    box = document.createElement("div");
    box.className = "srf-find-missing srf-port-conflict";
    box.setAttribute("role", "alert");
    var p = document.createElement("p");
    p.textContent = message;
    box.appendChild(p);
    var acts = document.createElement("div");
    acts.className = "srf-find-actions";
    var retry = document.createElement("button");
    retry.type = "button"; retry.textContent = "Try again";
    var close = document.createElement("button");
    close.type = "button"; close.textContent = "Close";
    acts.appendChild(retry); acts.appendChild(close);
    box.appendChild(acts);
    w.el.appendChild(box);
    retry.addEventListener("click", function (e) {
      e.stopPropagation();
      var child = w.spec.child, id = w.spec.id;
      if (child && id === FIND_WIN) {
        api("/api/finddock").then(function (j) {
          if (wins[id] !== w) return;
          if (j && j.ok && j.url) resumePortWindow(w, { url: j.url, health: "/api/ready?id=cc.fnd", width: 1000, height: 700 });
          else if (j && j.conflict) showPortConflict(w, j.error);
          else say((j && j.error) || "could not open");
        }).catch(function () { say("could not open"); });
      } else openRom(id);
    });
    close.addEventListener("click", function (e) {
      e.stopPropagation();
      requestCloseWin(w);
    });
  }

  function resumePortWindow(w, spec) {
    var box = $(".srf-port-conflict", w.el);
    if (box) box.remove();
    w._portConflict = "";
    var keep = w.spec;
    w.spec = keep.child ? Object.assign({}, keep, spec, { portConflict: "" }) : spec;
    var previous = w._compactConflict ? w._portPrevious : null;
    var compact = w._compactConflict;
    w._compactConflict = false;
    if (previous && previous.w && previous.h && !w.max) {
      w.x = previous.x; w.y = previous.y; w.w = previous.w; w.h = previous.h;
      if (+previous.wz) w.wz = +previous.wz;
      place(w);
    } else if (compact && spec.width && spec.height && !w.max) {
      var cx = w.x + w.w / 2, cy = w.y + w.h / 2;
      var vd = visibleDesk();
      w.w = Math.max(280, Math.min(spec.width, vd.x1 - vd.x0 - 24));
      w.h = Math.max(200, Math.min(spec.height, vd.y1 - vd.y0 - 24));
      w.x = cx - w.w / 2; w.y = cy - w.h / 2;
      place(w);
    }
    w.frame.hidden = false;
    w._down = false;
    w.el.classList.add("is-cold");
    front(w);
    waitWarm(w.spec, w, 0);
    remember();
  }
  function portConflictWindow(j, id) {
    var wid = j.id || id;
    var existing = wins[wid];
    if (existing) { front(existing); showPortConflict(existing, j.error); return; }
    var title = j.title || (tileById[wid] ? bmDisplayName(tileById[wid]) : "") || wid;
    spawnWindow({ id: wid, url: "", health: "", portConflict: j.error, title: title,
                  width: 560, height: 340 });
    // spawnWindow keeps existing windows; make sure a newly created one shows the message.
    if (wins[wid]) showPortConflict(wins[wid], j.error);
  }

  function showDeskPortWarning(message) {
    var old = document.getElementById("srf-desk-port-warning");
    if (old) old.remove();
    var box = document.createElement("div");
    box.id = "srf-desk-port-warning";
    box.className = "srf-port-warning srf-port-warning-desk";
    box.setAttribute("role", "alert");
    var p = document.createElement("span");
    p.textContent = message;
    var close = document.createElement("button");
    close.type = "button"; close.textContent = "Dismiss";
    close.addEventListener("click", function () { box.remove(); });
    box.appendChild(p); box.appendChild(close);
    document.body.appendChild(box);
  }

  function openRom(id) {
    if (isWebWinId(id)) { // roseWEB / grokCHAT live on the desk itself (rosewood-web.js)
      noteRecent(id);
      if (window.RosewoodWeb) window.RosewoodWeb.open(id);
      return Promise.resolve();
    }
    noteRecent(id);
    say("opening " + id + "\u2026");
    return api("/api/open", { id: id }).then(function (j) {
      if (!j.ok) {
        if (j.conflict) { say(""); portConflictWindow(j, id); }
        else say(j.error || "could not open");
        if (pendingSummon === id) pendingSummon = "";
        return;
      }
      if (wins[j.id] && wins[j.id]._portConflict && !j.external) {
        say(""); if (pendingSummon === j.id) pendingSummon = "";
        resumePortWindow(wins[j.id], j); return;
      }
      // external roms (manifest window: external) open as their own Deck Host window, not a tile
      if (j.external) { say(j.focused ? "" : j.title + " opening in its own window\u2026"); ext[id] = true; drawDock(); setTimeout(pollExt, 4000); return; }
      say(""); spawnWindow(j);
    });
  }

  // ---------- Load menu ----------
  var menu = $("#loadMenu"), drop = menu && $(".srf-drop", menu), mbtn = menu && $(".srf-menu-btn", menu), list = $("#romList");
  function shut() { if (!menu) return; drop.hidden = true; menu.classList.remove("is-open"); mbtn.setAttribute("aria-expanded", "false"); }
  if (mbtn) mbtn.addEventListener("click", function () {
    if (!drop.hidden) { shut(); return; }
    drop.hidden = false; menu.classList.add("is-open"); mbtn.setAttribute("aria-expanded", "true");
    refreshList();
  });
  document.addEventListener("pointerdown", function (e) { if (menu && !menu.contains(e.target)) shut(); });
  function refreshList() {
    return api("/api/tiles").then(function (j) {
      list.innerHTML = "";
      var tiles = (j.tiles || []);
      if (!tiles.length) { list.innerHTML = '<div class="srf-drop-note">no roms on this deck yet</div>'; return; }
      tiles.forEach(function (t) {
        var b = document.createElement("button");
        b.type = "button";
        b.disabled = !t.launchable;
        b.innerHTML = '<span class="srf-rom-dot"></span><span class="srf-rom-name"></span><span class="srf-rom-chip"></span>';
        $(".srf-rom-dot", b).classList.toggle("is-warm", !!t.warm);
        $(".srf-rom-name", b).textContent = t.name + (t.launchable ? "" : " \u00b7 " + (t.sub || "soon"));
        $(".srf-rom-chip", b).textContent = t.chip_code || t.label || "";
        b.addEventListener("click", function () { shut(); openRom(t.id); });
        list.appendChild(b);
      });
    });
  }
  function pywebview() { return window.pywebview && window.pywebview.api; }
  var ask = $("#ask"), askPath = $("#askPath");
  function askFor(title, note) {
    return new Promise(function (done) {
      $("#askTitle").textContent = title; $("#askNote").textContent = note || ""; askPath.value = "";
      ask.onclose = function () { done(ask.returnValue === "ok" ? askPath.value.trim() : ""); };
      ask.showModal(); askPath.focus();
    });
  }
  function pickThen(kind, title, endpoint) {
    var host = pywebview();
    var picker = host && (kind === "rom" ? host.pick_archive : host.pick_folder);
    var got = picker ? Promise.resolve(picker.call(host)).catch(function () { return ""; }) : Promise.resolve("");
    return got.then(function (p) {
      return (p && String(p).trim()) || askFor(title, kind === "rom" ? "a .rom (or .zip) cart file" : "an unpacked rom folder (rom.manifest, rom/ or server.py)");
    }).then(function (p) {
      if (!p) return;
      say("loading\u2026");
      return api(endpoint, { path: p }).then(function (j) {
        if (!j.ok) { say(j.error || "not loaded"); return; }
        say(j.message || "loaded");
        if (j.warning) showDeskPortWarning(j.warning);
        loadTiles();
        if (j.id) openRom(j.id);
      });
    });
  }
  if (drop) drop.addEventListener("click", function (e) {
    var b = e.target.closest("[data-act]"); if (!b) return;
    shut();
    if (b.getAttribute("data-act") === "rom") pickThen("rom", "Load a .rom cart", "/api/install");
    else pickThen("dev", "Point at a dev folder", "/api/link");
  });

  // ---------- dock (launch bar) ----------
  var pins = [], tiles = [], tileById = {};
  var pillsEl = $("#dockPills"), search = $("#dockSearch");
  var ext = {}; // running external-window roms (GrokXOI etc.) -> chip in the dock
  var sysConfig = { grok: false, update: false };
  var GROK_ID = "elle-xoi", GROK_WIN_ID = "cc.grok", grokBtn = $("#dockGrok");
  function paintGrok() {
    if (!grokBtn) return;
    var g = wins["cc.grk"];
    var on = !!(g && !g.el.hidden) || !!ext[GROK_ID];
    grokBtn.classList.toggle("is-on", on);
  }
  function updateGrokCards(el) {
    if (!el) return;
    var botBtn = $(".srf-grok-bot", el);
    if (botBtn) {
      botBtn.disabled = !sysConfig.grok; botBtn.hidden = !sysConfig.grok;
      var sm = $("small", botBtn);
      if (sm) sm.textContent = sysConfig.grok ? "Raise or start the Grok Bot desktop app." : "Available on Linux desktops with wmctrl.";
    }
    var xoiBtn = $(".srf-grok-xoi", el);
    if (xoiBtn) {
      var hasXoi = !!tileById[GROK_ID];
      xoiBtn.disabled = !hasXoi; xoiBtn.hidden = !hasXoi;
      var xsm = $("small", xoiBtn);
      if (xsm) xsm.textContent = hasXoi ? "Open or focus the seated GrokXOI cartridge." : "Install GrokXOI from the deck to launch here.";
    }
  }
  function openGrokWin() {
    var existing = wins[GROK_WIN_ID];
    if (existing && !existing.el.hidden) { requestCloseWin(existing); return; }
    if (existing) {
      existing.el.hidden = false;
      updateGrokCards(existing.el);
      front(existing);
      seekWin(existing);
      paintGrok();
      var inp0 = $(".srf-grok-input", existing.el);
      if (inp0) inp0.focus();
      return;
    }
    var w = {
      w: 540, h: 360,
      x: (viewCenter().x - view.x) / view.z - 270,
      y: (viewCenter().y - view.y) / view.z - 180,
      z: ++topZ,
      wz: 1,
      _ready: true,
      spec: { id: GROK_WIN_ID, title: "Grok", chip: "cc.grok", native: true, width: 540, height: 360 }
    };
    placeNew(w);
    var el = document.createElement("section");
    el.id = "grokWin";
    el.className = "srf-win srf-grok-win";
    el.setAttribute("data-rom", GROK_WIN_ID);
    el.setAttribute("role", "region");
    el.setAttribute("aria-label", "Grok");
    el.innerHTML =
      '<header class="srf-grok-bar">' +
        '<span class="srf-grok-chip">GROK</span>' +
        '<span class="srf-grok-title">Grok</span>' +
        '<div class="srf-grok-ctrls">' +
          '<button type="button" class="srf-grok-ctrl is-min" data-tip="Minimize" aria-label="Minimize">\u2014</button>' +
          '<button type="button" class="srf-grok-ctrl is-max" data-tip="Maximize" aria-label="Maximize">\u25a1</button>' +
          '<button type="button" class="srf-grok-ctrl is-close" data-tip="Close" aria-label="Close">\u00d7</button>' +
        '</div>' +
      '</header>' +
      '<div class="srf-grok-body">' +
        '<p class="srf-grok-intro">Launch Grok from one place, styled with your active Mira DSC skin.</p>' +
        '<form class="srf-grok-form">' +
          '<input type="text" class="srf-grok-input" placeholder="Ask Grok anything\u2026" autocomplete="off">' +
          '<button type="submit" class="srf-grok-send">Ask</button>' +
        '</form>' +
        '<div class="srf-grok-grid">' +
          '<button type="button" class="srf-grok-card srf-grok-bot"><b>Grok Bot</b><small>Raise or start the Grok Bot desktop app.</small></button>' +
          '<button type="button" class="srf-grok-card srf-grok-xoi"><b>GrokXOI</b><small>Open or focus the seated GrokXOI cartridge.</small></button>' +
          '<button type="button" class="srf-grok-card srf-grok-web"><b>grok.com</b><small>Open Grok on the web in a new tab.</small></button>' +
        '</div>' +
        '<div class="srf-grok-status" aria-live="polite"></div>' +
      '</div>' +
      '<div class="srf-win-grip" data-tip="resize"></div>';
    w.el = el;
    world.appendChild(el);
    wins[GROK_WIN_ID] = w;
    logAct("Opened Grok", "Grok");
    updateGrokCards(el);
    place(w);
    front(w);
    paint();
    drawDock();
    paintGrok();

    var statusEl = $(".srf-grok-status", el);
    function setStatus(msg) { if (statusEl) statusEl.textContent = msg || ""; }

    dragger($(".srf-grok-bar", el), w, "move");
    dragger($(".srf-win-grip", el), w, "size");
    el.addEventListener("pointerdown", function () { front(w); });

    $(".is-min", el).addEventListener("click", function (e) {
      e.stopPropagation();
      el.hidden = true;
      paintGrok();
      drawDock();
    });
    $(".is-max", el).addEventListener("click", function (e) {
      e.stopPropagation();
      if (w.max) {
        var s = w.max; w.max = null;
        w.x = s.x; w.y = s.y; w.w = s.w; w.h = s.h;
        el.classList.remove("is-max");
        place(w);
      } else {
        w.max = { x: w.x, y: w.y, w: w.w, h: w.h };
        el.classList.add("is-max");
        fitMax(w);
      }
    });
    $(".is-close", el).addEventListener("click", function (e) {
      e.stopPropagation();
      requestCloseWin(w);
    });
    $(".srf-grok-form", el).addEventListener("submit", function (e) {
      e.preventDefault();
      var q = ($(".srf-grok-input", el).value || "").trim();
      var url = q ? ("https://grok.com/?q=" + encodeURIComponent(q)) : "https://grok.com/";
      window.open(url, "_blank", "noopener");
      setStatus(q ? "Opened grok.com with your prompt." : "Opened grok.com.");
    });
    $(".srf-grok-bot", el).addEventListener("click", function () {
      setStatus("Connecting to Grok Bot\u2026");
      api("/api/grok", {}).then(function (j) {
        setStatus(j.ok ? (j.action === "launched" ? "Starting Grok Bot\u2026" : "Grok Bot brought to front.") : (j.error || "Grok Bot did not answer."));
      });
    });
    $(".srf-grok-xoi", el).addEventListener("click", function () {
      if (ext[GROK_ID]) {
        api("/api/rom/" + GROK_ID + "/focus", {}).then(function (j) {
          setStatus(j.ok ? "Focused GrokXOI." : (j.error || "Could not focus GrokXOI."));
          if (!j.ok) pollExt();
        });
      } else {
        setStatus("Opening GrokXOI\u2026");
        openRom(GROK_ID);
      }
    });
    $(".srf-grok-web", el).addEventListener("click", function () {
      openGrokChat();
      setStatus("Opened grokCHAT.");
    });
    var inp = $(".srf-grok-input", el);
    if (inp) inp.focus();
  }
  // The dock Grok button opens the real grokCHAT window (cc.grk), so it is saved in the layout,
  // marked running, and comes back after a reload, restart or update refresh.
  function openGrokChat() {
    var w = wins["cc.grk"];
    if (w) {
      if (w.el.hidden) restore(w);
      front(w);
      seekWin(w);
    } else {
      openRom("cc.grk");
    }
    paintGrok();
  }
  if (grokBtn) grokBtn.addEventListener("click", openGrokChat);
  // FIND (cc.fnd): one search over everything, in a desk window (started quietly by the desk if down)
  var FIND_WIN = "cc.fnd~dock", findBtn = $("#dockFind"), findOpening = false;
  // ARS-233: the Find window gets a Surface header with its title and a close button, so it can always be closed
  // (a 502 page or the install note has no caption of its own). The header also drags the window.
  function dressFindWindow(w, el) {
    el.classList.add("is-find");
    var bar = document.createElement("header");
    bar.className = "srf-find-bar";
    bar.innerHTML = '<span class="srf-find-title">fileFIND</span>' +
      '<button type="button" class="srf-find-close" data-tip="Close fileFIND" aria-label="Close fileFIND">\u00d7</button>';
    el.insertBefore(bar, el.firstChild);
    // the header drags the window on pointerdown; keep the close button's own press from starting a drag
    bar.querySelector(".srf-find-close").addEventListener("pointerdown", function (e) { e.stopPropagation(); });
    bar.querySelector(".srf-find-close").addEventListener("click", function (e) {
      e.stopPropagation(); e.preventDefault();
      requestCloseWin(w);
    });
    dragger(bar, w, "move");
  }
  // ARS-233: fileFIND is not installed on this desk: a themed note with Open in Store / Close, no iframe to a 502.
  function showFindMissing(w) {
    if (!w || !w.el) return;
    w._bootPending = false;
    w._bootMounted = false;
    w._bootLoaded = true;
    if (w._bootTimer) { clearTimeout(w._bootTimer); w._bootTimer = 0; }
    w._bootGen = (w._bootGen || 0) + 1;
    if (w.frame) { w.frame.removeAttribute("src"); w.frame.hidden = true; }
    w.el.classList.remove("is-cold", "is-boot-fade", "is-boot-failed", "is-veiled");
    var box = $(".srf-find-missing", w.el);
    if (!box) {
      box = document.createElement("div");
      box.className = "srf-find-missing";
      box.setAttribute("role", "status");
      var img = bmIconImg({ id: "cc.fnd", chip_code: "cc.fnd", name: "fileFIND" }, 64, "srf-find-ico");
      if (img) box.appendChild(img);
      var p = document.createElement("p");
      p.textContent = "fileFIND isn't installed on this desk yet.";
      box.appendChild(p);
      var acts = document.createElement("div");
      acts.className = "srf-find-actions";
      acts.innerHTML = '<button type="button" class="srf-find-store is-primary">Open in Store</button>' +
        '<button type="button" class="srf-find-dismiss">Close</button>';
      box.appendChild(acts);
      w.el.appendChild(box);
      acts.querySelector(".srf-find-store").addEventListener("click", function (e) {
        e.stopPropagation();
        requestCloseWin(w, function () { openStore("Core OS"); });
      });
      acts.querySelector(".srf-find-dismiss").addEventListener("click", function (e) {
        e.stopPropagation();
        requestCloseWin(w);
      });
    }
    box.hidden = false;
  }
  function findIsOnDeskList(tiles) {
    return (tiles || []).some(function (t) {
      return t && (t.id === "cc.fnd" || t.chip_code === "cc.fnd") && t.launchable !== false;
    });
  }
  function openFindMissing() {
    if (wins[FIND_WIN]) return;
    spawnWindow({ id: FIND_WIN, child: true, parent: "cc.fnd", url: "", health: "", findMissing: true,
      title: "fileFIND", chip: "cc.fnd", width: 560, height: 380 });
  }
  function toggleFind() {
    if (wins[FIND_WIN]) { requestCloseWin(wins[FIND_WIN]); return; } // ARS-233: dock button toggles Find closed
    if (findOpening) return;
    findOpening = true;
    // Check the desk's rom list and the desk's FIND answer before opening any frame, so a desk without
    // fileFIND never loads a proxy that answers 502.
    Promise.all([api("/api/finddock"), api("/api/tiles").catch(function () { return null; })]).then(function (res) {
      var j = res[0], t = res[1];
      findOpening = false;
      if (wins[FIND_WIN]) return;
      if (j && j.conflict) {
        spawnWindow({ id: FIND_WIN, child: true, parent: "cc.fnd", url: "", health: "", portConflict: j.error,
          title: "fileFIND", chip: "cc.fnd", width: 560, height: 340 });
        return;
      }
      if (!j || !j.ok) { if (j && j.blocked) findBtn.hidden = true; return; }
      if (j.installed === false) { openFindMissing(); return; }
      if (t && t.ok && !j.up && !findIsOnDeskList(t.tiles) && j.installed !== true) { openFindMissing(); return; }
      setTimeout(function () {
        if (wins[FIND_WIN]) return;
        spawnWindow({ id: FIND_WIN, child: true, parent: "cc.fnd", url: j.url, health: "/api/ready?id=cc.fnd",
          title: "FIND", chip: "cc.fnd", width: 1000, height: 700 });
      }, j.up ? 0 : 1500);
    }, function () { findOpening = false; });
  }
  if (findBtn) findBtn.addEventListener("click", toggleFind);
  // ARS-233: Escape closes the Find window (when no dialog is open on top of it).
  window.addEventListener("keydown", function (e) {
    if (e.key !== "Escape" || !wins[FIND_WIN]) return;
    if (document.querySelector("dialog[open]")) return;
    if (e.target && e.target.closest && e.target.closest("dialog")) return;
    e.preventDefault();
    requestCloseWin(wins[FIND_WIN]);
  });
  // dictation: the mic records here (desk page, 127.0.0.1 = secure context), turns the clip into 16 kHz mono WAV,
  // POSTs it to this Surface (/api/dictate: CS9 or the local model) and posts the text to the front window's
  // desk-embed, which types it at the caret of the field last focused there. No window or no field: clipboard.
  var micBtn = $("#dockMic"), mic = { rec: null, stream: null, parts: [], busy: false, starting: false, target: null, wait: null,
    ctx: null, src: null, proc: null, mute: null, pcm: [], rate: 0, pcmOk: null, stopTimer: null, t0: 0 };
  var MIC_STOP_MS = 4000;      // after "stop", onstop must come within this
  var MIC_DECODE_MS = 6000;    // turning the recording into WAV
  var MIC_POST_MS = 45000;     // the whole transcription (CS9 up to 20 s, then the local model)
  function micPaint() {
    if (micBtn) {
      micBtn.classList.toggle("is-rec", !!mic.rec);
      micBtn.classList.toggle("is-busy", mic.busy);
      micBtn.setAttribute("aria-pressed", mic.rec ? "true" : "false");
    }
    var wh = $("#whisper");
    if (wh) {
      wh.classList.toggle("is-rec", !!mic.rec);
      wh.classList.toggle("is-busy", !!mic.busy);
    }
  }
  function micReset() { // the button always comes back to idle, whatever happened
    if (mic.stopTimer) { clearTimeout(mic.stopTimer); mic.stopTimer = null; }
    mic.rec = null; mic.busy = false; mic.starting = false; micPaint();
  }
  function micLog(ev, extra) {
    try {
      var body = JSON.stringify(Object.assign({ ev: ev, t: Date.now(), rec_mime: mic.recMime || "", blob: mic.blobSize, pcm: mic.pcmLen }, extra || {}));
      if (navigator.sendBeacon) navigator.sendBeacon("/api/dictate/log", new Blob([body], { type: "application/json" }));
      else fetch("/api/dictate/log", { method: "POST", body: body, keepalive: true }).catch(function () {});
    } catch (e) {}
  }
  function micWithTimeout(p, ms, msg) {
    return new Promise(function (resolve, reject) {
      var done = false, t = setTimeout(function () { if (!done) { done = true; reject(new Error(msg)); } }, ms);
      p.then(function (v) { if (!done) { done = true; clearTimeout(t); resolve(v); } },
             function (e) { if (!done) { done = true; clearTimeout(t); reject(e); } });
    });
  }
  function micWav(f, rate) {
    var b = new ArrayBuffer(44 + f.length * 2), v = new DataView(b);
    function s(o, x) { for (var i = 0; i < x.length; i++) v.setUint8(o + i, x.charCodeAt(i)); }
    s(0, "RIFF"); v.setUint32(4, 36 + f.length * 2, true); s(8, "WAVEfmt ");
    v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
    v.setUint32(24, rate, true); v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
    s(36, "data"); v.setUint32(40, f.length * 2, true);
    for (var i = 0; i < f.length; i++) { var x = Math.max(-1, Math.min(1, f[i])); v.setInt16(44 + i * 2, x < 0 ? x * 0x8000 : x * 0x7fff, true); }
    return new Blob([b], { type: "audio/wav" });
  }
  // raw samples caught straight from the mic (ScriptProcessor), resampled to 16 kHz mono
  function micPcmTo16k(chunks, rate) {
    var n = 0; chunks.forEach(function (c) { n += c.length; });
    var all = new Float32Array(n), o = 0;
    chunks.forEach(function (c) { all.set(c, o); o += c.length; });
    if (rate === 16000) return all;
    var m = Math.max(1, Math.round(n * 16000 / rate)), out = new Float32Array(m), step = rate / 16000;
    for (var i = 0; i < m; i++) {
      var x = i * step, a = Math.floor(x), b = Math.min(n - 1, a + 1), f = x - a;
      out[i] = all[a] * (1 - f) + all[b] * f;
    }
    return out;
  }
  function micPcmCount() { var n = 0; mic.pcm.forEach(function (c) { n += c.length; }); return n; }
  function micStopPcm() {
    try { if (mic.proc) { mic.proc.onaudioprocess = null; mic.proc.disconnect(); } } catch (e) {}
    try { if (mic.src) mic.src.disconnect(); } catch (e) {}
    try { if (mic.mute) mic.mute.disconnect(); } catch (e) {}
    mic.proc = mic.src = mic.mute = null;
  }
  function micTo16k(blob) {
    var Ctx = window.AudioContext || window.webkitAudioContext, ctx = new Ctx();
    return blob.arrayBuffer().then(function (ab) { return ctx.decodeAudioData(ab); }).then(function (buf) {
      try { ctx.close(); } catch (e) {}
      var oc = new OfflineAudioContext(1, Math.max(1, Math.ceil(buf.duration * 16000)), 16000);
      var src = oc.createBufferSource(); src.buffer = buf; src.connect(oc.destination); src.start();
      return oc.startRendering();
    }).then(function (r) { return micWav(r.getChannelData(0), 16000); });
  }
  function micCopy(text, why) {
    function done(ok) { say(ok ? why + " Copied the words instead: paste them where you want them." : why + " Words: " + text); }
    try { navigator.clipboard.writeText(text).then(function () { done(true); }, function () { done(micCopyOld(text)); }); }
    catch (e) { done(micCopyOld(text)); }
  }
  function micCopyOld(text) {
    var ta = document.createElement("textarea"); ta.value = text; ta.style.position = "fixed"; ta.style.opacity = "0";
    document.body.appendChild(ta); ta.select();
    var ok = false; try { ok = document.execCommand("copy"); } catch (e) {}
    ta.remove(); return ok;
  }
  function micResult(w, d) {
    if (!mic.wait || mic.wait.w !== w) return;
    clearTimeout(mic.wait.timer);
    var text = mic.wait.text, where = mic.wait.where; mic.wait = null;
    if (d.ok) say("Dictated (" + where + ").");
    else micCopy(text, "No text field was picked in that window.");
  }
  function micDeliver(text, where) {
    var w = mic.target && wins[mic.target];
    if (!text) { say("Didn't catch any words."); return; }
    if (!w || !w.frame || !w.frame.contentWindow || w.el.hidden) { micCopy(text, "No window to type into."); return; }
    mic.wait = { w: w, text: text, where: where, timer: setTimeout(function () {
      if (mic.wait && mic.wait.w === w) { mic.wait = null; micCopy(text, "That window can't take dictation."); }
    }, 1200) };
    try { if (frameCanReceive(w.frame)) w.frame.contentWindow.postMessage({ desk: "cc.srf", t: "dictate", text: text }, originOf(w.frame.src)); }
    catch (e) { clearTimeout(mic.wait.timer); mic.wait = null; micCopy(text, "That window can't take dictation."); }
  }
  function micSend(wavPromise) {
    say("Writing it down…");
    micWithTimeout(wavPromise, MIC_DECODE_MS, "couldn't read the recording").then(function (wav) {
      if (!wav || wav.size <= 44) throw new Error("the recording was empty");
      var ctl = window.AbortController ? new AbortController() : null;
      var timer = ctl ? setTimeout(function () { ctl.abort(); }, MIC_POST_MS) : null;
      return fetch("/api/dictate", { method: "POST", headers: { "Content-Type": "audio/wav" }, body: wav,
        signal: ctl ? ctl.signal : undefined }).then(function (r) { return r.json(); }, function (e) {
        if (e && e.name === "AbortError") throw new Error("no answer in " + (MIC_POST_MS / 1000) + " s");
        throw e;
      }).then(function (j) { if (timer) clearTimeout(timer); return j; });
    }).then(function (j) {
      if (!j || !j.ok) { say("Dictation didn't work: " + ((j && j.error) || "no answer")); micLog("server-error", { error: j && j.error }); return; }
      micLog("ok", { where: j.where, ms: j.ms });
      micDeliver(String(j.text || "").trim(), j.where === "server" ? "Command Station" : "this computer");
    }).catch(function (e) {
      var m = (e && e.message) || String(e);
      say("Dictation didn't work: " + m + "."); micLog("fail", { error: m });
    }).then(function () { micReset(); });
  }
  function micFinish(blob) {
    micStopPcm();
    if (mic.stream) { try { mic.stream.getTracks().forEach(function (t) { t.stop(); }); } catch (e) {} }
    mic.stream = null;
    var pcmN = micPcmCount();
    mic.blobSize = blob ? blob.size : 0; mic.pcmLen = pcmN;
    var hasPcm = mic.pcmOk && pcmN >= mic.rate * 0.3;
    micLog("stop", {});
    if (hasPcm) { // straight from the mic: no container to decode (WebKitGTK's MediaRecorder gives empty audio/mp4)
      var chunks = mic.pcm, rate = mic.rate; mic.pcm = [];
      micSend(Promise.resolve(micWav(micPcmTo16k(chunks, rate), 16000)));
      return;
    }
    mic.pcm = [];
    if (blob && blob.size > 0) { micSend(micTo16k(blob)); return; }
    say("No sound was recorded. Check the mic and try again.");
    micReset();
  }
  function micStop() {
    var rec = mic.rec;
    if (!rec) return;
    mic.busy = true; mic.rec = null; micPaint(); say("Writing it down…");
    mic.stopTimer = setTimeout(function () { // recorder never said it stopped: go on with what we have
      mic.stopTimer = null; micLog("stop-timeout", {}); micFinish(new Blob(mic.parts, { type: mic.recMime || "" }));
    }, MIC_STOP_MS);
    try { rec.stop(); } catch (e) { clearTimeout(mic.stopTimer); mic.stopTimer = null; micFinish(new Blob(mic.parts, { type: mic.recMime || "" })); }
  }
  function micStart() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) { say("This browser can't record here."); return; }
    if (mic.starting) return;
    mic.starting = true;
    // WebKitGTK (Epiphany) leaves a new AudioContext "suspended" until resume() runs inside the click itself;
    // after getUserMedia answers, the click's permission is gone. So make and resume it here, synchronously.
    try {
      var Ctx0 = window.AudioContext || window.webkitAudioContext;
      if (Ctx0 && (!mic.ctx || mic.ctx.state === "closed")) mic.ctx = new Ctx0();
      if (mic.ctx && mic.ctx.state === "suspended") { var rp0 = mic.ctx.resume(); if (rp0 && rp0.catch) rp0.catch(function () {}); }
    } catch (e) {}
    var fw = frontWin(); mic.target = fw ? fw.spec.id : null;
    navigator.mediaDevices.getUserMedia({ audio: true }).then(function (stream) {
      mic.starting = false; mic.stream = stream; mic.parts = []; mic.pcm = []; mic.pcmOk = false;
      // raw mic samples (works in WebKitGTK/Epiphany, where MediaRecorder only makes empty audio/mp4)
      try {
        var Ctx = window.AudioContext || window.webkitAudioContext;
        mic.ctx = mic.ctx && mic.ctx.state !== "closed" ? mic.ctx : new Ctx();
        try { var rp = mic.ctx.resume(); if (rp && rp.catch) rp.catch(function () {}); } catch (e) {}
        mic.rate = mic.ctx.sampleRate;
        mic.src = mic.ctx.createMediaStreamSource(stream);
        mic.proc = mic.ctx.createScriptProcessor(4096, 1, 1);
        mic.proc.onaudioprocess = function (e) { mic.pcm.push(new Float32Array(e.inputBuffer.getChannelData(0))); mic.pcmOk = true; };
        mic.mute = mic.ctx.createGain(); mic.mute.gain.value = 0; // never play the mic back
        mic.src.connect(mic.proc); mic.proc.connect(mic.mute); mic.mute.connect(mic.ctx.destination);
      } catch (e) { mic.pcmOk = false; }
      // MediaRecorder alongside, used only when it gives data and the raw samples didn't arrive
      var rec = null;
      if (window.MediaRecorder) {
        try {
          var type = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/webm", "audio/ogg", "audio/mp4"].filter(function (t) {
            return MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported(t); })[0];
          rec = type ? new MediaRecorder(stream, { mimeType: type }) : new MediaRecorder(stream);
          mic.recMime = rec.mimeType || type || "";
          rec.ondataavailable = function (e) { if (e.data && e.data.size) mic.parts.push(e.data); };
          rec.onstop = function () {
            if (!mic.stopTimer) return; // already handled (stop timed out)
            clearTimeout(mic.stopTimer); mic.stopTimer = null;
            micFinish(new Blob(mic.parts, { type: rec.mimeType || type || "" }));
          };
          rec.onerror = function () { micLog("recorder-error", {}); };
          rec.start(250);
        } catch (e) { rec = null; }
      }
      mic.rec = rec || { stop: function () { if (mic.stopTimer) { clearTimeout(mic.stopTimer); mic.stopTimer = null; } micFinish(null); } };
      if (!rec && !mic.proc) { mic.rec = null; say("This browser can't record here."); micReset(); return; }
      micPaint(); say("● Listening… press Ctrl+Shift+M to stop.");
      micLog("start", {});
    }, function (e) {
      mic.starting = false;
      say("No mic: " + (e && e.name === "NotAllowedError" ? "permission was not given." : ((e && e.message) || e)));
      micReset();
    });
  }
  function toggleDictation() {
    if (mic.busy || mic.starting) return;
    if (mic.rec) micStop(); else micStart();
  }
  window.__srfToggleDictation = toggleDictation;
  if (micBtn) {
    micBtn.addEventListener("mousedown", function (e) { e.preventDefault(); });
    micBtn.addEventListener("click", toggleDictation);
    fetch("/api/dictate/ping", { cache: "no-store" }).then(function (r) { return r.json(); }).then(function (j) {
      if (!j || !j.ok || j.role === "off") micBtn.hidden = true;
    }).catch(function () { micBtn.hidden = true; });
  }
  document.addEventListener("keydown", function (e) {
    if ((e.ctrlKey || e.metaKey) && e.shiftKey && !e.altKey && (e.key === "M" || e.key === "m")) {
      e.preventDefault();
      toggleDictation();
    }
  });
  var extBusy = false;
  function pollExt() {
    if (extBusy) return; extBusy = true; // one poll at a time; slow checks must not pile up
    fetch("/api/external", { cache: "no-store" }).then(function (r) { return r.json(); }).then(function (j) {
      var next = {}; (j.roms || []).forEach(function (r) { if (r.running) next[r.id] = true; });
      if (Object.keys(next).sort().join() !== Object.keys(ext).sort().join()) { ext = next; drawDock(); }
      paintGrok();
    }).catch(function () {}).then(function () { extBusy = false; });
  }
  setInterval(pollExt, 5000);
  document.addEventListener("visibilitychange", function () { if (!document.hidden) pollExt(); });
  window.addEventListener("focus", pollExt);
  function shortCode(t) {
    var c = String((t && (t.chip_code || t.label)) || "");
    return (c.indexOf(".") >= 0 ? c.split(".").pop() : c).slice(0, 4).toLowerCase();
  }
  function isWebWinId(id) { return id === "cc.web" || id === "cc.grk" || /^cc\.web~[a-z0-9-]+$/.test(String(id || "")); }
  var WEB_TILES = [
    { id: "cc.web", name: "roseWEB", chip_code: "cc.web", category: "Catalogs, Media & Skins", launchable: true, web: true },
    { id: "cc.grk", name: "grokCHAT", chip_code: "cc.grk", category: "Catalogs, Media & Skins", launchable: true, web: true }
  ];
  function loadTiles() {
    return api("/api/tiles").then(function (j) {
      tiles = (j.tiles || []).filter(function (t) { return t.launchable; });
      WEB_TILES.forEach(function (t) { if (!tiles.some(function (x) { return x.id === t.id; })) tiles.push(Object.assign({}, t)); });
      tileById = {}; tiles.forEach(function (t) { tileById[t.id] = t; });
      drawDock();
    });
  }
  function dockIds() {
    var q = search.value.trim().toLowerCase();
    if (q) {
      return tiles.filter(function (t) {
        return (t.name + " " + (t.chip_code || "") + " " + t.id).toLowerCase().indexOf(q) >= 0;
      }).map(function (t) { return t.id; });
    }
    var ids = pins.filter(function (id) { return tileById[id] || wins[id]; });
    Object.keys(wins).forEach(function (id) {
      var w = wins[id];
      if (w.spec.child) { if (w.el.hidden && ids.indexOf(id) < 0) ids.push(id); return; }
      if (ids.indexOf(id) < 0) ids.push(id);
    });
    Object.keys(ext).forEach(function (id) { if (ids.indexOf(id) < 0) ids.push(id); });
    return ids.filter(function (id) { return id !== GROK_ID; });
  }
  // grouptabs: dock pills of roms in a surface group sit together under a tab named after it
  function tabFolds() { try { return JSON.parse(localStorage.getItem("cc.srf.tabfold") || "{}") || {}; } catch (e) { return {}; } }
  function drawDock() {
    if (hello) hello.hidden = Object.keys(wins).length > 0;
    if (!pillsEl) return;
    paintGrok(); // the dock Grok button shows grokCHAT as running however it was opened
    pillsEl.innerHTML = "";
    var ids = dockIds(), into = {}, tabs = {}, folds = tabFolds();
    if (!search.value.trim()) ids.forEach(function (id) {
      var g = groupOf(id); if (!g) return;
      if (!tabs[g]) {
        var G = groups[g], tab = document.createElement("div"); tab.className = "srf-ptab"; tab.setAttribute("data-grp", g);
        var h = document.createElement("button"); h.type = "button"; h.className = "srf-ptab-head";
        h.innerHTML = '<span class="srf-ptab-arrow"></span><span class="srf-ptab-name"></span><span class="srf-ptab-n"></span>';
        $(".srf-ptab-name", h).textContent = G.title || "Group";
        h.dataset.tip = "group \u00b7 click to " + (folds[g] ? "open" : "fold");
        tab.appendChild(h);
        var body = document.createElement("div"); body.className = "srf-ptab-body"; tab.appendChild(body);
        tab.classList.toggle("is-fold", !!folds[g]);
        pillsEl.appendChild(tab); tabs[g] = { tab: tab, body: body, n: 0 };
      }
      into[id] = tabs[g];
    });
    ids.forEach(function (id) {
      var t = tileById[id], w = wins[id];
      var b = document.createElement("button");
      b.type = "button"; b.className = "srf-pill"; b.setAttribute("data-rom", id);
      b.innerHTML = '<span class="srf-pill-code"></span><span class="srf-pill-name"></span>';
      var pillT = t || { id: id, chip_code: w && w.spec.chip, name: w && w.spec.title };
      var pillIco = bmIconImg(pillT, 48, "srf-pill-ico");
      if (pillIco) {
        var codeEl = $(".srf-pill-code", b);
        codeEl.classList.add("has-ico");
        codeEl.dataset.tip = shortCode(pillT);
        pillIco.onerror = function () { pillIco.remove(); codeEl.classList.remove("has-ico"); codeEl.textContent = shortCode(pillT); };
        codeEl.appendChild(pillIco);
      } else $(".srf-pill-code", b).textContent = shortCode(pillT);
      $(".srf-pill-name", b).textContent = (t ? bmDisplayName(t) : "") || (w && w.spec.title) || id;
      if (w) b.classList.add(w.el.hidden ? "is-min" : "is-open");
      if (ext[id]) b.classList.add("is-open");
      if (w && !w.el.hidden && w.el.classList.contains("is-front")) { b.classList.add("is-focus"); b.setAttribute("aria-current", "true"); }
      if (pins.indexOf(id) >= 0) b.classList.add("is-pinned");
      b.dataset.tip = (w && w.spec.child) ? "minimized \u00b7 click to bring it back \u00b7 Shift+click to bring it here"
        : (pins.indexOf(id) >= 0 ? "pinned" : "not pinned") + " \u00b7 click to go there \u00b7 Shift+click to bring it here \u00b7 right-click for pin or bring here";
      var T = into[id];
      if (T) { T.body.appendChild(b); T.n++; if (b.classList.contains("is-open") || b.classList.contains("is-min")) T.tab.classList.add("is-live"); }
      else pillsEl.appendChild(b);
    });
    Object.keys(tabs).forEach(function (g) { $(".srf-ptab-n", tabs[g].tab).textContent = tabs[g].n; $(".srf-ptab-arrow", tabs[g].tab).textContent = tabs[g].tab.classList.contains("is-fold") ? "\u25b8" : "\u25be"; });
  }
  // pan the canvas (current zoom kept) so the window sits in the middle of the viewport
  function winCenterOff(w) {
    var b = worldBox(w), s = view.z * b.s, c = viewCenter();
    return { dx: c.x - (view.x + b.x * view.z + w.w * s / 2), dy: c.y - (view.y + b.y * view.z + w.h * s / 2) };
  }
  function isCentered(w) { if (w.max || taken === w) return true; var o = winCenterOff(w); return Math.abs(o.dx) < 3 && Math.abs(o.dy) < 3; }
  function centerOn(w) {
    if (w.max || taken) return;
    var o = winCenterOff(w);
    view.x += o.dx; view.y += o.dy; paint(); remember();
  }

  function seekWin(w) { // pan to this window, unless boot / sync / takeover / max
    if (seekMute || !w || taken || w.max) return;
    if (w.el && w.el.hidden) return;
    front(w);
    centerOn(w);
  }
  function worldCenter() {
    var c = viewCenter();
    return { x: (c.x - view.x) / view.z, y: (c.y - view.y) / view.z };
  }
  function isBgWin(w) {
    return !!(w && (w.el.classList.contains("is-back") || (w.spec && w.spec.layer === "bg")));
  }
  function freeWin(w) { // leave a group, keeping canvas coords
    loosen(w);
    w.loose = false;
    if (!w.spec) return;
    var old = groupOf(w.spec.id);
    if (old && groups[old]) {
      groups[old].members = groups[old].members.filter(function (m) { return m !== w.spec.id; });
      paintGroup(groups[old]);
    }
  }
  function bringWinHere(w) { // move this window to the current view centre; keep size and wz
    if (!w || taken) return;
    if (w.el.hidden) restore(w);
    if (w.max) toggleMax(w);
    if (taken === w) return;
    freeWin(w);
    var c = worldCenter(), s = w.wz || 1;
    w.x = c.x - (w.w * s) / 2;
    w.y = c.y - (w.h * s) / 2;
    place(w); front(w); remember();
  }
  function bringHere(id) {
    if (!id) return;
    var w = wins[id];
    if (!w && ext[id]) { api("/api/rom/" + encodeURIComponent(id) + "/focus", {}).then(function (j) { if (!j.ok) pollExt(); }); return; }
    if (!w) { pendingSummon = id; openRom(id); return; }
    bringWinHere(w);
  }
  function gatherHere() { // lay open desk windows (and groups as units) around the view centre
    if (taken) { say("leave the full-screen rom first"); return; }
    var items = [], seenG = {};
    Object.keys(wins).forEach(function (id) {
      var w = wins[id];
      if (!w || w.el.hidden || w.max || taken === w || isBgWin(w)) return;
      var gid = groupOf(id);
      if (gid && groups[gid]) {
        if (!seenG[gid]) { seenG[gid] = 1; items.push({ kind: "group", G: groups[gid] }); }
        return;
      }
      items.push({ kind: "win", w: w });
    });
    if (!items.length) { say("nothing open to gather"); return; }
    items.forEach(function (it) {
      if (it.kind === "win") { var s = it.w.wz || 1; it.ww = it.w.w * s; it.hh = it.w.h * s; }
      else { var G = it.G; it.ww = G.w * G.s; it.hh = G.c ? GBAR : (GBAR + G.h * G.s); }
    });
    items.sort(function (a, b) {
      var ax = a.kind === "win" ? a.w.x : a.G.x, ay = a.kind === "win" ? a.w.y : a.G.y;
      var bx = b.kind === "win" ? b.w.x : b.G.x, by = b.kind === "win" ? b.w.y : b.G.y;
      return ax === bx ? ay - by : ax - bx;
    });
    var gap = 24 / view.z, n = items.length, cellW = 0, cellH = 0;
    items.forEach(function (it) { if (it.ww > cellW) cellW = it.ww; if (it.hh > cellH) cellH = it.hh; });
    cellW += gap; cellH += gap;
    var r = vp.getBoundingClientRect();
    var availW = (SCREENS ? SCREENS[0].w : r.width) / view.z;
    var cols = Math.max(1, Math.ceil(Math.sqrt(n)));
    while (cols > 1 && cols * cellW - gap > availW * 0.92) cols--;
    var rows = Math.ceil(n / cols);
    var gridW = cols * cellW - gap, gridH = rows * cellH - gap;
    var c = worldCenter(), x0 = c.x - gridW / 2, y0 = c.y - gridH / 2;
    items.forEach(function (it, i) {
      var col = i % cols, row = Math.floor(i / cols);
      var cx = x0 + col * cellW + (cellW - gap) / 2;
      var cy = y0 + row * cellH + (cellH - gap) / 2;
      if (it.kind === "win") {
        var s = it.w.wz || 1;
        it.w.x = cx - (it.w.w * s) / 2;
        it.w.y = cy - (it.w.h * s) / 2;
        place(it.w);
      } else {
        it.G.x = cx - it.ww / 2;
        it.G.y = cy - it.hh / 2;
        paintGroup(it.G);
        placeMembers(it.G);
      }
    });
    remember();
    drawDock();
    say("gathered here");
  }
  function pillGo(id) {
    noteRecent(id);
    var w = wins[id];
    // external rom (own Deck Host window): the server brings it to the front
    if (!w && ext[id]) { api("/api/rom/" + encodeURIComponent(id) + "/focus", {}).then(function (j) { if (!j.ok) pollExt(); }); return; }
    if (!w) { openRom(id); return; }
    if (w.el.hidden) { restore(w); centerOn(w); }
    else if (w.el.classList.contains("is-front") && isCentered(w)) minimize(w);
    else { front(w); centerOn(w); }
  }
  function openPill(id) { // the tile's right-click Open: show it and pan to it (never folds it away like a click on the front one)
    var w = wins[id];
    if (!w) { pillGo(id); return; }
    noteRecent(id);
    if (w.el.hidden) restore(w); else front(w);
    centerOn(w);
  }
  pillsEl.addEventListener("click", function (e) {
    var th = e.target.closest(".srf-ptab-head");
    if (th) { var g = th.parentNode.getAttribute("data-grp"), f = tabFolds(); if (f[g]) delete f[g]; else f[g] = 1; try { localStorage.setItem("cc.srf.tabfold", JSON.stringify(f)); } catch (x) {} drawDock(); return; }
    var b = e.target.closest(".srf-pill"); if (!b) return;
    if (e.shiftKey) bringHere(b.getAttribute("data-rom"));
    else pillGo(b.getAttribute("data-rom"));
  });
  pillsEl.addEventListener("contextmenu", function (e) {
    var b = e.target.closest(".srf-pill"); if (!b) return;
    e.preventDefault();
    var id = b.getAttribute("data-rom"), w = wins[id];
    openMenu([
      { label: "Open", icon: "open", fn: function () { openPill(id); } },
      { label: "Restart", off: !w, fn: function () { front(w); restartWin(w); } },
      { label: "Close", off: !w, fn: function () { requestCloseWin(w); } },
      "-",
      { label: "Bring here", fn: function () { bringHere(id); } },
      { label: pins.indexOf(id) >= 0 ? "Unpin" : "Pin", fn: function () {
        var i = pins.indexOf(id);
        if (i >= 0) pins.splice(i, 1); else pins.push(id);
        drawDock(); remember();
      } }
    ], e.clientX, e.clientY);
  });
  search.addEventListener("input", drawDock);
  var searchWrap = $("#dockSearchWrap"), searchToggle = $("#dockSearchToggle");
  function setSearchOpen(open) {
    if (!searchWrap) return;
    searchWrap.classList.toggle("is-open", !!open);
    if (searchToggle) searchToggle.setAttribute("aria-expanded", open ? "true" : "false");
    if (search) search.tabIndex = open ? 0 : -1;
    if (open && search) setTimeout(function () { search.focus(); }, 30);
  }
  if (searchToggle) {
    searchToggle.addEventListener("click", function () {
      var open = searchWrap && searchWrap.classList.contains("is-open");
      if (open) { if (search.value) { search.value = ""; drawDock(); } setSearchOpen(false); }
      else { setSearchOpen(true); }
    });
  }
  if (search) {
    search.addEventListener("blur", function () {
      setTimeout(function () {
        if (!search.value.trim() && document.activeElement !== searchToggle) setSearchOpen(false);
      }, 120);
    });
    search.addEventListener("keydown", function (e) {
      if (e.key === "Enter") { var ids = dockIds(); if (ids.length) { pillGo(ids[0]); search.value = ""; drawDock(); search.blur(); setSearchOpen(false); } }
      else if (e.key === "Escape") { search.value = ""; drawDock(); search.blur(); setSearchOpen(false); }
    });
  }
  document.addEventListener("keydown", function (e) {
    if (e.key === "/" && !e.ctrlKey && !e.metaKey && !e.altKey) {
      var t = document.activeElement;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.isContentEditable)) return;
      e.preventDefault();
      setSearchOpen(true);
    }
  });
  // hamburger = the Load menu's actions
  var burger = $("#dockBurger"), dmenu = $("#dockMenu");
  function shutDock() { dmenu.hidden = true; burger.setAttribute("aria-expanded", "false"); }
  // block menu: tiles grouped by 7 Linux Mint-style software category shelves + Alice Case
  var BM_SHELVES = [
    { name: "Core OS", key: "core" },
    { name: "Rose Suite", key: "rose" },
    { name: "Planning & Vaults", key: "plan" },
    { name: "Catalogs, Media & Skins", key: "media" },
    { name: "Studios", key: "studio" },
    { name: "Toys & Games", key: "games" },
    { name: "Research", key: "research" },
    { name: "Other", key: "other" }
  ];
  var BM_SHELF_BY_KEY = {};
  var BM_SHELF_INDEX = {};
  BM_SHELVES.forEach(function (s, idx) {
    BM_SHELF_BY_KEY[s.name.toLowerCase()] = s;
    BM_SHELF_BY_KEY[s.key] = s;
    BM_SHELF_INDEX[s.name] = idx;
  });
  var BM_KNOWN = {
    // 1. Core OS
    "cc.tfc": { shelf: "Core OS", alice: "fileCAB", order: 1, role: "files" },
    "cc.cab": { shelf: "Core OS", alice: "sideCAB", order: 2, role: "sidebar" },
    "cc.fnd": { shelf: "Core OS", alice: "fileFIND", order: 3, role: "search" },
    // 2. Rose Suite
    "cc.rdm": { shelf: "Rose Suite", alice: "roseDOC", order: 1, role: "docs" },
    "cc.sht": { shelf: "Rose Suite", alice: "roseCELL", order: 2, role: "sheets" },
    "cc.skb": { shelf: "Rose Suite", alice: "roseIMG", order: 3, role: "art" },
    "arch-i-tech": { shelf: "Rose Suite", alice: "rosePAGE", order: 4, role: "layout" },
    "cc.dry": { shelf: "Rose Suite", alice: "roseDIARY", order: 5, role: "diary" },
    // 3. Planning & Vaults
    "cc.dbx": { shelf: "Planning & Vaults", alice: "datBOX", order: 1, role: "vault" },
    "bb.gtd": { shelf: "Planning & Vaults", alice: "planBIN", order: 2, role: "tasks" },
    "bb.grm": { shelf: "Planning & Vaults", alice: "roadMAP", order: 3, role: "roadmap" },
    "bb.rqp": { shelf: "Planning & Vaults", alice: "bugBAY", order: 4, role: "bugs" },
    "abujo": { shelf: "Planning & Vaults", alice: "timeKEEP", order: 5, role: "clock" },
    // 4. Catalogs, Media & Skins
    "cc-clr": { shelf: "Catalogs, Media & Skins", alice: "clrCAT", order: 1, role: "colors" },
    "cc.clr": { shelf: "Catalogs, Media & Skins", alice: "clrCAT", order: 1, role: "colors" },
    "rom-cat": { shelf: "Catalogs, Media & Skins", alice: "romCAT", order: 2, role: "catalog" },
    "cc.rom": { shelf: "Catalogs, Media & Skins", alice: "romCAT", order: 2, role: "catalog" },
    "cc.spt": { shelf: "Catalogs, Media & Skins", alice: "callSPOT", order: 3, role: "calls" },
    "mira.dsc": { shelf: "Catalogs, Media & Skins", alice: "miraDSC", order: 4, role: "skins" },
    "mira.ide": { shelf: "Catalogs, Media & Skins", alice: "miraIDE", order: 5, role: "code" },
    "pocket-internet-surface": { shelf: "Catalogs, Media & Skins", alice: "miraNET", order: 6, role: "web" },
    "mira.net": { shelf: "Catalogs, Media & Skins", alice: "miraNET", order: 6, role: "web" },
    "cc.web": { shelf: "Catalogs, Media & Skins", alice: "roseWEB", order: 7, role: "browser" },
    "cc.grk": { shelf: "Catalogs, Media & Skins", alice: "grokCHAT", order: 8, role: "grok" },
    // 5. Studios
    "smh.kd1": { shelf: "Studios", alice: "clueSTUDIO", order: 1, role: "story studio" },
    "build-a-book": { shelf: "Studios", alice: "bookSTUDIO", order: 2, role: "books" },
    "elle.chp": { shelf: "Studios", alice: "zineSTUDIO", order: 3, role: "zines" },
    "mem-deck-tech": { shelf: "Studios", alice: "deckSTUDIO", order: 4, role: "decks" },
    "world-builder-studio": { shelf: "Studios", alice: "worldSTUDIO", order: 5, role: "worlds" },
    // 6. Toys & Games
    "elle.fco": { shelf: "Toys & Games", alice: "firstCOLONY", order: 1, role: "farm sim" },
    "elle.fc2": { shelf: "Toys & Games", alice: "firstCOLONY", order: 1, role: "farm sim" },
    "elle.cty": { shelf: "Toys & Games", alice: "casinoTYCOON", order: 2, role: "tycoon sim" },
    "despair": { shelf: "Toys & Games", alice: "playDESPAIR", order: 3, role: "office" },
    "elle.kde": { shelf: "Toys & Games", alice: "storyCHORDS", order: 4, role: "chords" },
    "the-terminal-cross": { shelf: "Toys & Games", alice: "jaxCROSS", order: 5, role: "mystery" },
    // 7. Research
    "elle.evb": { shelf: "Research", alice: "emsVOYNICH", order: 1, role: "bench" },
    "ems-voynich-bench": { shelf: "Research", alice: "emsVOYNICH", order: 1, role: "bench" },
    "edde.ems": { shelf: "Research", alice: "emsGENESIS", order: 2, role: "bench" },
    "ems-tech-bench": { shelf: "Research", alice: "emsGENESIS", order: 2, role: "bench" },
    "elle.gls": { shelf: "Research", alice: "dataFORESTER", order: 3, role: "forest" }
  };
  function bmLookupKnown(t) {
    if (!t) return null;
    var candidates = [t.chip_code, t.id];
    for (var i = 0; i < candidates.length; i++) {
      var raw = String(candidates[i] || "").trim().toLowerCase();
      if (!raw) continue;
      if (BM_KNOWN[raw]) return BM_KNOWN[raw];
      var dotted = raw.replace(/-/g, ".");
      if (BM_KNOWN[dotted]) return BM_KNOWN[dotted];
      var dashed = raw.replace(/\./g, "-");
      if (BM_KNOWN[dashed]) return BM_KNOWN[dashed];
    }
    return null;
  }
  function bmShelf(t) {
    var rawCat = String((t && t.category) || "").trim();
    if (rawCat) {
      var hit = BM_SHELF_BY_KEY[rawCat.toLowerCase()];
      if (hit) return hit.name;
    }
    var known = bmLookupKnown(t);
    if (known) return known.shelf;
    return "Other";
  }
  function bmShelfColor(shelfName) {
    var s = BM_SHELF_BY_KEY[String(shelfName || "").toLowerCase()] || BM_SHELF_BY_KEY.other;
    return "var(--bm-shelf-" + s.key + ")";
  }
  function bmDisplayName(t) {
    if (!t) return "";
    var raw = String(t.name || t.id || "").trim();
    // If manifest already carries Alice Case (lowerUPPER, e.g. fileCAB), keep it verbatim.
    if (/^[a-z]+[A-Z][A-Za-z0-9]*$/.test(raw)) return raw;
    var known = bmLookupKnown(t);
    if (known && known.alice) return known.alice;
    return raw;
  }
  // Start Menu chip: short plain-English role label (never the raw cc.* / elle.* SKU).
  // Known ROMs use the shelf map's role; unknown ROMs may carry manifest role/tagline; otherwise no chip.
  function bmRoleLabel(t) {
    if (!t) return "";
    var known = bmLookupKnown(t);
    if (known && known.role) return known.role;
    var raw = String(t.role || t.tagline || "").trim();
    if (!raw || /^(cc|elle|bb|mira|smh)[.-]/i.test(raw)) return "";
    return raw;
  }
  function bmPaintChip(b, t) {
    var chip = b.querySelector(".bm-chip");
    var role = bmRoleLabel(t);
    if (role) { chip.textContent = role; chip.hidden = false; }
    else { chip.textContent = ""; chip.hidden = true; }
  }
  // Surface Pocket ROM Atari cartridge icon kit (locked Lilah packs): theme-aware dark/light PNGs.
  // 64px optical for Recent tiles + Store cards, 48px optical for All ROMs rows + dock chips.
  var BM_ICON_NAMES = {};
  Object.keys(BM_KNOWN).forEach(function (k) { BM_ICON_NAMES[BM_KNOWN[k].alice] = 1; });
  function bmIconTone() {
    var de = document.documentElement;
    var scheme = de.getAttribute("data-scheme");
    if (scheme === "light" || scheme === "dark") return scheme;
    var code = (activeSkin && activeSkin.code) || de.getAttribute("data-dsc-skin") || "cc.dex";
    if (code === "cc.dxl" || code === "cc.vos") return "light";
    if (activeSkin && activeSkin.scheme) return activeSkin.scheme === "light" ? "light" : "dark";
    return "dark";
  }
  function bmIconAlice(t) {
    if (!t) return "";
    var known = bmLookupKnown(t);
    if (known && known.alice && BM_ICON_NAMES[known.alice]) return known.alice;
    var disp = bmDisplayName(t);
    if (BM_ICON_NAMES[disp]) return disp;
    var title = String(t.title || "").trim();
    if (BM_ICON_NAMES[title]) return title;
    return "";
  }
  function bmIconUrl(t, size) {
    var alice = bmIconAlice(t);
    if (!alice) return "";
    return "assets/icons/" + bmIconTone() + "/" + alice + "_" + (size === 48 ? 48 : 64) + ".png";
  }
  function bmIconImg(t, size, cls) {
    var alice = bmIconAlice(t);
    if (!alice) return null;
    var im = document.createElement("img");
    im.alt = "";
    im.className = cls || "bm-cart-ico";
    im.draggable = false;
    im.setAttribute("data-bm-icon", alice);
    im.setAttribute("data-bm-size", String(size === 48 ? 48 : 64));
    im.src = bmIconUrl(t, size);
    return im;
  }
  function bmGrokIconUrl() {
    return "assets/icons/grok/grok_" + bmIconTone() + "_64.png";
  }
  // Live skin switch: flip every rendered cartridge icon between its dark and light variant.
  function bmRefreshIcons() {
    var tone = bmIconTone();
    document.querySelectorAll("img[data-bm-icon]").forEach(function (im) {
      var want = "assets/icons/" + tone + "/" + im.getAttribute("data-bm-icon") + "_" + im.getAttribute("data-bm-size") + ".png";
      if (im.getAttribute("src") !== want) im.setAttribute("src", want);
    });
    var g = document.getElementById("dockGrokIcon");
    if (g && g.getAttribute("src") !== bmGrokIconUrl()) g.setAttribute("src", bmGrokIconUrl());
  }
  document.addEventListener("dsc:change", function () { bmRefreshIcons(); });
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", bmRefreshIcons);
  else bmRefreshIcons();
  try {
    new MutationObserver(function () { bmRefreshIcons(); }).observe(document.documentElement, { attributes: true, attributeFilter: ["data-scheme", "data-dsc-skin"] });
  } catch (e) {}

  function bmMono(name) {
    var s = String(name || "?").trim();
    // Alice Case (lowerUPPER): pick first char of lowercase prefix + first char of UPPER suffix (e.g. fileCAB -> FC, roseCELL -> RC)
    var m = s.match(/^([a-z])[a-z0-9]*([A-Z])/);
    if (m) return (m[1] + m[2]).toUpperCase();
    var w = s.replace(/^the\s+/i, "").split(/[\s\-]+/).filter(Boolean);
    return (w.length > 1 ? w[0][0] + w[1][0] : w[0].slice(0, 2)).toUpperCase();
  }
  // Box of ROMs cartridge label art: the same little ROM label rom.bar draws (cart-art.js),
  // cropped to its label sticker. Hidden by default in app.css, so every skin keeps its look;
  // a skin (VOSS) may show it on its toy cartridges.
  var bmArtSeq = 0;
  function bmCartArt(b, t) {
    if (bmIconAlice(t)) return;
    if (!window.RomCartArt || typeof window.RomCartArt.renderCartridgeSvg !== "function") return;
    try {
      var disp = bmDisplayName(t);
      var rom = { id: t.id, sku: t.chip_code || "", title: disp, monogram: t.label || "" };
      var svg = window.RomCartArt.renderCartridgeSvg(rom, "bm" + (++bmArtSeq) + "-" + String(t.id || "rom").replace(/[^a-zA-Z0-9_-]/g, ""), { mini: true });
      svg = svg.replace(/viewBox="[^"]*"/, 'viewBox="12 28 84 83"').replace(/\swidth="100%"\sheight="100%"/, "");
      var art = document.createElement("span");
      art.className = "bm-cart-art";
      art.setAttribute("aria-hidden", "true");
      art.innerHTML = svg;
      var ico = b.querySelector(".bm-ico");
      b.insertBefore(art, ico ? ico.nextSibling : b.firstChild);
    } catch (e) {}
  }
  function bmTile(t, go) {
    var disp = bmDisplayName(t);
    var shelf = bmShelf(t);
    var b = document.createElement("button"); b.type = "button"; b.className = "bm-tile";
    b.style.setProperty("--bm-c", bmShelfColor(shelf));
    // hero cartridge tile: icon + one-line Alice Case title only (role chips live in ALL ROMS)
    b.innerHTML = '<span class="bm-ico"></span><span class="bm-name"></span>';
    var ico = b.querySelector(".bm-ico");
    var kit = bmIconImg(t, 64);
    if (kit) { kit.onerror = function () { kit.remove(); ico.textContent = bmMono(disp); }; ico.appendChild(kit); ico.classList.add("has-cart"); }
    else if (t.icon) { var im = document.createElement("img"); im.alt = ""; im.src = t.icon; im.onerror = function () { ico.textContent = bmMono(disp); }; ico.appendChild(im); }
    else ico.textContent = bmMono(disp);
    b.querySelector(".bm-name").textContent = disp;
    b.dataset.tip = disp + (t.chip_code ? " \u00b7 " + t.chip_code : "") + " \u00b7 " + shelf;
    b.setAttribute("data-rom", t.id || "");
    bmCartArt(b, t);
    b.addEventListener("click", function () { go(t); });
    return b;
  }
  function bmRow(t, go) {
    var disp = bmDisplayName(t);
    var shelf = bmShelf(t);
    var b = document.createElement("button"); b.type = "button"; b.className = "bm-row";
    b.style.setProperty("--bm-c", bmShelfColor(shelf));
    b.innerHTML = '<span class="bm-ico"></span><span class="bm-name"></span><span class="bm-chip"></span>';
    var rico = b.querySelector(".bm-ico");
    var rkit = bmIconImg(t, 48);
    if (rkit) { rkit.onerror = function () { rkit.remove(); rico.textContent = bmMono(disp); }; rico.appendChild(rkit); rico.classList.add("has-cart"); }
    else if (t.icon) { var rim = document.createElement("img"); rim.alt = ""; rim.src = t.icon; rim.onerror = function () { rico.textContent = bmMono(disp); }; rico.appendChild(rim); }
    else rico.textContent = bmMono(disp);
    b.querySelector(".bm-name").textContent = disp;
    bmPaintChip(b, t);
    b.dataset.tip = disp + (t.chip_code ? " \u00b7 " + t.chip_code : "") + " \u00b7 " + shelf;
    b.setAttribute("data-rom", t.id || "");
    bmCartArt(b, t);
    b.addEventListener("click", function () { go(t); });
    return b;
  }
  function bmHead(box, label, color, cls) {
    var h = document.createElement("div"); h.className = cls || "bm-head";
    if (color) h.style.setProperty("--bm-c", color);
    if (!cls) h.innerHTML = '<span class="bm-dot"></span><span></span>';
    (h.lastChild || h).textContent = label; if (cls) h.textContent = label;
    box.appendChild(h);
  }
  function bmNote(box, text) { var n = document.createElement("div"); n.className = "bm-note"; n.textContent = text; box.appendChild(n); }
  // recent: ids most-recent first; falls back to pins, then the first tiles
  function bmPaint(box, tiles, recent, pins, query, go, note) {
    box.innerHTML = "";
    var left = document.createElement("div"); left.className = "bm-recent";
    var right = document.createElement("div"); right.className = "bm-all";
    var scroll = document.createElement("div"); scroll.className = "bm-scroll";
    box.appendChild(left); box.appendChild(right);
    bmHead(right, "ALL ROMS", "", "bm-title"); right.appendChild(scroll);
    var q = String(query || "").trim().toLowerCase();
    bmHead(left, q ? "MATCHES" : "RECENT", "", "bm-title");
    if (note) { bmNote(left, note); return; }
    if (!tiles.length) { bmNote(left, "no roms on this deck yet"); return; }
    var list = tiles;
    if (q) list = tiles.filter(function (t) {
      return (bmDisplayName(t) + " " + t.name + " " + (t.chip_code || "") + " " + t.id + " " + bmShelf(t) + " " + bmRoleLabel(t)).toLowerCase().indexOf(q) >= 0;
    });
    var byId = {}; tiles.forEach(function (t) { byId[t.id] = t; });
    function pick(ids) { return (ids || []).map(function (id) { return byId[id]; }).filter(Boolean); }
    var rec = q ? list : pick(recent);
    if (!rec.length) rec = pick(pins);
    if (!rec.length) rec = tiles;
    rec = rec.slice(0, 9);
    if (!list.length) { bmNote(left, "no rom matches that"); bmNote(scroll, "\u2014"); return; }
    var g = document.createElement("div"); g.className = "bm-grid";
    rec.forEach(function (t) { g.appendChild(bmTile(t, go)); });
    left.appendChild(g);
    var groups = {};
    list.forEach(function (t) {
      var sh = bmShelf(t);
      if (!groups[sh]) groups[sh] = [];
      groups[sh].push(t);
    });
    BM_SHELVES.forEach(function (s) {
      var items = groups[s.name];
      if (!items || !items.length) return;
      items.sort(function (a, b) {
        var ka = bmLookupKnown(a), kb = bmLookupKnown(b);
        var oa = ka ? ka.order : 999, ob = kb ? kb.order : 999;
        if (oa !== ob) return oa - ob;
        return bmDisplayName(a).localeCompare(bmDisplayName(b));
      });
      bmHead(scroll, s.name, bmShelfColor(s.name));
      items.forEach(function (t) { scroll.appendChild(bmRow(t, go)); });
    });
  }
  var bmSearch = $("#bmSearch");
  function paintDockList(note) {
    bmPaint($("#dockList"), tiles, readRecent(), pins, bmSearch.value, function (t) { shutDock(); pillGo(t.id); }, note);
  }
  bmSearch.addEventListener("input", function () { paintDockList(); });
  burger.addEventListener("click", function () {
    if (!dmenu.hidden) { shutDock(); return; }
    dmenu.hidden = false; burger.setAttribute("aria-expanded", "true"); pollExt();
    bmSearch.value = ""; bmSearch.focus();
    if (tiles.length) { paintDockList(); return; }
    paintDockList("loading roms\u2026");
    loadTiles().then(function () { paintDockList(); }, function () { paintDockList(); });
  });
  dmenu.addEventListener("click", function (e) {
    var b = e.target.closest("[data-act]"); if (!b) return;
    shutDock();
    var act = b.getAttribute("data-act");
    if (act === "settings") { paintSettings(); $("#settings").showModal(); return; }
    if (act === "skins") { paintSkins(); $("#skins").showModal(); return; }
    if (act === "store") { toggleStore(); return; }
    if (act === "about") { if (window.SRF_PROFILES && window.SRF_PROFILES.openAbout) window.SRF_PROFILES.openAbout(); return; }
    if (act === "deskstyle") { if (window.SRF_PROFILES && window.SRF_PROFILES.openStyling) window.SRF_PROFILES.openStyling(); return; }
    if (act === "reload") { reloadDesk(); return; }
  });
  // Load cart / Dev folder live in the ROM Store & Updates modal (same handlers as before).
  var storeInstall = $("#storeInstall");
  if (storeInstall) storeInstall.addEventListener("click", function (e) {
    var b = e.target.closest("[data-act]"); if (!b) return;
    var act = b.getAttribute("data-act");
    if (act === "rom") pickThen("rom", "Load a .rom cart", "/api/install").then(loadTiles);
    else if (act === "dev") pickThen("dev", "Point at a dev folder", "/api/link").then(loadTiles);
  });
  window.RosewoodDismiss.register({
    panel: function () { return dmenu; },
    opener: function () { return [burger]; },
    extra: ".srf-who-menu",
    isOpen: function () { return !!dmenu && !dmenu.hidden; },
    close: function (restoreFocus) { shutDock(); if (restoreFocus) burger.focus(); },
    escapeInside: function () { return !!document.querySelector(".srf-who-menu"); },
    deferChildEscape: true
  });
  function paintSettings() { var box = $("#setEdge"); if (box) box.checked = !!settings.edgeScroll; }
  function readSettings(m) {
    var edge = true;
    if (m && m.settings && m.settings.edgeScroll === false) edge = false;
    try {
      var local = JSON.parse(localStorage.getItem("cc.srf.settings") || "null");
      if (local && typeof local.edgeScroll === "boolean") edge = local.edgeScroll;
    } catch (e) {}
    settings.edgeScroll = edge;
    paintSettings();
    var c = m && m.settings && m.settings.cabdock;
    if (c && typeof c === "object") {
      cab.side = c.side === "left" ? "left" : "right";
      cab.open = c.open !== false;
      cab.pop = !!wins[CAB_POP]; // a pop-out is not re-seated on reload: back to the dock
    }
    paintCab();
  }

  // ---------- cab dock: cc.cab beside the canvas, outside the pan/zoom world ----------
  var CAB_POP = "cc.cab~pop";
  var cab = { side: "right", open: true, pop: false, url: "" };
  var cabEl = $("#cabdock"), cabFrame = cabEl ? $("iframe", cabEl) : null, cabTab = $("#cabtab");
  function cabState() { return { side: cab.side, open: cab.open, pop: cab.pop }; }
  function paintCab() {
    if (!cabEl) return;
    document.body.classList.toggle("cab-left", cab.side === "left");
    cabEl.hidden = cabBlocked || !cab.open || cab.pop;
    cabTab.hidden = cabBlocked || cab.open || cab.pop;
    $("#cabLeft").classList.toggle("is-on", cab.side === "left");
    $("#cabRight").classList.toggle("is-on", cab.side === "right");
    $("#cabLeft").setAttribute("aria-pressed", cab.side === "left" ? "true" : "false");
    $("#cabRight").setAttribute("aria-pressed", cab.side !== "left" ? "true" : "false");
    $("#cabHide").setAttribute("aria-expanded", cab.open && !cab.pop ? "true" : "false");
    if (cab.open && !cab.pop) loadCab();
    refitFill();
  }
  var cabLoading = null, cabBlocked = false; // acct-p4: cab hidden when not on this desk's rom list
  function loadCab() {
    if (cab.url) return Promise.resolve();
    if (cabLoading) return cabLoading;
    cabLoading = api("/api/cabdock").then(function (j) {
      cabLoading = null;
      if (j && j.conflict) { showDeskPortWarning(j.error); return; }
      if (j && j.blocked) { cabBlocked = true; cabEl.hidden = true; cabTab.hidden = true; return; }
      if (!j || !j.ok) return;
      if (j.installed === false) { showCabMissing(); return; } // CAB_MISSING 20261219
      hideCabMissing();
      cab.url = j.url;
      // DOCKED 20261119 (t1861u): ?dock=1 tells CAB it sits in this dock, not in a desk window, so it
      // hides the window buttons it cannot use here (this bar has the working ones). The pop-out keeps cab.url.
      var dockUrl = j.url + (j.url.indexOf("?") < 0 ? "?" : "&") + "dock=1";
      setTimeout(function () { cabFrame.src = dockUrl; }, j.up ? 0 : 1500);
    }, function () { cabLoading = null; });
    return cabLoading;
  }
  function cabSet(k, v) {
    var wasDocked = cabDockedNow();
    cab[k] = v; paintCab(); remember();
    if (cabDockedNow() !== wasDocked) respreadTiled();
  }
  // Tiled layout (Drive "tile"): remembered so the columns re-spread when the docked sideCAB
  // opens or closes and changes the desk width. Forgotten once a tiled window is moved,
  // resized, closed or no longer where the tile put it.
  var tiledLayout = null;
  function cabDockedNow() { return !!(cab.open && !cab.pop); }
  function tileColumns(ready) {
    var box = workBox();
    var pad = 12, gap = 12;
    var availW = Math.max(320, box.w - pad * 2);
    var availH = Math.max(240, box.h - pad * 2);
    var n = ready.length;
    if (!n) return;
    var colW = Math.floor((availW - gap * (n - 1)) / n);
    ready.forEach(function (w, idx) {
      if (w.max) { w.max = null; w.el.classList.remove("is-max"); }
      if (w.el.hidden) w.el.hidden = false;
      w.wz = 1;
      w.x = Math.round(box.x + pad + idx * (colW + gap));
      w.y = Math.round(box.y + pad);
      w.w = colW;
      w.h = Math.round(availH);
      place(w);
      front(w);
      tellState(w);
    });
    remember();
  }
  function tiledStillInPlace() {
    if (!tiledLayout) return false;
    var ids = tiledLayout.ids.filter(function (id) { return wins[id]; });
    if (!ids.length || ids.length !== tiledLayout.ids.length) return false;
    return ids.every(function (id) {
      var w = wins[id], p = tiledLayout.at[id];
      return p && !w.max && Math.abs(w.x - p.x) < 2 && Math.abs(w.y - p.y) < 2 && Math.abs(w.w - p.w) < 2 && Math.abs(w.h - p.h) < 2;
    });
  }
  function noteTiled(ready) {
    var at = {};
    ready.forEach(function (w) { at[w.spec.id] = { x: w.x, y: w.y, w: w.w, h: w.h }; });
    tiledLayout = ready.length ? { ids: ready.map(function (w) { return w.spec.id; }), at: at } : null;
  }
  function respreadTiled() {
    if (!tiledStillInPlace()) { tiledLayout = null; return; }
    requestAnimationFrame(function () {
      if (!tiledStillInPlace()) { tiledLayout = null; return; }
      var ready = tiledLayout.ids.map(function (id) { return wins[id]; }).filter(function (w) { return w && !w.el.hidden; });
      if (!ready.length) return;
      view = { x: 0, y: 0, z: 1 };
      paint();
      tileColumns(ready);
      noteTiled(ready);
    });
  }
  // CAB_MISSING 20261219: CAB is not installed beside this desk; say so plainly instead of a 502 page.
  // ARS-235: sideCAB is not installed on this desk: the same clean, themed note as the fileFIND install note
  // (cartridge icon, one line, Open in Store -> Core OS). Drawn by the desk itself, so no iframe page loads.
  var cabMissing = false;
  function showCabMissing() {
    if (!cabFrame) return;
    cabMissing = true;
    cabFrame.removeAttribute("src");
    cabFrame.removeAttribute("srcdoc");
    cabFrame.hidden = true;
    var box = $("#cabMissing");
    if (!box) return;
    if (!box.childNodes.length) {
      var img = bmIconImg({ id: "cc.cab", chip_code: "cc.cab", name: "sideCAB" }, 64, "srf-cab-missing-ico");
      if (img) box.appendChild(img);
      var p = document.createElement("p");
      p.textContent = "sideCAB isn't installed on this desk yet.";
      box.appendChild(p);
      var acts = document.createElement("div");
      acts.className = "srf-find-actions";
      acts.innerHTML = '<button type="button" class="srf-cab-store is-primary">Open in Store</button>';
      box.appendChild(acts);
      acts.querySelector(".srf-cab-store").addEventListener("click", function (e) {
        e.stopPropagation();
        openStore("Core OS");
      });
    }
    box.hidden = false;
  }
  function hideCabMissing() {
    cabMissing = false;
    var box = $("#cabMissing");
    if (box) box.hidden = true;
    if (cabFrame) cabFrame.hidden = false;
  }
  // ARS-235: after sideCAB is installed or uninstalled, ask the desk again and redraw the dock.
  function resetCabDock() {
    cab.url = "";
    cabLoading = null;
    if (wins[CAB_POP]) closeWin(wins[CAB_POP]);
    if (cabFrame) { cabFrame.removeAttribute("src"); cabFrame.removeAttribute("srcdoc"); }
    hideCabMissing();
    if (cab.open && !cab.pop) loadCab();
  }
  function cabPop() {
    loadCab().then(function () {
      if (!cab.url || wins[CAB_POP]) return;
      cab.pop = true; paintCab(); remember();
      respreadTiled(); // the dock is hidden while sideCAB is popped out
      spawnWindow({ id: CAB_POP, child: true, parent: "cc.cab", url: cab.url, health: "",
        title: "CAB", chip: "cc.cab", width: 420, height: 680 });
      // CAB_HEADER 20261213: the new window opens on the file you were just on, not on an empty prompt
      var pw = wins[CAB_POP];
      if (pw && pw.frame) pw.frame.addEventListener("load", cabReplay);
    });
  }
  // the newest rom window that has told CAB about a file (never CAB itself) -> send its file again
  function cabReplay() {
    var best = null;
    Object.keys(wins).forEach(function (k) {
      var w = wins[k];
      if (cabIsWin(w) || w.el.hidden || !cabActive[k]) return;
      if (!best || w.z > best.z) best = w;
    });
    if (best) cabSend(cabActive[best.spec.id]);
  }
  // CAB_HEADER 20261213: the dock's one title bar shows the name of the open file; CAB says it (desk: "cc.cab").
  window.addEventListener("message", function (e) {
    var d = e.data;
    if (!d || typeof d !== "object" || !cabFrame || e.source !== cabFrame.contentWindow) return;
    var isCabRwToast = d.type === "rosewood:toast";
    var isCabRwLog = d.type === "rosewood:log";
    if (d.desk !== "cc.srf" && !isCabRwToast && !isCabRwLog) return;
    if (e.origin !== originOf(cabFrame.src || cab.url)) return;
    if ((d.t === "toast" || isCabRwToast) && window.RosewoodToast) window.RosewoodToast.show(String(d.message || d.text || ""), { kind: String(d.kind || (d.bad ? "error" : "info")), source: String(d.source || "sideCAB") });
    else if ((d.t === "log" || isCabRwLog) && window.RosewoodLog) window.RosewoodLog.add(String(d.message || d.text || ""), { kind: String(d.kind || "info"), source: String(d.source || "sideCAB") });
    else if (d.t === "terminal" && window.RosewoodTerminal) window.RosewoodTerminal.toggle();
  });
  window.addEventListener("message", function (e) {
    var d = e.data;
    if (!d || d.desk !== "cc.cab" || d.t !== "title" || !cabFrame || e.source !== cabFrame.contentWindow) return;
    if (e.origin !== originOf(cabFrame.src || cab.url)) return;
    var t = $("#cabTitle");
    if (!t) return;
    t.textContent = d.title ? String(d.title) : "sideCAB";
    t.dataset.tip = String(d.tip || "");
    t.classList.toggle("is-empty", !d.title);
  });
  // CAB_FOLLOW 20261120: remember each window's last file and send it to CAB when that window is front.
  // A pinned CAB still ignores these messages (openPath(..., true) in cc.cab).
  function cabIsWin(w) {
    return !!(w && w.spec && (w.spec.id === CAB_POP || w.spec.chip === "cc.cab" || w.spec.parent === "cc.cab"));
  }
  function cabSend(path) {
    if (typeof syncDriveState === "function") syncDriveState();
    path = String(path || "");
    // SIDECAB_SELECT 20261228: an empty path is a ROM saying "nothing selected"; pass it on so sideCAB clears.
    var msg = { desk: "cc.srf", t: "active", path: path };
    if (cabFrame && cab.url && frameCanReceive(cabFrame)) { try { cabFrame.contentWindow.postMessage(msg, originOf(cab.url)); } catch (e) {} }
    var pw = wins[CAB_POP];
    if (pw && frameCanReceive(pw.frame)) { try { pw.frame.contentWindow.postMessage(msg, originOf(pw.frame.src)); } catch (e) {} }
  }
  function cabRelay(path, w) {
    path = String(path || "");
    if (w && cabIsWin(w)) return;
    if (w && w.spec && w.spec.id) {
      if (path) cabActive[w.spec.id] = path;
      else if (w.spec.id in cabActive) cabActive[w.spec.id] = ""; // SIDECAB_SELECT: remember the clear for cabFollow
      if (!w.el || !w.el.classList.contains("is-front")) return;
    }
    cabSend(path);
  }
  function cabFollow(w) {
    if (!w || cabIsWin(w)) return;
    if (!w.spec || !(w.spec.id in cabActive)) return;
    cabSend(cabActive[w.spec.id]); // may be "" (cleared)
  }
  if (cabEl) {
    $("#cabLeft").addEventListener("click", function () { cabSet("side", "left"); });
    $("#cabRight").addEventListener("click", function () { cabSet("side", "right"); });
    $("#cabHide").addEventListener("click", function () { cabSet("open", false); });
    $("#cabPop").addEventListener("click", cabPop);
    // POSHPASS 20261228: sideCAB cartridge art in the dock bar and edge tab follows the desk skin.
    var cabCartSync = function () {
      var light = document.documentElement.getAttribute("data-scheme") === "light" || document.documentElement.getAttribute("data-dsc-skin") === "cc.dxl";
      var src = "assets/icons/" + (light ? "light" : "dark") + "/sideCAB_48.png";
      var c = document.getElementById("cabCart"); if (c && !c.src.endsWith(src)) c.src = src;
      var t = cabTab && cabTab.querySelector(".srf-cab-tab-cart"); if (t && !t.src.endsWith(src)) t.src = src;
    };
    cabCartSync();
    new MutationObserver(cabCartSync).observe(document.documentElement, { attributes: true, attributeFilter: ["data-dsc-skin", "data-scheme", "data-theme"] });
    cabTab.addEventListener("click", function () { cabSet("open", true); });
  }
  if (window.ResizeObserver) {
    var fillRO = new ResizeObserver(function () { refitFill(); });
    fillRO.observe(vp);
    if (cabEl) fillRO.observe(cabEl);
  } else {
    window.addEventListener("resize", refitFill);
  }
  // srfmenu 20261120: Settings > Plain grid = the plain grid desk under any skin. A UI preference
  // for this window only (localStorage), never sent to the server or written to the layout.
  var PLAIN_KEY = "cc.srf.plaingrid", setPlain = $("#setPlainGrid");
  function plainGrid(on) {
    if (on) document.documentElement.setAttribute("data-srf-grid", "plain");
    else document.documentElement.removeAttribute("data-srf-grid");
    if (setPlain) setPlain.checked = !!on;
  }
  try { plainGrid(localStorage.getItem(PLAIN_KEY) === "1"); } catch (e) { plainGrid(false); }
  if (setPlain) setPlain.addEventListener("change", function () {
    try { if (setPlain.checked) localStorage.setItem(PLAIN_KEY, "1"); else localStorage.removeItem(PLAIN_KEY); } catch (e) {}
    plainGrid(setPlain.checked);
  });
  var setEdge = $("#setEdge");
  if (setEdge) setEdge.addEventListener("change", function () {
    settings.edgeScroll = !!setEdge.checked;
    try { localStorage.setItem("cc.srf.settings", JSON.stringify({ edgeScroll: settings.edgeScroll })); } catch (e) {}
    memory.settings = { edgeScroll: settings.edgeScroll, cabdock: cabState() };
    if (!settings.edgeScroll) stopEdge();
    remember();
  });
  // desk zoom slider (log scale) + % reset
  // Surface System Update (lives inside the unified ROM Store & Updates dialog; no browser confirm())
  var sysCheckBtn = $("#storeSysCheck"), sysApplyBtn = $("#storeSysApply"), sysNoteEl = $("#storeSysNote");
  if (sysCheckBtn) sysCheckBtn.addEventListener("click", function () {
    if (sysCheckBtn.disabled) return;
    sysCheckBtn.disabled = true;
    if (sysApplyBtn) sysApplyBtn.hidden = true;
    if (sysNoteEl) sysNoteEl.textContent = "Checking for Surface updates\u2026";
    api("/api/update/check", {}).then(function (j) {
      sysCheckBtn.disabled = false;
      if (!j.ok) { if (sysNoteEl) sysNoteEl.textContent = j.error || "Update check failed."; return; }
      if (!j.changed) { if (sysNoteEl) sysNoteEl.textContent = "Surface is up to date."; return; }
      if (sysNoteEl) sysNoteEl.textContent = j.changed + " file" + (j.changed === 1 ? "" : "s") + " ready to update (code only; your data stays).";
      if (sysApplyBtn) sysApplyBtn.hidden = false;
    }).catch(function () {
      sysCheckBtn.disabled = false;
      if (sysNoteEl) sysNoteEl.textContent = "Update check failed.";
    });
  });
  if (sysApplyBtn) sysApplyBtn.addEventListener("click", function () {
    if (sysApplyBtn.disabled) return;
    if (!sysApplyBtn.restartApproved) {
      window.RosewoodRestart.beforeUpdate().then(function (go) {
        if (!go) return;
        sysApplyBtn.restartApproved = true;
        sysApplyBtn.click();
      });
      return;
    }
    sysApplyBtn.restartApproved = false;
    sysApplyBtn.disabled = true;
    if (sysCheckBtn) sysCheckBtn.disabled = true;
    if (sysNoteEl) sysNoteEl.textContent = "Applying update & restarting Surface\u2026";
    api("/api/update/apply", {}).then(function (r) {
      if (!r.ok) {
        if (sysNoteEl) sysNoteEl.textContent = r.error || "Update failed.";
        sysApplyBtn.disabled = false;
        if (sysCheckBtn) sysCheckBtn.disabled = false;
        return;
      }
      if (r.restart_error) { window.RosewoodRestart.applied(r); return; }
      if (!r.restarting) {
        if (sysNoteEl) sysNoteEl.textContent = "Surface is up to date.";
        sysApplyBtn.hidden = true; sysApplyBtn.disabled = false;
        if (sysCheckBtn) sysCheckBtn.disabled = false;
        return;
      }
      window.RosewoodRestart.applied(r);
    }).catch(function () {
      if (sysNoteEl) sysNoteEl.textContent = "Update failed.";
      sysApplyBtn.disabled = false;
      if (sysCheckBtn) sysCheckBtn.disabled = false;
    });
  });
  // the chip's system menu (profiles.js) reuses these: same reload and Skins dialog
  window.SRF_SYS = {
    reload: function () { reloadDesk(); },
    skins: function () { paintSkins(); $("#skins").showModal(); }
  };
  var zs = $("#dockZoom"), zp = $("#dockPct");
  var LMIN = Math.log(Z_MIN), LMAX = Math.log(Z_MAX);
  window.__dockZoom = function () {
    zs.value = Math.round((Math.log(view.z) - LMIN) / (LMAX - LMIN) * 1000);
    zp.textContent = Math.round(view.z * 100) + "%";
  };
  function zoomCenter(z) { var r = vp.getBoundingClientRect(); zoomAt(r.width / 2, r.height / 2, z); }
  zs.addEventListener("input", function () { if (!taken) zoomCenter(Math.exp(LMIN + (+zs.value / 1000) * (LMAX - LMIN))); });
  zp.addEventListener("click", function () { if (!taken) zoomCenter(1); });
  var zo = $("#dockZoomOut"), zi = $("#dockZoomIn");
  if (zo) zo.addEventListener("click", function () { if (!taken) zoomCenter(view.z / 1.1); });
  if (zi) zi.addEventListener("click", function () { if (!taken) zoomCenter(view.z * 1.1); });
  var zg = $("#dockGather");
  if (zg) zg.addEventListener("click", function () { if (!taken) gatherHere(); });
  // clock
  var ctrlWrap = $("#dockControlsWrap"), ctrlToggle = $("#dockControlsToggle"), ctrlTray = $("#dockControlsTray");
  function setControlsOpen(open) {
    if (!ctrlWrap) return;
    ctrlWrap.classList.toggle("is-open", !!open);
    if (ctrlToggle) ctrlToggle.setAttribute("aria-expanded", open ? "true" : "false");
    if (ctrlTray) ctrlTray.setAttribute("aria-hidden", open ? "false" : "true");
  }
  if (ctrlToggle) {
    ctrlToggle.addEventListener("click", function () {
      setControlsOpen(!(ctrlWrap && ctrlWrap.classList.contains("is-open")));
    });
  }
  document.addEventListener("pointerdown", function (e) {
    if (ctrlWrap && ctrlWrap.classList.contains("is-open") && !ctrlWrap.contains(e.target)) setControlsOpen(false);
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && ctrlWrap && ctrlWrap.classList.contains("is-open")) setControlsOpen(false);
  });
  var skinToggle = $("#dockSkinToggle");
  if (skinToggle) {
    skinToggle.addEventListener("click", function () {
      // Light/Dark flips between the two core skins by scheme, so a light Community skin (VOSS)
      // goes to Orbital Obsidian and a dark one goes to Solar Alabaster.
      useSkin(deskScheme() === "light" ? "cc.dex" : "cc.dxl");
    });
  }
  function deskScheme() {
    var de = document.documentElement;
    var painted = de.getAttribute("data-dsc-skin");
    var scheme = de.getAttribute("data-scheme");
    if ((scheme === "light" || scheme === "dark") && (!activeSkin || !painted || activeSkin.code === painted)) return scheme;
    if (activeSkin && activeSkin.scheme) return activeSkin.scheme === "light" ? "light" : "dark";
    if (scheme === "light" || scheme === "dark") return scheme;
    return painted === "cc.dxl" || painted === "cc.vos" ? "light" : "dark";
  }
  function syncSkinToggle() {
    if (!skinToggle) return;
    var code = document.documentElement.getAttribute("data-dsc-skin") || (activeSkin && activeSkin.code) || "cc.dex";
    var light = deskScheme() === "light";
    var name = code === "cc.dex" ? "Orbital Obsidian" : code === "cc.dxl" ? "Solar Alabaster" : ((activeSkin && activeSkin.code === code && (activeSkin.label || activeSkin.name)) || code);
    skinToggle.setAttribute("data-skin", code);
    skinToggle.setAttribute("data-scheme", light ? "light" : "dark");
    skinToggle.setAttribute("aria-pressed", light ? "true" : "false");
    skinToggle.dataset.tip = name + " (" + (light ? "Light" : "Dark") + ") · switch to " + (light ? "Orbital Obsidian" : "Solar Alabaster");
  }
  document.addEventListener("dsc:change", syncSkinToggle);
  syncSkinToggle();
  var clk = $("#dockClock");
  function tick() { clk.textContent = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }); }
  tick(); setInterval(tick, 15000);
  window.__dockZoom();

  // ---------- keep-alive: the desk server exits once no desk page is left ----------
  // sleep-fix: srf-down.js pings and shows the "Surface stopped" screen when this computer's Surface goes away
  if (window.SRF_DOWN) window.SRF_DOWN.start();
  else { var alive = function () { fetch("/api/alive", { cache: "no-store" }).catch(function () {}); }; alive(); setInterval(alive, 10000); }
  window.addEventListener("pagehide", function () { try { navigator.sendBeacon("/api/bye", "{}"); } catch (e) {} });

  function readLocked() {
    try {
      var j = JSON.parse(localStorage.getItem("cc.srf.locked") || "[]");
      return Array.isArray(j) ? j : [];
    } catch (e) { return []; }
  }
  function savedLocks() {
    var byId = {};
    Object.keys(memory.windows || {}).forEach(function (id) {
      var m = memory.windows[id];
      if (!m || (m.layer !== "pin" && m.layer !== "bg") || !m.path || m.open === false) return;
      byId[id] = Object.assign({ id: id }, m);
    });
    readLocked().forEach(function (row) {
      if (!row || !row.id || (row.layer !== "pin" && row.layer !== "bg")) return;
      if (!byId[row.id]) return;
      byId[row.id] = row;
    });
    return Object.keys(byId).map(function (k) { return byId[k]; });
  }
  function whenParent(id) {
    return new Promise(function (resolve) {
      var n = 0;
      (function tick() {
        var p = wins[id];
        if (p && p.frame && p.frame.src) return resolve(p);
        if (++n > 40) return resolve(null);
        setTimeout(tick, 250);
      })();
    });
  }
  function openLocked(row) {
    var path = popPath(row && row.path ? row.path : "");
    if (!path || !row.parent) return Promise.resolve();
    return whenParent(row.parent).then(function (parent) {
      if (!parent || wins[row.id]) return;
      var org = scopeOf(parent.frame.src);
      if (!org) return;
      var fit = ["center", "fill", "stretch", "tile"].indexOf(row.fit) >= 0 ? row.fit : (row.layer === "bg" ? "fill" : "center");
      memory.windows[row.id] = {
        x: +row.x || 0, y: +row.y || 0, w: +row.w || 760, h: +row.h || 640, wz: +row.wz || 1,
        open: true, layer: row.layer, path: path, title: row.title || "", parent: row.parent, chip: row.chip || "",
        fit: fit
      };
      spawnWindow({
        id: row.id, child: true, parent: row.parent, url: org + path, health: "",
        title: row.title || parent.spec.title, chip: row.chip || parent.spec.chip,
        bare: /(?:\?|&)bare=1(?:&|$)/.test(path), layer: row.layer, fit: fit,
        width: Math.max(180, +row.w || 760), height: Math.max(140, +row.h || 640)
      });
    });
  }
  function reopenLocked() {
    return savedLocks().reduce(function (p, row) {
      return p.then(function () { return openLocked(row); });
    }, Promise.resolve());
  }

  // camera pins: the view only, kept in the corner above the dock
  var CAM_KEY = "cc.srf.camPins";
  var camPins = [];
  function readCamPins() {
    try {
      var rows = JSON.parse(localStorage.getItem(CAM_KEY) || "[]");
      if (!Array.isArray(rows)) return [];
      return rows.filter(function (p) {
        return p && typeof p.x === "number" && typeof p.y === "number" && typeof p.z === "number";
      }).slice(0, 12);
    } catch (e) { return []; }
  }
  function saveCamPins() {
    try { localStorage.setItem(CAM_KEY, JSON.stringify(camPins)); } catch (e) {}
  }
  function sameView(p) {
    return Math.abs(p.x - view.x) < 0.5 && Math.abs(p.y - view.y) < 0.5 && Math.abs(p.z - view.z) < 0.002;
  }
  function drawCamPins() {
    var list = $("#camPinList");
    if (!list) return;
    list.textContent = "";
    camPins.forEach(function (p, i) {
      var chip = document.createElement("span");
      chip.className = "srf-pin";
      var go = document.createElement("button");
      go.type = "button";
      go.className = "srf-pin-go";
      go.textContent = String(i + 1);
      go.dataset.tip = "Back to this view · " + Math.round(p.z * 100) + "%";
      go.addEventListener("click", function () {
        if (taken) return;
        view.x = p.x; view.y = p.y; view.z = p.z;
        paint(); remember();
      });
      var drop = document.createElement("button");
      drop.type = "button";
      drop.className = "srf-pin-x";
      drop.textContent = "\u00d7";
      drop.dataset.tip = "Drop this pin";
      drop.setAttribute("aria-label", "Drop pin " + (i + 1));
      drop.addEventListener("click", function () {
        camPins.splice(i, 1);
        saveCamPins();
        drawCamPins();
      });
      chip.appendChild(go);
      chip.appendChild(drop);
      list.appendChild(chip);
    });
    if (window.__markCamPins) window.__markCamPins();
  }
  window.__markCamPins = function () {
    var chips = document.querySelectorAll("#camPinList .srf-pin");
    for (var i = 0; i < chips.length; i++) chips[i].classList.toggle("is-on", !!(camPins[i] && sameView(camPins[i])));
  };
  function addCamPin() {
    if (taken) return;
    if (camPins.some(sameView)) { say("this view is already pinned"); return; }
    if (camPins.length >= 12) { say("the corner is full"); return; }
    camPins.push({ x: view.x, y: view.y, z: view.z });
    saveCamPins();
    drawCamPins();
    say("view pinned");
  }
  camPins = readCamPins();
  drawCamPins();
  var camAdd = $("#camPinAdd");
  if (camAdd) camAdd.addEventListener("click", addCamPin);

  // ---------- boot ----------
  api("/api/config").then(function (c) {
    if (c && c.os_label && !c.accounts && !c.mindsets) {
      var chipEl = $("#osChip");
      if (chipEl) chipEl.textContent = c.os_label;
    }
    sysConfig.grok = !!(c && c.grok);
    sysConfig.update = !!(c && c.update);
    var sysRow = $("#storeSysUpdate");  // ARS-240: the Rosewood OS row always shows; LAN feed buttons only when configured
    var lanChk = $("#storeSysCheck");
    if (lanChk) lanChk.hidden = !sysConfig.update;
    var lanNote = $("#storeSysNote");
    if (lanNote) lanNote.hidden = !sysConfig.update;
    if (wins[GROK_WIN_ID]) updateGrokCards(wins[GROK_WIN_ID].el);
    if (c && (c.accounts || c.mindsets) && c.profile) tellAllMindsets(c.profile);
  });
  api("/api/layout").then(function (m) {
    memory = { view: m.view || null, windows: m.windows || {}, dock: m.dock || [], settings: m.settings || {}, groups: m.groups || {} };
    Object.keys(memory.groups).forEach(function (g) { setGroup(g, memory.groups[g]); sentGroups[g] = JSON.stringify(groupRow(groups[g])); });
    Object.keys(memory.windows).forEach(function (id) { sentRows[id] = rowKey(memory.windows[id]); });
    sentDock = JSON.stringify(memory.dock); sentSettings = JSON.stringify(memory.settings); sentView = JSON.stringify(memory.view);
    listen();
    Object.keys(memory.windows).forEach(function (id) {
      var row = memory.windows[id];
      if (!/^cc\.tfc[-~]f-/.test(id) || !/-(png|jpe?g|gif|webp|svg|ico)$/.test(id)) return;
      if (row && row.path && (row.layer === "pin" || row.layer === "bg")) return;
      delete memory.windows[id];
    });
    // Older layouts could hold the old Grok launcher window (cc.grok). If it was open, bring back
    // the real grokCHAT window (cc.grk) in its place; the launcher itself is never reopened.
    (function () {
      var old = memory.windows[GROK_WIN_ID];
      if (!old) return;
      var g = memory.windows["cc.grk"];
      if (old.open && !(g && g.open)) {
        memory.windows["cc.grk"] = { x: +old.x || 0, y: +old.y || 0, w: 560, h: 720, z: +old.z || 0, wz: 1, open: true, min: false, url: "", pageZoom: 1 };
      }
      delete memory.windows[GROK_WIN_ID];
    })();
    if (m.grokchatStart) {
      document.dispatchEvent(new CustomEvent("rosewood:grokchat-start", { detail: m.grokchatStart }));
    }
    readSettings(memory);
    pins = (m.dock || []).slice(); loadTiles().then(pollExt);
    var mv = m.view;
    if (VIEW_N) { try { mv = JSON.parse(localStorage.getItem(VIEW_KEY) || "null"); } catch (e) { mv = null; } }
    if (mv && typeof mv.z === "number") view = { x: mv.x, y: mv.y, z: mv.z };
    paint();
    var reopen = Object.keys(memory.windows).filter(function (k) {
      var row = memory.windows[k];
      return row && row.open && row.layer !== "pin" && row.layer !== "bg";
    });
    try { document.dispatchEvent(new CustomEvent("srf:layout-known", { detail: { expected: reopen.length } })); } catch (err) {}
    function deskBootDone() {
      locksReady = true; layoutDone = true; remember();
      try { document.dispatchEvent(new CustomEvent("srf:layout-ready", { detail: { expected: reopen.length } })); } catch (err) {}
    }
    seekMute++;
    reopen.reduce(function (p, id) {
      return p.then(function () { return openRom(id); }).catch(function () {});
    }, Promise.resolve()).then(reopenLocked).then(function () { seekMute--; deskBootDone(); }, function () { seekMute--; deskBootDone(); });
  }).catch(function () {
    layoutDone = true;
    try { document.dispatchEvent(new CustomEvent("srf:layout-known", { detail: { expected: 0 } })); } catch (err) {}
    try { document.dispatchEvent(new CustomEvent("srf:layout-ready", { detail: { expected: 0 } })); } catch (err) {}
  });
  paint();
  // ---------- shared desk sync - sync-p2 (server push, per-item ops) ----------
  // Every window streams /api/events. Another window's op touches only that item; the item
  // this window is dragging / resizing / has taken over is left alone. Pan/zoom never travels.
  var syncOpening = {};
  function applyRow(id, row) {
    if (!row) return;
    memory.windows[id] = row; sentRows[id] = rowKey(row);
    if (row.layer === "pin" || row.layer === "bg" || id.indexOf("~") >= 0) return;
    var w = wins[id];
    if (row.open && !w) {
      if (syncOpening[id]) return;
      syncOpening[id] = 1;
      seekMute++;
      Promise.resolve(openRom(id)).then(function () { seekMute--; delete syncOpening[id]; }, function () { seekMute--; delete syncOpening[id]; });
      return;
    }
    if (!row.open && w && !w.spec.child) { if (taken !== w) closeWin(w); return; }
    if (!w || w.max || w.loose || !row.w || taken === w || gripW === w || (dragging && dragging.w === w)) return;
    w.x = +row.x || 0; w.y = +row.y || 0; w.w = +row.w; w.h = +row.h || w.h; w.wz = +row.wz || 1;
    place(w);
  }
  function applyDock(dock) {
    var d = JSON.stringify(dock || []);
    if (d === JSON.stringify(pins)) { sentDock = d; return; }
    pins = (dock || []).slice(); memory.dock = pins.slice(); sentDock = d; drawDock();
  }
  // ---------- Drive it with Grok (cc.srf host surface) ----------
  function cleanDriveText(v) {
    return String(v == null ? "" : v).replace(/\s+/g, " ").trim().slice(0, 200);
  }

  function recordDriveDocument(w, d) {
    if (!w || !w.spec || !d) return;
    if (typeof d.title === "string" || typeof d.item === "string") {
      winDoc[w.spec.id] = {
        title: cleanDriveText(d.title),
        item: String(d.item || "").slice(0, 1000)
      };
    }
  }

  function driveMarkers(w) {
    var out = { dirty: false, clean: false, title: "" };
    try {
      var fw = w && w.frame && w.frame.contentWindow;
      var fd = fw && fw.document;
      if (!fw || !fd) return out;
      var nodes = [fd.documentElement, fd.body];
      var flag = fw.__rosewoodDirty;
      if (typeof flag === "function") flag = flag.call(fw);
      if (flag) out.dirty = true;
      else if (flag === false) out.clean = true;
      nodes.forEach(function (n) {
        if (!n || !n.dataset) return;
        if (n.dataset.documentTitle && !out.title) out.title = cleanDriveText(n.dataset.documentTitle);
        if (n.dataset.dirty === "true") out.dirty = true;
        if (n.dataset.dirty === "false") out.clean = true;
      });
      if (fd.querySelector && fd.querySelector('[data-dirty="true"]')) out.dirty = true;
      if (!out.title && fd.title) {
        var t = cleanDriveText(fd.title);
        var app = cleanDriveText(winName(w));
        if (app && t.toLowerCase().indexOf(app.toLowerCase() + " · ") === 0) out.title = t.slice(app.length + 3);
      }
    } catch (e) { /* cross-origin ROM: use postMessage */ }
    return out;
  }

  function driveDocument(w) {
    var id = w.spec.id;
    var markers = driveMarkers(w);
    var doc = winDoc[id];
    var item = winItem[id] || cabActive[id] || "";
    var title = "";
    if (doc) {
      title = doc.title || "";
      item = doc.item || "";
    }
    if (!title) title = markers.title;
    return { title: title, item: item };
  }

  function driveDocumentLabel(doc) {
    if (doc.title) return doc.title;
    if (doc.item) {
      var parts = String(doc.item).split("\\").join("/").split("/");
      return cleanDriveText(parts[parts.length - 1] || doc.item);
    }
    return "";
  }

  function driveRefusal(w, kind) {
    var id = w.spec.id;
    var label = driveDocumentLabel(driveDocument(w));
    var reason = kind === "unknown" ? "can't confirm saved, pass --force" :
      "unsaved edits" + (label ? " in " + label : "");
    var caller = winCallerDirty[id];
    if (caller) reason += " [marked dirty by caller" + (caller.note ? ": " + caller.note : "") + "]";
    return reason;
  }

  function isWindowDirty(w) {
    if (!w || !w.spec) return { dirty: false, reason: "" };
    var id = w.spec.id;
    var markers = driveMarkers(w);
    if ((winDirty[id] && winDirty[id].dirty) || markers.dirty || winCallerDirty[id]) {
      return { dirty: true, reason: driveRefusal(w, "dirty") };
    }
    return { dirty: false, reason: "" };
  }

  var driveQuerySeq = 0;
  function queryDriveWindow(w) {
    return new Promise(function (resolve) {
      var frame = w.frame;
      var target = frame && frame.contentWindow;
      var origin = frame ? originOf(frame.src) : "";
      var queryId = "dirty-" + (++driveQuerySeq) + "-" + Date.now();
      var done = false;
      var timer = 0;
      var cleanReply = null, settleTimer = 0;
      function finish(reply) {
        if (done) return;
        done = true;
        clearTimeout(timer);
        clearTimeout(settleTimer);
        window.removeEventListener("message", onMessage);
        resolve(reply || null);
      }
      function onMessage(e) {
        var d = e.data;
        if (!d || typeof d !== "object" || d.desk !== "cc.srf" || d.t !== "dirty-state") return;
        if (e.source !== target || !origin || e.origin !== origin || d.query_id !== queryId) return;
        // A rom and the desk shim may both answer. "Unsaved" wins; a clean answer waits briefly
        // so a later unsaved answer from the rom itself is not missed.
        if (d.dirty === true) { finish(d); return; }
        if (!cleanReply) cleanReply = d;
        if (d.dirty === false && !settleTimer) settleTimer = setTimeout(function () { finish(cleanReply); }, 300);
      }
      if (!target || !frameCanReceive(frame)) { resolve(null); return; }
      window.addEventListener("message", onMessage);
      timer = setTimeout(function () { finish(cleanReply); }, 800);
      try {
        target.postMessage({ desk: "cc.srf", t: "query-dirty", query_id: queryId }, origin || "*");
      } catch (e) { finish(null); }
    });
  }

  // Drive close and the person's own close use the same answer: any dirty signal counts.
  function closeIsDirty(w, reply) {
    var id = w.spec.id;
    return !!((reply && reply.dirty === true) || driveMarkers(w).dirty ||
              (winDirty[id] && winDirty[id].dirty) || winCallerDirty[id]);
  }

  var autosaveFlushSeq = 0;
  function windowHasAutosave(w, reply) {
    if (reply && reply.autosave === true) return true;
    try {
      var fw = w.frame && w.frame.contentWindow;
      return !!(fw && fw.document.documentElement.dataset.autosave === "true");
    } catch (e) { return false; }
  }
  function flushWindowAutosave(w) {
    return new Promise(function (resolve) {
      var frame = w.frame;
      var target = frame && frame.contentWindow;
      var origin = frame ? originOf(frame.src) : "";
      if (!target || !origin) { resolve(false); return; }
      var queryId = "flush-" + (++autosaveFlushSeq) + "-" + Date.now();
      var timer = 0;
      function finish(ok) {
        clearTimeout(timer);
        window.removeEventListener("message", onMessage);
        resolve(ok);
      }
      function onMessage(e) {
        var d = e.data;
        if (!d || typeof d !== "object" || d.desk !== "cc.srf" || d.t !== "flush-autosave-done") return;
        if (e.source !== target || e.origin !== origin || d.query_id !== queryId) return;
        finish(d.dirty === false);
      }
      window.addEventListener("message", onMessage);
      timer = setTimeout(function () { finish(false); }, 5000);
      try { target.postMessage({ desk: "cc.srf", t: "flush-autosave", query_id: queryId }, origin); }
      catch (e) { finish(false); }
    });
  }

  var closeRequests = new Map();
  var closeDialogQueue = Promise.resolve();

  function discardWindowAutosave(w) {
    return new Promise(function (resolve) {
      var frame = w.frame;
      var target = frame && frame.contentWindow;
      var origin = frame ? originOf(frame.src) : "";
      if (!target || !origin) { resolve(); return; }
      var queryId = "discard-" + (++autosaveFlushSeq) + "-" + Date.now();
      var timer = setTimeout(finish, 500);
      function finish() {
        clearTimeout(timer);
        window.removeEventListener("message", onMessage);
        resolve();
      }
      function onMessage(e) {
        var d = e.data;
        if (!d || typeof d !== "object" || d.desk !== "cc.srf" || d.t !== "discard-autosave-done") return;
        if (e.source !== target || e.origin !== origin || d.query_id !== queryId) return;
        finish();
      }
      window.addEventListener("message", onMessage);
      try {
        target.postMessage({ desk: "cc.srf", t: "discard-autosave", query_id: queryId }, origin);
      } catch (e) { finish(); }
    });
  }

  function requestCloseWin(w, after, restarting) {
    if (!w || !w.spec) return Promise.resolve(false);
    var id = w.spec.id;
    if (wins[id] !== w) return Promise.resolve(false);
    if (closeRequests.has(w)) return closeRequests.get(w);

    var closeReply = null;
    function closeNow() {
      if (wins[id] !== w) return false;
      if (restarting) {
        delete winDirty[id];
        restartWin(w, true);
        return true;
      }
      if (taken === w) exitTakeover();
      closeWin(w);
      if (after) after();
      return true;
    }

    var query;
    try { query = queryDriveWindow(w); }
    catch (e) { query = Promise.resolve(null); }
    var request = Promise.resolve(query).catch(function () { return null; }).then(function (reply) {
      if (wins[id] !== w) return false;
      closeReply = reply;
      if (!closeIsDirty(w, reply)) return closeNow();
      if (windowHasAutosave(w, reply)) {
        return flushWindowAutosave(w).then(function (saved) {
          if (wins[id] !== w) return false;
          if (saved && !driveMarkers(w).dirty && !winCallerDirty[id]) {
            delete winDirty[id];
            return closeNow();
          }
          return requestCloseQuestion();
        });
      }
      return requestCloseQuestion();

      function requestCloseQuestion() {
      var ask = function () {
        if (wins[id] !== w) return false;
        return window.RosewoodModal.confirm({
          title: (restarting ? "Restart " : "Close ") + winName(w) + " without saving?",
          message: "This window has unsaved edits. " + (restarting ? "Restarting" : "Closing") + " it will discard them.",
          cancel: "Stay",
          ok: "Close without saving",
          danger: true
        }).then(function (leave) {
          if (!leave) return false;
          if (wins[id] !== w) return false;
          if (windowHasAutosave(w, closeReply)) {
            return discardWindowAutosave(w).then(closeNow);
          }
          return closeNow();
        });
      };
      var result = closeDialogQueue.then(ask);
      closeDialogQueue = result.catch(function () {});
      return result;
      }
    });
    closeRequests.set(w, request);
    function release() { if (closeRequests.get(w) === request) closeRequests.delete(w); }
    request.then(release, release);
    return request;
  }

  function collectDriveState() {
    var outWins = {};
    var fw = frontWin();
    var fid = fw && fw.spec ? fw.spec.id : "";
    Object.keys(wins).forEach(function (id) {
      var w = wins[id];
      if (!w || !w.spec) return;
      var dinfo = isWindowDirty(w);
      outWins[id] = {
        id: id,
        rom: (tileById[id] && tileById[id].sku) || id,
        name: winName(w),
        item: driveDocument(w).item,
        document_title: driveDocument(w).title,
        x: Math.round((w.x || 0) * 10) / 10,
        y: Math.round((w.y || 0) * 10) / 10,
        w: Math.round((w.w || 0) * 10) / 10,
        h: Math.round((w.h || 0) * 10) / 10,
        z: +w.z || 0,
        wz: w.wz || 1,
        focused: id === fid && !w.el.hidden,
        fullscreen: taken === w,
        maximized: !!w.max,
        minimized: !!w.el.hidden,
        dirty: dinfo.dirty,
        dirty_reason: dinfo.reason
      };
    });
    var selPath = (fid && cabActive[fid]) || "";
    var r = vp ? vp.getBoundingClientRect() : { width: window.innerWidth, height: window.innerHeight };
    return {
      windows: outWins,
      docked: {
        sidecab: cabState(),
        find: { open: !!wins[FIND_WIN] }
      },
      selection: { rom: fid, item: selPath, path: selPath },
      viewport: { w: Math.round(r.width || window.innerWidth), h: Math.round(r.height || window.innerHeight) },
      session_id: (window.RosewoodLog && typeof window.RosewoodLog.sessionId === "function") ? window.RosewoodLog.sessionId() : ""
    };
  }

  var driveSyncTimer = 0;
  function syncDriveState(immediate) {
    function sendNow() {
      driveSyncTimer = 0;
      fetch("/api/drive/state", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(collectDriveState())
      }).catch(function () {});
    }
    if (immediate) {
      if (driveSyncTimer) { clearTimeout(driveSyncTimer); driveSyncTimer = 0; }
      sendNow();
      return;
    }
    if (driveSyncTimer) clearTimeout(driveSyncTimer);
    driveSyncTimer = setTimeout(sendNow, 120);
  }

  function ensureWinOpen(id) {
    if (wins[id]) {
      if (wins[id].el.hidden) restore(wins[id]);
      return Promise.resolve(wins[id]);
    }
    return Promise.resolve(openRom(id)).then(function () {
      return new Promise(function (resolve) {
        var tries = 0;
        (function poll() {
          if (wins[id]) { resolve(wins[id]); return; }
          if (tries++ < 30) setTimeout(poll, 80);
          else resolve(null);
        })();
      });
    });
  }

  function driveAck(cmdId, extra) {
    if (!cmdId) { syncDriveState(true); return; }
    var body = Object.assign({ cmd_id: cmdId, ok: true, state: collectDriveState() }, extra || {});
    fetch("/api/drive/ack", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body)
    }).catch(function () {});
  }

  function isCabId(id) {
    var s = String(id || "").toLowerCase();
    return s === "cc.cab" || s === "cc-cab" || s === "sidecab";
  }

  function applyDriveOp(op) {
    var act = String(op.action || "").toLowerCase();
    var cmdId = op.cmd_id || "";
    var id = String(op.id || "");

    if (act === "exit-fullscreen") {
      if (taken) exitTakeover();
      driveAck(cmdId, { ok: true });
      return;
    }

    if (act === "open") {
      if (isCabId(id)) {
        cab.pop = false;
        cabSet("open", true);
        driveAck(cmdId, { ok: true });
        return;
      }
      if (taken && (!wins[id] || taken !== wins[id])) exitTakeover();
      ensureWinOpen(id).then(function (w) {
        if (w) {
          front(w);
          seekWin(w);
          if (op.item) {
            delete winDoc[id];
            winItem[id] = String(op.item);
            if (isFileCabId(id, w)) {
              var want = String(op.item);
              Promise.resolve(fetchHelpBooklets()).catch(function () {}).then(function () {
                var booklet = helpBookletFor(want);
                if (booklet) deliverHelpBooklet(id, booklet);
                else deliverOpen(id, want);
              });
            } else deliverOpen(id, String(op.item));
            cabRelay(String(op.item), w);
          }
        }
        driveAck(cmdId, w ? { ok: true } : { ok: false, error: "the window did not open" });
      });
      return;
    }

    if (act === "focus") {
      if (isCabId(id)) {
        cabSet("open", true);
        driveAck(cmdId, { ok: true });
        return;
      }
      var wf = wins[id];
      if (!wf) { driveAck(cmdId, { ok: false, error: "window not open" }); return; }
      if (taken && taken !== wf) exitTakeover();
      if (wf.el.hidden) restore(wf);
      front(wf);
      seekWin(wf);
      driveAck(cmdId, { ok: true });
      return;
    }

    if (act === "fullscreen") {
      if (isCabId(id)) {
        cabSet("open", true);
        driveAck(cmdId, { ok: true });
        return;
      }
      ensureWinOpen(id).then(function (w) {
        if (!w) { driveAck(cmdId, { ok: false, error: "could not open window" }); return; }
        if (taken && taken !== w) exitTakeover();
        if (w.el.hidden) restore(w);
        if (taken !== w) takeover(w);
        driveAck(cmdId, { ok: true });
      });
      return;
    }

    if (act === "minimize") {
      if (isCabId(id)) {
        cabSet("open", false);
        driveAck(cmdId, { ok: true });
        return;
      }
      var wm = wins[id];
      if (wm) {
        if (taken === wm) exitTakeover();
        minimize(wm);
      }
      driveAck(cmdId, { ok: !!wm });
      return;
    }

    if (act === "restore") {
      if (isCabId(id)) {
        cabSet("open", true);
        driveAck(cmdId, { ok: true });
        return;
      }
      var wr = wins[id];
      if (wr) {
        if (taken === wr) exitTakeover();
        if (wr.max) toggleMax(wr);
        if (wr.el.hidden) restore(wr);
        front(wr);
      }
      driveAck(cmdId, { ok: !!wr });
      return;
    }

    if (act === "close") {
      var callerKey = id;
      if (isCabId(id)) {
        // Closing the sideCAB dock only hides it; its frame and edits remain.
        var popped = wins[CAB_POP];
        if (!(cab.pop && popped)) {
          if (winCallerDirty[id] && !op.force) {
            driveAck(cmdId, { ok: false, refused: true, reason: "unsaved edits [marked dirty by caller" +
              (winCallerDirty[id].note ? ": " + winCallerDirty[id].note : "") + "]" });
            return;
          }
          cabSet("open", false);
          delete winCallerDirty[id];
          driveAck(cmdId, { ok: true });
          return;
        }
        id = CAB_POP;
      }
      var wc = wins[id];
      if (!wc) { driveAck(cmdId, { ok: true }); return; }
      var closeId = id;
      var finishClose = function () {
        delete winCallerDirty[callerKey];
        if (taken === wc) exitTakeover();
        closeWin(wc);
        driveAck(cmdId, { ok: true });
      };
      if (op.force) { finishClose(); return; }
      var frame = wc.frame;
      var loadedSrc = frame && frame.src;
      var loadedWindow = frame && frame.contentWindow;
      queryDriveWindow(wc).then(function (reply) {
        if (wins[closeId] !== wc) {
          driveAck(cmdId, { ok: !wins[closeId], refused: !!wins[closeId],
            unconfirmed: !!wins[closeId], reason: "can't confirm saved, pass --force" });
          return;
        }
        if (reply) recordDriveDocument(wc, reply);
        if (callerKey !== closeId && winCallerDirty[callerKey]) winCallerDirty[closeId] = winCallerDirty[callerKey];
        var markers = driveMarkers(wc);
        var dirty = closeIsDirty(wc, reply);
        var expired = op.deadline && Date.now() > Number(op.deadline);
        var changed = wc.frame !== frame || (frame && (frame.src !== loadedSrc || frame.contentWindow !== loadedWindow));
        // Confirmed saved: the window answered dirty:false, it carries a clean marker, or it is a
        // readable (same-origin) window that shows no dirty signal and did not answer. A
        // cross-origin window that does not answer still can't be confirmed.
        var readable = false;
        try { readable = !!(frame && frame.contentWindow && frame.contentWindow.document && frame.contentWindow.document.documentElement); } catch (e) { readable = false; }
        // grokCHAT / roseWEB are the desk's own windows (no ROM frame to ask): nothing to save.
        var ownWindow = !!(wc.spec && wc.spec.web);
        var confirmed = !expired && !changed && (
          (reply && reply.dirty === false) || (!reply && markers.clean) ||
          (!reply && readable && !markers.dirty) ||
          (ownWindow && !reply && !markers.dirty)
        );
        if (dirty || !confirmed) {
          var doc = driveDocument(wc);
          driveAck(cmdId, { ok: false, refused: true, unconfirmed: !dirty,
            reason: driveRefusal(wc, dirty ? "dirty" : "unknown"), document_title: doc.title, item: doc.item });
          return;
        }
        finishClose();
      }).catch(function () {
        driveAck(cmdId, { ok: false, refused: true, unconfirmed: true,
          reason: "can't confirm saved, pass --force" });
      });
      return;
    }

    if (act === "tile") {
      var ids = Array.isArray(op.ids) ? op.ids.map(String) : [];
      if (taken) exitTakeover();
      var hasCab = ids.some(isCabId);
      var romIds = ids.filter(function (x) { return !isCabId(x); });
      if (hasCab) {
        cab.pop = false;
        cab.side = "right";
        cabSet("open", true);
      }
      Promise.all(romIds.map(ensureWinOpen)).then(function (opened) {
        var ready = opened.filter(Boolean);
        // Wait one animation frame so docked sideCAB has its painted width in workBox()
        requestAnimationFrame(function () {
          view = { x: 0, y: 0, z: 1 };
          paint();
          var n = ready.length;
          var uniqueRomIds = romIds.filter(function (x, i) { return romIds.indexOf(x) === i; });
          if ((n > 0 || hasCab) && n === uniqueRomIds.length) {
            // Minimize, never close, background windows so the tile margins stay clear.
            Object.keys(wins).forEach(function (k) {
              var bg = wins[k];
              if (bg && ready.indexOf(bg) < 0 && !bg.el.hidden) minimize(bg);
            });
          }
          if (n > 0) tileColumns(ready);
          noteTiled(n > 0 ? ready : []);
          driveAck(cmdId, { ok: true });
        });
      });
      return;
    }

    driveAck(cmdId, { ok: false, error: "unknown drive action" });
  }

  window.RosewoodDrive = {
    state: collectDriveState,
    setDirty: function (id, dirty, reason) {
      if (dirty) winDirty[id] = { dirty: true, reason: String(reason || "unsaved edits") };
      else delete winDirty[id];
      syncDriveState(true);
    }
  };

  // Whole-desktop reload guard: ask first when any open window has unsaved work.
  var reloadAllowed = false;
  function dirtyWindowNames() {
    var list = Object.keys(wins).map(function (k) { return wins[k]; }).filter(function (w) { return w && w.spec && w.frame; });
    return Promise.all(list.map(function (w) {
      var q;
      try { q = queryDriveWindow(w); } catch (e) { q = Promise.resolve(null); }
      return Promise.resolve(q).catch(function () { return null; }).then(function (reply) {
        return closeIsDirty(w, reply) ? winName(w) : "";
      });
    })).then(function (names) { return names.filter(Boolean); });
  }
  function reloadDesk() {
    return dirtyWindowNames().then(function (names) {
      if (!names.length) { reloadAllowed = true; location.reload(); return true; }
      return window.RosewoodModal.confirm({
        title: "Reload Rosewood with unsaved work?",
        message: (names.length === 1 ? names[0] + " has" : names.join(", ") + " have") + " unsaved edits. Reloading the desktop will discard them.",
        cancel: "Stay",
        ok: "Reload anyway",
        danger: true
      }).then(function (go) {
        if (go) { reloadAllowed = true; location.reload(); }
        return !!go;
      });
    });
  }
  window.RosewoodReloadDesk = reloadDesk;
  window.RosewoodHasUnsavedWork = dirtyWindowNames;
  window.RosewoodConfirmRestart = function () {
    return dirtyWindowNames().then(function (names) {
      if (!names.length) return true;
      return window.RosewoodModal.confirm({
        title: "Restart Rosewood with unsaved work?",
        message: (names.length === 1 ? names[0] + " has" : names.join(", ") + " have") + " unsaved edits. Restarting Rosewood will discard them.",
        cancel: "Stay",
        ok: "Restart anyway",
        danger: true
      }).then(function (go) { return !!go; });
    });
  };
  window.RosewoodReloadAfterRestart = function () { reloadAllowed = true; location.reload(); };
  window.addEventListener("beforeunload", function (e) {
    if (reloadAllowed) return;
    var dirty = Object.keys(wins).some(function (k) {
      var w = wins[k];
      return w && w.spec && (isWindowDirty(w).dirty || driveMarkers(w).dirty);
    });
    if (!dirty) return;
    e.preventDefault();
    e.returnValue = "";
  });


  // Small "Driving · <actor>" sign while something drives the desktop; fades out after a pause.
  var drivingEl = null, drivingTimer = 0;
  function showDrivingSign(actor) {
    if (!drivingEl) {
      drivingEl = document.createElement("div");
      drivingEl.className = "srf-driving";
      drivingEl.setAttribute("role", "status");
      drivingEl.setAttribute("aria-live", "polite");
      document.body.appendChild(drivingEl);
    }
    var who = cleanDriveText(actor) || "Grok";
    drivingEl.textContent = "Driving · " + who;
    drivingEl.classList.add("is-on");
    clearTimeout(drivingTimer);
    drivingTimer = setTimeout(function () { if (drivingEl) drivingEl.classList.remove("is-on"); }, 2600);
  }

  function applyOp(op) {
    if (!op) return;
    if (op.t === "grokchat-start") {
      document.dispatchEvent(new CustomEvent("rosewood:grokchat-start", { detail: "refresh" }));
      return;
    }
    if (op.t === "drive") { showDrivingSign(op.actor); applyDriveOp(op); return; }
    if (op.t === "drive-log") {
      showDrivingSign(op.actor);
      if (window.RosewoodLog) {
        window.RosewoodLog.add(String(op.message || ""), {
          source: "Drive · " + String(op.actor || "Grok"),
          kind: String(op.kind || "info"),
          skipPersist: true
        });
      }
      return;
    }
    if (op.t === "drive-dirty") {
      if (op.dirty) winCallerDirty[op.id] = { note: cleanDriveText(op.caller_note) };
      else delete winCallerDirty[op.id];
      syncDriveState();
      return;
    }
    if (op.t === "win") applyRow(op.id, op.row);
    else if (op.t === "win-del") { delete memory.windows[op.id]; delete sentRows[op.id]; }
    else if (op.t === "dock") applyDock(op.dock);
    else if (op.t === "group") { if (grpDrag !== op.id) { setGroup(op.id, op.row); sentGroups[op.id] = JSON.stringify(groupRow(groups[op.id])); } }
    else if (op.t === "group-del") { dropGroup(op.id); delete sentGroups[op.id]; }
  }
  var esOpened = false;
  function listen() {
    if (!window.EventSource) return;
    var es = new EventSource("/api/events");
    es.onopen = function () {
      if (esOpened) {  // reconnected: catch up on anything missed
        document.dispatchEvent(new CustomEvent("rosewood:grokchat-start", { detail: "refresh" }));
        api("/api/layout").then(function (m) {
          if (!m || !m.ok) return;
          Object.keys(m.windows || {}).forEach(function (id) {
            if (rowKey(m.windows[id]) !== sentRows[id]) applyRow(id, m.windows[id]);
          });
          applyDock(m.dock || []);
          Object.keys(m.groups || {}).forEach(function (g) { setGroup(g, m.groups[g]); sentGroups[g] = JSON.stringify(groupRow(groups[g])); });
          Object.keys(groups).forEach(function (g) { if (!(m.groups || {})[g]) { dropGroup(g); delete sentGroups[g]; } });
        });
      }
      esOpened = true;
      syncDriveState(true);
    };
    es.onmessage = function (e) {
      var d; try { d = JSON.parse(e.data); } catch (x) { return; }
      if (!d || d.src === CLIENT) return;
      (d.ops || []).forEach(function (op) { try { applyOp(op); } catch (x) {} });
    };
  }

  // ---------- span-p1 helpers ----------
  if (SCREENS) { // the dock sits on the primary monitor, not across the bounding box
    var dk = $("#dock"), S0 = SCREENS[0];
    document.body.classList.add("is-span");
    if (dk) { dk.style.position = "fixed"; dk.style.left = S0.x + "px"; dk.style.top = (S0.y + S0.h - 56) + "px"; dk.style.width = S0.w + "px"; dk.style.height = "56px"; }
  }
  function viewCenter() { // viewport px: the middle of what you can see (the CAB dock excluded); span = the primary monitor's centre
    var v = visiblePx();
    return { x: (v.L + v.R) / 2, y: (v.T + v.B) / 2 };
  }
  function screenOf(w) { // the monitor holding most of this rom
    var b = w.el.getBoundingClientRect(), best = SCREENS[0], area = -1;
    SCREENS.forEach(function (S) {
      var ox = Math.max(0, Math.min(b.right, S.x + S.w) - Math.max(b.left, S.x));
      var oy = Math.max(0, Math.min(b.bottom, S.y + S.h) - Math.max(b.top, S.y));
      if (ox * oy > area) { area = ox * oy; best = S; }
    });
    return best;
  }

  // ---------- groups-p1 + selection ----------
  function groupOf(id) {
    var hit = "";
    Object.keys(groups).forEach(function (g) { if (!hit && groups[g].members.indexOf(id) >= 0) hit = g; });
    return hit;
  }
  function worldBox(w) { // where a rom really sits on the canvas, and its total scale
    var gid = (!w.loose && !w.max && taken !== w && w.spec) ? groupOf(w.spec.id) : "";
    var G = gid ? groups[gid] : null;
    if (!G) return { x: w.x, y: w.y, s: w.wz, g: null };
    return { x: G.x + w.x * G.s, y: G.y + GBAR + w.y * G.s, s: w.wz * G.s, g: G };
  }
  function groupRow(G) {
    return { x: Math.round(G.x * 10) / 10, y: Math.round(G.y * 10) / 10, w: Math.round(G.w * 10) / 10, h: Math.round(G.h * 10) / 10,
      s: Math.round(G.s * 1000) / 1000, title: G.title, members: G.members.slice(), c: !!G.c };
  }
  function placeMembers(G) { G.members.forEach(function (id) { if (wins[id]) place(wins[id]); }); }
  function paintGroup(G) {
    if (!G || !G.el) return;
    var el = G.el;
    el.style.left = G.x + "px"; el.style.top = G.y + "px";
    el.style.width = G.w * G.s + "px"; el.style.height = (G.c ? GBAR : GBAR + G.h * G.s) + "px";
    el.classList.toggle("is-folded", !!G.c);
    var tt = $(".srf-grp-title", el); if (!G.editing) tt.textContent = G.title;
    $(".srf-grp-pct", el).textContent = Math.round(G.s * 100) + "%";
    $('[data-g="fold"]', el).textContent = G.c ? "\u25b8" : "\u25be";
  }
  function scaleGroup(G, s, save) {
    G.s = Math.max(0.2, Math.min(3, s));
    paintGroup(G); placeMembers(G);
    if (save) remember();
  }
  function fitGroup(G) { // grow the frame so every member fits inside it
    G.members.forEach(function (id) {
      var o = wins[id]; if (!o || o.loose || o.max) return;
      G.w = Math.max(G.w, o.x + o.w * o.wz + 16); G.h = Math.max(G.h, o.y + o.h * o.wz + 16);
    });
    paintGroup(G);
  }
  function groupEl(G) {
    var el = document.createElement("div");
    el.className = "srf-grp";
    el.innerHTML = '<div class="srf-grp-bar"><span class="srf-grp-title" spellcheck="false"></span><span class="srf-grp-tools">' +
      '<button type="button" data-g="out" data-tip="shrink the group (ctrl+wheel)">\u2212</button><span class="srf-grp-pct"></span>' +
      '<button type="button" data-g="in" data-tip="grow the group (ctrl+wheel)">+</button>' +
      '<button type="button" data-g="fold" data-tip="collapse / expand"></button>' +
      '<button type="button" data-g="ungroup" data-tip="ungroup (the roms stay)">\u00d7</button></span></div>' +
      '<div class="srf-grp-grip" data-tip="resize = scale the whole group"></div>';
    world.appendChild(el);
    var bar = $(".srf-grp-bar", el), title = $(".srf-grp-title", el);
    bar.addEventListener("pointerdown", function (e) {
      if (e.button !== 0 || G.editing || e.target.closest("button")) return;
      e.preventDefault(); e.stopPropagation(); hideCtx();
      if (e.detail >= 2) { renameGroup(G); return; } // grouptabs: 2nd press = rename (capture eats dblclick)
      bar.setPointerCapture(e.pointerId); grpDrag = G.id; busy(true);
      var sx = e.clientX, sy = e.clientY, ox = G.x, oy = G.y;
      function mv(ev) { G.x = ox + (ev.clientX - sx) / view.z; G.y = oy + (ev.clientY - sy) / view.z; paintGroup(G); placeMembers(G); }
      function up() {
        bar.removeEventListener("pointermove", mv); bar.removeEventListener("pointerup", up); bar.removeEventListener("pointercancel", up);
        grpDrag = ""; busy(false); remember();
      }
      bar.addEventListener("pointermove", mv); bar.addEventListener("pointerup", up); bar.addEventListener("pointercancel", up);
    });
    var grip = $(".srf-grp-grip", el);
    grip.addEventListener("pointerdown", function (e) {
      if (e.button !== 0) return;
      e.preventDefault(); e.stopPropagation();
      grip.setPointerCapture(e.pointerId); grpDrag = G.id; busy(true);
      var sx = e.clientX, s0 = G.s, d0 = G.w * G.s;
      function mv(ev) { scaleGroup(G, s0 * Math.max(40, d0 + (ev.clientX - sx) / view.z) / d0, false); }
      function up() {
        grip.removeEventListener("pointermove", mv); grip.removeEventListener("pointerup", up); grip.removeEventListener("pointercancel", up);
        grpDrag = ""; busy(false); remember();
      }
      grip.addEventListener("pointermove", mv); grip.addEventListener("pointerup", up); grip.addEventListener("pointercancel", up);
    });
    el.addEventListener("click", function (e) {
      var b = e.target.closest("button"); if (!b) return;
      var a = b.getAttribute("data-g");
      if (a === "in") scaleGroup(G, G.s * 1.1, true);
      else if (a === "out") scaleGroup(G, G.s / 1.1, true);
      else if (a === "fold") { G.c = !G.c; paintGroup(G); placeMembers(G); remember(); }
      else if (a === "ungroup") ungroup(G);
    });
    el.addEventListener("wheel", function (e) {
      if (!e.ctrlKey) return;
      e.preventDefault(); e.stopPropagation();
      scaleGroup(G, G.s * Math.exp(zoomLog(wheelDelta(e, "y"), PINCH_K)), true);
    }, { passive: false });
    bar.addEventListener("dblclick", function (e) {
      if (e.target.closest("button") || G.editing) return;
      e.preventDefault(); e.stopPropagation(); renameGroup(G);
    });
    bar.addEventListener("contextmenu", function (e) {
      if (e.target.isContentEditable) return; // cc.spl: renaming the title keeps the shared text menu (spelling)
      e.preventDefault(); e.stopPropagation(); showGrpCtx(G, e.clientX, e.clientY);
    });
    title.addEventListener("keydown", function (e) {
      e.stopPropagation();
      if (e.key === "Enter") { e.preventDefault(); title.blur(); }
      else if (e.key === "Escape") { title.textContent = G.title; title.blur(); }
    });
    title.addEventListener("blur", function () {
      if (!G.editing) return;
      G.editing = false; title.contentEditable = "false";
      G.title = (title.textContent || "").replace(/\s+/g, " ").trim().slice(0, 80) || "Group";
      paintGroup(G); remember(); drawDock();
    });
    return el;
  }
  function renameGroup(G) { // grouptabs: title into edit mode, all text selected
    var title = G && G.el && $(".srf-grp-title", G.el); if (!title) return;
    G.editing = true; title.contentEditable = "true"; title.focus();
    try { var rg = document.createRange(); rg.selectNodeContents(title); var s = getSelection(); s.removeAllRanges(); s.addRange(rg); } catch (x) {}
  }
  function showGrpCtx(G, cx, cy) {
    hideCtx();
    ctx = document.createElement("div"); ctx.className = "srf-ctx";
    var b = ctxButton("Rename group", "rename");
    b.addEventListener("click", function () { hideCtx(); renameGroup(G); });
    ctx.appendChild(b);
    ctx.style.left = cx + "px"; ctx.style.top = cy + "px";
    document.body.appendChild(ctx);
  }
  function setGroup(id, row) { // create or update from a stored / remote row
    if (!row) return;
    var G = groups[id] || (groups[id] = { id: id, members: [] });
    G.x = +row.x || 0; G.y = +row.y || 0; G.w = +row.w || 640; G.h = +row.h || 400; G.s = +row.s || 1;
    G.title = String(row.title || "Group"); G.c = !!row.c;
    var mem = Array.isArray(row.members) ? row.members.slice() : [];
    Object.keys(groups).forEach(function (g) { if (g !== id) groups[g].members = groups[g].members.filter(function (m) { return mem.indexOf(m) < 0; }); });
    G.members = mem;
    if (!G.el) G.el = groupEl(G);
    paintGroup(G);
    Object.keys(wins).forEach(function (k) { place(wins[k]); });
    drawDock();
  }
  function dropGroup(id) {
    var G = groups[id]; if (!G) return;
    if (G.el) G.el.remove();
    delete groups[id];
    Object.keys(wins).forEach(function (k) { place(wins[k]); });
    drawDock();
  }
  function newGroup(x, y) {
    var id = "g-" + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
    setGroup(id, { x: x, y: y, w: 640, h: 400, s: 1, title: "Group", members: [], c: false });
    return groups[id];
  }
  function ungroup(G) {
    G.members.forEach(function (id) { var o = wins[id]; if (o) { loosen(o); o.loose = false; } });
    dropGroup(G.id); remember();
  }
  function loosen(o) { // a rom about to move freely: switch it to plain canvas coords
    if (o.loose) return;
    var gid = o.max ? "" : groupOf(o.spec.id), G = groups[gid];
    if (G) { o.x = G.x + o.x * G.s; o.y = G.y + GBAR + o.y * G.s; o.wz = o.wz * G.s; }
    o.loose = true;
  }
  function groupAt(px, py) {
    var hit = null;
    Object.keys(groups).forEach(function (g) {
      var G = groups[g];
      if (G.c) return;
      if (px >= G.x && px <= G.x + G.w * G.s && py >= G.y && py <= G.y + GBAR + G.h * G.s) hit = G;
    });
    return hit;
  }
  function settle(o, into) { // dropped: join the group under its centre (or `into`), else stay free
    if (!o.loose) return;
    o.loose = false;
    var old = groupOf(o.spec.id);
    if (old) groups[old].members = groups[old].members.filter(function (m) { return m !== o.spec.id; });
    var T = into || (o.max ? null : groupAt(o.x + o.w * o.wz / 2, o.y + o.h * o.wz / 2));
    if (T && !o.max) {
      o.x = Math.max(0, (o.x - T.x) / T.s); o.y = Math.max(0, (o.y - T.y - GBAR) / T.s);
      o.wz = Math.max(0.05, o.wz / T.s);
      T.members.push(o.spec.id);
      fitGroup(T);
    }
    if (old && groups[old]) paintGroup(groups[old]);
    place(o); drawDock();
  }
  function setSel(w, on) {
    var id = w.spec.id;
    if (on) sel[id] = 1; else delete sel[id];
    w.el.classList.toggle("is-sel", !!on);
    tell(w, { t: "sel", on: !!on });
  }
  function clearSel() {
    var any = false;
    Object.keys(sel).forEach(function (id) { any = true; if (wins[id]) setSel(wins[id], false); else delete sel[id]; });
    return any;
  }
  function selWins() { return Object.keys(sel).map(function (id) { return wins[id]; }).filter(function (o) { return o && !o.el.hidden; }); }
  function movers(w) {
    if (!sel[w.spec.id]) return [w];
    var list = selWins().filter(function (o) { return !o.max && taken !== o; });
    if (list.indexOf(w) < 0) list.push(w);
    return list;
  }
  function marquee(e) { // shift + drag on empty canvas
    var box = document.createElement("div"); box.className = "srf-marq"; document.body.appendChild(box);
    var sx = e.clientX, sy = e.clientY, add = e.ctrlKey;
    if (!add) clearSel();
    function rect(ev) { return { l: Math.min(sx, ev.clientX), t: Math.min(sy, ev.clientY), r: Math.max(sx, ev.clientX), b: Math.max(sy, ev.clientY) }; }
    function mv(ev) { var q = rect(ev); box.style.left = q.l + "px"; box.style.top = q.t + "px"; box.style.width = (q.r - q.l) + "px"; box.style.height = (q.b - q.t) + "px"; }
    function up(ev) {
      window.removeEventListener("pointermove", mv, true); window.removeEventListener("pointerup", up, true);
      box.remove();
      var q = rect(ev);
      if (q.r - q.l < 4 && q.b - q.t < 4) return;
      Object.keys(wins).forEach(function (k) {
        var o = wins[k]; if (o.el.hidden || o.el.classList.contains("is-folded")) return;
        var b = o.el.getBoundingClientRect();
        if (b.left < q.r && b.right > q.l && b.top < q.b && b.bottom > q.t) setSel(o, true);
      });
    }
    window.addEventListener("pointermove", mv, true); window.addEventListener("pointerup", up, true);
  }
  function groupSel() { // fit a new frame around the selection, with them inside
    var ws = selWins().filter(function (o) { return !o.max && taken !== o; });
    if (!ws.length) return;
    ws.forEach(loosen);
    var x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    ws.forEach(function (o) { x0 = Math.min(x0, o.x); y0 = Math.min(y0, o.y); x1 = Math.max(x1, o.x + o.w * o.wz); y1 = Math.max(y1, o.y + o.h * o.wz); });
    var pad = 24, G = newGroup(x0 - pad, y0 - pad - GBAR);
    G.w = x1 - x0 + 2 * pad; G.h = y1 - y0 + 2 * pad;
    ws.forEach(function (o) { settle(o, G); });
    paintGroup(G); clearSel(); remember(); renameGroup(G);
  }
  var ctx = null;
  function hideCtx() { if (!ctx) return false; ctx.remove(); ctx = null; return true; }
  // HIG 04 rule 4 / 05: every desk right-click action carries its matching Rosewood line icon (24 grid, stroke 2).
  var CTX_ICONS = {
    plus: '<path d="M12 5v14M5 12h14"/>',
    group: '<rect x="3.5" y="3.5" width="7.5" height="7.5" rx="1.5"/><rect x="13" y="3.5" width="7.5" height="7.5" rx="1.5"/><rect x="3.5" y="13" width="7.5" height="7.5" rx="1.5"/><rect x="13" y="13" width="7.5" height="7.5" rx="1.5"/>',
    gather: '<path d="M4 4l5.5 5.5M9.5 5.5v4h-4"/><path d="M20 4l-5.5 5.5M14.5 5.5v4h4"/><path d="M4 20l5.5-5.5M9.5 18.5v-4h-4"/><path d="M20 20l-5.5-5.5M14.5 18.5v-4h4"/>',
    reload: '<path d="M19.5 12a7.5 7.5 0 1 1-2.2-5.3"/><path d="M19.5 4.5v4.5H15"/>',
    restart: '<path d="M4.5 12a7.5 7.5 0 1 0 2.2-5.3"/><path d="M4.5 4.5V9H9"/>',
    open: '<path d="M12.5 4.5H6.5A2 2 0 0 0 4.5 6.5v11A2 2 0 0 0 6.5 19.5h11a2 2 0 0 0 2-2v-6"/><path d="M10.5 13.5 19.5 4.5"/><path d="M14.75 4.5h4.75v4.75"/>',
    close: '<path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/>',
    bring: '<path d="M12 19.5v-14"/><path d="M6 11.5l6-6 6 6"/>',
    here: '<path d="M12 4.5v10"/><path d="M8 10.5l4 4 4-4"/><path d="M5 19.5h14"/>',
    front: '<rect x="4" y="7.5" width="12.5" height="12.5" rx="2"/><path d="M8 7.5V6a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-1.5"/>',
    pin: '<path d="M9 4h6l-1 5 3 3H7l3-3z"/><path d="M12 12v8"/>',
    unpin: '<path d="M9 4h6l-1 5 3 3H7l3-3z"/><path d="M12 12v8"/><path d="M4.5 4.5l15 15"/>',
    rename: '<rect x="2.75" y="6" width="18.5" height="12" rx="2.5"/><path d="M12 8.5v7"/><path d="M10.4 8.5h3.2M10.4 15.5h3.2"/><path d="M5.75 12h3M15.25 12h3"/>',
    fragment: '<rect x="4.5" y="4.5" width="15" height="15" rx="2"/><path d="M8.5 9.5h7M8.5 12.5h7M8.5 15.5h4"/>',
    more: '<circle cx="5.5" cy="12" r="1.6" fill="currentColor" stroke="none"/><circle cx="12" cy="12" r="1.6" fill="currentColor" stroke="none"/><circle cx="18.5" cy="12" r="1.6" fill="currentColor" stroke="none"/>'
  };
  function ctxIconFor(label) {
    var t = String(label || "").toLowerCase();
    if (t.indexOf("unpin") === 0) return "unpin";
    if (t.indexOf("pin") === 0) return "pin";
    if (t.indexOf("rename") === 0) return "rename";
    if (t.indexOf("new group") === 0) return "plus";
    if (t.indexOf("group these") === 0) return "group";
    if (t.indexOf("gather") === 0) return "gather";
    if (t.indexOf("reload") === 0) return "reload";
    if (t.indexOf("restart") === 0) return "restart";
    if (t.indexOf("close") === 0) return "close";
    if (t.indexOf("bring to front") === 0) return "front";
    if (t.indexOf("bring here") === 0) return "here";
    if (t.indexOf("bring") === 0) return "bring";
    if (t === "open" || t.indexOf("open ") === 0) return "open";
    if (t.indexOf("fragment") === 0) return "fragment";
    return "more";
  }
  function ctxSvg(name) {
    var svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("class", "srf-ctx-ico rw-ic");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("fill", "none");
    svg.setAttribute("stroke", "currentColor");
    svg.setAttribute("stroke-width", "2");
    svg.setAttribute("stroke-linecap", "round");
    svg.setAttribute("stroke-linejoin", "round");
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("focusable", "false");
    svg.innerHTML = CTX_ICONS[name] || CTX_ICONS.more;
    return svg;
  }
  // one menu row: icon + label (replaces plain textContent buttons)
  function ctxButton(label, icon) {
    var b = document.createElement("button"); b.type = "button"; b.setAttribute("role", "menuitem");
    b.appendChild(ctxSvg(icon || ctxIconFor(label)));
    var s = document.createElement("span"); s.className = "srf-ctx-lab"; s.textContent = label;
    b.appendChild(s);
    return b;
  }
  // context menus (rom title bar, dock tile): the desk menu's own look (.srf-ctx), kept inside the screen,
  // Up/Down/Escape work. items: { label, fn, off } or "-" for a rule.
  function openMenu(items, cx, cy) {
    hideCtx();
    ctx = document.createElement("div"); ctx.className = "srf-ctx"; ctx.setAttribute("role", "menu");
    items.forEach(function (it) {
      if (it === "-") { if (ctx.lastChild && ctx.lastChild.tagName !== "HR") ctx.appendChild(document.createElement("hr")); return; }
      if (it.off) return;
      var b = ctxButton(it.label, it.icon);
      if (it.off) b.disabled = true;
      else b.addEventListener("click", function () { hideCtx(); it.fn(); });
      ctx.appendChild(b);
    });
    document.body.appendChild(ctx);
    var r = ctx.getBoundingClientRect();
    ctx.style.left = Math.max(4, Math.min(cx, window.innerWidth - r.width - 4)) + "px";
    ctx.style.top = Math.max(4, Math.min(cy, window.innerHeight - r.height - 4)) + "px";
    var m = ctx;
    m.addEventListener("keydown", function (e) {
      var bs = Array.prototype.slice.call(m.querySelectorAll("button:not(:disabled)")); if (!bs.length) return;
      var i = bs.indexOf(document.activeElement);
      if (e.key === "ArrowDown") i = i < 0 ? 0 : (i + 1) % bs.length;
      else if (e.key === "ArrowUp") i = i < 0 ? bs.length - 1 : (i - 1 + bs.length) % bs.length;
      else return;
      e.preventDefault(); bs[i].focus();
    });
    // nothing is highlighted on open (Enter right away does nothing); Down/Up pick the first/last item
    m.tabIndex = -1; m.focus({ preventScroll: true });
  }
  // right-click on a rom's title bar (desk-embed.js posts "title-ctx"): that rom's own menu
  function showWinMenu(w, cx, cy) {
    openMenu([
      { label: "Restart", fn: function () { front(w); restartWin(w); } },
      { label: "Reload", fn: function () { reloadOneFrame(w); } },
      { label: "Bring to front", fn: function () { front(w); } },
      "-",
      { label: "Close", fn: function () { requestCloseWin(w); } }
    ], cx, cy);
  }
  window.addEventListener("blur", function () { hideCtx(); }); // a click into a rom's frame never reaches this page's pointerdown
  function showCtx(cx, cy, fromRom) {
    hideCtx();
    var n = selWins().length;
    if (fromRom && !n) return;
    ctx = document.createElement("div"); ctx.className = "srf-ctx";
    var r = vp.getBoundingClientRect();
    var wx = (cx - r.left - view.x) / view.z, wy = (cy - r.top - view.y) / view.z;
    if (!fromRom) {
      var b1 = ctxButton("New group");
      b1.addEventListener("click", function () { hideCtx(); var G = newGroup(wx, wy); remember(); renameGroup(G); });
      ctx.appendChild(b1);
    }
    if (n) {
      var b2 = ctxButton("Group these (" + n + ")", "group");
      b2.addEventListener("click", function () { hideCtx(); groupSel(); });
      ctx.appendChild(b2);
    }
    if (!taken) {
      var bG = ctxButton("Gather here");
      bG.addEventListener("click", function () { hideCtx(); gatherHere(); });
      ctx.appendChild(bG);
    }
    if (!fromRom) {
      var bR = ctxButton("Reload Surface");
      bR.addEventListener("click", function () { hideCtx(); window.SRF_SYS.reload(); });
      ctx.appendChild(bR);
    }
    ctx.style.left = cx + "px"; ctx.style.top = cy + "px";
    document.body.appendChild(ctx);
  }
  document.addEventListener("pointerdown", function (e) { if (ctx && !ctx.contains(e.target)) hideCtx(); }, true);
  vp.addEventListener("contextmenu", function (e) {
    if (e.target !== vp && e.target !== world) return;
    e.preventDefault();
    if (!taken) showCtx(e.clientX, e.clientY, false);
  });

  // ---------- skins (.dsc) - skins-p1 ----------
  // List, choice and installs live on the ROM Deck launcher (43170).
  var SKIN_HOST = ""; // lan-p1: the desk relays /skins/ to the launcher (same door on the LAN)
  var activeSkin = null;
  function rememberSkin(s) { if (s && s.code) activeSkin = s; }
  function noteProfile(d) {
    if (d && d.profile && window.__dsc && window.__dsc.profile) window.__dsc.profile(d.profile);
  }
  function loadActiveSkin() {
    return fetch(SKIN_HOST + "/skins/active", { cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        noteProfile(d);
        if (d && d.skin) {
          rememberSkin(d.skin);
          // ARS-7: apply the mindset's saved colorway from the server even when this
          // origin has no localStorage pick (the iPad LAN door is not 127.0.0.1).
          if (window.__dsc && window.__dsc.apply) window.__dsc.apply(d.skin);
        }
      })
      .catch(function () {});
  }
  // phxskin / mindset-tint 20261120: a skin with colorways (dsc-load v9 tints) goes out with
  // this mindset's colorway, so every hosted rom wears it (a rom's own pick still wins there).
  function withTint(s) {
    var d = window.__dsc && window.__dsc.tints ? window.__dsc.tints() : null;
    if (!s || !d || d.code !== s.code || !d.list || !d.list.length) return s;
    var o = {}; Object.keys(s).forEach(function (k) { o[k] = s[k]; });
    o.tint = window.__dsc.tint();
    return o;
  }
  // ---------- ARS-241: Option 1 Unified Top Bar, Cartridge Menu & Per-ROM Dress-up ----------
  var helpBookletsCache = [];
  function fetchHelpBooklets() {
    return fetch("/api/help/booklets", { cache: "no-store" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) { if (d && Array.isArray(d.booklets)) helpBookletsCache = d.booklets; return helpBookletsCache; })
      .catch(function () { return helpBookletsCache; });
  }
  fetchHelpBooklets();

  function romSkinKey(w) {
    var code = (w && w.spec && (w.spec.chip || w.spec.id)) || "";
    return "dsc-pick:" + code;
  }
  function getRomSkinOverride(w) {
    try {
      var v = localStorage.getItem(romSkinKey(w)) || "";
      return (v && v !== "system" && v !== "follow") ? v : "";
    } catch (e) { return ""; }
  }
  function skinByCode(code) {
    if (!code) return null;
    var list = skinShelfCache || [];
    for (var i = 0; i < list.length; i++) {
      if (list[i] && list[i].code === code) return list[i];
    }
    if (code === "cc.dex") return { code: "cc.dex", name: "DEX_DARK", label: "Orbital Obsidian", scheme: "dark", preview: ["#0E1015", "#DFB460"], v: 1 };
    if (code === "cc.dxl") return { code: "cc.dxl", name: "DEX_LIGHT", label: "Solar Alabaster", scheme: "light", preview: ["#FAF7F0", "#9E7830"], v: 1 };
    if (code === "cc.vos") return { code: "cc.vos", name: "VOSS", label: "VOSS", scheme: "light", preview: ["#FDFBF5", "#E45735"], v: 1 };
    return { code: code, name: code, label: code, scheme: "dark", v: 1 };
  }
  function effectiveSkinForWin(w) {
    var ov = getRomSkinOverride(w);
    if (ov) return { skin: skinByCode(ov), override: true };
    var base = activeSkin || paintedSkin();
    return { skin: base ? withTint(base) : null, override: false };
  }
  function paintWinBarSkin(w) {
    if (!w || !w.el) return;
    var ov = getRomSkinOverride(w);
    var eff = effectiveSkinForWin(w);
    var skin = eff.skin;
    if (ov && skin) {
      w.el.setAttribute("data-win-skin", skin.code);
      w.el.setAttribute("data-win-scheme", skin.scheme === "light" ? "light" : "dark");
    } else {
      w.el.removeAttribute("data-win-skin");
      w.el.removeAttribute("data-win-scheme");
    }
    var cartBtn = $(".rw-cart-btn", w.el);
    if (cartBtn) {
      var im = $("img[data-bm-icon]", cartBtn);
      if (im) {
        var tone = (ov && skin) ? (skin.scheme === "light" ? "light" : "dark") : bmIconTone();
        var want = "assets/icons/" + tone + "/" + im.getAttribute("data-bm-icon") + "_" + (im.getAttribute("data-bm-size") || "48") + ".png";
        if (im.getAttribute("src") !== want) im.setAttribute("src", want);
      }
    }
  }
  function setRomSkinOverride(w, code) {
    try {
      if (!code || code === "system") localStorage.removeItem(romSkinKey(w));
      else localStorage.setItem(romSkinKey(w), code);
    } catch (e) {}
    tellSkin(w);
    var sk = code && code !== "system" ? skinByCode(code) : null;
    logAct(winName(w) + " dressed in " + (code && code !== "system" ? ((sk && (sk.label || sk.name)) || code) : "the Rosewood OS skin"), winName(w));
  }
  function matchHelpBooklet(w) {
    if (!w) return "";
    var title = String(w.displayTitle || (w.spec && w.spec.title) || "").trim().toLowerCase();
    for (var i = 0; i < helpBookletsCache.length; i++) {
      if (String(helpBookletsCache[i]).trim().toLowerCase() === title) return helpBookletsCache[i];
    }
    return "";
  }
  function openHelpBookletFor(bookletName) {
    if (!bookletName) return;
    var fcTile = null;
    for (var i = 0; i < tiles.length; i++) {
      var t = tiles[i];
      if (!t) continue;
      var cid = String(t.chip_code || t.sku || t.id || "").toLowerCase();
      var nm = String(t.name || "").toLowerCase();
      if (cid === "cc.tfc" || cid.indexOf("file-cabinet") >= 0 || cid === "filecab" || nm === "filecab") {
        fcTile = t; break;
      }
    }
    if (!fcTile) return;
    var existing = wins[fcTile.id];
    if (existing) {
      existing.el.hidden = false;
      front(existing);
      seekWin(existing);
      tell(existing, { t: "open-help-booklet", booklet: bookletName });
      return;
    }
    openRom(fcTile.id);
    var tries = 0;
    var iv = setInterval(function () {
      var fw = wins[fcTile.id];
      if (fw && fw.frame && !fw.el.classList.contains("is-cold")) {
        clearInterval(iv);
        tell(fw, { t: "open-help-booklet", booklet: bookletName });
      } else if (++tries > 40) {
        clearInterval(iv);
      }
    }, 150);
  }

  var rwCartMenuEl = null;
  var rwCartSubEl = null;
  var rwCartAnchorBtn = null;
  function closeCartridgeMenu() {
    if (rwCartMenuEl) { rwCartMenuEl.remove(); rwCartMenuEl = null; }
    if (rwCartSubEl) { rwCartSubEl.remove(); rwCartSubEl = null; }
    if (rwCartAnchorBtn) { rwCartAnchorBtn.setAttribute("aria-expanded", "false"); rwCartAnchorBtn = null; }
  }
  document.addEventListener("pointerdown", function (e) {
    if (!rwCartMenuEl) return;
    var t = e.target;
    if ((rwCartMenuEl && rwCartMenuEl.contains(t)) || (rwCartSubEl && rwCartSubEl.contains(t)) || (rwCartAnchorBtn && rwCartAnchorBtn.contains(t))) return;
    closeCartridgeMenu();
  }, true);
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && rwCartMenuEl) { e.stopPropagation(); closeCartridgeMenu(); }
  });

  function skinSwatches(s) {
    if (s && Array.isArray(s.preview) && s.preview.length >= 2) return [s.preview[0], s.preview[1]];
    if (s && s.code === "cc.dex") return ["#0E1015", "#DFB460"];
    if (s && s.code === "cc.dxl") return ["#FAF7F0", "#9E7830"];
    if (s && s.code === "cc.vos") return ["#EFE9DB", "#E45735"];
    return [s && s.scheme === "light" ? "#F5F2EB" : "#181C24", "#DFB460"];
  }
  function openCartridgeMenu(w, btn) {
    if (rwCartAnchorBtn === btn && rwCartMenuEl) { closeCartridgeMenu(); return; }
    closeCartridgeMenu();
    front(w);
    rwCartAnchorBtn = btn;
    btn.setAttribute("aria-expanded", "true");
    var rect = btn.getBoundingClientRect();
    var menu = document.createElement("div");
    menu.setAttribute("data-dsc-role", "menu");
    menu.setAttribute("role", "menu");
    menu.setAttribute("aria-label", (w.displayTitle || "ROM") + " menu");
    menu.style.left = Math.max(8, Math.min(window.innerWidth - 220, rect.left)) + "px";
    menu.style.top = Math.max(8, Math.min(window.innerHeight - 160, rect.bottom + 6)) + "px";

    var dressBtn = document.createElement("button");
    dressBtn.type = "button";
    dressBtn.className = "rw-menu-item";
    dressBtn.setAttribute("role", "menuitem");
    dressBtn.setAttribute("aria-haspopup", "menu");
    dressBtn.innerHTML = '<span class="rw-menu-ico" aria-hidden="true">&#9680;</span><span>Dress-up…</span><span class="rw-menu-arrow" aria-hidden="true">&#9656;</span>';
    menu.appendChild(dressBtn);

    var booklet = matchHelpBooklet(w);
    var helpBtn = document.createElement("button");
    helpBtn.type = "button";
    helpBtn.className = "rw-menu-item";
    helpBtn.setAttribute("role", "menuitem");
    helpBtn.innerHTML = '<span class="rw-menu-ico" aria-hidden="true">&#128214;</span><span>Open Help booklet</span>';
    if (!booklet) {
      helpBtn.disabled = true;
      helpBtn.hidden = true;
    } else {
      helpBtn.addEventListener("click", function () {
        closeCartridgeMenu();
        openHelpBookletFor(booklet);
      });
    }
    menu.appendChild(helpBtn);

    var sep = document.createElement("div");
    sep.className = "rw-menu-sep";
    menu.appendChild(sep);

    var rstBtn = document.createElement("button");
    rstBtn.type = "button";
    rstBtn.className = "rw-menu-item";
    rstBtn.setAttribute("role", "menuitem");
    rstBtn.innerHTML = '<span class="rw-menu-ico" aria-hidden="true">&#8635;</span><span>Restart ROM</span>';
    rstBtn.addEventListener("click", function () {
      closeCartridgeMenu();
      restartWin(w);
    });
    menu.appendChild(rstBtn);

    function openDressSub() {
      if (rwCartSubEl) { rwCartSubEl.remove(); rwCartSubEl = null; }
      dressBtn.classList.add("is-open");
      var sub = document.createElement("div");
      sub.setAttribute("data-dsc-role", "menu");
      sub.setAttribute("role", "menu");
      sub.setAttribute("aria-label", "Per-ROM Theme");
      var mRect = menu.getBoundingClientRect();
      var left = mRect.right + 6;
      if (left + 225 > window.innerWidth - 8) left = Math.max(8, mRect.left - 226);
      sub.style.left = left + "px";
      sub.style.top = Math.max(8, Math.min(window.innerHeight - 280, mRect.top)) + "px";
      sub.style.minWidth = "216px";

      var head = document.createElement("div");
      head.className = "rw-menu-head";
      head.textContent = "Per-ROM Theme";
      sub.appendChild(head);

      var curOv = getRomSkinOverride(w);
      var follow = document.createElement("button");
      follow.type = "button";
      follow.className = "rw-menu-item" + (!curOv ? " is-selected" : "");
      follow.setAttribute("role", "menuitemradio");
      follow.setAttribute("aria-checked", !curOv ? "true" : "false");
      follow.setAttribute("data-skin-pick", "system");
      follow.innerHTML = '<span class="rw-menu-ico" aria-hidden="true">' + (!curOv ? "&#10003;" : "") + '</span><span>Follow Rosewood OS</span>';
      follow.addEventListener("click", function () {
        setRomSkinOverride(w, "");
        closeCartridgeMenu();
      });
      sub.appendChild(follow);

      var sSep = document.createElement("div");
      sSep.className = "rw-menu-sep";
      sub.appendChild(sSep);

      var skins = (skinShelfCache && skinShelfCache.length) ? skinShelfCache : [skinByCode("cc.dex"), skinByCode("cc.dxl"), skinByCode("cc.vos")];
      skins.forEach(function (s) {
        if (!s || !s.code) return;
        var sw = skinSwatches(s);
        var item = document.createElement("button");
        item.type = "button";
        item.className = "rw-menu-item" + (curOv === s.code ? " is-selected" : "");
        item.setAttribute("role", "menuitemradio");
        item.setAttribute("aria-checked", curOv === s.code ? "true" : "false");
        item.setAttribute("data-skin-pick", s.code);
        var swPair = document.createElement("span");
        swPair.className = "rw-swatch-pair";
        swPair.setAttribute("aria-hidden", "true");
        var d0 = document.createElement("span"); d0.className = "rw-swatch-dot"; d0.style.background = sw[0];
        var d1 = document.createElement("span"); d1.className = "rw-swatch-dot"; d1.style.background = sw[1];
        swPair.appendChild(d0); swPair.appendChild(d1);
        var lab = document.createElement("span");
        lab.textContent = String(s.label || s.name || s.code);
        item.appendChild(swPair);
        item.appendChild(lab);
        if (curOv === s.code) {
          var ck = document.createElement("span");
          ck.className = "rw-menu-arrow";
          ck.setAttribute("aria-hidden", "true");
          ck.textContent = "\u2713";
          item.appendChild(ck);
        }
        item.addEventListener("click", function () {
          setRomSkinOverride(w, s.code);
          closeCartridgeMenu();
        });
        sub.appendChild(item);
      });

      document.body.appendChild(sub);
      rwCartSubEl = sub;
    }

    dressBtn.addEventListener("mouseenter", openDressSub);
    dressBtn.addEventListener("click", function (e) {
      e.stopPropagation();
      if (rwCartSubEl && dressBtn.__pinned) { rwCartSubEl.remove(); rwCartSubEl = null; dressBtn.classList.remove("is-open"); dressBtn.__pinned = false; return; }
      openDressSub(); dressBtn.__pinned = true;
    });

    document.body.appendChild(menu);
    rwCartMenuEl = menu;
    fetchHelpBooklets().then(function () {
      if (!rwCartMenuEl || rwCartMenuEl !== menu) return;
      var bk = matchHelpBooklet(w);
      if (bk && helpBtn.disabled) {
        helpBtn.disabled = false;
        helpBtn.hidden = false;
        helpBtn.addEventListener("click", function () { closeCartridgeMenu(); openHelpBookletFor(bk); });
      }
    });
  }

  function wireRwWinBar(w, el) {
    var bar = $(".rw-win-bar", el);
    if (!bar) return;
    var titleEl = $(".rw-win-title", bar);
    if (titleEl) titleEl.textContent = w.displayTitle || w.spec.title || w.spec.id;
    var cartBtn = $(".rw-cart-btn", bar);
    if (cartBtn) {
      var tile = bootTile(w);
      var img = bmIconImg(tile, 48, "rw-cart-ico");
      if (img) cartBtn.appendChild(img);
      else if (window.RomCartArt && window.RomCartArt.renderCartridgeSvg) {
        cartBtn.innerHTML = window.RomCartArt.renderCartridgeSvg(
          { id: tile.id || w.spec.id, name: w.displayTitle || w.spec.id },
          "rwcart-" + String(w.spec.id).replace(/[^a-zA-Z0-9_-]/g, ""),
          { mini: true }
        );
      } else {
        cartBtn.textContent = bmMono(w.displayTitle || w.spec.id);
      }
      cartBtn.addEventListener("click", function (e) {
        e.stopPropagation();
        e.preventDefault();
        openCartridgeMenu(w, cartBtn);
      });
    }
    var minB = $('.rw-win-ctrl[data-act="min"]', bar);
    var maxB = $('.rw-win-ctrl[data-act="max"]', bar);
    var clsB = $('.rw-win-ctrl[data-act="close"]', bar);
    if (minB) minB.addEventListener("click", function (e) { e.stopPropagation(); minimize(w); });
    if (maxB) maxB.addEventListener("click", function (e) { e.stopPropagation(); toggleMax(w); });
    if (clsB) clsB.addEventListener("click", function (e) { e.stopPropagation(); requestCloseWin(w); });

    bar.addEventListener("dblclick", function (e) {
      if (e.target.closest && e.target.closest("button")) return;
      e.preventDefault();
      toggleMax(w);
    });
    bar.addEventListener("contextmenu", function (e) {
      e.preventDefault(); e.stopPropagation();
      front(w);
      showWinMenu(w, e.clientX, e.clientY);
    });
    bar.addEventListener("pointerdown", function (e) {
      if (e.button !== 0 || w.max) return;
      if (e.target.closest && e.target.closest("button")) return;
      e.preventDefault();
      try { bar.setPointerCapture(e.pointerId); } catch (err) {}
      front(w);
      shieldOthers(true, w);
      var sx = e.clientX, sy = e.clientY, ox = w.x, oy = w.y;
      function mv(ev) {
        w.x = ox + (ev.clientX - sx) / view.z;
        w.y = oy + (ev.clientY - sy) / view.z;
        place(w);
      }
      function up() {
        bar.removeEventListener("pointermove", mv);
        bar.removeEventListener("pointerup", up);
        bar.removeEventListener("pointercancel", up);
        shieldOthers(false);
        remember();
      }
      bar.addEventListener("pointermove", mv);
      bar.addEventListener("pointerup", up);
      bar.addEventListener("pointercancel", up);
    });
    paintWinBarSkin(w);
  }

  function tellSkin(w) {
    var go = function () {
      var eff = effectiveSkinForWin(w);
      paintWinBarSkin(w);
      if (eff.skin) tell(w, { t: "skin", skin: eff.skin, override: eff.override });
    };
    if (activeSkin || getRomSkinOverride(w)) { go(); return; }
    loadActiveSkin().then(go);
  }
  // DBX_MINDSET 20261120: tell a seated rom the current mindset id (DATBOX uses this to restore its view).
  function withMindset(url) {
    if (!activeMindset) return url;
    try {
      var u = new URL(url, location.href);
      u.searchParams.set("mindset", activeMindset);
      return u.href;
    } catch (e) { return url; }
  }
  function tellMindset(w) {
    if (activeMindset) tell(w, { t: "mindset", id: activeMindset });
  }
  function tellAllMindsets(id) {
    id = String(id || "").trim();
    if (!id) return;
    activeMindset = id;
    Object.keys(wins).forEach(function (k) { tellMindset(wins[k]); });
  }
  function tellAllSkins(skin) {
    if (!skin) return;
    activeSkin = skin;
    skin = withTint(skin);
    Object.keys(wins).forEach(function (k) { tellSkin(wins[k]); });
    if (cabFrame && cab.url) {
      if (frameCanReceive(cabFrame)) { try { cabFrame.contentWindow.postMessage({ desk: "cc.srf", t: "skin", skin: skin }, originOf(cab.url)); } catch (e) {} }
    }
  }
  // livesheet: a sheet editor (mira.dsc) saved a skin file and told the launcher (POST /skins/reload).
  // The launcher's counter comes through the /skins/ relay; when it moves, the desk and every hosted
  // window re-read their sheets in place (dsc-load reloadSheets: no repaint, no reload, no flash).
  function reloadAllSheets() {
    if (window.__dsc && window.__dsc.reloadSheets) window.__dsc.reloadSheets();
    Object.keys(wins).forEach(function (k) { tell(wins[k], { t: "sheets" }); });
    if (cabFrame && cab.url) {
      if (frameCanReceive(cabFrame)) { try { cabFrame.contentWindow.postMessage({ desk: "cc.srf", t: "sheets" }, originOf(cab.url)); } catch (e) {} }
    }
  }
  var sheetRev = null, sheetRevSkip = 0;
  function pollSheetRev() {
    if (document.visibilityState === "hidden") return;
    if (sheetRevSkip > 0) { sheetRevSkip -= 1; return; }
    fetch(SKIN_HOST + "/skins/rev", { cache: "no-store" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        if (!d || d.rev == null) { sheetRevSkip = 14; return; } // launcher not answering yet: ask again in ~15 s
        var moved = sheetRev !== null && sheetRev !== d.rev;
        sheetRev = d.rev;
        if (moved) reloadAllSheets();
      })
      .catch(function () { sheetRevSkip = 14; });
  }
  pollSheetRev();
  setInterval(pollSheetRev, 1000);
  loadActiveSkin();
  if (cabFrame) cabFrame.addEventListener("load", function () {
    if (!activeSkin) return;
    tellCabSkin(paintedSkin() || activeSkin);
  });
  // sideCAB skin sync: every desk skin paint (Light/Dark toggle, Skins > Use, dsc-load repaint,
  // another tab) reaches the docked CAB, even when the paint did not go through useSkin().
  var skinShelfCache = null;
  function tellCabSkin(skin) {
    if (!skin || !cabFrame || !cab.url || !cabFrame.contentWindow) return;
    if (frameCanReceive(cabFrame)) { try { cabFrame.contentWindow.postMessage({ desk: "cc.srf", t: "skin", skin: withTint(skin) }, originOf(cabFrame.src || cab.url)); } catch (e) {} }
  }
  function paintedSkin() {
    var code = document.documentElement.getAttribute("data-dsc-skin");
    if (!code) return null;
    if (activeSkin && activeSkin.code === code) return activeSkin;
    var hit = (skinShelfCache || []).filter(function (s) { return s.code === code; })[0];
    if (hit) return hit;
    var scheme = document.documentElement.getAttribute("data-scheme");
    return { code: code, name: document.documentElement.getAttribute("data-theme") || code, scheme: scheme === "light" ? "light" : "dark", v: 1 };
  }
  function syncCabSkin() {
    var skin = paintedSkin();
    if (!skin) return;
    if (!activeSkin || activeSkin.code !== skin.code) rememberSkin(skin);
    tellCabSkin(skin);
    var pw = wins[CAB_POP];
    if (pw) tell(pw, { t: "skin", skin: withTint(skin) });
  }
  function readSkinShelf() {
    return fetch(SKIN_HOST + "/skins/list", { cache: "no-store" }).then(function (r) { return r.json(); })
      .then(function (d) { skinShelfCache = d.skins || []; }).catch(function () {});
  }
  document.addEventListener("dsc:change", function () {
    var code = document.documentElement.getAttribute("data-dsc-skin");
    if (code && (!activeSkin || activeSkin.code !== code) && !(skinShelfCache || []).some(function (s) { return s.code === code; })) {
      readSkinShelf().then(syncCabSkin);
      return;
    }
    syncCabSkin();
  });
  try {
    new MutationObserver(function () { syncCabSkin(); syncSkinToggle(); }).observe(document.documentElement, { attributes: true, attributeFilter: ["data-dsc-skin"] });
  } catch (e) {}
  readSkinShelf();
  // a new colorway on the desk (Skins dialog, Theme menu, another desk tab) reaches every window
  // and is saved for this mindset only (data/tints.json via /skins/tint).
  var lastPostedTint = "";
  document.addEventListener("dsc:tint", function (ev) {
    if (activeSkin) tellAllSkins(activeSkin);
    if ($("#skins") && $("#skins").open) paintSkins(true);
    var d = ev.detail || {};
    // ARS-7: only a user pick is written. A paint that defaulted to the skin's first
    // colorway (green) must not overwrite the mindset record in data/tints.json.
    if (!d.picked || !d.code || !d.tint) return;
    var key = (d.code || "") + ":" + (d.tint || "");
    if (key === lastPostedTint) return;
    lastPostedTint = key;
    skinPost("/skins/tint", { code: d.code, tint: d.tint }).catch(function () { lastPostedTint = ""; });
  });
  function skinPost(path, body) {
    // text/plain keeps it a simple cross-port request (the launcher reads the JSON body either way)
    return fetch(SKIN_HOST + path, { method: "POST", headers: { "Content-Type": "text/plain" }, body: JSON.stringify(body) })
      .then(function (r) { return r.json(); });
  }
  // Use = save, re-skin the desk, then tell every hosted rom (desk-embed.js passes it to dsc-load.js).
  // Skins modal shelves: Core / Installed (Orbital Obsidian, Solar Alabaster + local skins) and Community Skins (VOSS).
  var skinTab = "core";
  var skinShelf = null;
  var COMMUNITY_SKINS = { "cc.vos": 1 };
  function skinIsCommunity(s) { return !!(s && COMMUNITY_SKINS[s.code]); }
  function paintSkinTabs() {
    var tabs = $("#skinTabs"); if (!tabs) return;
    Array.prototype.forEach.call(tabs.querySelectorAll("[data-skin-tab]"), function (b) {
      var on = b.getAttribute("data-skin-tab") === skinTab;
      b.classList.toggle("is-on", on);
      b.setAttribute("aria-selected", on ? "true" : "false");
    });
  }
  if ($("#skinTabs")) $("#skinTabs").addEventListener("click", function (e) {
    var b = e.target.closest("[data-skin-tab]"); if (!b) return;
    skinTab = b.getAttribute("data-skin-tab") === "community" ? "community" : "core";
    paintSkinTabs();
    if (skinShelf) renderSkins(skinShelf);
  });
  function paintSkins(keepNote) {
    var note = $("#skinNote");
    if (!keepNote) note.textContent = "";
    var dscBtn = $("#skinOpenDsc");
    if (dscBtn) {
      var hasDsc = function (list) { return (list || []).some(function (x) { return x && (x.id === "mira.dsc" || x.chip_code === "mira.dsc") && x.launchable !== false; }); };
      dscBtn.hidden = !hasDsc(tiles);
      if (!tiles.length) api("/api/tiles").then(function (t) { dscBtn.hidden = !hasDsc(t && t.tiles); }).catch(function () {});
    }
    fetch(SKIN_HOST + "/skins/list", { cache: "no-store" }).then(function (r) { return r.json(); }).then(function (d) {
      if (d.active) rememberSkin(d.active);
      skinShelf = d;
      // Open on the shelf that holds the skin in use.
      if (!keepNote) { skinTab = skinIsCommunity(d.active) ? "community" : "core"; paintSkinTabs(); }
      renderSkins(d);
    }).catch(function () { note.textContent = "Couldn't read the skins shelf."; });
  }
  // Core house skins (Lilah v2): Orbital Obsidian (DEX_DARK) and Solar Alabaster (DEX_LIGHT).
  var CORE_SKINS = { "cc.dex": 1, "cc.dxl": 1 };
  // One-line card blurbs for community skins whose manifest carries no description.
  var SKIN_BLURBS = {
    "cc.vos": "Pocket Ledger & OLFA cutting-mat desk with cream paper."
  };
  function skinSwatch(s, cls) {
    var sw = document.createElement("span"); sw.className = "srf-skin-sw" + (cls ? " " + cls : "");
    sw.setAttribute("aria-hidden", "true");
    (s.preview || []).forEach(function (c) {
      var b = document.createElement("i"); b.style.background = c; sw.appendChild(b);
    });
    return sw;
  }
  function skinUseButton(d, s) {
    var on = !!(d.active && d.active.code === s.code);
    var use = document.createElement("button"); use.type = "button";
    if (s.installed === false && !on) {
      use.className = "srf-keep";
      use.textContent = "Get";
      use.disabled = true;
      use.hidden = true;
      use.style.display = "none";
      return use;
    }
    use.className = on ? "srf-keep" : "srf-ghost";
    use.textContent = on ? "In use" : "Use";
    use.addEventListener("click", function () { useSkin(s.code); });
    return use;
  }
  function skinBadge(text, core) {
    var b = document.createElement("span");
    b.className = "srf-skin-badge" + (core ? " is-core" : "");
    b.textContent = text;
    return b;
  }
  // Live mini desktop drawn from the skin's own preview palette:
  // [desk, window/paper, accent, soft, ink]. A manifest preview image wins when present.
  function skinMiniPreview(s) {
    var mini = document.createElement("span");
    mini.className = "srf-skin-mini";
    mini.setAttribute("aria-hidden", "true");
    var img = s.previewImage || s.preview_image || s.thumbnail || s.thumb || "";
    if (typeof img === "string" && img) {
      var im = document.createElement("img"); im.src = img; im.alt = "";
      mini.appendChild(im);
      return mini;
    }
    var p = s.preview || [];
    var desk = p[0] || "#888", win = p[1] || "#fff", accent = p[2] || "#c63", soft = p[3] || win, ink = p[4] || "#111";
    mini.style.setProperty("--mini-desk", desk);
    mini.style.setProperty("--mini-win", win);
    mini.style.setProperty("--mini-bar", soft);
    mini.style.setProperty("--mini-accent", accent);
    mini.style.setProperty("--mini-ink", ink);
    mini.style.setProperty("--mini-task", desk);
    mini.style.setProperty("--mini-task-ink", ink);
    var w = document.createElement("span"); w.className = "srf-skin-mini-win";
    var bar = document.createElement("span"); bar.className = "srf-skin-mini-bar";
    for (var i = 0; i < 3; i++) bar.appendChild(document.createElement("i"));
    var lines = document.createElement("span"); lines.className = "srf-skin-mini-lines";
    for (var j = 0; j < 3; j++) lines.appendChild(document.createElement("b"));
    var btn = document.createElement("span"); btn.className = "srf-skin-mini-btn";
    w.appendChild(bar); w.appendChild(lines); w.appendChild(btn);
    var task = document.createElement("span"); task.className = "srf-skin-mini-task";
    mini.appendChild(w); mini.appendChild(task);
    return mini;
  }
  function skinRow(d, s) {
    var on = !!(d.active && d.active.code === s.code);
    var row = document.createElement("div");
    row.className = "srf-skin srf-skin-row" + (on ? " is-on" : "");
    row.setAttribute("data-skin-code", s.code);
    row.dataset.tip = s.code + (s.builtin ? " · built in" : "");
    var nm = document.createElement("span"); nm.className = "srf-skin-name";
    nm.textContent = s.label || s.name;
    var core = !!CORE_SKINS[s.code];
    row.appendChild(skinSwatch(s));
    row.appendChild(nm);
    row.appendChild(skinBadge(core ? "Core" : "Installed", core));
    row.appendChild(skinUseButton(d, s));
    return row;
  }
  function skinCard(d, s) {
    var on = !!(d.active && d.active.code === s.code);
    var card = document.createElement("div");
    card.className = "srf-skin srf-skin-card" + (on ? " is-on" : "");
    card.setAttribute("data-skin-code", s.code);
    var body = document.createElement("div"); body.className = "srf-skin-card-body";
    var head = document.createElement("div"); head.className = "srf-skin-card-head";
    var nm = document.createElement("span"); nm.className = "srf-skin-card-title";
    nm.textContent = s.label || s.name;
    head.appendChild(nm);
    head.appendChild(skinBadge(s.installed === false ? "Available" : "Community", false));
    if (s.builtin) head.appendChild(skinBadge("Built in", false));
    var desc = document.createElement("div"); desc.className = "srf-skin-card-desc";
    desc.textContent = s.description || s.set || SKIN_BLURBS[s.code] || ((s.scheme === "dark" ? "Dark" : "Light") + " community skin.");
    desc.dataset.tip = desc.textContent;
    var meta = document.createElement("div"); meta.className = "srf-skin-card-meta";
    meta.appendChild(skinSwatch(s));
    var ver = document.createElement("span"); ver.className = "srf-skin-card-ver";
    ver.textContent = s.code + (s.v ? " · v" + s.v : "");
    meta.appendChild(ver);
    body.appendChild(head); body.appendChild(desc); body.appendChild(meta);
    var act = document.createElement("div"); act.className = "srf-skin-card-act";
    act.appendChild(skinUseButton(d, s));
    card.appendChild(skinMiniPreview(s)); card.appendChild(body); card.appendChild(act);
    return card;
  }
  function renderSkins(d) {
    var list = $("#skinList");
    list.textContent = "";
    var community = skinTab === "community";
    list.classList.toggle("is-cards", community);
    var shown = (d.skins || []).filter(function (s) { return skinIsCommunity(s) === community; });
    if (!shown.length) {
      var empty = document.createElement("p");
      empty.className = "srf-skin-empty";
      empty.textContent = community ? "No community skins yet." : "No skins installed.";
      list.appendChild(empty);
    }
    shown.forEach(function (s) {
        list.appendChild(community ? skinCard(d, s) : skinRow(d, s));
        if (d.active && d.active.code === s.code) tintRow(list, s);
      });
  }
  // the colorways of the skin in use (PHOSPHOR: green / red / amber / blue), saved for this mindset only
  function tintRow(list, s) {
    var d = window.__dsc && window.__dsc.tints ? window.__dsc.tints() : null;
    // ARS-7: if computed-style detection has not landed yet, the skin card from
    // /skins/list (declared colorways) is enough to draw the picker.
    if ((!d || !d.list || !d.list.length || d.code !== s.code) && s && s.tints && s.tints.length) {
      d = { code: s.code, list: s.tints, label: s.tintLabel || (d && d.label) || "Colorway" };
    }
    if (!d || d.code !== s.code || !d.list || !d.list.length) return;
    var cur = window.__dsc.tint();
    var row = document.createElement("div");
    row.className = "srf-skin srf-skin-tints";
    var nm = document.createElement("span"); nm.className = "srf-skin-name";
    nm.textContent = d.label || "Colorway";
    var cd = document.createElement("small"); cd.textContent = "this mindset \u00b7 other mindsets keep theirs";
    nm.appendChild(cd);
    row.appendChild(nm);
    d.list.forEach(function (t) {
      var b = document.createElement("button"); b.type = "button";
      b.className = t === cur ? "srf-keep" : "srf-ghost";
      b.textContent = t.charAt(0).toUpperCase() + t.slice(1);
      b.setAttribute("data-tint", t);
      b.addEventListener("click", function () { window.__dsc.tint(t); });
      row.appendChild(b);
    });
    list.appendChild(row);
  }

  // mindset-tint 20261120: the old shared localStorage key (dsc-tint:<skin>) painted every
  // mindset the same color. Copy today's color onto each existing mindset, then drop the
  // shared key so later picks stay per-mindset (dsc-tint:<profile>:<skin> plus data/tints.json).
  function legacyTintMap() {
    var out = {};
    try {
      for (var i = 0; i < localStorage.length; i++) {
        var k = localStorage.key(i) || "";
        var m = /^dsc-tint:([^:]+)$/.exec(k);
        if (!m) continue;
        var t = localStorage.getItem(k) || "";
        if (/^[a-z0-9-]{1,24}$/.test(t)) out[m[1]] = t;
      }
    } catch (e) {}
    return out;
  }
  function seedLocalTints(ids, legacy) {
    (ids || []).forEach(function (pid) {
      if (!pid) return;
      Object.keys(legacy).forEach(function (code) {
        var key = "dsc-tint:" + pid + ":" + code;
        try { if (!localStorage.getItem(key)) localStorage.setItem(key, legacy[code]); } catch (e) {}
      });
    });
    Object.keys(legacy).forEach(function (code) {
      try { localStorage.removeItem("dsc-tint:" + code); } catch (e) {}
    });
  }
  function migrateDeskTints() {
    var legacy = legacyTintMap();
    fetch("/api/profile", { cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(function (info) {
        if (!info || !info.accounts) return;
        if (info.profile && window.__dsc && window.__dsc.profile) window.__dsc.profile(info.profile);
        var ids = [];
        function add(pid) { if (pid && ids.indexOf(pid) < 0) ids.push(pid); }
        add(info.profile);
        (info.profiles || []).forEach(function (p) { add(p && p.id); });
        seedLocalTints(ids, legacy);
        var go = function () {
          return loadActiveSkin().then(function () {
            if (activeSkin && window.__dsc) window.__dsc.apply(withTint(activeSkin));
            if (activeSkin) tellAllSkins(activeSkin);
          });
        };
        if (!Object.keys(legacy).length) return go();
        return skinPost("/skins/tint/migrate", { tints: legacy }).then(go, go);
      })
      .catch(function () {});
  }
  migrateDeskTints();
  function useSkin(code) {
    skinPost("/skins/active", { code: code })
      .then(function (d) {
        if (!d.ok) { $("#skinNote").textContent = d.error || "Couldn't switch skins."; return; }
        rememberSkin(d.skin);
        logAct("Desk dressed in " + ((d.skin && (d.skin.label || d.skin.name || d.skin.code)) || code), "Skins");
        if (window.__dsc) window.__dsc.apply(d.skin);
        tellAllSkins(d.skin);
        paintSkins();
      })
      .catch(function () { $("#skinNote").textContent = "Couldn't switch skins."; });
  }

  // Open miraDSC (mira.dsc) through the desk's normal ROM launch; say so plainly if it is not installed.
  if ($("#skinOpenDsc")) $("#skinOpenDsc").addEventListener("click", function () {
    var note = $("#skinNote");
    var missing = function () {
      note.textContent = "miraDSC is not installed on this desk.";
      say("miraDSC is not installed on this desk.");
    };
    // Check the desk's rom list first, so a missing miraDSC never makes a failed /api/open request.
    api("/api/tiles").then(function (t) {
      var has = ((t && t.tiles) || []).some(function (x) { return x && (x.id === "mira.dsc" || x.chip_code === "mira.dsc") && x.launchable !== false; });
      if (!has) { missing(); return; }
      return api("/api/open", { id: "mira.dsc" }).then(function (j) {
      if (!j || !j.ok) { missing(); return; }
      var dlg = $("#skins"); if (dlg.open) dlg.close();
      if (j.external) { say(j.focused ? "" : j.title + " opening in its own window…"); ext[j.id || "mira.dsc"] = true; drawDock(); setTimeout(pollExt, 4000); return; }
      note.textContent = "";
      say(""); spawnWindow(j);
      });
    }).catch(function () {
      note.textContent = "Couldn't reach miraDSC.";
    });
  });

  $("#skinInstall").addEventListener("click", function () {
    var host = pywebview(), note = $("#skinNote");
    var got = host && host.pick_skin ? Promise.resolve(host.pick_skin()).catch(function () { return ""; }) : Promise.resolve("");
    got.then(function (p) {
      return (p && String(p).trim()) || askFor("Install a .dsc skin", "the full path to a .dsc skin file");
    }).then(function (p) {
      if (!p) return;
      note.textContent = "installing\u2026";
      return skinPost("/skins/install", { path: p }).then(function (j) {
        note.textContent = j.ok ? (j.message || "installed") : (j.error || "not installed");
        if (j.ok) paintSkins(true);
      });
    }).catch(function () { note.textContent = "Couldn't reach the launcher."; });
  });

  window.ROM_SURFACE = { open: openRom, pins: function () { return pins.slice(); }, view: function () { return view; }, reset: resetView,
    win: function (id) { var w = wins[id]; return w && { x: w.x, y: w.y, w: w.w, h: w.h, wz: w.wz, max: !!w.max, taken: taken === w }; },
    setWz: function (id, z) { if (wins[id]) setWz(wins[id], z); },
    centered: function (id) { return !!wins[id] && isCentered(wins[id]); } };

  // Rosewood Store v2 host bridge: keeps legacy capabilities (Load cart, Dev folder, Open, Uninstall).
  window.RosewoodDesk = {
    openRom: function (id) { openRom(id); },
    roms: function () { return tiles.filter(function (t) { return t && t.launchable !== false; }).map(function (t) { return { id: t.id, label: bmDisplayName(t) || t.name || t.id }; }); },
    useSkin: function (code) { useSkin(code); },
    skins: function () {
      return fetch(SKIN_HOST + "/skins/list", { cache: "no-store" }).then(function (r) { return r.json(); }).then(function (d) {
        var cur = document.documentElement.getAttribute("data-dsc-skin") || (d.active && d.active.code);
        return (d.skins || []).filter(function (s) { return s && s.code && s.installed !== false; }).map(function (s) {
          return { code: s.code, name: s.name, label: s.code === "cc.dex" ? "Orbital Obsidian" : s.code === "cc.dxl" ? "Solar Alabaster" : String(s.label || s.name || s.code), on: s.code === cur };
        });
      }).catch(function () { return []; });
    },
    papers: function () {
      var w = frontWin();
      var open = Object.keys(wins).map(function (k) { return winName(wins[k]); });
      var lines = ["papers please · " + (w ? winName(w) : "desk")];
      if (w) {
        lines.push("  rom      " + (w.spec.chip || w.spec.id));
        if (cabActive[w.spec.id]) lines.push("  file     " + cabActive[w.spec.id]);
        lines.push("  window   " + Math.round(w.w) + "×" + Math.round(w.h));
      }
      var sc = document.documentElement.getAttribute("data-dsc-skin") || "";
      var sk = skinByCode(sc);
      lines.push("  skin     " + (sc === "cc.dex" ? "Orbital Obsidian" : sc === "cc.dxl" ? "Solar Alabaster" : ((sk && (sk.label || sk.name)) || sc || "—")));
      lines.push("  open     " + (open.length ? open.join(", ") : "nothing"));
      return lines;
    }
  };
  window.RosewoodHost = {
    openRom: function (id) { if (typeof openRom === "function") openRom(id); },
    nextZ: function () { topZ = Math.min(8999, topZ + 1); return topZ; },
    refreshTiles: function () {
      if (typeof loadTiles !== "function") return Promise.resolve();
      return loadTiles().then(function () { if (typeof paintDockList === "function") paintDockList(); }, function () {});
    },
    installFile: function () { return pickThen("rom", "Load a .rom cart", "/api/install").then(function () { return loadTiles(); }); },
    linkFolder: function () { return pickThen("dev", "Point at a dev folder", "/api/link").then(function () { return loadTiles(); }); },
    askUninstall: function (rom, desk) { askUninstall(rom, desk); }
  };

  // ---------- Cartridge ROM Store ----------
  // Store shelf filter: "All" plus the 7 Start Menu shelves, same shelf resolver (bmShelf).
  var storeShelf = "All";
  var storeRoms = [];
  var STORE_TABS = ["All"].concat(BM_SHELVES.filter(function (s) { return s.key !== "other"; }).map(function (s) { return s.name; }));
  function storeRomShelf(rom) {
    return bmShelf({ id: rom.tile_id || rom.id, chip_code: rom.id, category: rom.category });
  }
  function paintStoreTabs() {
    var tabsEl = $("#storeTabs");
    if (!tabsEl) return;
    tabsEl.innerHTML = "";
    STORE_TABS.forEach(function (name) {
      var n = name === "All" ? storeRoms.length : storeRoms.filter(function (r) { return storeRomShelf(r) === name; }).length;
      var b = document.createElement("button");
      b.type = "button";
      b.className = "srf-store-tab" + (name === storeShelf ? " is-active" : "");
      b.setAttribute("role", "tab");
      b.setAttribute("aria-selected", name === storeShelf ? "true" : "false");
      b.setAttribute("data-shelf", name);
      b.appendChild(document.createTextNode(name));
      var c = document.createElement("span");
      c.className = "srf-store-tab-count";
      c.textContent = String(n);
      b.appendChild(c);
      b.addEventListener("click", function () {
        storeShelf = name;
        paintStoreTabs();
        renderStoreList();
      });
      tabsEl.appendChild(b);
    });
  }
  function openStore(shelf) {
    if (window.RosewoodStore && typeof window.RosewoodStore.open === "function") { window.RosewoodStore.open(shelf); return; }
    var dlg = $("#romStore");
    if (!dlg) return;
    storeShelf = (typeof shelf === "string" && STORE_TABS.indexOf(shelf) >= 0) ? shelf : "All";
    paintStore(false);
    osUpdateStatus(false);
    if (!dlg.open) dlg.showModal();
  }
  function paintStore(fresh) {
    var listEl = $("#storeList"), noteEl = $("#storeNote"), libEl = $("#storeLibLabel");
    if (!listEl) return Promise.resolve();
    listEl.innerHTML = "<div class='srf-store-meta'>Loading store catalog...</div>";
    return fetch("/api/store" + (fresh ? "?fresh=1&force=1" : ""), { cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (!d || !d.ok) {
          listEl.innerHTML = "";
          if (noteEl) noteEl.textContent = (d && d.error) || "Store catalog unavailable.";
          return;
        }
        if (libEl) {
          var srcTag = d.source === "live" ? "live" : (d.source || "");
          libEl.textContent = (srcTag ? "· " + srcTag + " " : "") + (d.library_dir ? "· " + d.library_dir : "");
        }
        storeRoms = (d.roms || []).filter(Boolean);
        updateStoreBadge(storeRoms.filter(function (x) { return x && x.status === "update"; }).length);
        paintStoreTabs();
        renderStoreList();
      })
      .catch(function (err) {
        if (noteEl) noteEl.textContent = "Store load error: " + err;
      });
  }
  function renderStoreList() {
    var listEl = $("#storeList"), noteEl = $("#storeNote");
    if (!listEl) return;
    var roms = storeShelf === "All" ? storeRoms : storeRoms.filter(function (r) { return storeRomShelf(r) === storeShelf; });
    listEl.innerHTML = "";
    if (!roms.length) {
      var empty = document.createElement("div");
      empty.className = "srf-store-empty";
      empty.textContent = storeShelf === "All" ? "No cartridges in the Store yet." : "No cartridges in " + storeShelf + " yet.";
      listEl.appendChild(empty);
      return;
    }
    roms.forEach(function (rom) {
          var card = document.createElement("div");
          card.className = "srf-store-card";
          card.setAttribute("data-rom-id", rom.id);

          var head = document.createElement("div");
          head.className = "srf-store-head";
          var storeIco = bmIconImg({ id: rom.tile_id || rom.id, chip_code: rom.id, name: rom.title }, 64, "srf-store-ico");
          if (storeIco) {
            storeIco.setAttribute("data-rom-id", rom.id);
            head.appendChild(storeIco);
            head.classList.add("has-ico");
          }
          var title = document.createElement("span");
          title.className = "srf-store-title";
          title.textContent = rom.title;
          if (rom.category) {
            var cat = document.createElement("span");
            cat.className = "srf-store-cat";
            cat.textContent = rom.category;
            title.appendChild(cat);
          }
          var ver = document.createElement("span");
          ver.className = "srf-store-meta";
          ver.textContent = rom.installed_version
            ? "installed " + rom.installed_version + " · latest " + rom.latest
            : "v" + rom.latest;
          head.appendChild(title);
          head.appendChild(ver);

          var desc = document.createElement("div");
          desc.className = "srf-store-desc";
          desc.textContent = rom.description || rom.repo || rom.id;

          card.appendChild(head);
          card.appendChild(desc);

          if (rom.changelog) {
            var log = document.createElement("div");
            log.className = "srf-store-log";
            log.textContent = rom.changelog;
            card.appendChild(log);
          }

          var foot = document.createElement("div");
          foot.className = "srf-store-foot";

          var badge = document.createElement("span");
          badge.className = "srf-store-badge " + (rom.status === "update" ? "is-update" : rom.status === "installed" ? "is-installed" : "");
          badge.textContent = rom.status === "update" ? "Update available" : rom.status === "installed" ? "Installed" : "Available";
          foot.appendChild(badge);

          var actions = document.createElement("div");
          actions.className = "srf-store-actions";

          if (rom.status === "get" || rom.status === "update") {
            var btn = document.createElement("button");
            btn.type = "button";
            btn.className = "srf-keep";
            btn.textContent = rom.status === "update" ? "Update" : "Get";
            btn.addEventListener("click", function () {
              btn.disabled = true;
              if (noteEl) noteEl.textContent = (rom.status === "update" ? "Downloading & updating " : "Downloading & installing ") + rom.title + "...";
              fetch("/api/store/install", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ id: rom.id }),
              })
                .then(function (r) { return r.json(); })
                .then(function (res) {
                  if (res && res.ok) {
                    if (noteEl) {
                      noteEl.textContent = (res.action === "update" ? "Updated " : "Installed ") + rom.title + " v" + res.version +
                        (res.backup_path ? " (backup saved)" : "") + ".";
                    }
                    if (res.warning && noteEl) noteEl.textContent += " " + res.warning;
                    if (typeof loadTiles === "function") loadTiles();
                    if ((rom.id === "cc.cab" || rom.tile_id === "cc.cab") && cabMissing) resetCabDock();
                    paintStore(false);
                  } else {
                    btn.disabled = false;
                    if (noteEl) noteEl.textContent = "Failed: " + ((res && res.error) || "unknown error");
                  }
                })
                .catch(function (err) {
                  btn.disabled = false;
                  if (noteEl) noteEl.textContent = "Error: " + err;
                });
            });
            actions.appendChild(btn);
          }

          if (rom.status === "installed" || rom.status === "update") {
            var openBtn = document.createElement("button");
            openBtn.type = "button";
            openBtn.className = "srf-ghost";
            openBtn.textContent = "Open";
            openBtn.addEventListener("click", function () {
              var dlg = $("#romStore");
              if (dlg && dlg.open) dlg.close();
              if (typeof openRom === "function") openRom(rom.tile_id || rom.id);
            });
            actions.appendChild(openBtn);
          }

          // ARS-235: Uninstall (managed Store install) or Remove link (dev folder / unmanaged), with an in-app confirm.
          var desk = rom.desk || ((rom.status === "installed" || rom.status === "update") ? "managed" : "");
          if (rom.status === "linked") badge.textContent = "Linked dev folder";
          if ((desk === "managed" || desk === "shelf" || desk === "link") && rom.id !== "cc.srf") {
            var rmBtn = document.createElement("button");
            rmBtn.type = "button";
            rmBtn.className = "srf-ghost srf-store-remove";
            rmBtn.textContent = desk === "link" ? "Remove link" : "Uninstall";
            rmBtn.setAttribute("data-desk", desk);
            rmBtn.addEventListener("click", function () { askUninstall(rom, desk); });
            actions.appendChild(rmBtn);
          }

          foot.appendChild(actions);
          card.appendChild(foot);
          listEl.appendChild(card);
    });
  }
  // ---------- ARS-235: toast + uninstall confirm ----------
  function showToast(msg) {
    if (window.RosewoodToast) window.RosewoodToast.show(msg, { kind: "success" });
    else say(msg);
  }
  var uninstallPending = null;
  function askUninstall(rom, desk) {
    var dlg = $("#uninstallAsk");
    if (!dlg) return;
    var link = desk === "link";
    var name = rom.title || rom.id;
    uninstallPending = { rom: rom, desk: desk };
    $("#uninstallTitle").textContent = (link ? "Remove link to " : "Uninstall ") + name + "?";
    $("#uninstallText").textContent = link
      ? "This stops " + name + " if it is running and removes its link from this desk. The dev folder and its files stay where they are."
      : "This stops " + name + " if it is running, closes its window, and removes its installed package.";
    $("#uninstallKeepRow").hidden = link;
    $("#uninstallKeep").checked = true;
    $("#uninstallNote").textContent = "";
    $("#uninstallGo").textContent = link ? "Remove link" : "Uninstall";
    $("#uninstallGo").disabled = false;
    if (!dlg.open) dlg.showModal();
    $("#uninstallCancel").focus();
  }
  function closeRomWindows(ids) {
    Object.keys(wins).slice().forEach(function (k) {
      var w = wins[k];
      if (!w) return;
      var owner = w.spec && w.spec.child ? w.spec.parent : k;
      if (ids.indexOf(k) >= 0 || ids.indexOf(owner) >= 0) closeWin(w);
    });
  }
  function afterRemoved(rom, res) {
    var ids = [rom.tile_id || rom.id, rom.id];
    closeRomWindows(ids);
    if (ids.indexOf("cc.cab") >= 0) resetCabDock();
    if (ids.indexOf("cc.fnd") >= 0 && wins[FIND_WIN]) closeWin(wins[FIND_WIN]);
    var name = rom.title || res.title || rom.id;
    showToast(res.action === "unlink" ? name + " link removed." : name + " uninstalled.");
    return loadTiles().then(function () {
      paintDockList();
      paintStore(false);
    }, function () { paintStore(false); });
  }
  (function wireUninstall() {
    var dlg = $("#uninstallAsk");
    if (!dlg) return;
    $("#uninstallCancel").addEventListener("click", function () { dlg.close(); uninstallPending = null; });
    dlg.addEventListener("cancel", function () { uninstallPending = null; });
    $("#uninstallGo").addEventListener("click", function () {
      var pend = uninstallPending;
      if (!pend) return;
      var go = $("#uninstallGo");
      go.disabled = true;
      var keep = $("#uninstallKeep").checked;
      fetch("/api/store/uninstall", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: pend.rom.id, keep_data: pend.desk === "link" ? true : keep }),
      })
        .then(function (r) { return r.json(); })
        .then(function (res) {
          go.disabled = false;
          if (res && res.ok) {
            dlg.close();
            uninstallPending = null;
            afterRemoved(pend.rom, res);
          } else {
            $("#uninstallNote").textContent = "Couldn't remove it: " + ((res && res.error) || "unknown error");
          }
        })
        .catch(function (err) {
          go.disabled = false;
          $("#uninstallNote").textContent = "Couldn't remove it: " + err;
        });
    });
  })();
  function updateStoreBadge(count) {
    var n = Math.max(0, Number(count) || 0);
    var b = $("#dockStoreBadge");
    if (b) {
      if (n > 0) { b.textContent = String(n); b.hidden = false; b.setAttribute("aria-label", n + (n === 1 ? " update available" : " updates available")); }
      else { b.textContent = ""; b.hidden = true; b.removeAttribute("aria-label"); }
    }
    var dot = $("#dockStartDot");
    if (dot) dot.hidden = !(n > 0);
  }
  // Quietly check for ROM updates on boot to light up the Store badge when updates exist
  fetch("/api/store", { cache: "no-store" })
    .then(function (r) { return r.json(); })
    .then(function (data) {
      if (data && data.ok && Array.isArray(data.roms)) {
        updateStoreBadge(data.roms.filter(function (x) { return x && x.status === "update"; }).length);
      }
    }).catch(function () {});
  var dockStoreBtn = $("#dockStore");

  // ---------- ARS-240: Rosewood OS update checker (inside the ROM Store) ----------
  var osCheckBtn = $("#osUpCheck"), osApplyBtn = $("#osUpApply"), osReloadBtn = $("#osUpReload");
  var osShaEl = $("#osUpSha"), osPillEl = $("#osUpPill"), osNoteEl = $("#osUpNote"), osCommitsEl = $("#osUpCommits");
  var osBusy = false;
  function osPill(text, state) {
    if (!osPillEl) return;
    osPillEl.textContent = text;
    osPillEl.setAttribute("data-state", state || "idle");
  }
  function osCommits(list) {
    if (!osCommitsEl) return;
    osCommitsEl.innerHTML = "";
    (list || []).forEach(function (c) {
      var li = document.createElement("li");
      var code = document.createElement("code");
      code.textContent = c.sha || "";
      li.appendChild(code);
      li.appendChild(document.createTextNode(" " + (c.subject || "")));
      osCommitsEl.appendChild(li);
    });
    osCommitsEl.hidden = !(list && list.length);
  }
  function osRender(j) {
    if (!j) return;
    if (osShaEl && j.current_sha) osShaEl.textContent = j.current_sha;
    var n = +j.behind || 0, commits = n + " commit" + (n === 1 ? "" : "s");
    var st = j.status || "error";
    if (osApplyBtn) osApplyBtn.hidden = !(st === "update_available" && j.can_apply);
    osCommits((st === "update_available" || st === "dirty" || st === "diverged") ? j.commits : []);
    if (st === "not_checked" || (st === "up_to_date" && j.checked === false)) osPill("Not checked yet", "idle");
    else if (st === "up_to_date") osPill("Up to date", "ok");
    else if (st === "update_available") osPill("Update available (" + commits + ")", "new");
    else if (st === "dirty") osPill("Update available (" + commits + ")", "warn");
    else if (st === "diverged") osPill("Needs a manual update", "warn");
    else if (st === "non_git") osPill(j.remote_sha && j.checked && !/up to date/.test(j.message || "") ? "Not a git checkout" : (j.checked && /up to date/.test(j.message || "") ? "Up to date" : "Not a git checkout"), "idle");
    else osPill("Check failed", "warn");
    if (osNoteEl) {
      var unchecked = st === "not_checked" || (st === "up_to_date" && j.checked === false);
      osNoteEl.textContent = unchecked ? "Click Check for updates to check GitHub for newer commits." : (j.message || "");
    }
  }
  function osUpdateStatus(check) {
    return fetch("/api/surface/update-status" + (check ? "?check=1" : ""), { cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(function (j) { osRender(j); return j; })
      .catch(function () { osPill("Check failed", "warn"); if (osNoteEl) osNoteEl.textContent = "Could not read the Rosewood OS update status."; return null; });
  }
  if (osCheckBtn) osCheckBtn.addEventListener("click", function () {
    if (osBusy) return;
    osBusy = true; osCheckBtn.disabled = true;
    osPill("Checking\u2026", "busy");
    if (osNoteEl) osNoteEl.textContent = "Checking Rosewood OS and the ROM Store\u2026";
    Promise.all([osUpdateStatus(true), paintStore(true)]).then(function () {
      osBusy = false; osCheckBtn.disabled = false;
    }, function () { osBusy = false; osCheckBtn.disabled = false; });
  });
  if (osApplyBtn) osApplyBtn.addEventListener("click", function () {
    if (osBusy) return;
    if (!osApplyBtn.restartApproved) {
      window.RosewoodRestart.beforeUpdate().then(function (go) {
        if (!go) return;
        osApplyBtn.restartApproved = true;
        osApplyBtn.click();
      });
      return;
    }
    osApplyBtn.restartApproved = false;
    osBusy = true; osApplyBtn.disabled = true; if (osCheckBtn) osCheckBtn.disabled = true;
    osPill("Updating\u2026", "busy");
    if (osNoteEl) osNoteEl.textContent = "Updating Rosewood OS (fast-forward only)\u2026";
    fetch("/api/surface/update-apply", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" })
      .then(function (r) { return r.json().catch(function () { return { ok: false, error: "bad reply" }; }); })
      .then(function (j) {
        osBusy = false; osApplyBtn.disabled = false; if (osCheckBtn) osCheckBtn.disabled = false;
        if (!j || !j.ok) {
          osApplyBtn.hidden = true;
          osPill(j && j.status === "dirty" ? "Local edits" : "Update not applied", "warn");
          if (osNoteEl) osNoteEl.textContent = (j && j.error) || "The update was not applied.";
          return;
        }
        osApplyBtn.hidden = true;
        if (osShaEl && j.current_sha) osShaEl.textContent = j.current_sha;
        if (!j.changed && !j.restart_required) { osPill("Up to date", "ok"); if (osNoteEl) osNoteEl.textContent = j.message || "Rosewood OS is already up to date."; return; }
        osPill("Updated", "ok");
        osCommits(j.commits || []);
        if (osNoteEl) osNoteEl.textContent = (j.summary || "Rosewood OS updated.") + (j.restarting ? " Restarting Rosewood…" : " Rosewood needs a full restart to finish updating.");
        window.RosewoodRestart.applied(j);
        paintStore(true);
      })
      .catch(function () {
        osBusy = false; osApplyBtn.disabled = false; if (osCheckBtn) osCheckBtn.disabled = false;
        osPill("Update not applied", "warn");
        if (osNoteEl) osNoteEl.textContent = "The update was not applied.";
      });
  });
  if (osReloadBtn) osReloadBtn.addEventListener("click", function () { reloadDesk(); });
  if (dockStoreBtn) dockStoreBtn.addEventListener("click", toggleStore);
  function toggleStore() {
    var dlg = $("#romStore");
    if (dlg && dlg.open) { dlg.close(); return; }
    openStore();
  }
  var storeRefreshBtn = $("#storeRefresh");
  if (storeRefreshBtn) storeRefreshBtn.addEventListener("click", function () { paintStore(true); });


  // ---------- desk bridge for roseWEB / grokCHAT (rosewood-web.js) ----------
  window.RosewoodDesk = {
    wins: wins, groups: groups, get view() { return view; }, vp: vp, world: world, viewCenter: viewCenter,
    isWebWinId: isWebWinId,
    memoryRow: function (id) { return memory.windows[id] || null; },
    layoutReady: function () { return layoutDone; },
    remember: remember, place: place, front: front, closeWin: closeWin, minimize: minimize, restore: restore,
    toggleMax: toggleMax, fitMax: fitMax, placeNew: placeNew, drawDock: drawDock, busy: busy, shieldOthers: shieldOthers,
    loosen: loosen, settle: settle, dragger: dragger, wireRwWinBar: wireRwWinBar, queueWinZoom: queueWinZoom,
    zoomLog: zoomLog, wheelDelta: wheelDelta, pinchK: PINCH_K, paint: paint, viewScale: function () { return view.z; },
    tileById: function () { return tileById; }, openRom: openRom
  };
  try { document.dispatchEvent(new CustomEvent("rosewood:desk-ready")); } catch (e) {}
})();
