#!/usr/bin/env node
// Rosewood Electron shell · prototype main process.
//
// Opens Rosewood OS (the existing desk server, unchanged) inside an Electron BrowserWindow with
// <webview> enabled, and injects a canvas helper that adds real Chromium <webview> windows
// (roseWEB · Web Browser, grokCHAT · Grok) to the Rosewood desk.
//
//   npm start                                   connect to ROSEWOOD_URL, or spawn ../rom-deck-surface
//   ROSEWOOD_URL=http://127.0.0.1:8787 npm start connect to an already running Rosewood
//   npm start -- --url http://127.0.0.1:43177
//   npm start -- --rosewood-dir C:\path\to\rom-deck-surface\rom-surface [--port 43177]
//
// Options / env:
//   --url / ROSEWOOD_URL                 Rosewood OS URL to load
//   --rosewood-dir / ROSEWOOD_DIR        Rosewood folder containing server.py (rom-surface) to spawn
//   --port / ROSEWOOD_PORT               port for the spawned server (default: first free from 43177)
//   --grok-url / ROSEWOOD_GROK_URL       page for the grokCHAT window (default https://grok.com/)
//   --browser-home / ROSEWOOD_BROWSER_HOME  home page for roseWEB (default https://example.com/)
//   --user-data <dir>                    where the persistent persist:rosewood session lives
//   --verify <dir>                       run the automated verification and write screenshots to <dir>

"use strict";

const { app, BrowserWindow, session, ipcMain, shell, Menu } = require("electron");
const { spawn } = require("child_process");
const http = require("http");
const net = require("net");
const fs = require("fs");
const crypto = require("crypto");
const path = require("path");

const SHELL_VERSION = require("./package.json").version;
const PARTITION = "persist:rosewood";

// ---------- args ----------
function parseArgs(argv) {
  const out = { _: [] };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a.startsWith("--")) {
      const eq = a.indexOf("=");
      if (eq > 0) out[a.slice(2, eq)] = a.slice(eq + 1);
      else if (i + 1 < argv.length && !argv[i + 1].startsWith("--")) out[a.slice(2)] = argv[++i];
      else out[a.slice(2)] = true;
    } else out._.push(a);
  }
  return out;
}
const args = parseArgs(process.argv.slice(app.isPackaged ? 1 : 2));
const opt = (flag, env, dflt) => (typeof args[flag] === "string" ? args[flag] : (process.env[env] || dflt));

const ROSEWOOD_URL = opt("url", "ROSEWOOD_URL", "");
const ROSEWOOD_DIR = opt("rosewood-dir", "ROSEWOOD_DIR", "");
const ROSEWOOD_PORT = opt("port", "ROSEWOOD_PORT", "");
const GROK_URL = opt("grok-url", "ROSEWOOD_GROK_URL", "https://grok.com/");
const BROWSER_HOME = opt("browser-home", "ROSEWOOD_BROWSER_HOME", "https://alicebox.io/");
const VERIFY_DIR = typeof args.verify === "string" ? args.verify : "";
const START_FULLSCREEN = !!args.fullscreen || process.env.ROSEWOOD_FULLSCREEN === "1";

// Persistent profile lives outside the repository, in the person's home folder.
const USER_DATA = opt("user-data", "ROSEWOOD_SHELL_USER_DATA", path.join(app.getPath("home"), ".rosewood-shell-profile"));
app.setPath("userData", path.resolve(USER_DATA));

// A Chrome-like UA without the "Electron/x" and app tokens, so sign-in pages that reject
// embedded browsers are less likely to refuse. (Google still may refuse; see README caveats.)
function chromeUA() {
  const chrome = process.versions.chrome;
  const plat = process.platform === "win32"
    ? "Windows NT 10.0; Win64; x64"
    : process.platform === "darwin" ? "Macintosh; Intel Mac OS X 10_15_7" : "X11; Linux x86_64";
  return "Mozilla/5.0 (" + plat + ") AppleWebKit/537.36 (KHTML, like Gecko) Chrome/" + chrome + " Safari/537.36";
}

// ---------- Rosewood server discovery / spawn ----------
let spawned = null;
let shellQuitting = false;

function shellFingerprint() {
  const hash = crypto.createHash("sha256");
  for (const name of ["main.js", "preload.js", "guest-preload.js", "icon.png"]) {
    hash.update(name + "\0");
    try { hash.update(fs.readFileSync(path.join(__dirname, name))); } catch (_) {}
  }
  return hash.digest("hex");
}
const START_SHELL_FINGERPRINT = shellFingerprint();

