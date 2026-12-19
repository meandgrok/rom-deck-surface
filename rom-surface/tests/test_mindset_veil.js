/* mindset veil: begin / arrive / ready / hard cap / abort / double switch / reduced motion. Fake clock, no browser. */
const assert = require("assert");
const path = require("path");
const api = require(path.join(__dirname, "..", "rom", "mindset-veil.js"));

function clock() {
  let t = 0, id = 0; const timers = new Map(); const ints = new Map();
  return {
    now: () => t,
    setTimeout: (f, ms) => { timers.set(++id, [t + ms, f]); return id; },
    clearTimeout: (i) => timers.delete(i),
    setInterval: (f, ms) => { ints.set(++id, [ms, t + ms, f]); return id; },
    clearInterval: (i) => ints.delete(i),
    advance(ms) {
      const end = t + ms;
      for (;;) {
        let best = null;
        timers.forEach((v, k) => { if (v[0] <= end && (!best || v[0] < best[1][0])) best = [k, v, "t"]; });
        ints.forEach((v, k) => { if (v[1] <= end && (!best || v[1] < (best[2] === "t" ? best[1][0] : best[1][1]))) best = [k, v, "i"]; });
        if (!best) break;
        if (best[2] === "t") { t = best[1][0]; timers.delete(best[0]); best[1][1](); }
        else { t = best[1][1]; best[1][1] += best[1][0]; best[1][2](); }
      }
      t = end;
    }
  };
}
function fake(c, opts) {
  const cls = new Set(); const props = {};
  const html = {
    classList: { add: (...a) => a.forEach((x) => cls.add(x)), remove: (...a) => a.forEach((x) => cls.delete(x)), contains: (x) => cls.has(x) },
    style: { setProperty: (k, v) => { props[k] = v; }, removeProperty: (k) => { delete props[k]; } },
    getAttribute: () => null
  };
  const mem = {}; const events = [];
  const store = { getItem: (k) => (k in mem ? mem[k] : null), setItem: (k, v) => { mem[k] = String(v); }, removeItem: (k) => { delete mem[k]; } };
  const doc = { documentElement: html, dispatchEvent: (e) => { events.push(e.detail && e.detail.reason); }, querySelector: () => null };
  global.CustomEvent = global.CustomEvent || function (n, o) { this.type = n; this.detail = o && o.detail; };
  const v = api.create(Object.assign({ document: doc, window: null, storage: store, reduced: false }, c, opts || {}));
  return { v, cls, props, mem, events, store, doc };
}

// begin paints, writes the seed, fades; the switch refused lifts and clears the seed
(function () {
  const c = clock(); const x = fake(c);
  x.v.begin({ bg: "#7a1f3d", auto: false });
  assert.ok(x.cls.has("srf-veiling")); assert.strictEqual(x.props["--srf-veil-bg"], "#7a1f3d");
  assert.ok(x.mem[api.KEY]);
  x.v.fail();
  assert.ok(x.cls.has("srf-veil-out")); assert.ok(!x.mem[api.KEY], "refused switch clears the seed");
  c.advance(400);
  assert.ok(!x.cls.has("srf-veiling")); assert.strictEqual(x.v.phase(), "idle");
})();

// begin whose answer never comes: the cap lifts it but keeps the seed for the reload that may still come
(function () {
  const c = clock(); const x = fake(c);
  x.v.begin({ bg: "#112233", auto: true });
  c.advance(api.CAP_MS - 1); assert.ok(x.cls.has("srf-veiling") && !x.cls.has("srf-veil-out"));
  c.advance(2); assert.ok(x.cls.has("srf-veil-out"), "cap lifts the old desk's veil");
  assert.ok(x.mem[api.KEY], "seed kept");
  c.advance(400); assert.ok(!x.cls.has("srf-veiling"));
})();

