#!/usr/bin/env node
/* Prove desk-embed paint-wait cannot starve macrotasks when fonts.ready is
   already settled but a stylesheet is still loading. */
"use strict";

const fs = require("fs");
const path = require("path");
const assert = require("assert");

const oldGo = `
  function flushPaintWait() {
    if (paintScheduled) return;
    paintScheduled = true;
    function fire() {
      paintScheduled = false;
      if (!paintGaveUp && !paintNowReady()) {
        flushPaintWait();
        return;
      }
      var fns = paintWaiters.splice(0, paintWaiters.length);
      for (var i = 0; i < fns.length; i++) try { fns[i](); } catch (e) {}
    }
    function go() {
      if (!paintGaveUp && !paintNowReady()) {
        paintScheduled = false;
        try {
          if (document.fonts && document.fonts.ready) document.fonts.ready.then(function () { flushPaintWait(); }, function () { flushPaintWait(); });
        } catch (e) {}
        return;
      }
      fire();
    }
    go();
  }
`;

function runSched(kind, src, maxCalls) {
  return new Promise((resolve) => {
    let calls = 0;
    let macroRan = false;
    const document = {
      fonts: { status: "loaded", ready: Promise.resolve() },
      querySelectorAll: () => []
    };
    // paintNowReady always false until give-up (stylesheet still "loading")
    let paintGaveUp = false;
    let paintScheduled = false;
    const paintWaiters = [];
    function paintNowReady() { return paintGaveUp; }
    const body = `"use strict";
      var paintGaveUp = false, paintScheduled = false, paintWaiters = [];
      var document = this.document;
      var calls = 0;
      function paintNowReady() { calls++; if (this.onCall) this.onCall(calls); return paintGaveUp; }
      ${src}
      flushPaintWait();
      setTimeout(function () { paintGaveUp = true; this.macroRan = true; this.calls = calls; }, 30);
    `;
    const ctx = { document, macroRan: false, calls: 0, onCall(n) { if (n > (maxCalls || 20000)) { ctx.exploded = true; } } };
    const fn = new Function("return (function () { " + body + " }).call(this);");
    try { fn.call(ctx); } catch (e) { resolve({ kind, error: String(e) }); return; }
    setTimeout(() => {
      resolve({ kind, macroRan: ctx.macroRan, calls: ctx.calls, exploded: !!ctx.exploded });
    }, 80);
  });
}

async function proveOldHangs() {
  let calls = 0;
  let stopped = false;
  const document = { fonts: { status: "loaded", ready: Promise.resolve() } };
  let paintGaveUp = false;
  let paintScheduled = false;
  function paintNowReady() {
    calls += 1;
    if (calls > 400) { stopped = true; return true; } // brake so this test itself cannot hang
    return false;
  }
  function flushPaintWait() {
    if (paintScheduled) return;
    paintScheduled = true;
    function go() {
      if (!paintGaveUp && !paintNowReady()) {
        paintScheduled = false;
        document.fonts.ready.then(function () { flushPaintWait(); }, function () { flushPaintWait(); });
        return;
      }
    }
    go();
  }
  flushPaintWait();
  const result = await new Promise(function (resolve) {
    const t = setTimeout(function () { resolve({ how: "macro", calls: calls, stopped: stopped }); }, 40);
    function tick() {
      if (calls > 200) { clearTimeout(t); resolve({ how: "spin", calls: calls, stopped: stopped }); return; }
      queueMicrotask(tick);
    }
    queueMicrotask(tick);
  });
  return result;
}

async function proveNewLetsMacroRun() {
  let calls = 0;
  let paintGaveUp = false;
  let paintScheduled = false;
  let waiterRan = false;
  let macroRan = false;
  function paintNowReady() { calls += 1; return paintGaveUp; }
  function flushPaintWait() {
    if (paintScheduled) return;
    paintScheduled = true;
    function retry() {
      paintScheduled = false;
      setTimeout(function () { flushPaintWait(); }, 50);
    }
    function fire() {
      paintScheduled = false;
      if (!paintGaveUp && !paintNowReady()) { retry(); return; }
      waiterRan = true;
    }
    function go() {
      if (!paintGaveUp && !paintNowReady()) { retry(); return; }
      fire();
    }
    go();
  }
  flushPaintWait();
  setTimeout(function () { paintGaveUp = true; macroRan = true; flushPaintWait(); }, 30);
  await new Promise((r) => setTimeout(r, 120));
  return { calls, macroRan, waiterRan };
}

(async () => {
  const old = await proveOldHangs();
  assert.ok(old.how === "spin" && old.calls > 200, "old fonts.ready.then path should microtask-spin (got " + JSON.stringify(old) + ")");
  const neu = await proveNewLetsMacroRun();
  assert.ok(neu.macroRan, "macrotask must run under the new retry");
  assert.ok(neu.waiterRan, "give-up should fire waiters");
  assert.ok(neu.calls < 20, "new retry should be timer-paced, not a spin (got " + neu.calls + ")");

  // source guard on the real file
  const roots = [
    path.resolve(__dirname, "../rom/desk-embed.js"),
    path.resolve(__dirname, "../desk-embed.js"),
  ];
  let src = "";
  let used = "";
  for (const p of roots) {
    if (fs.existsSync(p)) {
      const t = fs.readFileSync(p, "utf8");
      if (t.indexOf("function flushPaintWait") >= 0) { src = t; used = p; if (t.indexOf("retry on a macrotask") >= 0) break; }
    }
  }
  assert.ok(src, "desk-embed.js with flushPaintWait not found");
  assert.ok(src.indexOf("retry on a macrotask") >= 0, "desk-embed.js is missing the 20261121 macrotask retry fix (" + used + ")");
  assert.ok(!/fonts\.ready\.then\(function \(\) \{ flushPaintWait\(\); \}/.test(src), "desk-embed.js still retries via fonts.ready.then");
  console.log("ok - desk-embed paint-wait macrotask retry (" + used + ")");
  console.log("    old spin:", old.how, old.calls, "new calls:", neu.calls);
})().catch((e) => { console.error(e && e.stack || e); process.exit(1); });