function probe(url, timeoutMs = 1500) {
  return new Promise((resolve) => {
    let done = false;
    const finish = (v) => { if (!done) { done = true; resolve(v); } };
    try {
      const req = http.get(url, (res) => { res.resume(); finish(res.statusCode > 0 && res.statusCode < 500); });
      req.on("error", () => finish(false));
      req.setTimeout(timeoutMs, () => { req.destroy(); finish(false); });
    } catch (e) { finish(false); }
  });
}

function portFree(port) {
  return new Promise((resolve) => {
    const s = net.createServer();
    s.once("error", () => resolve(false));
    s.once("listening", () => s.close(() => resolve(true)));
    s.listen(port, "127.0.0.1");
  });
}

function findServerDir(dir) {
  if (!dir) return "";
  const cands = [dir, path.join(dir, "rom-surface")];
  for (const c of cands) if (fs.existsSync(path.join(c, "server.py"))) return c;
  return "";
}

async function resolveRosewood() {
  if (ROSEWOOD_URL) {
    if (!(await probe(ROSEWOOD_URL))) {
      console.warn("[rosewood-shell] " + ROSEWOOD_URL + " did not answer yet; loading anyway.");
    }
    return { url: ROSEWOOD_URL, spawned: false };
  }
  const defaultDir = path.join(__dirname, "..", "rom-surface");
  const serverDir = findServerDir(ROSEWOOD_DIR || defaultDir);
  if (!serverDir) {
    throw new Error("No Rosewood URL given and no server.py found. Pass --url http://127.0.0.1:<port> or --rosewood-dir <folder>.");
  }
  let port = parseInt(ROSEWOOD_PORT || "43177", 10);
  if (!ROSEWOOD_PORT) {
    // Never attach to or disturb a Rosewood that is already running on the default port:
    // pick a free port for our own scratch server instead.
    while (!(await portFree(port))) port++;
  }
  const py = process.platform === "win32" ? "python" : "python3";
  const env = Object.assign({}, process.env, { SURFACE_PORT: String(port), ROSEWOOD_SUPERVISOR: "desktop" });
  console.log("[rosewood-shell] starting Rosewood server: " + py + " server.py  (cwd " + serverDir + ", port " + port + ")");
  function startServer(restart) {
    const child = spawn(py, ["server.py"], { cwd: serverDir, env: restart ? Object.assign({}, env, { ROSEWOOD_RESTARTED: "1" }) : env, stdio: ["ignore", "pipe", "pipe"] });
    spawned = child;
    child.stdout.on("data", (d) => process.stdout.write("[rosewood] " + d));
    child.stderr.on("data", (d) => process.stderr.write("[rosewood] " + d));
    child.on("exit", (code) => {
      if (spawned !== child) return;
      console.log("[rosewood-shell] Rosewood server exited (" + code + ")");
      spawned = null;
      if (code === 75 && !shellQuitting) startServer(true);
    });
  }
  startServer(false);
  const url = "http://127.0.0.1:" + port + "/";
  const t0 = Date.now();
  while (Date.now() - t0 < 30000) {
    if (await probe(url)) return { url, spawned: true };
    await new Promise((r) => setTimeout(r, 300));
  }
  throw new Error("Rosewood server did not come up at " + url);
}

function stopSpawned() {
  shellQuitting = true;
  if (!spawned) return;
  const child = spawned;
  spawned = null;
  try {
    if (process.platform === "win32") spawn("taskkill", ["/pid", String(child.pid), "/T", "/F"]);
    else child.kill("SIGTERM");
  } catch (e) { /* ignore */ }
}

// ---------- popups ----------
const AUTH_HOST = /(^|\.)(accounts\.google\.com|accounts\.youtube\.com|appleid\.apple\.com|login\.microsoftonline\.com|login\.live\.com|login\.x\.com|api\.x\.com|github\.com|auth\.openai\.com|accounts\.x\.ai)$/i;

function isAuthPopup(url, details) {
  try {
    const u = new URL(url);
    if (AUTH_HOST.test(u.hostname) && /oauth|signin|login|authorize|auth|account/i.test(u.pathname + u.search)) return true;
  } catch (e) { /* about:blank popups opened by scripts */ }
  // Script-opened popups (window.open with size features) are how OAuth flows usually work.
  return details.disposition === "new-window" || /width=|height=/i.test(details.features || "");
}

