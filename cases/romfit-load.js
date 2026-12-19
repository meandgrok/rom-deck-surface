/* romfit-load.js · ROM fits (.romfit case packs) for any screen that draws rom cases.
 * Served at /cases/romfit-load.js (ROM Cat or the ROM Deck launcher). Packs carry no js.
 * window.RomFit:
 *   ready            Promise: /cases/list + /cases/usage loaded (never rejects)
 *   need(roms)       load the css for the case types and looks those roms wear (only those)
 *   type(r)          case type, falling back to case_shell, then classicboi
 *   isFit(r)         true when the type is a non-cart fit (cubie, flowerpot, icon ...)
 *   classes(r)       extra classes: look, decay stage, daily thirst ('' when nothing is set)
 *   html(r, plateAttr, statusHtml)  inner markup for a non-cart fit
 *   style(r)         inline style for tints and maker rim
 *   tints()          julie / case tint presets [{id, swatch}] from CLASSIC.romfit (the one list)
 *   types() / looksFor(type)  wardrobe choices from the installed packs
 *   reload()         re-read /cases/list (after an install); returns a promise
 * Wilt stages (days since last launch; pack wilt_days or [3, 7, 14, 30]):
 *   bloom (running) · fresh <3d or never/unknown (healthy default) · droop 3-6 ·
 *   wilt 7-13 · dry 14-29 · dormant 30+ (never dead)
 * Preview only: r.preview_stage (one of STAGES) and r.preview_thirsty override usage.
 */
