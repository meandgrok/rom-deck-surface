/* win-veil 20261121: ready / settle / cap, stale events, and re-arm on reload. */
"use strict";

const fs = require("fs");
const path = require("path");
const assert = require("assert");

const api = require(path.join(__dirname, "..", "rom", "win-veil.js"));
assert.strictEqual(api.CAP_MS, 2500, "hard cap is 2.5s");
assert.strictEqual(api.SETTLE_MS, 180, "short settle after iframe load");
assert.ok(api.isBlankSrc(""), "empty is blank");
assert.ok(api.isBlankSrc("about:blank"), "about:blank is blank");
assert.ok(api.isBlankSrc("about:blank#blocked"), "about:blank# is blank");
assert.ok(!api.isBlankSrc("http://127.0.0.1:43177/rom/abujo/"), "rom url is not blank");

function clock() {
  var t = 0, seq = 0, jobs = [];
  return {
    now: function () { return t; },
    setTimeout: function (fn, ms) {
      var id = ++seq;
      jobs.push({ id: id, fn: fn, at: t + (+ms || 0), live: true });
      return id;
    },
    clearTimeout: function (id) {
      jobs.forEach(function (j) { if (j.id === id) j.live = false; });
    },
    advance: function (ms) {
      t += +ms || 0;
      var due = jobs.filter(function (j) { return j.live && j.at <= t; })
        .sort(function (a, b) { return a.at - b.at || a.id - b.id; });
      due.forEach(function (j) {
        if (!j.live) return;
        j.live = false;
        j.fn();
      });
    },
    pending: function () { return jobs.filter(function (j) { return j.live; }).length; }
  };
}

function make(ck, extra) {
  var events = [];
  var opts = Object.assign({
    setTimeout: ck.setTimeout,
    clearTimeout: ck.clearTimeout,
    onVeil: function () { events.push("veil"); },
    onUnveil: function () { events.push("unveil"); }
  }, extra || {});
  return { v: api.create(opts), events: events, ck: ck };
}

// arm veils immediately; ready unveils before the cap
(function () {
  var x = make(clock());
  x.v.arm();
  assert.strictEqual(x.v.isVeiled(), true);
  assert.deepStrictEqual(x.events, ["veil"]);
  x.v.onReady();
  assert.strictEqual(x.v.isVeiled(), false);
  assert.deepStrictEqual(x.events, ["veil", "unveil"]);
  x.ck.advance(3000);
  assert.deepStrictEqual(x.events, ["veil", "unveil"], "cap must not unveil twice");
})();

// hard cap unveils even with no ready/load
(function () {
  var x = make(clock());
  x.v.arm();
  x.ck.advance(2499);
  assert.strictEqual(x.v.isVeiled(), true, "still veiled just before the cap");
  x.ck.advance(1);
  assert.strictEqual(x.v.isVeiled(), false);
  assert.deepStrictEqual(x.events, ["veil", "unveil"]);
})();

// iframe load + short settle unveils when embed never speaks
(function () {
  var x = make(clock());
  x.v.arm();
  x.v.onLoad("http://127.0.0.1:43177/rom/abujo/?mindset=demo-night");
  assert.strictEqual(x.v.isVeiled(), true, "still veiled during settle");
  x.ck.advance(179);
  assert.strictEqual(x.v.isVeiled(), true);
  x.ck.advance(1);
  assert.strictEqual(x.v.isVeiled(), false);
  assert.deepStrictEqual(x.events, ["veil", "unveil"]);
})();

// about:blank load does not start settle or unveil
(function () {
  var x = make(clock());
  x.v.arm();
  x.v.onLoad("about:blank");
  x.v.onLoad("");
  x.ck.advance(180);
  assert.strictEqual(x.v.isVeiled(), true, "blank load is ignored");
  x.v.onReady();
  assert.strictEqual(x.v.isVeiled(), false);
})();

// later navigation/reload re-arms; stale ready from the previous gen is ignored
(function () {
  var x = make(clock());
  x.v.arm();
  x.v.onReady();
  assert.strictEqual(x.v.isVeiled(), false);
  var g1 = x.v.generation();
  x.v.onLoad("http://127.0.0.1:43177/rom/abujo/"); // reload while visible
  assert.strictEqual(x.v.isVeiled(), true, "reload re-arms the veil");
  assert.ok(x.v.generation() > g1);
  // a stale cap/ready from gen 1 must not stick: fire ready? current gen should accept current ready
  x.ck.advance(180);
  assert.strictEqual(x.v.isVeiled(), false, "reload uses load+settle");
  // arm again, then re-arm before cap; old cap must not unveil the new veil early
  x.v.arm();
  x.ck.advance(2000); // 2s into first cap, but... this is the current cap
  x.v.arm(); // new gen, cap resets
  x.ck.advance(2000);
  assert.strictEqual(x.v.isVeiled(), true, "previous cap cannot unveil a newer arm");
  x.ck.advance(500);
  assert.strictEqual(x.v.isVeiled(), false);
})();

// ready wins over a pending settle
(function () {
  var x = make(clock());
  x.v.arm();
  x.v.onLoad("http://127.0.0.1:43177/rom/iox/");
  x.ck.advance(50);
  x.v.onReady();
  assert.strictEqual(x.v.isVeiled(), false);
  x.ck.advance(500);
  assert.deepStrictEqual(x.events, ["veil", "unveil"]);
})();

// no promise/microtask retry path in the source
(function () {
  var src = fs.readFileSync(path.join(__dirname, "..", "rom", "win-veil.js"), "utf8");
  assert.ok(src.indexOf("setTimeout") >= 0, "waits use setTimeout");
  assert.ok(!/\.then\s*\(/.test(src), "no promise then() retry in win-veil");
  var css = fs.readFileSync(path.join(__dirname, "..", "rom", "app.css"), "utf8");
  assert.ok(css.indexOf("srf-win-veil") >= 0, "veil styles in app.css");
  assert.ok(css.indexOf("prefers-reduced-motion") >= 0, "reduced motion skips the fade");
  assert.ok(css.indexOf("color-scheme") >= 0, "color-scheme keeps the iframe canvas from going white");
  var idx = fs.readFileSync(path.join(__dirname, "..", "rom", "index.html"), "utf8");
  assert.ok(idx.indexOf("win-veil.js?v=20261121-winveil") >= 0, "win-veil cache bust");
  assert.ok(idx.indexOf("app.js?v=20261213-cabhead") >= 0, "app.js cache bust");
  assert.ok(idx.indexOf("app.css?v=20261213-cabhead") >= 0, "app.css cache bust");
  assert.ok(idx.indexOf("mindset-cover.js") < 0, "cover stays off");
  var app = fs.readFileSync(path.join(__dirname, "..", "rom", "app.js"), "utf8");
  assert.ok(app.indexOf("SRF_WIN_VEIL") >= 0, "app wires the veil");
  assert.ok(app.indexOf("mindset-ready") >= 0, "app listens for embed ready");
  assert.ok(app.indexOf("setFrameSrc") >= 0, "src changes re-arm the veil");
})();

console.log("ok - win-veil ready/cap/reload");
