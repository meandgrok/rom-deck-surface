/* livesheet: __dsc.reloadSheets swaps each painted sheet for a cache-busted twin, no flash. */
"use strict";
const fs = require("fs");
const path = require("path");
const assert = require("assert");
const vm = require("vm");

const root = path.join(__dirname, "..");
const dsc = fs.readFileSync(path.join(root, "..", "skins", "dsc-load.js"), "utf8");
const app = fs.readFileSync(path.join(root, "rom", "app.js"), "utf8");
const emb = fs.readFileSync(path.join(root, "rom", "desk-embed.js"), "utf8");

assert.ok(dsc.indexOf("reloadSheets: reloadSheets") >= 0, "__dsc.reloadSheets is exposed");
assert.ok(dsc.indexOf("(?<!") < 0 && dsc.indexOf("(?<=") < 0, "no lookbehind in dsc-load.js");
assert.ok(dsc.indexOf("if (d.rev != null)") >= 0, "the launcher's rev counter is followed");
assert.ok(app.indexOf('"/skins/rev"') >= 0 && app.indexOf('t: "sheets"') >= 0, "desk polls /skins/rev and tells hosted windows");
assert.ok(emb.indexOf('d.t === "sheets"') >= 0, "desk-embed reloads sheets on the desk's word");

// run the real function against a tiny DOM
const a = dsc.indexOf("  var SHEET_IDS = ");
const b = dsc.indexOf("  function reloadSheets() {", a);
const c = dsc.indexOf("\n  }\n", dsc.indexOf("old.parentNode.insertBefore(twin", b)) + 5;
assert.ok(a > 0 && b > a && c > b, "reloadSheets markers");
const src = dsc.slice(a, c) + "\nthis.reloadSheets = reloadSheets;\n";

function setup() {
  const kids = [];
  const head = {
    removeChild(x) { const i = kids.indexOf(x); if (i >= 0) kids.splice(i, 1); x.parentNode = null; },
    insertBefore(n, ref) { n.parentNode = head; kids.splice(ref ? kids.indexOf(ref) : kids.length, 0, n); },
  };
  function el(tag, id) {
    return { tag, id: id || "", attrs: {}, parentNode: null, ls: {},
      get nextSibling() { return kids[kids.indexOf(this) + 1] || null; },
      setAttribute(k, v) { this.attrs[k] = String(v); },
      getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; },
      hasAttribute(k) { return k in this.attrs; },
      removeAttribute(k) { delete this.attrs[k]; },
      addEventListener(t, f) { (this.ls[t] = this.ls[t] || []).push(f); },
      fire(t) { (this.ls[t] || []).splice(0).forEach((f) => f()); } };
  }
  const mk = (id, href) => { const e = el("link", id); e.attrs.href = href; e.attrs["data-dsc-href"] = href; head.insertBefore(e, null); return e; };
  const oldTokens = mk("dsc-tokens", "/skins/x.abc/tokens.css?v=3");
  const oldRom = mk("dsc-rom", "/skins/x.abc/roms/r.css?v=3");
  const draft = el("style", "dsc-draft-tokens"); head.insertBefore(draft, null);
  const de = el("html"); de.attrs["data-dsc-skin"] = "x.abc"; de.attrs["data-theme"] = "X"; de.attrs["data-scheme"] = "dark";
  const events = [];
  const doc = { documentElement: de, getElementById: (id) => kids.find((e) => e.id === id) || null,
    createElement: (t) => el(t) };
  const ctx = { document: doc, Date, String, tintRecheck: () => events.push("tint"),
    changed: (s) => events.push("changed:" + s.code + ":" + s.name + ":" + s.scheme) };
  vm.runInNewContext(src, ctx);
  return { kids, ctx, oldTokens, oldRom, draft, events };
}

// 1. a twin goes in right after each old sheet; the old one stays until its twin loads; drafts stay last
let s = setup();
s.ctx.reloadSheets();
assert.deepStrictEqual(s.kids.map((e) => e.id), ["dsc-tokens", "", "dsc-rom", "", "dsc-draft-tokens"], "twins sit right after their sheets");
const tw = s.kids[1], tr = s.kids[3];
assert.ok(/^\/skins\/x\.abc\/tokens\.css\?v=3&r=\d+$/.test(tw.attrs.href), "cache-buster rides the existing ?v=");
assert.strictEqual(s.events.length, 0, "nothing finished yet");
tw.fire("load");
assert.ok(s.kids.indexOf(s.oldTokens) < 0, "old tokens dropped after the twin loaded");
assert.strictEqual(tw.id, "dsc-tokens", "twin takes the id");
assert.strictEqual(tw.attrs["data-dsc-href"], "/skins/x.abc/tokens.css?v=3", "twin keeps the sheet's own address");
assert.ok(s.kids.indexOf(s.oldRom) >= 0, "the other old sheet stays until its twin loads");
assert.strictEqual(s.events.length, 0, "not every twin loaded: no event yet");
tr.fire("load");
assert.ok(s.kids.indexOf(s.oldRom) < 0 && tr.id === "dsc-rom", "rom sheet swapped too");
assert.deepStrictEqual(s.events, ["tint", "changed:x.abc:X:dark"], "tints re-read and dsc:change fired once");
assert.strictEqual(s.kids[s.kids.length - 1], s.draft, "drafts stay last");

// 2. a second call while twins are loading does not stack more twins
s = setup();
s.ctx.reloadSheets(); s.ctx.reloadSheets();
assert.strictEqual(s.kids.length, 5, "no extra twins while a swap is pending");

// 3. a twin that fails keeps the old sheet
s = setup();
s.ctx.reloadSheets();
const bad = s.kids[1];
bad.fire("error");
assert.ok(s.kids.indexOf(s.oldTokens) >= 0 && s.kids.indexOf(bad) < 0, "failed twin dropped, old sheet kept");
assert.ok(!s.oldTokens.hasAttribute("data-dsc-swap"), "the old sheet can be reloaded again");

// 4. the sheet changed address while the twin loaded (another skin was painted): the stale twin is dropped
s = setup();
s.ctx.reloadSheets();
const stale = s.kids[1];
s.oldTokens.attrs["data-dsc-href"] = "/skins/y.def/tokens.css?v=1";
stale.fire("load");
assert.ok(s.kids.indexOf(stale) < 0 && s.kids.indexOf(s.oldTokens) >= 0, "stale twin dropped, painted sheet kept");

console.log("test_dsc_reload_sheets: ok");