function wireGuest(contents, hostWindow) {
  contents.setWindowOpenHandler((details) => {
    const url = details.url || "about:blank";
    if (/^(mailto|tel):/i.test(url)) { shell.openExternal(url).catch(() => {}); return { action: "deny" }; }
    if (isAuthPopup(url, details)) {
      // Real popup window sharing the persistent Rosewood session, so OAuth can postMessage back.
      return {
        action: "allow",
        overrideBrowserWindowOptions: {
          width: 520, height: 680, autoHideMenuBar: true, title: "Sign in",
          icon: path.join(__dirname, "icon.png"), webPreferences: { partition: PARTITION, preload: path.join(__dirname, "guest-preload.js"), contextIsolation: true, nodeIntegration: false, sandbox: false }
        }
      };
    }
    // Ordinary target=_blank links open as a new roseWEB canvas window on the desk.
    if (hostWindow && !hostWindow.isDestroyed() && /^https?:/i.test(url)) {
      hostWindow.webContents.send("rosewood-shell:open-in-browser", url);
      return { action: "deny" };
    }
    return { action: "deny" };
  });

  // F11 toggles true OS-covering fullscreen even when focus is inside a guest <webview>.
  contents.on("before-input-event", (event, input) => {
    if (input.type !== "keyDown") return;
    if (input.key === "F11" && !input.control && !input.alt && !input.meta) {
      event.preventDefault();
      if (hostWindow && !hostWindow.isDestroyed()) hostWindow.setFullScreen(!hostWindow.isFullScreen());
      return;
    }
    const mod = process.platform === "darwin" ? input.meta : input.control;
    if (!mod || input.alt) return;
    let dir = null;
    if (input.key === "+" || input.key === "=" || input.code === "NumpadAdd") dir = "in";
    else if (input.key === "-" || input.key === "_" || input.code === "NumpadSubtract") dir = "out";
    else if (input.key === "0" || input.code === "Numpad0") dir = "reset";
    if (!dir) return;
    event.preventDefault();
    if (hostWindow && !hostWindow.isDestroyed()) {
      hostWindow.webContents.send("rosewood-shell:zoom-key", { id: contents.id, dir });
    }
  });
}

// ---------- window ----------
function localServerPost(base, route, body) {
  return new Promise((resolve) => {
    try {
      const u = new URL(route, base);
      if (!/^https?:$/.test(u.protocol) || !["127.0.0.1", "localhost", "[::1]", "::1"].includes(u.hostname)) {
        resolve(null); return;
      }
      const data = JSON.stringify(body || {});
      const req = http.request(u, { method: "POST", headers: { "Content-Type": "application/json", "Content-Length": Buffer.byteLength(data) } }, (res) => {
        let text = "";
        res.on("data", (c) => { text += c; });
        res.on("end", () => { try { resolve({ status: res.statusCode, body: JSON.parse(text) }); } catch (_) { resolve(null); } });
      });
      req.setTimeout(5000, () => { req.destroy(); resolve(null); });
      req.on("error", () => resolve(null));
      req.end(data);
    } catch (_) { resolve(null); }
  });
}

let deskUrl = "";
let deskWindow = null;