(function () {
  "use strict";
  var me = document.currentScript;
  var BASE = "";
  try { if (me && me.src) BASE = new URL(me.src, document.baseURI).origin === window.location.origin ? "" : new URL(me.src, document.baseURI).origin; } catch (e) { /* */ }
  var CART = { classicboi: 1, julie: 1 };
  var BUILTIN_DECAY = { flowerpot: true };
  var STAGES = ["bloom", "fresh", "droop", "wilt", "dry", "dormant"];
  var TINTS = {};
  var GLYPHS = {};
  var list = { types: {}, looks: {}, tints: [], glyphs: {} };
  var lastMap = {};
  var loadedTypes = {}, loadedLooks = {};

  function getJSON(path) {
    return fetch(BASE + path, { cache: "no-store" }).then(function (r) { return r.json(); }).catch(function () { return null; });
  }
  function takeList(j) {
    if (!j || !j.types) return;
    list = j;
    list.tints = j.tints || [];
    list.glyphs = j.glyphs || {};
    TINTS = {};
    list.tints.forEach(function (t) { TINTS[t.id] = t.swatch; });
    GLYPHS = list.glyphs;
  }
  var ready = Promise.all([getJSON("/cases/list"), getJSON("/cases/usage")]).then(function (res) {
    takeList(res[0]);
    if (res[1] && res[1].last) lastMap = res[1].last;
    return true;
  });
  function reload() {
    return getJSON("/cases/list").then(function (j) { takeList(j); return list; });
  }
  function tints() { return list.tints.slice(); }
  function types() {
    return Object.keys(list.types).map(function (id) {
      var t = list.types[id];
      return { id: id, name: t.name, pack: t.pack, cart: !!CART[id], decay_default: !!t.decay_default, default_look: t.default_look };
    });
  }
  function looksFor(t) {
    return Object.keys(list.looks).filter(function (k) { return list.looks[k].type === t; }).map(function (k) {
      var lk = list.looks[k];
      return { key: k, name: lk.name, only_roms: lk.only_roms || [] };
    });
  }

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function known(t) { return !!(list.types[t] || CART[t] || t === "cubie" || t === "flowerpot" || t === "icon"); }
  function type(r) {
    var t = String((r && r.case_type) || "").trim().toLowerCase();
    if (t && known(t)) return t;
    return r && r.case_shell === "julie" ? "julie" : "classicboi";
  }
  function isFit(r) { return !CART[type(r)]; }
  function look(r) {
    var t = type(r), key = String((r && r.case_look) || "").trim(), lk = list.looks[key];
    if (lk && lk.type === t && (!lk.only_roms.length || lk.only_roms.indexOf(r.id) >= 0)) return key;
    return (list.types[t] && list.types[t].default_look) || "";
  }
  function lookClass(key) { return key ? "rf-look-" + key.toLowerCase().replace(/[^a-z0-9-]/g, "-") : ""; }
  function decayOn(r) {
    if (typeof r.case_decay === "boolean") return r.case_decay;
    var t = type(r);
    return list.types[t] ? !!list.types[t].decay_default : !!BUILTIN_DECAY[t];
  }
  function lastUsed(r) { return String(r.last_used || lastMap[r.id] || ""); }
  function wiltDays(r) { var t = list.types[type(r)]; return (t && t.wilt_days) || [3, 7, 14, 30]; }
  /** bloom (running) · fresh 0-2d or never/unknown (healthy) · droop 3-6 · wilt 7-13 · dry 14-29 · dormant 30+ */
  function stage(r, now) {
    if (r.preview_stage && STAGES.indexOf(r.preview_stage) >= 0) return r.preview_stage;
    if (r.warm) return "bloom";
    var last = Date.parse(lastUsed(r));
    if (!last) return "fresh";
    var days = Math.floor(((now || Date.now()) - last) / 86400000), d = wiltDays(r);
    if (days < d[0]) return "fresh";
    if (days < d[1]) return "droop";
    if (days < d[2]) return "wilt";
    if (days < d[3]) return "dry";
    return "dormant";
  }
  /** daily roms: not launched since local midnight (gentle, separate from decay) */
  function thirsty(r, now) {
    if (typeof r.preview_thirsty === "boolean") return r.daily === true && r.preview_thirsty;
    if (r.daily !== true || r.warm) return false;
    var mid = new Date(now || Date.now()); mid.setHours(0, 0, 0, 0);
    var last = Date.parse(lastUsed(r));
    return !last || last < mid.getTime();
  }
  function classes(r) {
    var out = [];
    if (isFit(r)) out.push("rf-case", lookClass(look(r)));
    if (decayOn(r)) out.push("rf-decay", "rf-stage-" + stage(r));
    if (thirsty(r)) out.push("is-thirsty");
    return out.filter(Boolean).join(" ");
  }
  function style(r) {
    var bits = [], tint = String(r.case_tint || "").trim().toLowerCase();
    if (isFit(r) && tint) bits.push("--rf-tint:" + (TINTS[tint] || tint));
    return bits.join(";");
  }
  function attrs(r) {
    return 'data-rom="' + esc(r.id) + '" data-maker="' + esc(r.producer_id || "") + '"' +
      (style(r) ? ' style="' + esc(style(r)) + '"' : "");
  }
  function initial(r) {
    var n = String(r.name || r.id || "?").replace(/^the\s+/i, "").trim();
    var words = n.split(/[^A-Za-z0-9]+/).filter(Boolean);
    if (words.length >= 2) return esc((words[0][0] + words[1][0]).toUpperCase());
    return esc((n[0] || "?").toUpperCase());
  }
  function glyphUrl(r) {
    if (!r) return "";
    var u = GLYPHS[r.id] || GLYPHS[r.chip_code] || "";
    return u ? (u.indexOf("http") === 0 || u.charAt(0) === "/" ? (u.charAt(0) === "/" ? BASE + u : u) : BASE + "/" + u) : "";
  }
  function html(r, plateAttr, statusHtml) {
    var gUrl = glyphUrl(r);
    var gStyle = gUrl ? ' style="background-image:url(\'' + esc(gUrl) + '\');color:transparent"' : "";
    return (
      '<span class="rf-body" aria-hidden="true"></span>' +
      '<span class="rf-art" aria-hidden="true"><span class="rf-a1"></span><span class="rf-a2"></span><span class="rf-a3"></span></span>' +
      '<span class="rf-glyph" aria-hidden="true"' + gStyle + ">" + (gUrl ? "" : initial(r)) + "</span>" +
      '<span class="rf-label" ' + (plateAttr || "") + '><span class="rf-label-main">' + esc(r.name || r.id) + "</span></span>" +
      '<span class="rf-sku">' + esc(String(r.chip_code || "").slice(0, 18)) + "</span>" +
      thirstHtml(r) + (statusHtml || "")
    );
  }
  function thirstHtml(r) { return thirsty(r) ? '<span class="rf-thirst" title="not watered yet today"></span>' : ""; }
  function need(roms) {
    var types = [], looks = [];
    (roms || []).forEach(function (r) {
      var t = type(r), k = look(r);
      if (isFit(r) || decayOn(r) || r.daily === true) { if (!loadedTypes[t] && types.indexOf(t) < 0) types.push(t); }
      if (k && !loadedLooks[k] && looks.indexOf(k) < 0) looks.push(k);
    });
    if (!types.length && !looks.length) return;
    types.forEach(function (t) { loadedTypes[t] = 1; });
    looks.forEach(function (k) { loadedLooks[k] = 1; });
    var link = document.createElement("link");
    link.rel = "stylesheet";
    link.href = BASE + "/cases/fit.css?types=" + encodeURIComponent(types.join(",")) + "&looks=" + encodeURIComponent(looks.join(","));
    document.head.appendChild(link);
  }
  window.RomFit = { base: BASE, ready: ready, need: need, type: type, isFit: isFit, look: look, classes: classes,
    style: style, attrs: attrs, html: html, thirstHtml: thirstHtml, stage: stage, thirsty: thirsty, decayOn: decayOn, STAGES: STAGES,
    tints: tints, types: types, looksFor: looksFor, reload: reload, glyphUrl: glyphUrl, initial: initial };
})();
