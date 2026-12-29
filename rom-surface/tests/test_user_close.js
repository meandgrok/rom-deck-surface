// Regression test for the person's own close controls, using the host's actual handlers.
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const assert = require("assert");

const src = fs.readFileSync(path.join(__dirname, "..", "rom", "app.js"), "utf8");
const start = src.indexOf("  function cleanDriveText(v) {");
const end = src.indexOf("  window.RosewoodDrive = {");
assert(start >= 0 && end > start);

async function run(options) {
  const listeners = new Set();
  const origin = "http://127.0.0.1:43650";
  const ctx = {
    wins: {}, winDirty: {}, winCallerDirty: {}, winDoc: {}, winItem: {},
    cabActive: {}, CAB_POP: "cc.cab~pop", cab: { pop: false }, taken: null,
    console, URL, Promise, Date,
    setTimeout: (fn) => setTimeout(fn, 15), clearTimeout,
  };
  const window = {
    addEventListener: (t, fn) => listeners.add(fn),
    removeEventListener: (t, fn) => listeners.delete(fn),
  };
  ctx.window = window;
  const frameWin = {};
  if (options.cross) {
    Object.defineProperty(frameWin, "document", { get() { throw new Error("cross-origin"); } });
  } else {
    const html = { dataset: {} };
    if (options.marker !== undefined) html.dataset.dirty = options.marker;
    if (options.title) html.dataset.documentTitle = options.title;
    frameWin.document = { documentElement: html, body: { dataset: {} }, title: "", querySelector: () => null };
    if (options.flag !== undefined) frameWin.__rosewoodDirty = options.flag;
  }
  let sent = 0;
  frameWin.postMessage = (msg) => {
    sent++;
    assert.equal(msg.t, "query-dirty");
    if (options.spoof) {
      for (const fn of [...listeners]) fn({
        source: {}, origin,
        data: { desk: "cc.srf", t: "dirty-state", query_id: msg.query_id, dirty: false }
      });
    }
    if (options.reply) {
      setImmediate(() => {
        for (const fn of [...listeners]) fn({
          source: frameWin, origin,
          data: Object.assign({ desk: "cc.srf", t: "dirty-state", query_id: msg.query_id }, options.reply)
        });
      });
    }
  };
  const w = { spec: { id: "cc.rdm", title: "roseDOC" }, frame: { src: origin + "/rom/cc.rdm/", contentWindow: frameWin }, el: { hidden: false } };
  ctx.wins["cc.rdm"] = w;
  if (options.reportedDirty) ctx.winDirty["cc.rdm"] = { dirty: true };
  if (options.caller) ctx.winCallerDirty["cc.rdm"] = { note: "caller says other.rose" };
  ctx.cabActive["cc.rdm"] = "/papers/actual.rosedoc";
  ctx.originOf = (u) => new URL(u).origin;
  ctx.frameCanReceive = () => true;
  ctx.winName = () => "roseDOC";
  ctx.isCabId = () => false;
  let closed = false;
  ctx.closeWin = () => { closed = true; delete ctx.wins["cc.rdm"]; };
  const exits = [];
  ctx.exitTakeover = () => { exits.push(ctx.taken); ctx.taken = null; };
  const realClose = ctx.closeWin;
  ctx.closeWin = (target) => { assert.equal(target, w); realClose(); };
  ctx.queryTimeout = options.timeout || 15;
  ctx.setTimeout = (fn) => setTimeout(fn, ctx.queryTimeout);
  if (options.noFrame) w.frame = null;
  if (options.throwQuery) ctx.originOf = () => { throw new Error("unavailable"); };
  const prompts = [];
  let answer = null;
  window.RosewoodModal = {
    confirm: (o) => {
      prompts.push(o);
      return new Promise((resolve) => { answer = resolve; });
    }
  };
  const acks = [];
  ctx.__ack = (id, body) => acks.push(body);
  const handlers = {};
  const clsB = { addEventListener: (t, fn) => { handlers["x"] = fn; } };
  ctx.$ = (s) => s.includes('"close"') ? clsB : null;
  ctx.bar = {};
  ctx.el = { addEventListener() {}, classList: { contains() { return false; } } };
  ctx.hideCtx = () => {};
  ctx.pillsEl = { addEventListener: (t, fn) => { if (t === "contextmenu") handlers.dock = fn; } };
  ctx.pins = [];
  let menu = null;
  ctx.openMenu = (items) => { menu = items; };
  vm.createContext(ctx);
  vm.runInContext(src.slice(start, end) + "\ndriveAck = __ack;", ctx);

  // Run the actual event-handler source from the host for each user control.
  function line(prefix, occurrence = 0) {
    const found = src.split("\n").filter(l => l.includes(prefix));
    assert(found.length > occurrence, "missing handler: " + prefix);
    return found[occurrence];
  }
  ctx.w = w;
  ctx.clsB = clsB;
  ctx.e = { stopPropagation() {}, preventDefault() {}, clientX: 0, clientY: 0,
    target: { closest: () => ({ getAttribute: () => "cc.rdm" }) } };
  vm.runInContext("var clsB = globalThis.clsB;", ctx);
  ctx.menuRun = () => {
    assert(menu, "menu opened");
    menu.find(item => item && item.label === "Close").fn();
  };

  function trigger(route) {
    if (route === "x") {
      vm.runInContext(line("if (clsB) clsB.addEventListener"), ctx);
      handlers.x(ctx.e);
    } else if (route === "dock") {
      const item = line('{ label: "Close", off: !w');
      vm.runInContext("openMenu([" + item + "]);", ctx);
      ctx.menuRun();
    } else if (route === "menu") {
      ctx.showWinMenu(w, 0, 0);
      ctx.menuRun();
    } else if (route === "message") {
      ctx.d = { t: "close" };
      vm.runInContext("{ const d = globalThis.d; if (false) {} " +
        line('else if (d.t === "close")') + " }", ctx);
    }
  }
  const a = src.indexOf("  function showWinMenu(w, cx, cy) {");
  const b = src.indexOf("\n  }\n", a) + 5;
  vm.runInContext(src.slice(a, b), ctx);

  const settle = () => new Promise(r => setTimeout(r, 60));
  return { ctx, w, prompts, acks, trigger, settle, exits, listeners,
    closed: () => closed,
    answer: (yes) => { assert(answer); const fn = answer; answer = null; fn(yes); } };
}

