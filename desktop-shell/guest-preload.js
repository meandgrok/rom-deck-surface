"use strict";
// Guest preload for Rosewood <webview> panes and auth popups.
// 1. Disables platform WebAuthn/passkey prompts so Linux laptops without a fingerprint
//    reader drop straight to normal password/2FA sign-in on X / Grok.
// 2. Forwards Ctrl/Cmd + scroll wheel (window scale) and Shift + scroll wheel (desk zoom)
//    with cursor coordinates to the Rosewood host window, matching native ROM windows.
const { ipcRenderer, webFrame } = require("electron");

try {
  webFrame.executeJavaScript(`(() => {
    try {
      if (window.PublicKeyCredential) {
        window.PublicKeyCredential.isUserVerifyingPlatformAuthenticatorAvailable = () => Promise.resolve(false);
        window.PublicKeyCredential.isConditionalMediationAvailable = () => Promise.resolve(false);
      }
      if (navigator.credentials) {
        const origGet = navigator.credentials.get && navigator.credentials.get.bind(navigator.credentials);
        if (origGet) {
          navigator.credentials.get = function (opts) {
            if (opts && opts.publicKey) {
              return Promise.reject(new DOMException("Passkeys unavailable in this window", "NotAllowedError"));
            }
            return origGet(opts);
          };
        }
        const origCreate = navigator.credentials.create && navigator.credentials.create.bind(navigator.credentials);
        if (origCreate) {
          navigator.credentials.create = function (opts) {
            if (opts && opts.publicKey) {
              return Promise.reject(new DOMException("Passkeys unavailable in this window", "NotAllowedError"));
            }
            return origCreate(opts);
          };
        }
      }
    } catch (_) {}
  })();`, true).catch(() => {});
} catch (_) {}

window.addEventListener("wheel", (e) => {
  const ctrl = !!(e.ctrlKey || e.metaKey);
  const shift = !!e.shiftKey;
  if (!ctrl && !shift) return;
  if (e.altKey) return;
  e.preventDefault();
  e.stopPropagation();
  ipcRenderer.send("rosewood-shell:guest-wheel", {
    ctrl,
    shift,
    dx: e.deltaX || 0,
    dy: e.deltaY || 0,
    mode: e.deltaMode || 0,
    cx: e.clientX || 0,
    cy: e.clientY || 0,
    iw: window.innerWidth || 1,
    ih: window.innerHeight || 1
  });
}, { passive: false, capture: true });

// Alt + drag inside the page pans the Rosewood desk (the guest owns the pointer, so forward the travel).
(() => {
  let pan = null;
  window.addEventListener("pointerdown", (e) => {
    if (!e.altKey || e.button !== 0) return;
    e.preventDefault();
    e.stopPropagation();
    pan = { x: e.screenX, y: e.screenY };
    try { e.target.setPointerCapture && e.target.setPointerCapture(e.pointerId); } catch (_) {}
  }, true);
  window.addEventListener("pointermove", (e) => {
    if (!pan) return;
    const dx = e.screenX - pan.x, dy = e.screenY - pan.y;
    pan = { x: e.screenX, y: e.screenY };
    if (dx || dy) ipcRenderer.send("rosewood-shell:guest-pan", { dx, dy });
  }, true);
  const end = () => { pan = null; };
  window.addEventListener("pointerup", end, true);
  window.addEventListener("pointercancel", end, true);
})();
