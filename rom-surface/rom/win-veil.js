/* ROM Surface Desk · cc.srf · per-window iframe veil
 * Hides a seated rom's iframe until it is ready (or the cap fires),
 * so the unstyled white page never flashes through. Every wait is a
 * setTimeout; nothing retries through a promise/microtask loop.
 */
(function (root) {
  "use strict";

  var CAP_MS = 2500;
  var SETTLE_MS = 180;

  function isBlankSrc(src) {
    if (src == null || src === "") return true;
    src = String(src);
    if (src === "about:blank" || src === "about:srcdoc") return true;
    // some engines report a resolved about:blank
    if (src.indexOf("about:blank") === 0) return true;
    return false;
  }

  function create(opts) {
    opts = opts || {};
    var capMs = opts.capMs != null ? +opts.capMs : CAP_MS;
    var settleMs = opts.settleMs != null ? +opts.settleMs : SETTLE_MS;
    var setT = opts.setTimeout || (typeof setTimeout === "function" ? setTimeout : null);
    var clearT = opts.clearTimeout || (typeof clearTimeout === "function" ? clearTimeout : function () {});
    var onVeil = opts.onVeil || function () {};
    var onUnveil = opts.onUnveil || function () {};
    var gen = 0;
    var veiled = false;
    var capId = 0;
    var settleId = 0;
    var pendingLoad = false;

    function clearTimers() {
      if (capId) { clearT(capId); capId = 0; }
      if (settleId) { clearT(settleId); settleId = 0; }
    }

    function unveil(g) {
      if (g !== gen) return;
      if (!veiled) return;
      clearTimers();
      pendingLoad = false;
      veiled = false;
      onUnveil();
    }

    function arm() {
      gen += 1;
      var g = gen;
      clearTimers();
      pendingLoad = true;
      veiled = true;
      onVeil();
      if (typeof setT !== "function") { unveil(g); return g; }
      capId = setT(function () { unveil(g); }, capMs);
      return g;
    }

    function onReady() {
      unveil(gen);
    }

    function onLoad(src) {
      if (isBlankSrc(src)) return;
      if (!pendingLoad || !veiled) arm();
      var g = gen;
      pendingLoad = false;
      if (settleId) { clearT(settleId); settleId = 0; }
      if (typeof setT !== "function") { unveil(g); return; }
      settleId = setT(function () { unveil(g); }, settleMs);
    }

    function cancel() {
      gen += 1;
      clearTimers();
      pendingLoad = false;
      if (veiled) {
        veiled = false;
        onUnveil();
      }
    }

    return {
      arm: arm,
      onReady: onReady,
      onLoad: onLoad,
      cancel: cancel,
      isVeiled: function () { return veiled; },
      generation: function () { return gen; }
    };
  }

  var api = {
    create: create,
    isBlankSrc: isBlankSrc,
    CAP_MS: CAP_MS,
    SETTLE_MS: SETTLE_MS
  };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.SRF_WIN_VEIL = api;
})(typeof window !== "undefined" ? window : (typeof global !== "undefined" ? global : this));
