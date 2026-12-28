#!/usr/bin/env node
// Launches the desktop shell under the current display (use xvfb-run on a headless box)
// with --verify, against a scratch copy of Rosewood so the source clone is never written to.
"use strict";
const { spawnSync } = require("child_process");
const fs = require("fs");
const path = require("path");

const repo = path.resolve(__dirname, "..", "..");
const shots = path.resolve(process.argv[2] || path.join(repo, "..", "rosewood-verify", "desktop-shell"));
const scratch = path.join(repo, "..", "rosewood-verify", "scratch-rosewood");
fs.rmSync(scratch, { recursive: true, force: true });
fs.cpSync(repo, scratch, { recursive: true, filter: (p) => !p.includes(path.sep + ".git") && !p.includes("node_modules") });
const electron = require("electron");
const args = [".", "--verify", shots, "--rosewood-dir", path.join(scratch, "rom-surface"), "--user-data", path.join(repo, "..", "rosewood-verify", "scratch-profile")];
if (process.platform === "linux") args.push("--no-sandbox", "--disable-gpu");
const r = spawnSync(electron, args, { cwd: path.resolve(__dirname, ".."), stdio: "inherit", env: Object.assign({}, process.env, { ROSEWOOD_URL: "" }) });
process.exit(r.status == null ? 1 : r.status);
