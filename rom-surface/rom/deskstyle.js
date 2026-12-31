/* deskstyle-p1: per-mindset desk style. The server (deskstyle.py) owns the whitelist and
   hands back clean tokens; this file puts them on <html> (inline, so they win over app.css
   and the .dsc skin), paints the CSS-only background, passes title-bar colors to each seated
   rom, and runs the "Edit desk style…" window (code + side panel, kept in sync both ways). */
(function () {
  "use strict";
  var de = document.documentElement;
  var saved = { text: "", tokens: {}, css: {} }; // what is on disk
  var live = {};                                  // css values on screen right now
  var schema = null, canEdit = false, setKeys = [], profile = "";

  function api(path, body) {
    var o = body === undefined ? { cache: "no-store" } : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
    return fetch(path, o).then(function (r) { return r.json().catch(function () { return { ok: false, error: "bad reply" }; }); });
  }
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; }
  function mix(c, pct, other) { return "color-mix(in srgb, " + c + " " + pct + "%, " + (other || "transparent") + ")"; }

  // token -> the existing Surface variables it drives (all inline on <html>, so last wins)
  var A = "var(--srf-accent)", T = "var(--srf-shadow-tint)";
  var ALIAS = {
    "--srf-desk-bg": { "--srf-paper": "var(--srf-desk-bg)", "--dex-paper": "var(--srf-desk-bg)", "--srf-desk": "var(--srf-desk-bg)", "--srf-desk-image": "none" },
    "--srf-text": { "--srf-ink": "var(--srf-text)", "--dex-ink": "var(--srf-text)" },
    "--srf-muted": { "--srf-mute": "var(--srf-muted)", "--dex-mute": "var(--srf-muted)" },
    "--srf-accent": {
      "--dex-accent": A, "--srf-gold": A, "--srf-plum": A,
      "--dex-accent-hi": mix(A, 70, "white"), "--srf-gold-hi": mix(A, 70, "white"), "--srf-plum-hi": mix(A, 70, "white"),
      "--dex-accent-lo": mix(A, 75, "black"), "--srf-gold-lo": mix(A, 75, "black"),
      "--dex-accent-a16": mix(A, 16), "--dex-accent-a28": mix(A, 28), "--dex-accent-a45": mix(A, 45), "--dex-accent-a55": mix(A, 55),
      "--dex-hover": mix(A, 18), "--srf-hover": mix(A, 18),
      "--srf-p-on": A, "--srf-p-on-edge": mix(A, 75, "black") // srfmenu: the front window's chip keeps her accent under a skin
    },
    "--srf-accent-ink": { "--dex-chip-ink": "var(--srf-accent-ink)", "--srf-p-on-ink": "var(--srf-accent-ink)" },
    "--srf-selection": { "--srf-sel": "var(--srf-selection)", "--srf-marq-bg": mix("var(--srf-selection)", 14) },
    "--srf-radius": { "--dex-radius": "var(--srf-radius)" },
    "--srf-menu-hover": { "--dex-hover": "var(--srf-menu-hover)", "--srf-hover": "var(--srf-menu-hover)" },
    "--srf-shadow-tint": {
      "--dex-win-shadow-back": "0 8px 28px " + mix(T, 45) + ", 0 1px 4px " + mix(T, 30),
      "--dex-win-shadow-front": "0 12px 38px " + mix(T, 55) + ", 0 2px 6px " + mix(T, 35),
      "--dex-win-shadow": "0 10px 34px " + mix(T, 55) + ", 0 2px 6px " + mix(T, 35),
      "--srf-win-shadow": "0 10px 34px " + mix(T, 55) + ", 0 2px 6px " + mix(T, 35),
      "--dex-menu-shadow": "0 18px 48px " + mix(T, 50) + ", 0 2px 8px " + mix(T, 35)
    }
  };
  var FONT_ALIAS = { "--srf-font": ["--dex-font"], "--srf-font-chip": ["--dex-font-chip"] };
  var ORDER_LAST = ["--srf-menu-hover"]; // wins over the accent's hover

  // ---------- apply ----------
  function apply(css) {
    css = css || {};
    setKeys.forEach(function (k) { de.style.removeProperty(k); });
    setKeys = [];
    function put(k, v) { de.style.setProperty(k, v); setKeys.push(k); }
    var names = Object.keys(css).sort(function (a, b) { return ORDER_LAST.indexOf(a) - ORDER_LAST.indexOf(b); });
    names.forEach(function (n) {
      if (!/^--srf-[a-z0-9-]+$/.test(n)) return;
      put(n, css[n]);
      var al = ALIAS[n]; if (al) Object.keys(al).forEach(function (k) { put(k, al[k]); });
      (FONT_ALIAS[n] || []).forEach(function (k) { put(k, css[n]); });
    });
    var on = names.map(function (n) { return n.replace(/^--srf-/, ""); }).join(" ");
    if (on) de.setAttribute("data-ds", on); else de.removeAttribute("data-ds");
    live = css;
    if (window.__srfRepaint) window.__srfRepaint();
    tellAll();
  }

  // ---------- background (pure CSS; panned + zoomed with the desk, gradient stays put) ----------
  function px(v, d) { var n = parseFloat(v); return isFinite(n) ? n : d; }
  var DEF = { grid: [32, 1, 0.16], dots: [24, 1.5, 0.35], paper: [180, 1, 0.1], scanlines: [4, 1, 0.12], crosshatch: [20, 1, 0.12], checker: [32, 0, 0.06], stripes: [28, 0, 0.06] };
  window.__srfDeskBg = function (view) {
    var t = live["--srf-bg-type"];
    if (!t) return null; // no desk style background: the Surface's own grid
    var z = (view && view.z) || 1, x = (view && view.x) || 0, y = (view && view.y) || 0;
    var d = DEF[t] || [32, 1, 0.15];
    var size = px(live["--srf-bg-size"], d[0]) * z, w = Math.max(0.6, px(live["--srf-bg-weight"], d[1]) * Math.max(z, 0.5));
    var op = live["--srf-bg-opacity"] !== undefined ? px(live["--srf-bg-opacity"], d[2]) : d[2];
    var base = live["--srf-bg-color"] || "var(--dex-accent)";
    var c = mix(base, Math.round(op * 1000) / 10), c2 = mix(base, Math.round(op * 500) / 10);
    var S = size + "px " + size + "px", P = x + "px " + y + "px", L = [], Z = [];
    function lay(img, sz) { L.push(img); Z.push(sz || S); }
    if (t === "solid") return { image: "none", size: "auto", position: "0 0" };
    if (t === "gradient") {
      var stops = [1, 2, 3].map(function (i) { return live["--srf-bg-stop-" + i]; }).filter(Boolean);
      if (stops.length < 2) stops = [stops[0] || "var(--srf-paper)", mix(base, 35, "var(--srf-paper)")];
      var g = live["--srf-bg-shape"] === "radial"
        ? "radial-gradient(circle at 50% 40%, " + stops.join(", ") + ")"
        : "linear-gradient(" + (live["--srf-bg-angle"] || "135deg") + ", " + stops.join(", ") + ")";
      return { image: g, size: "100% 100%", position: "0 0" };
    }
    if (t === "grid") {
      var G = size * 4;
      lay("linear-gradient(" + c + " " + w + "px, transparent " + w + "px)", G + "px " + G + "px");
      lay("linear-gradient(90deg, " + c + " " + w + "px, transparent " + w + "px)", G + "px " + G + "px");
      lay("linear-gradient(" + c2 + " " + w + "px, transparent " + w + "px)");
      lay("linear-gradient(90deg, " + c2 + " " + w + "px, transparent " + w + "px)");
    } else if (t === "dots") {
      lay("radial-gradient(circle, " + c + " " + w + "px, transparent " + (w + 0.6) + "px)");
    } else if (t === "scanlines") {
      lay("linear-gradient(" + c + " " + w + "px, transparent " + w + "px)", "100% " + size + "px");
    } else if (t === "crosshatch") {
      var h = w / 2;
      lay("linear-gradient(45deg, transparent calc(50% - " + h + "px), " + c + " calc(50% - " + h + "px), " + c + " calc(50% + " + h + "px), transparent calc(50% + " + h + "px))");
      lay("linear-gradient(-45deg, transparent calc(50% - " + h + "px), " + c + " calc(50% - " + h + "px), " + c + " calc(50% + " + h + "px), transparent calc(50% + " + h + "px))");
    } else if (t === "checker") {
      lay("conic-gradient(" + c + " 25%, transparent 0 50%, " + c + " 0 75%, transparent 0)");
    } else if (t === "stripes") {
      lay("linear-gradient(45deg, " + c + " 25%, transparent 25% 50%, " + c + " 50% 75%, transparent 75%)");
    } else if (t === "paper") { // fibres + soft blotches, all gradients
      var f = mix(base, Math.round(op * 400) / 10), hh = w / 2;
      lay("radial-gradient(circle at 18% 27%, " + c + ", transparent 22%)");
      lay("radial-gradient(circle at 71% 64%, " + c2 + ", transparent 30%)", (size * 0.62) + "px " + (size * 0.62) + "px");
      lay("radial-gradient(ellipse at 40% 85%, " + c2 + ", transparent 18%)", (size * 0.37) + "px " + (size * 0.37) + "px");
      lay("linear-gradient(33deg, transparent calc(50% - " + hh + "px), " + f + " 50%, transparent calc(50% + " + hh + "px))", (size / 9) + "px " + (size / 9) + "px");
      lay("linear-gradient(-57deg, transparent calc(50% - " + hh + "px), " + f + " 50%, transparent calc(50% + " + hh + "px))", (size / 13) + "px " + (size / 13) + "px");
    }
    return { image: L.join(","), size: Z.join(","), position: L.map(function () { return P; }).join(",") };
  };

  // ---------- title bars inside each seated rom (desk-embed.js sets --dex-cap-*) ----------
  function capVars(front) {
    var v = {};
    var bg = front ? live["--srf-title-bg"] : (live["--srf-title-idle-bg"] || live["--srf-title-bg"]);
    var ink = front ? live["--srf-title-ink"] : (live["--srf-title-idle-ink"] || live["--srf-title-ink"]);
    if (bg) v["--dex-cap-bg"] = bg;
    if (ink) v["--dex-cap-ink"] = ink;
    if (live["--srf-frame"]) v["--dex-cap-rule"] = live["--srf-frame"];
    if (live["--srf-font"]) v["--dex-font"] = live["--srf-font"];
    return v;
  }
  var lastSent = new WeakMap();
  function tellFrame(win, force) {
    var f = win.querySelector("iframe");
    if (!f || !f.contentWindow) return;
    var src0 = f.getAttribute("src") || "";
    if (!src0 || src0 === "about:blank") return;
    try { if (f.contentWindow.location.href === "about:blank") return; } catch (e) {}
    var vars = capVars(win.classList.contains("is-front"));
    var key = JSON.stringify(vars);
    if (!force && lastSent.get(f) === key) return;
    lastSent.set(f, key);
    var origin = "*";
    try { origin = new URL(f.src, location.href).origin; } catch (e) {}
    try { f.contentWindow.postMessage({ desk: "cc.srf", t: "deskstyle", vars: vars }, origin); } catch (e) {}
  }
  function tellAll(force) { Array.prototype.forEach.call(document.querySelectorAll(".srf-win"), function (w) { tellFrame(w, force); }); }
  var world = document.getElementById("world");
  if (world && window.MutationObserver) {
    new MutationObserver(function (muts) {
      muts.forEach(function (m) {
        if (m.type === "attributes" && m.target.classList && m.target.classList.contains("srf-win")) tellFrame(m.target);
        Array.prototype.forEach.call(m.addedNodes || [], function (n) { if (n.nodeType === 1) Array.prototype.forEach.call(n.matches && n.matches(".srf-win") ? [n] : n.querySelectorAll(".srf-win"), function (w) { tellFrame(w, true); }); });
      });
    }).observe(world, { subtree: true, childList: true, attributes: true, attributeFilter: ["class"] });
    world.addEventListener("load", function (e) { // a rom page (re)loaded: tell it again
      var w = e.target && e.target.closest && e.target.closest(".srf-win");
      if (w) tellFrame(w, true);
    }, true);
  }

  // ---------- the editor window ----------
  var win = null, ta, hl, gut, errBox, note, side, fileLab, titleLab, btnSave, btnRevert, btnReset;
  var checkT = 0, lastChecked = null, errLines = {}, ctl = {}, quiet = false;

  function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  function span(cls, s, extra) { return '<span class="' + cls + '"' + (extra || "") + ">" + esc(s) + "</span>"; }
  function hlLine(s, st) {
    var out = "", i = 0, m, rest;
    while (i < s.length) {
      rest = s.slice(i);
      if (st.c) { var end = rest.indexOf("*/"); if (end < 0) { out += span("c", rest); break; } out += span("c", rest.slice(0, end + 2)); i += end + 2; st.c = false; continue; }
      if (rest.slice(0, 2) === "/*") { st.c = true; continue; }
      if ((m = /^--[\w-]+(?=\s*:)/.exec(rest))) out += span("p", m[0]);
      else if ((m = /^:root\b/.exec(rest))) out += span("s", m[0]);
      else if ((m = /^@[\w-]+|^[a-z-]+:(?!\s)|^url\(/i.exec(rest))) out += span("a", m[0]);
      else if ((m = /^#[0-9a-fA-F]{3,8}\b|^(rgba?|hsla?)\([^)]*\)/.exec(rest))) out += span("n h", m[0], ' style="--sw:' + esc(m[0]) + '"');
      else if ((m = /^-?(\d+\.?\d*|\.\d+)(px|rem|em|deg|%)?/.exec(rest))) out += span("n", m[0]);
      else if ((m = /^[A-Za-z][\w-]*/.exec(rest))) out += span("k", m[0]);
      else if ((m = /^[{};:,]/.exec(rest))) out += span("b", m[0]);
      else { m = [rest[0]]; out += esc(m[0]); }
      i += m[0].length;
    }
    return out;
  }
  function paintCode() {
    var lines = ta.value.split("\n"), st = { c: false }, h = "", g = "";
    lines.forEach(function (ln, i) {
      var bad = errLines[i + 1];
      h += '<span class="r' + (bad ? " is-err" : "") + '"' + (bad ? ' data-tip="' + esc(bad) + '"' : "") + ">" + (hlLine(ln, st) || "\u200b") + "</span>";
      g += '<div' + (bad ? ' class="is-err" data-tip="' + esc(bad) + '"' : "") + ">" + (i + 1) + "</div>";
    });
    hl.innerHTML = h; gut.innerHTML = g; syncScroll();
  }
  function syncScroll() { hl.scrollTop = ta.scrollTop; hl.scrollLeft = ta.scrollLeft; gut.scrollTop = ta.scrollTop; }
  function showErrors(errors, dropped) {
    errLines = {}; errBox.textContent = "";
    (errors || []).forEach(function (e) {
      if (e.line && !dropped) errLines[e.line] = (errLines[e.line] ? errLines[e.line] + "; " : "") + e.msg;
      var b = el("button"); b.type = "button";
      b.appendChild(el("b", "", e.line ? "line " + e.line + ": " : ""));
      b.appendChild(document.createTextNode(e.msg + (dropped ? " \u2014 left out of the saved file" + (e.text ? " (" + e.text + ")" : "") : " \u2014 ignored")));
      if (!dropped) b.addEventListener("click", function () { goLine(e.line); });
      errBox.appendChild(b);
    });
    paintCode();
  }
  function goLine(n) {
    if (!n) return;
    var lines = ta.value.split("\n"), pos = 0;
    for (var i = 0; i < n - 1 && i < lines.length; i++) pos += lines[i].length + 1;
    ta.focus(); ta.setSelectionRange(pos, pos + (lines[n - 1] || "").length);
    ta.scrollTop = Math.max(0, (n - 4) * 20); syncScroll();
  }
  function dirty() { return ta.value !== saved.text; }
  function paintNote(msg) {
    var d = dirty();
    note.classList.toggle("is-dirty", d && !msg);
    note.textContent = msg || (!canEdit ? "This desk's style is locked by the owner (read-only)." :
      d ? "Unsaved changes \u2014 previewing live. Save keeps them for this mindset." : (saved.text && Object.keys(saved.tokens).length ? "Saved." : "Using the skin. Set a token to start."));
    btnSave.disabled = !canEdit || !d; btnRevert.disabled = !d;
    btnReset.disabled = !canEdit || !Object.keys(saved.tokens).length;
    btnSave.hidden = btnSave.disabled; btnRevert.hidden = btnRevert.disabled; btnReset.hidden = btnReset.disabled;
  }
  function check() {
    clearTimeout(checkT);
    var text = ta.value;
    checkT = setTimeout(function () {
      api("/api/deskstyle/check", { text: text }).then(function (j) {
        if (!j.ok || ta.value !== text) return;
        lastChecked = j.tokens;
        apply(j.css); showErrors(j.errors); syncPanel(j.tokens); paintNote();
      });
    }, 140);
  }

  // text <-> panel
  function reEsc(s) { return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"); }
  function setDecl(name, value) {
    var t = ta.value;
    var re = new RegExp("^([ \\t]*)" + reEsc(name) + "\\s*:[^;\\n}]*;?[ \\t]*(\\n|$)", "m");
    if (re.test(t)) {
      t = t.replace(re, function (_, ind, nl) { return value == null ? "" : ind + name + ": " + value + ";" + nl; });
    } else if (value != null) {
      var isBg = name.indexOf("--srf-bg-") === 0, at = -1;
      var bgMark = t.indexOf("/* background");
      var from = isBg ? (bgMark >= 0 ? bgMark : t.lastIndexOf(":root")) : t.indexOf(":root");
      if (from >= 0) at = t.indexOf("}", t.indexOf("{", from));
      if (at < 0) t = t.replace(/\s*$/, "") + "\n\n:root {\n  " + name + ": " + value + ";\n}\n";
      else {
        var lineStart = t.lastIndexOf("\n", at - 1) + 1;
        var before = t.slice(lineStart, at).trim() ? at : lineStart;
        var pre = before === at ? "\n" : "";
        t = t.slice(0, before) + pre + "  " + name + ": " + value + ";\n" + t.slice(before);
      }
    }
    ta.value = t; paintCode(); check();
  }
  function rgbHex(c) {
    if (!c) return "";
    var cv = rgbHex.cv || (rgbHex.cv = document.createElement("canvas").getContext("2d"));
    cv.fillStyle = "#000"; cv.fillStyle = c.trim();
    var v = cv.fillStyle;
    if (/^#[0-9a-f]{6}$/i.test(v)) return v;
    var m = /rgba?\((\d+),\s*(\d+),\s*(\d+)/.exec(v);
    return m ? "#" + [m[1], m[2], m[3]].map(function (n) { return ("0" + (+n).toString(16)).slice(-2); }).join("") : "";
  }
  // what the desk shows today for a token that isn't set (so a picker starts from the skin)
  var PROBE = { "--srf-desk-bg": "--srf-paper", "--srf-text": "--srf-ink", "--srf-muted": "--srf-mute", "--srf-accent": "--dex-accent",
    "--srf-accent-ink": "--dex-chip-ink", "--srf-selection": "--srf-sel", "--srf-focus": "--dex-accent", "--srf-frame": "--srf-cap-rule",
    "--srf-title-bg": "--dex-cap-bg", "--srf-title-ink": "--dex-cap-ink", "--srf-title-idle-bg": "--dex-cap-bg", "--srf-title-idle-ink": "--dex-mute",
    "--srf-shadow-tint": "", "--srf-strip-bg": "--srf-strip", "--srf-strip-ink": "--srf-strip-ink", "--srf-chip-bg": "--srf-gold", "--srf-chip-ink": "--dex-chip-ink",
    "--srf-chip-rule": "--srf-gold-lo", "--srf-menu-bg": "--dex-panel", "--srf-menu-ink": "--dex-ink", "--srf-menu-rule": "--srf-cap-rule", "--srf-menu-hover": "--dex-hover",
    "--srf-dock-bg": "--dex-panel", "--srf-dock-ink": "--srf-ink", "--srf-tile-bg": "--dex-panel-hi", "--srf-tile-ink": "--bm-tile-ink", "--srf-tile-rule": "--dex-ghost-rule",
    "--srf-bg-color": "--dex-accent", "--srf-bg-stop-1": "--srf-paper", "--srf-bg-stop-2": "--dex-accent", "--srf-bg-stop-3": "", "--srf-radius": "--srf-radius" };
  function probe(name) { var p = PROBE[name]; return p ? getComputedStyle(de).getPropertyValue(p).trim() : ""; }

  var RANGES = { radius: [0, 32, 1, "px"], length: [4, 200, 1, "px"], weight: [0.5, 8, 0.5, "px"], opacity: [0, 1, 0.01, ""], angle: [0, 360, 1, "deg"] };
  function buildPanel() {
    side.textContent = "";
    var groups = {}, order = [];
    schema.tokens.forEach(function (t) { if (!groups[t.group]) { groups[t.group] = []; order.push(t.group); } groups[t.group].push(t); });
    order.forEach(function (g, gi) {
      var d = el("details"); d.open = gi === 0 || g === "Background";
      d.appendChild(el("summary", "", g));
      groups[g].forEach(function (t) { d.appendChild(row(t)); });
      if (g === "Background") d.appendChild(el("p", "srf-ds-help", "Pure CSS, no images. Patterns pan and zoom with the desk; a gradient stays put. The desk background color sits under every pattern."));
      side.appendChild(d);
    });
    side.appendChild(el("p", "srf-ds-help", "Only colors, fonts, corners and the background live here \u2014 never positions or sizes. Clear a row (\u00d7) to fall back to the skin."));
  }
  function row(t) {
    var r = el("div", "srf-ds-row"), lab = el("label", "", t.label), c = { row: r, kind: t.kind };
    lab.dataset.tip = t.name; r.appendChild(lab);
    var clr = el("button", "srf-ds-clr", "\u00d7"); clr.type = "button"; clr.dataset.tip = "Clear (use the skin)";
    clr.addEventListener("click", function () { if (canEdit) setDecl(t.name, null); });
    if (t.kind === "color") {
      var pick = document.createElement("button"); pick.type = "button"; pick.className = "srf-ds-swatch";
      pick.dataset.tip = "Pick a color"; pick.setAttribute("aria-label", t.label + " color");
      pick.setAttribute("aria-haspopup", "dialog");
      var txt = document.createElement("input"); txt.type = "text"; txt.spellcheck = false; txt.placeholder = "skin";
      pick.addEventListener("click", function () {
        if (!canEdit || !window.ColorPick) return;
        if (pick.getAttribute("aria-expanded") === "true") { ColorPick.closeAll(); return; }
        ColorPick.openPopover(pick, {
          value: txt.value || probe(t.name) || "#888888",
          onInput: function (col) { txt.value = col.hex; setDecl(t.name, col.hex); },
          saved: {
            load: function () {
              return fetch("/api/colorpick/favorites", { cache: "no-store" })
                .then(function (res) { return res.ok ? res.json() : { colors: [] }; })
                .catch(function () { return { colors: [] }; });
            }
          }
        });
      });
      txt.addEventListener("change", function () { if (!quiet) setDecl(t.name, txt.value.trim() || null); });
      r.appendChild(pick); r.appendChild(txt); c.pick = pick; c.txt = txt;
    } else if (t.kind === "font" || t.kind === "bgtype" || t.kind === "shape") {
      r.classList.add("is-wide");
      var sel = document.createElement("select");
      var opts = t.kind === "font" ? Object.keys(schema.fonts) : t.kind === "bgtype" ? schema.bg_types : schema.shapes;
      sel.appendChild(new Option(t.kind === "bgtype" ? "skin grid" : "skin", ""));
      opts.forEach(function (o) { sel.appendChild(new Option(o, o)); });
      sel.addEventListener("change", function () { if (!quiet) setDecl(t.name, sel.value || null); });
      r.appendChild(sel); c.sel = sel;
    } else {
      var R = RANGES[t.kind] || [0, 100, 1, ""];
      var rg = document.createElement("input"); rg.type = "range"; rg.min = R[0]; rg.max = R[1]; rg.step = R[2];
      var val = el("span", "srf-ds-val", "skin");
      rg.addEventListener("input", function () { if (!quiet) { val.textContent = rg.value + R[3]; setDecl(t.name, rg.value + R[3]); } });
      r.appendChild(rg); r.appendChild(val); c.rg = rg; c.val = val; c.unit = R[3];
      r.style.gridTemplateColumns = "minmax(0,1fr) 92px 30px 20px";
    }
    r.appendChild(clr);
    ctl[t.name] = c;
    return r;
  }
  var BG_SHOW = {
    "--srf-bg-color": /grid|dots|paper|scanlines|crosshatch|checker|stripes/, "--srf-bg-opacity": /grid|dots|paper|scanlines|crosshatch|checker|stripes/,
    "--srf-bg-size": /grid|dots|paper|scanlines|crosshatch|checker|stripes/, "--srf-bg-weight": /grid|dots|paper|scanlines|crosshatch/,
    "--srf-bg-shape": /gradient/, "--srf-bg-angle": /gradient/, "--srf-bg-stop-1": /gradient/, "--srf-bg-stop-2": /gradient/, "--srf-bg-stop-3": /gradient/
  };
  function syncPanel(tokens) {
    quiet = true;
    Object.keys(ctl).forEach(function (n) {
      var c = ctl[n], v = tokens[n];
      c.row.classList.toggle("is-off", v === undefined);
      if (c.kind === "color") {
        c.txt.value = v || "";
        var hex = rgbHex(v || probe(n));
        if (hex) { c.pick.style.background = hex; c.pick.style.setProperty("--sw", hex); }
      } else if (c.sel) c.sel.value = v || "";
      else {
        var num = parseFloat(v);
        if (isFinite(num)) c.rg.value = num;
        c.val.textContent = v === undefined ? "skin" : num + c.unit;
      }
      var show = BG_SHOW[n];
      if (show) c.row.hidden = !show.test(tokens["--srf-bg-type"] || "");
    });
    quiet = false;
  }

  function template() {
    return "/* Desk style \u00b7 " + ((window.ROM_SURFACE_WHO && (window.ROM_SURFACE_WHO.config() || {}).display) || profile || "this desk") +
      "\n   Colors, fonts, corners and the background only: positions and sizes stay\n   with the Surface. Delete a line to fall back to the skin. */\n:root {\n}\n\n" +
      "/* background: " + (schema ? schema.bg_types.join(" | ") : "") + " */\n:root {\n}\n";
  }
  function useSaved(d) {
    saved = { text: Object.keys(d.tokens || {}).length ? d.text : template(), tokens: d.tokens || {}, css: d.css || {} };
  }
  function build() {
    win = el("section", "srf-ds"); win.setAttribute("role", "dialog"); win.setAttribute("aria-label", "Edit desk style");
    var bar = el("div", "srf-ds-bar");
    titleLab = el("span", "srf-ds-title", "Desk style");
    btnRevert = el("button", "", "Revert"); btnRevert.type = "button"; btnRevert.dataset.tip = "Back to the last saved style";
    btnReset = el("button", "", "Reset to skin"); btnReset.type = "button"; btnReset.dataset.tip = "Delete this mindset's desk style; the skin shows again";
    btnSave = el("button", "is-keep", "Save"); btnSave.type = "button"; btnSave.dataset.tip = "Save for this mindset (Ctrl+S / Ctrl+Enter)";
    var x = el("button", "srf-ds-x", "\u00d7"); x.type = "button"; x.dataset.tip = "Close";
    [titleLab, btnRevert, btnReset, btnSave, x].forEach(function (b) { bar.appendChild(b); });
    var main = el("div", "srf-ds-main"), left = el("div", "srf-ds-left");
    fileLab = el("div", "srf-ds-file", "data/styles/\u2026");
    var code = el("div", "srf-ds-code"); gut = el("div", "srf-ds-gut");
    var sc = el("div", "srf-ds-scroll"); hl = el("pre", "srf-ds-hl"); hl.setAttribute("aria-hidden", "true");
    ta = document.createElement("textarea"); ta.className = "srf-ds-ta"; ta.spellcheck = false; ta.wrap = "off";
    ta.setAttribute("autocomplete", "off"); ta.setAttribute("aria-label", "desk style CSS");
    sc.appendChild(hl); sc.appendChild(ta); code.appendChild(gut); code.appendChild(sc);
    errBox = el("div", "srf-ds-errs"); note = el("div", "srf-ds-note");
    left.appendChild(fileLab); left.appendChild(code); left.appendChild(errBox); left.appendChild(note);
    side = el("div", "srf-ds-side");
    main.appendChild(left); main.appendChild(side);
    win.appendChild(bar); win.appendChild(main);
    document.body.appendChild(win);

    ta.addEventListener("input", function () { paintCode(); check(); paintNote(); });
    ta.addEventListener("scroll", syncScroll);
    ta.addEventListener("keydown", function (e) {
      if (e.key === "Tab") { e.preventDefault(); var s = ta.selectionStart; ta.setRangeText("  ", s, ta.selectionEnd, "end"); ta.dispatchEvent(new Event("input")); }
      if ((e.ctrlKey || e.metaKey) && (e.key.toLowerCase() === "s" || e.key === "Enter")) { e.preventDefault(); save(); }
      if (e.key === "Escape") { e.preventDefault(); close(); }
      e.stopPropagation(); // keep desk shortcuts out of the editor
    });
    btnSave.addEventListener("click", save);
    btnRevert.addEventListener("click", function () { ta.value = saved.text; showErrors([]); apply(saved.css); syncPanel(saved.tokens); paintNote(); });
    btnReset.addEventListener("click", function () {
      window.RosewoodModal.confirm({ title: "Reset this mindset to its skin?", message: "Its desk style file is removed.", ok: "Reset", danger: true }).then(function (yes) {
        if (!yes) return;
        api("/api/deskstyle/reset", {}).then(function (j) {
          if (!j.ok) { paintNote(j.error || "not reset"); return; }
          useSaved(j); ta.value = saved.text; showErrors([]); apply({}); syncPanel({}); fileLabel(false); paintNote("Back to the skin.");
          if (window.RosewoodLog) window.RosewoodLog.add("Desk style reset to the skin", { source: "Desk style" });
        });
      });
    });
    x.addEventListener("click", close);
    // drag by the bar (the editor's own spot; never saved, never part of a layout)
    bar.addEventListener("pointerdown", function (e) {
      if (e.target.closest("button")) return;
      var r = win.getBoundingClientRect(), ox = e.clientX - r.left, oy = e.clientY - r.top;
      function mv(ev) { win.style.left = Math.max(0, Math.min(innerWidth - 80, ev.clientX - ox)) + "px"; win.style.top = Math.max(0, Math.min(innerHeight - 40, ev.clientY - oy)) + "px"; win.style.right = "auto"; }
      function up() { removeEventListener("pointermove", mv); removeEventListener("pointerup", up); }
      addEventListener("pointermove", mv); addEventListener("pointerup", up);
    });
    win.addEventListener("pointerdown", function (e) { e.stopPropagation(); });
    win.addEventListener("keydown", function (e) { if (e.key === "Escape" && e.target !== ta) close(); e.stopPropagation(); });
    win.addEventListener("wheel", function (e) { e.stopPropagation(); }, { passive: true });
  }
  function save() {
    if (!canEdit) return;
    api("/api/deskstyle/save", { text: ta.value }).then(function (j) {
      if (!j.ok) { paintNote(j.error || "not saved"); return; }
      if (window.RosewoodLog) window.RosewoodLog.add("Desk style saved", { source: "Desk style", kind: "success" });
      var dropped = j.errors || [];
      useSaved(j); ta.value = saved.text; apply(j.css); syncPanel(j.tokens); showErrors(dropped, true); fileLabel(!!j.saved);
      paintNote(dropped.length ? "Saved. " + dropped.length + " line" + (dropped.length > 1 ? "s were" : " was") + " ignored (listed above)." : "Saved for this mindset.");
    });
  }
  function close() {
    if (!win || win.hidden) return;
    function shut() { apply(saved.css); win.hidden = true; }
    if (!dirty()) { shut(); return; }
    if (close.asking) return;
    close.asking = true;
    window.RosewoodModal.confirm({ title: "Close without saving?", message: "The desk goes back to the saved style.", ok: "Close", danger: true }).then(function (yes) {
      close.asking = false;
      if (yes) shut();
    });
  }
  function fileLabel(isSaved) {
    fileLab.textContent = "data/styles/" + profile + ".css" + (isSaved ? "" : "  (not saved yet)") + "  \u00b7  layers: Surface \u2192 skin \u2192 this";
  }
  function open() {
    if (win && !win.hidden) { close(); return; }
    api("/api/deskstyle").then(function (d) {
      if (!d.ok) { if (window.RosewoodToast) window.RosewoodToast.show(d.error || "couldn't open desk style", { kind: "error", source: "Desk style" }); return; }
      schema = d.schema; canEdit = !!d.can_edit; profile = d.profile;
      if (!win) build();
      buildPanel();
      useSaved(d);
      var who = (window.ROM_SURFACE_WHO && window.ROM_SURFACE_WHO.config()) || {};
      titleLab.textContent = "Edit desk style \u00b7 " + (who.display || d.profile);
      fileLabel(!!d.saved);
      ta.value = saved.text; ta.readOnly = !canEdit;
      win.classList.toggle("srf-ds-ro", !canEdit);
      win.hidden = false;
      apply(saved.css); showErrors([]); syncPanel(saved.tokens); paintNote();
      ta.focus();
    });
  }

  // Settings dialog button
  var sb = document.getElementById("setDeskStyle");
  if (sb) sb.addEventListener("click", function () {
    var s = document.getElementById("settings");
    if (s && s.open && window.RosewoodSettingsLeave) { window.RosewoodSettingsLeave(open); return; }
    if (s && s.open) s.close();
    open();
  });

  // first paint: this mindset's saved style
  api("/api/deskstyle").then(function (d) {
    if (!d || !d.ok) return;
    schema = d.schema; canEdit = !!d.can_edit; profile = d.profile;
    useSaved(d); apply(saved.css);
    document.dispatchEvent(new CustomEvent("rosewood:style-ready"));
  });
  window.ROM_SURFACE_STYLE = { open: open, apply: apply, canEdit: function () { return canEdit; }, live: function () { return live; } };
})();
