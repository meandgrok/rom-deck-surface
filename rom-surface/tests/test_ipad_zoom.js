/* ipadzoom 20261121: two-finger world pinch/pan over windows, double-tap, coarse dock, no page zoom. */
"use strict";
const fs = require("fs");
const path = require("path");
const assert = require("assert");

const root = path.join(__dirname, "..");
const app = fs.readFileSync(path.join(root, "rom", "app.js"), "utf8");
const css = fs.readFileSync(path.join(root, "rom", "app.css"), "utf8");
const emb = fs.readFileSync(path.join(root, "rom", "desk-embed.js"), "utf8");
const idx = fs.readFileSync(path.join(root, "rom", "index.html"), "utf8");
const server = fs.readFileSync(path.join(root, "server.py"), "utf8");

assert.ok(idx.indexOf("app.js?v=20261213-cabhead") >= 0, "app.js cache bust");
assert.ok(idx.indexOf("app.css?v=20261213-cabhead") >= 0, "app.css cache bust");
assert.ok(idx.indexOf("maximum-scale=1") >= 0 && idx.indexOf("user-scalable=no") >= 0, "viewport stops Safari page zoom");
assert.ok(server.indexOf("v=20261210-dictate") >= 0, "embed cache bust");

// wheel / trackpad scheme must stay (zoomrework)
assert.ok(app.indexOf("Shift+scroll anywhere = zoom the desk around the cursor") >= 0, "shift-scroll desk zoom kept");
assert.ok(app.indexOf("Ctrl+scroll / pinch: over a window = scale that window; over empty desk = zoom the desk") >= 0, "ctrl-scroll window scale kept");
assert.ok(app.indexOf("function wheelDelta(e, axis)") >= 0, "wheelDelta kept");
assert.ok(app.indexOf("queueWinZoom(w, e.clientX, e.clientY, zoomLog(wheelDelta(e, \"y\"), PINCH_K))") >= 0, "ctrl wheel still scales a window");
assert.ok(emb.indexOf("if (ctrl) post(\"wheel\", Object.assign({ dy: e.deltaY, mode: e.deltaMode }, at(e)));") >= 0, "embed Ctrl+wheel still posts wheel");
assert.ok(emb.indexOf("else post(\"desk-zoom\", Object.assign({ dx: e.deltaX, dy: e.deltaY, mode: e.deltaMode }, at(e)));") >= 0, "embed Shift+scroll still posts desk-zoom");
assert.ok(emb.indexOf("if (pinchLock || touchActive >= 2) return;") >= 0, "embed trackpad gesture still posts wheel unless a finger pinch is on");

// world pinch / pan / shield
assert.ok(app.indexOf("function applyWorldFingers()") >= 0, "applyWorldFingers pinch+pans the world");
assert.ok(app.indexOf("else if (d.t === \"fingers\")") >= 0, "desk accepts fingers from a seated rom");
assert.ok(app.indexOf("tellPinchLock(true)") >= 0, "desk tells roms to lock and keep forwarding");
assert.ok(app.indexOf("shieldOthers(true, worldFingerSources())") >= 0, "other iframes are shaded; sources stay open");
assert.ok(app.indexOf("source.length && !source.el") >= 0, "shieldOthers accepts several source windows");
assert.ok(emb.indexOf("post(\"fingers\", { ev: ev.type, pts: touchPts(ev) })") >= 0, "embed posts fingers");
assert.ok(emb.indexOf("else if (d.t === \"pinch-lock\") pinchLock = !!d.on;") >= 0, "embed honors pinch-lock");
assert.ok(emb.indexOf("if (many && ev.cancelable) ev.preventDefault()") >= 0, "embed preventDefault on two-finger touch");

// double-tap + coarse controls + page zoom
assert.ok(app.indexOf("function maybeDoubleTap(cx, cy)") >= 0, "double-tap zoom");
assert.ok(app.indexOf("zoomAt(cx - r.left, cy - r.top, 1.8)") >= 0, "double-tap zooms in around the point");
assert.ok(css.indexOf("touch-action: none") >= 0 && css.indexOf("html, body") >= 0, "html/body touch-action none");
assert.ok(css.indexOf("@media (pointer: coarse), (hover: none)") >= 0, "coarse-pointer dock zoom");
assert.ok(css.indexOf(".srf-dock-zbtn") >= 0 && css.indexOf("min-height: 44px") >= 0, "dock +/- is 44px on touch");
assert.ok(app.indexOf("window.addEventListener(\"gestureend\"") >= 0, "gestureend preventDefault");
assert.ok(app.indexOf("e.touches.length >= 2 && e.cancelable) e.preventDefault()") >= 0, "document two-finger touchmove is non-passive");

console.log("ok test_ipad_zoom.js");
