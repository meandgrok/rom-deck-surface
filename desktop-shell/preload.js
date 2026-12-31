// Rosewood Electron shell · preload bridge.
// Exposes a tiny, read-only marker so the injected canvas helper (and Rosewood itself, later)
// can tell it is running inside the Electron shell. No Node APIs leak into the page.
const { contextBridge, ipcRenderer, webFrame } = require("electron");

const arg = (name) => {
  const hit = process.argv.find((a) => a.startsWith("--rosewood-" + name + "="));
  return hit ? hit.slice(("--rosewood-" + name + "=").length) : "";
};

contextBridge.exposeInMainWorld("rosewoodShell", {
  isElectron: true,
  platform: process.platform,
  version: arg("shell-version") || "0.1.0",
  electronVersion: process.versions.electron,
  chromeVersion: process.versions.chrome,
  partition: "persist:rosewood",
  grokUrl: arg("grok-url") || "https://grok.com/",
  browserHome: arg("browser-home") || "https://alicebox.io/",
  // Open a URL in the person's normal system browser (http/https only; main validates).
  openExternal: (url) => ipcRenderer.invoke("rosewood-shell:open-external", String(url || "")),
  // Ask the shell to open a URL in a new roseWEB canvas window (used for popups / target=_blank).
  onOpenInBrowser: (cb) => {
    ipcRenderer.on("rosewood-shell:open-in-browser", (_e, url) => { try { cb(String(url)); } catch (err) { console.error(err); } });
  },
  // Zoom shortcuts pressed while focus is inside a <webview> guest.
  onZoomKey: (cb) => {
    ipcRenderer.on("rosewood-shell:zoom-key", (_e, payload) => { try { cb(payload); } catch (err) { console.error(err); } });
  },
  // Ctrl/Shift/Alt wheel gestures that happened inside a <webview> page, forwarded by the guest preload.
  onGuestWheel: (cb) => {
    ipcRenderer.on("rosewood-shell:guest-wheel", (_e, payload) => { try { cb(payload); } catch (err) { console.error(err); } });
  },
  // Alt + drag that started inside a <webview> page: pan the Rosewood desk.
  onGuestPan: (cb) => {
    ipcRenderer.on("rosewood-shell:guest-pan", (_e, payload) => { try { cb(payload); } catch (err) { console.error(err); } });
  },
  restartIfUpdated: () => ipcRenderer.invoke("rosewood-shell:restart-if-updated"),
  log: (msg) => ipcRenderer.send("rosewood-shell:log", String(msg))
});

// Ctrl+scroll isolation lives in Rosewood itself (rom/rosewood-web.js): a capture-phase guard there
// scales only the roseWEB / grokCHAT window under the pointer, and wheel gestures from inside a
// <webview> arrive through onGuestWheel above. No second scaler is registered here, so a gesture
// is never applied twice.
