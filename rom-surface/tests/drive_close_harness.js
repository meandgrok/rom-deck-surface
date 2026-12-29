// Runs the host's actual Drive close handler against simulated ROM frames.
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
  let done;
  const ackPromise = new Promise((r) => { done = r; });
  ctx.__ack = (id, body) => done(body);
  ctx.syncDriveState = () => {};
  vm.createContext(ctx);
  vm.runInContext(src.slice(start, end) + String.fromCharCode(10) + 'driveAck = __ack;', ctx);
  ctx.applyDriveOp({ action: "close", id: "cc.rdm", cmd_id: "1", force: !!options.force, deadline: options.deadline });
  const ack = await ackPromise;
  assert.equal(listeners.size, 0);
  if (!options.force) assert.equal(sent, 1);
  return { closed, ack };
}

(async () => {
  let r = await run({ reply: { dirty: false, title: "Actual Paper", item: "/papers/actual.rosedoc" }, cross: true });
  assert.equal(r.closed, true);

  r = await run({ reply: { dirty: true, title: "Actual Paper", item: "/papers/actual.rosedoc" }, cross: true });
  assert.equal(r.closed, false);
  assert.equal(r.ack.reason, "unsaved edits in Actual Paper");

  r = await run({ cross: true });
  assert.equal(r.closed, false);
  assert.equal(r.ack.refused, true);
  assert.equal(r.ack.unconfirmed, true);
  assert.equal(r.ack.reason, "can't confirm saved, pass --force");

  r = await run({ cross: true, spoof: true });
  assert.equal(r.closed, false);

  r = await run({ reply: { title: "Actual Paper" }, cross: true });
  assert.equal(r.closed, false);

  r = await run({ marker: "false" });
  assert.equal(r.closed, true);

  r = await run({ flag: false });
  assert.equal(r.closed, true);

  r = await run({ marker: "true", title: "Actual Paper", reply: { dirty: false } });
  assert.equal(r.closed, false);
  assert.equal(r.ack.reason, "unsaved edits in Actual Paper");

  r = await run({ flag: true });
  assert.equal(r.closed, false);

  r = await run({ reportedDirty: true, reply: { dirty: false } });
  assert.equal(r.closed, false);

  r = await run({ caller: true, reply: { dirty: false, title: "Actual Paper", item: "/papers/actual.rosedoc" } });
  assert.equal(r.closed, false);
  assert.equal(r.ack.reason, "unsaved edits in Actual Paper [marked dirty by caller: caller says other.rose]");

  r = await run({ reply: { dirty: false }, deadline: 1 });
  assert.equal(r.closed, false);

  r = await run({ cross: true, force: true });
  assert.equal(r.closed, true);
  console.log("drive close harness: 14 cases passed");
})().catch((e) => { console.error(e); process.exit(1); });
