/* ARS-21: iPad/Safari touch drag, drag shields, romFix relative APIs, iframe fill. */
"use strict";
const fs = require("fs");
const path = require("path");
const assert = require("assert");
const { URL, pathToFileURL } = require("url");

const root = path.join(__dirname, "..");
const app = fs.readFileSync(path.join(root, "rom", "app.js"), "utf8");
const css = fs.readFileSync(path.join(root, "rom", "app.css"), "utf8");
const emb = fs.readFileSync(path.join(root, "rom", "desk-embed.js"), "utf8");
const idx = fs.readFileSync(path.join(root, "rom", "index.html"), "utf8");
const server = fs.readFileSync(path.join(root, "server.py"), "utf8");

assert.ok(idx.indexOf("app.js?v=20261213-cabhead") >= 0, "app.js cache bust");
assert.ok(idx.indexOf("app.css?v=20261213-cabhead") >= 0, "app.css cache bust");
assert.ok(idx.indexOf("app.js?v=20261121-winveil") < 0, "old app.js bust retired");
assert.ok(server.indexOf("v=20261210-dictate") >= 0, "embed cache bust");
assert.ok(server.indexOf("v=20261121-embed-hang") < 0, "old embed bust retired");

// ---- desk-embed: touch handling ----
assert.ok(emb.indexOf("touch-action:none") >= 0, "caption and hand regions get touch-action:none");
assert.ok(emb.indexOf("function fillSeat()") >= 0, "fillSeat pins iframe html/body to innerHeight");
assert.ok(emb.indexOf("visualViewport") >= 0, "fillSeat follows visualViewport resize");
assert.ok(emb.indexOf("{ capture: true, passive: false }") >= 0, "drag listeners are non-passive");
assert.ok(emb.indexOf('ev.type === "pointercancel" && e.pointerType !== "mouse"') >= 0, "touch pointercancel does not end the drag");
assert.ok(emb.indexOf("bindPtr(window, \"touchmove\", mv)") >= 0, "caption drag listens to touchmove");
assert.ok(emb.indexOf("useScreen = e.pointerType !== \"mouse\"") >= 0, "touch starts on the screen-delta path");
assert.ok(emb.indexOf("msg.mx = accX * unit; msg.my = accY * unit;") >= 0, "mouse still sends movementX deltas");
assert.ok(emb.indexOf("e.button !== 0 && e.pointerType === \"mouse\"") >= 0, "touch pointerdown is not rejected for button");

// ---- parent desk: shields and pan ----
assert.ok(app.indexOf("function shieldOthers(on, source)") >= 0, "shieldOthers covers other windows");
assert.ok(app.indexOf("shieldOthers(true, w);") >= 0, "drag-start/hand-start raises the shield");
assert.ok(app.indexOf("shieldOthers(false)") >= 0, "drag-end and clearHand lift the shield");
assert.ok(app.indexOf('classList.toggle("is-drag-src"') >= 0, "source window is marked is-drag-src");
assert.ok(app.indexOf("if (e.cancelable) e.preventDefault();") >= 0, "desk pan preventDefault");
assert.ok(app.indexOf('vp.addEventListener("pointerdown", function (e) {') >= 0, "desk pan still uses pointer events");
assert.ok(app.indexOf("}, { passive: false });") >= 0, "desk pan listeners are non-passive");
assert.ok(css.indexOf("body.is-busy .srf-win.is-drag-src .srf-win-shade { display: none; }") >= 0, "source window shade stays down");
assert.ok(css.indexOf("z-index: 3; touch-action: none;") >= 0, "other-window shades block touch");
assert.ok(css.indexOf(".srf-win-grip") >= 0 && css.indexOf("touch-action: none;") >= 0, "grips have touch-action:none");
assert.ok(css.indexOf(".srf-viewport") >= 0 && /touch-action:\s*none/.test(css), "viewport keeps touch-action:none");

// mouse path on the parent is unchanged: mx/my still wins when present
assert.ok(app.indexOf("if (dragging.sx > 0 && (isFinite(+d.mx) || isFinite(+d.my))) {") >= 0, "mouse mx/my path preserved");
assert.ok(app.indexOf("w.x = dragging.x + (+d.mx || 0) * dragging.sx / view.z;") >= 0, "mouse movement still scales from the grab");
assert.ok(app.indexOf("w.x = dragging.x + (+d.dx || 0) / view.z;") >= 0, "screen-delta path still used when mx is absent");

// ---- romFix: relative api/ and absolute /api/ ----
const start = emb.indexOf("function fix(u) {");
const end = emb.indexOf("window.__romFix = fix;");
assert.ok(start >= 0 && end > start, "fix() present");
const P = "/rom/cc.dbx";
const fix = eval("(function () { var P = \"" + P + "\"; return " + emb.slice(start, end).trim() + "; })()");

assert.strictEqual(fix("/api/decks"), "/rom/cc.dbx/api/decks", "absolute /api/ is prefixed");
assert.strictEqual(fix("api/decks"), "/rom/cc.dbx/api/decks", "relative api/ is prefixed");
assert.strictEqual(fix("api/list?d=casework"), "/rom/cc.dbx/api/list?d=casework", "relative api/ keeps query");
assert.strictEqual(fix("/rom/cc.dbx/api/decks"), "/rom/cc.dbx/api/decks", "already-prefixed path is left alone");
assert.strictEqual(fix("/skins/dsc-load.js"), "/skins/dsc-load.js", "desk /skins/ is not prefixed");
assert.strictEqual(fix("/__desk/embed.js"), "/__desk/embed.js", "desk embed path is not prefixed");
assert.strictEqual(fix("/mypi/libs/x.js"), "/mypi/libs/x.js", "desk /mypi/ is not prefixed");
assert.strictEqual(fix("http://127.0.0.1:43186/api/decks"), "http://127.0.0.1:43186/api/decks", "absolute http is left to rewrite/proxy");
assert.strictEqual(fix("#ok"), "#ok", "hash is left alone");
assert.strictEqual(fix("../x"), "../x", "dot-relative is left alone");
assert.strictEqual(fix("//cdn.example/x"), "//cdn.example/x", "protocol-relative is left alone");

// fillSeat must not appear only as a comment
const fill = emb.indexOf("function fillSeat()");
const fillBody = emb.slice(fill, fill + 500);
assert.ok(fillBody.indexOf("innerHeight") >= 0 && fillBody.indexOf("document.documentElement.style") >= 0, "fillSeat writes html height");

// LAN seating still uses the desk door (no raw 43192/43186 handed to a LAN client)
assert.ok(server.indexOf('url = f"/rom/{rid}/"') >= 0, "LAN open_spec still uses /rom/<id>/");
assert.ok(server.indexOf('if LAN_ON:  # lan-p1: one door') >= 0, "LAN door comment stays");

console.log("test_ipad_touch: ok");
