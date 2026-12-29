/* CAB_FOLLOW 20261120: Surface CAB tracks the front window's last file. */
"use strict";
const fs = require("fs");
const path = require("path");
const assert = require("assert");

const surfaceApp = path.join(__dirname, "..", "rom", "app.js");
const surfaceIdx = path.join(__dirname, "..", "rom", "index.html");
const datboxApp = path.join(__dirname, "..", "..", "..", "DATBOX", "prod", "dbx_sys", "app.js");
const cabApp = path.join(__dirname, "..", "..", "..", "CAB", "prod", "cab_sys", "app.js");

const app = fs.readFileSync(surfaceApp, "utf8");
const idx = fs.readFileSync(surfaceIdx, "utf8");
// DATBOX and CAB live beside ROM DECK in the full Pocket ROMs tree. A standalone checkout of
// ROM DECK does not include them, so their source checks are skipped there.
const haveSiblings = fs.existsSync(datboxApp) && fs.existsSync(cabApp);
const dbx = haveSiblings ? fs.readFileSync(datboxApp, "utf8") : "";
const cab = haveSiblings ? fs.readFileSync(cabApp, "utf8") : "";

assert.ok(app.indexOf("var cabActive = {};") >= 0, "cabActive store");
assert.ok(app.includes([
  '    else if (d.t === "active") {',
  '      var activeId = w.spec && w.spec.id;',
  '      if (activeId) {',
  '        delete winItem[activeId];',
  '        if (winDoc[activeId] && winDoc[activeId].item !== String(d.path || "")) delete winDoc[activeId];',
  '      }',
  '      cabRelay(d.path, w);',
  '    }',
].join("\n")), "active passes window");
assert.ok(app.indexOf("if (typeof cabFollow === \"function\") cabFollow(w);") >= 0, "front calls cabFollow");
assert.ok(app.indexOf("if (cabActive) delete cabActive[id];") >= 0, "closeWin clears store");
assert.ok(idx.indexOf("app.js?v=20261213-cabhead") >= 0, "surface cache bust");
if (haveSiblings) {
  assert.ok(dbx.indexOf("function announceActive()") >= 0, "DATBOX announceActive");
  assert.ok(/if \(j\.ok\) announceActive\(\);/.test(dbx), "DATBOX announces on load");
  assert.ok(dbx.indexOf("de.post(\"active\", { path:") >= 0, "DATBOX posts active path");
  assert.ok(cab.indexOf("if (fromDesk && pinned) return;") >= 0, "CAB pin still holds");
  assert.ok(cab.indexOf("d.t !== \"active\"") >= 0, "CAB still listens for active");
} else {
  console.log("test_cab_follow_focus.js: DATBOX/CAB sources not beside this checkout; sibling checks skipped");
}

// Behaviour: the same helpers as rom/app.js, with cabSend recording to a list.
var CAB_POP = "cc.cab~pop";
var cabActive = {};
var sent = [];
function cabIsWin(w) {
  return !!(w && w.spec && (w.spec.id === CAB_POP || w.spec.chip === "cc.cab" || w.spec.parent === "cc.cab"));
}
function cabSend(path) {
  path = String(path || "");
  if (!path) return;
  sent.push(path);
}
function cabRelay(path, w) {
  path = String(path || "");
  if (w && cabIsWin(w)) return;
  if (w && w.spec && w.spec.id) {
    if (path) cabActive[w.spec.id] = path;
    else delete cabActive[w.spec.id];
    if (!w.el || !w.el.classList.contains("is-front")) return;
  }
  cabSend(path);
}
function cabFollow(w) {
  if (!w || cabIsWin(w)) return;
  var p = w.spec && cabActive[w.spec.id];
  if (p) cabSend(p);
}
function win(id, front) {
  return { spec: { id: id, chip: id }, el: { classList: { contains: function (c) { return c === "is-front" && !!front; } } } };
}

var tfcMd = "D:\\Demo\\Notes\\ABILITIES\\Timeline Jumping.md";
var dbxCard = "D:\\Demo\\Pocket\\.mypi\\decks\\source\\abilities\\timeline-alterations\\timeline-jumping.rosedoc";
var tfc = win("cc.tfc", true);
var dbxWin = win("cc.dbx", false);
var pop = { spec: { id: CAB_POP, chip: "cc.cab", parent: "cc.cab" }, el: { classList: { contains: function () { return true; } } } };

cabRelay(tfcMd, tfc);
assert.deepStrictEqual(sent, [tfcMd], "front TFC relay");
sent = [];

cabRelay(dbxCard, dbxWin);
assert.deepStrictEqual(sent, [], "background DATBOX does not steal CAB");
assert.strictEqual(cabActive["cc.dbx"], dbxCard);
assert.strictEqual(cabActive["cc.tfc"], tfcMd);

dbxWin.el.classList.contains = function (c) { return c === "is-front"; };
cabFollow(dbxWin);
assert.deepStrictEqual(sent, [dbxCard], "focus DATBOX sends its rosedoc");
sent = [];

cabRelay(dbxCard, dbxWin);
assert.deepStrictEqual(sent, [dbxCard], "front DATBOX relays");
sent = [];

cabFollow(tfc);
assert.deepStrictEqual(sent, [tfcMd], "focus TFC sends its last file");
sent = [];

tfc.el.classList.contains = function () { return false; };
cabRelay(tfcMd, tfc);
assert.deepStrictEqual(sent, [], "background TFC re-announce ignored");

cabFollow(pop);
assert.deepStrictEqual(sent, [], "focusing CAB is a no-op");
cabRelay("C:\\should-not-store", pop);
assert.strictEqual(cabActive[CAB_POP], undefined, "CAB pop is not stored");

dbxWin.el.classList.contains = function (c) { return c === "is-front"; };
cabRelay("", dbxWin);
assert.strictEqual(cabActive["cc.dbx"], undefined, "empty path clears store");
assert.deepStrictEqual(sent, [], "empty path does not send");

var find = win("cc.find", true);
cabFollow(find);
assert.deepStrictEqual(sent, [], "window with no page does not clear CAB");

console.log("test_cab_follow_focus.js ok");