// new desk: fresh seed shows the veil with no fade-in; lifts when layout is ready and nothing pending
(function () {
  const c = clock(); const x = fake(c);
  x.store.setItem(api.KEY, JSON.stringify({ bg: "#445566", auto: false, t: c.now() }));
  assert.strictEqual(x.v.arrive(), true);
  assert.ok(x.cls.has("srf-veiling") && x.cls.has("srf-veil-arrived"));
  let layout = false, pending = 2;
  x.v.attach({ layoutReady: () => layout, pending: () => pending });
  c.advance(1000); assert.ok(!x.cls.has("srf-veil-out"), "waits for layout and roms");
  layout = true; c.advance(300); assert.ok(!x.cls.has("srf-veil-out"), "still waiting on 2 roms");
  pending = 0; c.advance(200); assert.ok(x.cls.has("srf-veil-out"), "lifts once every rom is settled");
  assert.ok(!x.mem[api.KEY]);
  c.advance(400); assert.ok(!x.cls.has("srf-veiling")); assert.deepStrictEqual(x.events, ["ready"]);
})();

// a rom that never reports: the hard cap lifts it anyway; a host that throws cannot hold it either
(function () {
  const c = clock(); const x = fake(c);
  x.store.setItem(api.KEY, JSON.stringify({ bg: "", auto: true, t: c.now() }));
  x.v.arrive();
  x.v.attach({ layoutReady: () => { throw new Error("boom"); }, pending: () => 1 });
  c.advance(api.CAP_MS - 200); assert.ok(!x.cls.has("srf-veil-out"));
  c.advance(300); assert.ok(x.cls.has("srf-veil-out"));
  c.advance(400); assert.deepStrictEqual(x.events, ["timeout"]); assert.ok(!x.cls.has("srf-veiling"));
})();

// never attached (app.js failed to load): still lifts at the cap
(function () {
  const c = clock(); const x = fake(c);
  x.store.setItem(api.KEY, JSON.stringify({ bg: "", auto: true, t: c.now() }));
  x.v.arrive(); c.advance(api.CAP_MS + 400);
  assert.ok(!x.cls.has("srf-veiling"));
})();

// a stale seed (older than the window) is ignored and cleared
(function () {
  const c = clock(); const x = fake(c);
  x.store.setItem(api.KEY, JSON.stringify({ bg: "#000000", auto: false, t: -api.SEED_MAX_MS - 5 }));
  assert.strictEqual(x.v.arrive(), false); assert.ok(!x.cls.has("srf-veiling")); assert.ok(!x.mem[api.KEY]);
})();

// double switch: the second begin keeps one veil, takes the new color, restarts the cap; lift is clean
(function () {
  const c = clock(); const x = fake(c);
  x.v.begin({ bg: "#111111", auto: false }); c.advance(2000);
  x.v.begin({ bg: "#222222", auto: false });
  assert.strictEqual(x.props["--srf-veil-bg"], "#222222"); assert.ok(x.cls.has("srf-veil-arrived"), "no second fade-in");
  c.advance(api.CAP_MS - 100); assert.ok(!x.cls.has("srf-veil-out"), "cap restarted by the second switch");
  c.advance(200); assert.ok(x.cls.has("srf-veil-out"));
  c.advance(400); assert.strictEqual(x.v.phase(), "idle");
  // begin again while fading out: wins back the veil
  x.v.begin({ bg: "#333333", auto: false }); x.v.lift("x"); c.advance(100);
  x.v.begin({ bg: "#444444", auto: false }); c.advance(1000);
  assert.ok(x.cls.has("srf-veiling") && !x.cls.has("srf-veil-out"));
})();

// reduced motion: no fade, gone at once
(function () {
  const c = clock(); const x = fake(c, { reduced: true });
  x.v.begin({ bg: "#7a1f3d", auto: false }); x.v.fail();
  assert.ok(!x.cls.has("srf-veiling") && !x.cls.has("srf-veil-out"));
})();

// colors: only safe values reach the page
assert.strictEqual(api.safeColor("url(http://x)"), "");
assert.strictEqual(api.safeColor("#7a1f3d"), "#7a1f3d");
assert.strictEqual(api.safeColor("rgb(18, 21, 30)"), "rgb(18, 21, 30)");
console.log("ok test_mindset_veil");
