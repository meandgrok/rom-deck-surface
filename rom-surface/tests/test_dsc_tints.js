/* ARS-7: terminal colorways must be detectable on iPad Safari (no computed-style-only path). */
"use strict";
const fs = require("fs");
const path = require("path");
const assert = require("assert");
const vm = require("vm");

const root = path.join(__dirname, "..");
const skins = path.join(root, "..", "skins", "dsc-load.js");
// when running from scratch, dsc-load sits at scratch/skins; from live, at ROM_DECK/skins
const dscPath = fs.existsSync(skins) ? skins : path.join(__dirname, "..", "..", "skins", "dsc-load.js");
const dsc = fs.readFileSync(dscPath, "utf8");
const app = fs.readFileSync(path.join(root, "rom", "app.js"), "utf8");
const idx = fs.readFileSync(path.join(root, "rom", "index.html"), "utf8");

assert.ok(dsc.indexOf("(?<!") < 0 && dsc.indexOf("(?<=") < 0, "no lookbehind in dsc-load.js");
assert.ok(app.indexOf("(?<!") < 0 && app.indexOf("(?<=") < 0, "no lookbehind in app.js");
assert.ok(dsc.indexOf("function parseTintsCss(text)") >= 0, "parseTintsCss reads --dex-tints from the file");
assert.ok(dsc.indexOf("function readSheetCss(el)") >= 0, "cssRules fallback when computed style is empty");
assert.ok(dsc.indexOf("fetch(el.href)") >= 0, "tokens.css text is fetched if the CSSOM is empty");
assert.ok(dsc.indexOf("never cache an empty read") >= 0, "empty computed reads are not cached");
assert.ok(dsc.indexOf("if (!tintList.length) return;") >= 0, "cacheTints skips empty lists");
assert.ok(dsc.indexOf("function retry()") >= 0, "watchTints retries after the first layout");
assert.ok(dsc.indexOf("requestAnimationFrame") >= 0, "one retry is on rAF");
assert.ok(dsc.indexOf("picked: !!picked") >= 0, "dsc:tint says whether the user picked");
assert.ok(dsc.indexOf("paintTint(true, true)") >= 0, "user __dsc.tint() marks picked");
assert.ok(dsc.indexOf("ROM === \"cc.srf\" && Object.prototype.hasOwnProperty.call(deskTint, code)") >= 0,
  "desk currentTint prefers the server mindset tint");
assert.ok(dsc.indexOf("version: 10") >= 0, "dsc-load version 10");
assert.ok(idx.indexOf("dsc-load.js?v=10") >= 0, "desk cache-busts dsc-load v10");
assert.ok(idx.indexOf("app.js?v=20261213-cabhead") >= 0, "app.js cache bust ars7");
assert.ok(app.indexOf("if (!d.picked || !d.code || !d.tint) return;") >= 0, "auto-paint does not POST /skins/tint");
assert.ok(app.indexOf("s.tints && s.tints.length") >= 0, "tintRow can use declared colorways from /skins/list");
assert.ok(app.indexOf("window.__dsc.apply") >= 0, "loadActiveSkin applies the server skin (with tint)");

// parseTintsCss behavior (extract and run the function body in a sandbox)
const start = dsc.indexOf("  function parseTintsCss(text) {");
const end = dsc.indexOf("  function takeList(list, label)", start);
assert.ok(start > 0 && end > start, "parseTintsCss + takeList markers");
const src = "var TINT_RE = /^[a-z0-9-]{1,24}$/;\n" + dsc.slice(start, end) + "\nthis.parseTintsCss = parseTintsCss;\n";
const box = {};
vm.runInNewContext(src, box);
const p = box.parseTintsCss(':root { --dex-tints: green red amber blue; --dex-tint-label: "Phosphor"; }');
assert.strictEqual(p.list.join(" "), "green red amber blue");
assert.strictEqual(p.label, "Phosphor");
const empty = box.parseTintsCss(":root { --dex-ink: #33ff33; }");
assert.strictEqual(empty.list.join(" "), "");
const quoted = box.parseTintsCss("--dex-tints: green,red,amber,blue; --dex-tint-label: 'Phosphor';");
assert.strictEqual(quoted.list.join(" "), "green red amber blue");
assert.strictEqual(quoted.label, "Phosphor");

console.log("ok test_dsc_tints.js");
