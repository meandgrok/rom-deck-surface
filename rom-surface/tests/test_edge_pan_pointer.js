/* EDGE_PAN 20261120: canvas edge-scroll follows the pointer, not the rom chrome. */
"use strict";
const fs = require("fs");
const path = require("path");
const assert = require("assert");

const surfaceApp = path.join(__dirname, "..", "rom", "app.js");
const surfaceIdx = path.join(__dirname, "..", "rom", "index.html");
const app = fs.readFileSync(surfaceApp, "utf8");
const idx = fs.readFileSync(surfaceIdx, "utf8");

assert.ok(idx.indexOf("app.js?v=20261213-cabhead") >= 0, "surface cache bust");
assert.ok(idx.indexOf("app.css?v=20261213-cabhead") >= 0, "keep app.css bust");
assert.ok(idx.indexOf("profiles.js?v=20261209-polish1") >= 0, "keep profiles bust");
assert.ok(idx.indexOf("deskstyle.js?v=20261122-savekeys") >= 0, "keep deskstyle bust");
assert.ok(idx.indexOf("app.js?v=20261120-mindset-view") < 0, "old app.js bust retired");

assert.ok(app.indexOf("var EDGE_ZONE = 24;") >= 0, "pointer zone is 24px");
assert.ok(app.indexOf("function speed(over) { return over <= 0 ? 0 : Math.min(14, 1.5 + over * 0.28); }") >= 0, "speed ramp unchanged");
assert.ok(app.indexOf("if (!settings.edgeScroll || !w || w.el.hidden || w.max || taken || !edgePtr) return false;") >= 0, "setting still gates pushEdge");
assert.ok(app.indexOf("if (!dragging || !settings.edgeScroll) return;") >= 0, "setting still gates edgeTick and pointer tracking");
assert.ok(app.indexOf("noteEdgePtr(e.clientX, e.clientY)") >= 0, "window pointermove tracks the cursor over the desk");
assert.ok(app.indexOf("dragging.px = p0.x; dragging.py = p0.y; noteEdgePtr(p0.x, p0.y);") >= 0, "drag-start records the grab pointer");
assert.ok(app.indexOf("edgePtrFromDrag(w, d);") >= 0, "drag messages refresh the pointer");
assert.ok(app.indexOf("edgePtr = null;") >= 0, "drag-end clears the pointer");

var pushStart = app.indexOf("function pushEdge(w) {");
var pushEnd = app.indexOf("function edgeTick() {", pushStart);
assert.ok(pushStart >= 0 && pushEnd > pushStart, "pushEdge block");
var push = app.slice(pushStart, pushEnd);
assert.ok(push.indexOf("w.el.getBoundingClientRect()") < 0, "pushEdge does not use the rom chrome rect");
assert.ok(push.indexOf("edgePushDelta(edgePtr.x, edgePtr.y") >= 0, "pushEdge uses the pointer");

var start = app.indexOf("function edgePushDelta(px, py, vr, zone) {");
var end = app.indexOf("\n  function edgePtrFromDrag", start);
assert.ok(start >= 0 && end > start, "edgePushDelta present");
const edgePushDelta = eval("(" + app.slice(start, end).trim() + ")");

var vr = { left: 0, top: 0, right: 1920, bottom: 1080 };
var zone = 24;

assert.deepStrictEqual(edgePushDelta(960, 540, vr, zone), { dx: 0, dy: 0 }, "center does not pan");
assert.deepStrictEqual(edgePushDelta(200, 40, vr, zone), { dx: 0, dy: 0 }, "inside the desk, even near a window chrome, does not pan");

function speed(over) { return over <= 0 ? 0 : Math.min(14, 1.5 + over * 0.28); }

var right = edgePushDelta(1910, 540, vr, zone);
assert.strictEqual(right.dx, speed(1910 - (1920 - zone)), "right-edge speed ramp");
assert.strictEqual(right.dy, 0, "right-edge has no vertical pan");

var left = edgePushDelta(10, 540, vr, zone);
assert.strictEqual(left.dx, -speed((0 + zone) - 10), "left-edge speed ramp");
assert.strictEqual(left.dy, 0, "left-edge has no vertical pan");

var top = edgePushDelta(960, 6, vr, zone);
assert.strictEqual(top.dx, 0, "top-edge has no horizontal pan");
assert.strictEqual(top.dy, -speed((0 + zone) - 6), "top-edge speed ramp");

var bottom = edgePushDelta(960, 1070, vr, zone);
assert.strictEqual(bottom.dx, 0, "bottom-edge has no horizontal pan");
assert.strictEqual(bottom.dy, speed(1070 - (1080 - zone)), "bottom-edge speed ramp");

var corner = edgePushDelta(1916, 1072, vr, zone);
assert.strictEqual(corner.dx, speed(1916 - (1920 - zone)), "corner pans horizontally");
assert.strictEqual(corner.dy, speed(1072 - (1080 - zone)), "corner pans vertically");

var wall = edgePushDelta(1920, 540, vr, zone);
assert.strictEqual(wall.dx, speed(24), "pointer on the wall uses full 24px over");
assert.ok(wall.dx < 14, "24px over does not hit the cap");

var cap = edgePushDelta(1920, 540, vr, 48);
assert.strictEqual(cap.dx, 14, "speed still caps at 14");

assert.deepStrictEqual(edgePushDelta(960, 540, vr, 0), { dx: 0, dy: 0 }, "zero zone falls back and center still rests");
assert.deepStrictEqual(edgePushDelta(NaN, 10, vr, zone), { dx: 0, dy: 0 }, "bad pointer is a no-op");

console.log("test_edge_pan_pointer: ok");
