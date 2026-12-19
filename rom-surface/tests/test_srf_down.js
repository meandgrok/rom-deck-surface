/* sleep-fix: "Surface stopped" screen. Fake clock and fetch, no browser, no server. */
const assert = require("assert");
const path = require("path");
const api = require(path.join(__dirname, "..", "rom", "srf-down.js"));

function rig(opts) {
  let t = 0, id = 0; const timers = new Map();
  const r = { up: true, launcher: "ok", calls: [], reloads: 0, renders: [] };
  const settle = () => new Promise((res) => setImmediate(res));
  r.fetch = (u, o) => {
    r.calls.push([u, o && o.method]);
    if (u.indexOf("/api/surface/start") >= 0) {
      if (r.launcher === "down") return Promise.reject(new Error("refused"));
      return Promise.resolve({ json: () => Promise.resolve(r.launcher === "ok" ? { ok: true, new_pid: 9 } : { ok: false, message: "port held" }) });
    }
    return r.up ? Promise.resolve({ ok: true }) : Promise.reject(new Error("refused"));
  };
  r.d = api.create(Object.assign({
    fetch: r.fetch, now: () => t,
    setTimeout: (f, ms) => { timers.set(++id, [t + ms, f]); return id; },
    clearTimeout: (i) => timers.delete(i),
    hostname: "127.0.0.1", linux: true,
    reload: () => { r.reloads++; }, render: (st) => r.renders.push(Object.assign({}, st))
  }, opts || {}));
  r.advance = async (ms) => {
    const end = t + ms;
    for (;;) {
      await settle();
      let best = null;
      timers.forEach((v, k) => { if (v[0] <= end && (!best || v[0] < best[1][0])) best = [k, v]; });
      if (!best) break;
      t = best[1][0]; timers.delete(best[0]); best[1][1]();
    }
    t = end; await settle();
  };
  return r;
}

(async () => {
  // up: periodic pings, no screen
  let r = rig(); r.d.start(); await r.advance(35000);
  assert.strictEqual(r.d.state.state, "up"); assert.ok(r.calls.filter((c) => c[0] === "/api/alive").length >= 4);

  // server dies: two failed pings -> stopped screen; comes back -> reload once
  r = rig(); r.d.start(); await r.advance(1000); r.up = false; await r.advance(12000);
  assert.strictEqual(r.d.state.state, "down");
  const w = r.d.words();
  assert.ok(/This laptop.s Surface stopped/.test(w.title), w.title);
  assert.ok(/not the LAN or Command Station/.test(w.body), w.body);
  r.up = true; await r.advance(5000);
  assert.strictEqual(r.d.state.state, "back"); assert.strictEqual(r.reloads, 1);

  // one blip is not a stop
  r = rig(); r.d.start(); await r.advance(1000); r.up = false; await r.advance(10000); r.up = true; await r.advance(3000);
  assert.strictEqual(r.d.state.state, "up");

  // after wake: visibilitychange/online/focus ping at once
  r = rig(); r.d.start(); await r.advance(500); r.up = false; r.d.wake(); await r.advance(2000);
  assert.strictEqual(r.d.state.state, "down");

  // Restart asks the launcher (POST) and then reloads when Surface answers
  r = rig(); r.d.start(); r.up = false; await r.advance(12000);
  await r.d.restart();
  assert.ok(r.calls.some((c) => c[0] === "http://127.0.0.1:43170/api/surface/start" && c[1] === "POST"));
  assert.ok(/starting/.test(r.d.state.msg), r.d.state.msg);
  r.up = true; await r.advance(5000); assert.strictEqual(r.reloads, 1);

  // launcher down too: says so plainly and keeps retrying
  r = rig(); r.d.start(); r.up = false; await r.advance(12000); r.launcher = "down";
  await r.d.restart();
  assert.ok(/can.t restart Surface by itself/.test(r.d.state.msg), r.d.state.msg);
  r.up = true; await r.advance(5000); assert.strictEqual(r.reloads, 1);

  // launcher answers not-ok: its message shows
  r = rig(); r.d.start(); r.up = false; await r.advance(12000); r.launcher = "bad";
  await r.d.restart(); assert.ok(/port held/.test(r.d.state.msg), r.d.state.msg);

  // LAN guest: no restart, guest wording
  r = rig({ hostname: "192.168.4.28", linux: false }); r.d.start(); r.up = false; await r.advance(12000);
  assert.strictEqual(r.d.state.local, false);
  await r.d.restart(); assert.ok(!r.calls.some((c) => /surface\/start/.test(c[0])));
  assert.ok(/192\.168\.4\.28/.test(r.d.words().body));

  // Windows (CS9): "this computer", no Command Station line
  r = rig({ linux: false }); assert.ok(/This computer.s Surface stopped/.test(r.d.words().title));
  assert.ok(!/Command Station/.test(r.d.words().body));

  // Update restarts Surface on purpose: hushed, no screen
  r = rig(); r.d.start(); r.d.hush(90000); r.up = false; await r.advance(60000);
  assert.strictEqual(r.d.state.state, "up");

  console.log("srf-down: all ok");
})().catch((e) => { console.error(e); process.exit(1); });