(async () => {
  for (const route of ["x", "dock", "menu", "message"]) {
    let t = await run({ reply: { dirty: false } });
    t.trigger(route); await t.settle();
    assert(t.closed(), route + ": clean window closes");
    assert.equal(t.prompts.length, 0, route + ": clean window does not ask");

    t = await run({ reply: { dirty: true } });
    t.ctx.taken = t.w;
    t.trigger(route); t.trigger(route); t.trigger(route === "x" ? "dock" : "x");
    await t.settle();
    assert.equal(t.prompts.length, 1, route + ": repeated close asks once");
    assert.equal(t.closed(), false);
    assert.equal(t.prompts[0].danger, true, "safe choice gets focus");
    t.answer(false); await t.settle();
    assert.equal(t.closed(), false, route + ": stay keeps window");
    assert.equal(t.ctx.taken, t.w, route + ": stay keeps full screen");

    t.trigger(route); await t.settle();
    assert.equal(t.prompts.length, 2, route + ": can ask again after staying");
    t.answer(true); await t.settle();
    assert(t.closed(), route + ": leave closes");
    assert.equal(t.ctx.taken, null);
    assert.equal(t.listeners.size, 0);
  }

  for (const options of [
    { cross: true }, { noFrame: true }, { throwQuery: true },
    { marker: "false" }, { reply: { dirty: false }, cross: true },
    { reply: { title: "Older ROM" } }, { spoof: true, cross: true }
  ]) {
    const t = await run(options);
    t.trigger("x"); await t.settle();
    assert(t.closed(), "silent or clean ROM closes: " + JSON.stringify(options));
    assert.equal(t.prompts.length, 0);
    assert.equal(t.listeners.size, 0);
  }

  for (const options of [
    { cross: true, reportedDirty: true }, { marker: "true" },
    { flag: true }, { caller: true }, { throwQuery: true, reportedDirty: true },
    { reply: { dirty: false }, reportedDirty: true },
    { reply: { dirty: true } }
  ]) {
    const t = await run(options);
    t.trigger("x"); await t.settle();
    assert.equal(t.closed(), false);
    assert.equal(t.prompts.length, 1, "dirty ROM asks: " + JSON.stringify(options));
    t.answer(false); await t.settle();
    assert.equal(t.closed(), false);
  }

  // Drive keeps refusing dirty or unknown windows and never opens a dialog.
  for (const options of [{ reply: { dirty: true } }, { cross: true }]) {
    const t = await run(options);
    t.ctx.applyDriveOp({ action: "close", id: "cc.rdm", cmd_id: "1" });
    await t.settle();
    assert.equal(t.closed(), false);
    assert.equal(t.acks[0].refused, true);
    assert.equal(t.prompts.length, 0);
  }
  {
    const t = await run({ reply: { dirty: true } });
    t.trigger("x"); await t.settle();
    t.ctx.applyDriveOp({ action: "close", id: "cc.rdm", cmd_id: "2" });
    await t.settle();
    assert.equal(t.acks[0].refused, true);
    assert.equal(t.prompts.length, 1);
    t.ctx.applyDriveOp({ action: "close", id: "cc.rdm", cmd_id: "3", force: true });
    assert(t.closed());
    assert.equal(t.acks[1].ok, true);
    const replacement = { spec: { id: "cc.rdm" }, frame: null, el: {} };
    t.ctx.wins["cc.rdm"] = replacement;
    let closes = 0;
    t.ctx.closeWin = () => { closes++; };
    t.answer(true); await t.settle();
    assert.equal(closes, 0, "an old answer does not close a reopened window");
  }

  // Every remaining user-initiated close goes through the same check.
  const direct = [...src.matchAll(/\bcloseWin\(([^)]*)\)/g)].map(m => m[1]);
  assert.deepEqual(direct, ["w", "wins[CAB_POP]", "w", "w", "wc", "w", "wins[FIND_WIN]"],
    "direct closes are limited to the approved close, Drive, and system removal");

  console.log("user close tests passed");
})().catch((e) => { console.error(e); process.exit(1); });