async function createDesk(url) {
  deskUrl = url;
  const ses = session.fromPartition(PARTITION);
  ses.setUserAgent(chromeUA());
  session.defaultSession.setUserAgent(chromeUA());

  deskWindow = new BrowserWindow({
    width: 1440,
    height: 900,
    minWidth: 720,
    minHeight: 480,
    title: "Rosewood OS",
    icon: path.join(__dirname, "icon.png"),
    fullscreen: START_FULLSCREEN,
    backgroundColor: "#06090E",
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      webviewTag: true,
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      additionalArguments: [
        "--rosewood-shell-version=" + SHELL_VERSION,
        "--rosewood-grok-url=" + GROK_URL,
        "--rosewood-browser-home=" + BROWSER_HOME
      ]
    }
  });
  // Keep the OS window title stable.
  deskWindow.on("page-title-updated", (e) => e.preventDefault());
  deskWindow.webContents.on("before-input-event", (event, input) => {
    if (input.type === "keyDown" && input.key === "F11" && !input.control && !input.alt && !input.meta) {
      event.preventDefault();
      deskWindow.setFullScreen(!deskWindow.isFullScreen());
    }
  });

  const guestPreload = path.join(__dirname, "guest-preload.js");
  deskWindow.webContents.on("will-attach-webview", (event, webPreferences, params) => {
    // Guests never get Node, always live in the persistent Rosewood session, and get our tiny guest preload.
    webPreferences.preload = guestPreload;
    webPreferences.nodeIntegration = false;
    webPreferences.contextIsolation = true;
    webPreferences.sandbox = false;
    params.partition = PARTITION;
  });
  deskWindow.webContents.on("did-attach-webview", (event, guest) => {
    wireGuest(guest, deskWindow);
    guest.on("dom-ready", () => {
      // Ctrl+scroll inside the page is a Rosewood window-scale gesture, never Chromium page zoom.
      guest.setVisualZoomLevelLimits(1, 1).catch(() => {});
    });
  });

  // The desk itself never navigates away to an outside site.
  deskWindow.webContents.setWindowOpenHandler(({ url: u }) => {
    if (/^https?:/i.test(u) && !u.startsWith(new URL(url).origin)) {
      deskWindow.webContents.send("rosewood-shell:open-in-browser", u);
    }
    return { action: "deny" };
  });

  // roseWEB and grokCHAT are native Rosewood desk windows now (rom/rosewood-web.js); nothing is injected.
  deskWindow.webContents.on("did-finish-load", () => {
    // Ctrl+scroll must never become Chromium page zoom of the desk itself.
    deskWindow.webContents.setVisualZoomLevelLimits(1, 1).catch(() => {});
    deskWindow.webContents.setZoomFactor(1);
  });

  deskWindow.webContents.on("did-finish-load", () => {
    localServerPost(url, "/api/surface/desktop-shell", { folder: __dirname });
  });
  localServerPost(url, "/api/surface/desktop-shell", { folder: __dirname });

  ipcMain.handle("rosewood-shell:restart-if-updated", async (event) => {
    try {
      if (!deskWindow || event.sender !== deskWindow.webContents ||
          !event.senderFrame || event.senderFrame !== deskWindow.webContents.mainFrame ||
          new URL(event.senderFrame.url).origin !== new URL(deskUrl).origin) {
        return { ok: false, restarting: false };
      }
    } catch (_) { return { ok: false, restarting: false }; }
    await localServerPost(deskUrl, "/api/surface/desktop-shell", { folder: __dirname });
    if (shellFingerprint() === START_SHELL_FINGERPRINT) return { ok: true, restarting: false };
    // Keep the same browser profile, including profiles stored beside a separate shell copy.
    const nextArgs = process.argv.slice(1);
    const clean = [];
    for (let i = 0; i < nextArgs.length; i++) {
      const a = nextArgs[i];
      if (a === "--user-data") { i++; continue; }
      if (a.startsWith("--user-data=")) continue;
      clean.push(a);
    }
    clean.push("--user-data=" + app.getPath("userData"));
    try {
      // If this shell owns the server, the replacement starts its own server with the original options.
      app.relaunch({ args: clean });
      setTimeout(() => { stopSpawned(); app.exit(0); }, 150);
      return { ok: true, restarting: true };
    } catch (e) {
      return { ok: false, restarting: false, error: "The Rosewood desktop app could not restart." };
    }
  });

  await deskWindow.loadURL(url);
  if (VERIFY_DIR) {
    const { runVerification } = require("./verify/driver");
    try {
      await runVerification({ app, deskWindow, dir: path.resolve(VERIFY_DIR), url, partition: PARTITION });
    } catch (e) {
      console.error("[verify] crashed:", e);
      process.exitCode = 1;
    }
    stopSpawned();
    app.exit(process.exitCode || 0);
  }
}

// ---------- IPC ----------
ipcMain.handle("rosewood-shell:open-external", async (_e, url) => {
  if (!/^https?:\/\//i.test(url)) return false;
  await shell.openExternal(url);
  return true;
});
ipcMain.on("rosewood-shell:log", (_e, msg) => console.log("[canvas] " + msg));
ipcMain.on("rosewood-shell:guest-wheel", (event, payload) => {
  if (!payload || typeof payload !== "object") return;
  if (deskWindow && !deskWindow.isDestroyed()) {
    deskWindow.webContents.send("rosewood-shell:guest-wheel", Object.assign({ id: event.sender.id }, payload));
  }
});
ipcMain.on("rosewood-shell:guest-pan", (event, payload) => {
  if (!payload || typeof payload !== "object") return;
  if (deskWindow && !deskWindow.isDestroyed()) {
    deskWindow.webContents.send("rosewood-shell:guest-wheel", Object.assign({ id: event.sender.id, alt: true, kind: "pan" }, payload));
  }
});

// ---------- lifecycle ----------
if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => { if (deskWindow) { if (deskWindow.isMinimized()) deskWindow.restore(); deskWindow.focus(); } });
  app.whenReady().then(async () => {
    Menu.setApplicationMenu(null);
    app.on("web-contents-created", (_e, contents) => {
      // OAuth popup windows (allowed above) get the Chrome-like UA and safe prefs too.
      if (contents.getType() === "window" && contents !== (deskWindow && deskWindow.webContents)) {
        contents.setUserAgent(chromeUA());
      }
    });
    try {
      const rw = await resolveRosewood();
      console.log("[rosewood-shell] loading " + rw.url + (rw.spawned ? " (spawned by shell)" : ""));
      await createDesk(rw.url);
    } catch (e) {
      console.error("[rosewood-shell] " + (e && e.message ? e.message : e));
      stopSpawned();
      app.exit(1);
    }
  });
  app.on("window-all-closed", () => { stopSpawned(); app.quit(); });
  app.on("before-quit", stopSpawned);
  process.on("SIGINT", () => { stopSpawned(); app.exit(0); });
  process.on("SIGTERM", () => { stopSpawned(); app.exit(0); });
}
