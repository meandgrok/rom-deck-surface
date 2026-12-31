/* Rosewood OS · roseWEB (cc.web) and grokCHAT (cc.grk) as native desk windows.
 *
 * These windows live in the desk's own window registry (RosewoodDesk.wins), so they get dock chips,
 * window-group membership, Ctrl+scroll window scale, and desk-state persistence (data/layout.json)
 * exactly like ROM windows: open state, x, y, w, h, wz, interior pageZoom, last url, minimized.
 *
 * Inside the Electron desktop shell (window.rosewoodShell) the page is a real Chromium <webview
 * partition="persist:rosewood">. In a plain browser <webview> does not exist, so the window shows a
 * calm fallback card with the address and "Open in your browser".
 */
(function () {
  "use strict";

  var WEB_HOME = "https://alicebox.io/";
  var GROK_HOME = "https://grok.com/";
  var PARTITION = "persist:rosewood";
  var ZOOM_STEPS = [0.25, 0.33, 0.5, 0.67, 0.75, 0.8, 0.9, 1, 1.1, 1.25, 1.5, 1.75, 2, 2.5, 3, 4, 5];
  var D = null;
  var seq = 0;

  function shell() { return window.rosewoodShell && window.rosewoodShell.isElectron ? window.rosewoodShell : null; }
  function isWebId(id) { return id === "cc.web" || id === "cc.grk" || /^cc\.web~[a-z0-9-]+$/.test(String(id || "")); }
  function kindOf(id) { return id === "cc.grk" ? "grok" : "web"; }
  function homeFor(kind) {
    var s = shell();
    if (kind === "grok") return (s && s.grokUrl) || GROK_HOME;
    return (s && s.browserHome) || WEB_HOME;
  }

  // ---------- persisted grokCHAT opening page ----------
  var startSaved = "", startEditable = true, startLoaded = false, startParked = null;
  var startSeq = 0, startSaving = null;
  var startInput = document.getElementById("setGrokStart");
  var startRow = document.getElementById("setGrokRow");
  var startSaveBtn = document.getElementById("setGrokSave");
  var startResetBtn = document.getElementById("setGrokReset");
  var startActions = document.getElementById("setGrokActions");
  var startMsg = document.getElementById("setGrokMsg");
  var startDialog = document.getElementById("settings");

  function validGrokStart(value) {
    if (typeof value !== "string") return "";
    var s = value.trim();
    if (!s || s.length > 2048 || /[\\\u0000-\u0020\u007f]/.test(s)) return "";
    if (!/^https:\/\/grok\.com(?::443)?(?:[\/?#]|$)/i.test(s)) return "";
    try {
      var u = new URL(s);
      if (u.protocol !== "https:" || u.hostname !== "grok.com" || u.username || u.password || (u.port && u.port !== "443")) return "";
      return s;
    } catch (e) { return ""; }
  }
  var startRestartBtn = null;
  var LENGTH_ERROR = "This address is too long. Use 2,048 characters or fewer.";
  function startMessage(text, error) {
    if (!startMsg) return;
    startMsg.textContent = text || "";
    startMsg.hidden = !text;
    startMsg.classList.toggle("is-error", !!error);
    if (startRestartBtn) startRestartBtn.hidden = true;
    if (startInput) {
      if (error) startInput.setAttribute("aria-invalid", "true");
      else startInput.removeAttribute("aria-invalid");
    }
  }
  function startDirty() {
    return !!startInput && startInput.value.trim() !== startSaved;
  }
  function paintStartControls() {
    if (!startInput) return;
    startRow.hidden = !startEditable;
    var dirty = startDirty();
    startSaveBtn.hidden = !dirty;
    startResetBtn.hidden = !startSaved;
    startActions.hidden = !dirty && !startSaved;
  }
  function acceptStart(st, resetInput) {
    if (!st || !st.ok) return;
    if (st.editable === false) {
      st = { ok: true, url: "", effective: GROK_HOME, editable: false };
    }
    var dirty = startDirty();
    startSaved = validGrokStart(st.url);
    startEditable = st.editable !== false;
    startLoaded = true;
    if (startInput && (resetInput || !dirty)) startInput.value = startSaved;
    paintStartControls();
  }
  function loadStart() {
    var seq = ++startSeq;
    return fetch("/api/settings/grokchat", { cache: "no-store" }).then(function (r) { return r.json(); }).then(function (st) {
      if (seq === startSeq) acceptStart(st, false);
    }).catch(function () {}).then(function () { startLoaded = true; });
  }
  var startReady = loadStart();
  document.addEventListener("rosewood:grokchat-start", function (e) {
    var d = e.detail;
    if (d === "refresh") { loadStart(); return; }
    if (d && d.ok) { ++startSeq; acceptStart(d, !startDialog || !startDialog.open); }
  });

  var savingValue = null;
  function restartNeeded() {
    var R = window.RosewoodRestart;
    if (!R) {
      startMessage("Rosewood needs a full restart to finish updating", true);
      return Promise.resolve(false);
    }
    return R.stale(404).then(function (info) {
      startMessage(info.canRestart
        ? "Rosewood needs a full restart to finish updating"
        : "Rosewood needs a full restart to finish updating. Close and start Rosewood again with its launcher.", true);
      if (info.canRestart && info.owner) {
        if (!startRestartBtn) {
          startRestartBtn = document.createElement("button");
          startRestartBtn.type = "button";
          startRestartBtn.id = "setGrokRestart";
          startRestartBtn.className = "srf-ghost";
          startRestartBtn.textContent = "Restart Rosewood";
          startRestartBtn.addEventListener("click", function () { R.restart(); });
          startMsg.insertAdjacentElement("afterend", startRestartBtn);
        }
        startRestartBtn.hidden = false;
      }
      return false;
    });
  }

  function saveStart(value, quietFocus) {
    var v = String(value || "").trim();
    if (startSaving) {
      if (savingValue === v) return startSaving;
      return startSaving.then(function (ok) {
        if (!ok) return false;
        return saveStart(v, quietFocus);
      });
    }
    if (v.length > 2048 || (v && !validGrokStart(v))) {
      startMessage(v.length > 2048 ? LENGTH_ERROR : "Enter an https://grok.com/ address, or leave this empty to use the default.", true);
      if (!quietFocus) startInput.focus();
      return Promise.resolve(false);
    }
    ++startSeq;
    savingValue = v;
    var beforeSave = startInput.value.trim();
    startSaving = fetch("/api/settings/grokchat", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ url: v })
    }).then(function (r) {
      if (r.status === 404 || r.status === 405) return restartNeeded();
      return r.json().catch(function () { return {}; }).then(function (st) {
        if (!r.ok || !st || !st.ok) {
          var err = new Error((st && st.error) || "");
          err.status = r.status;
          throw err;
        }
        ++startSeq;
        var editedMeanwhile = startInput.value.trim() !== beforeSave && startInput.value.trim() !== v;
        var current = startInput.value;
        acceptStart(st, true);
        if (editedMeanwhile) {
          startInput.value = current;
          paintStartControls();
        }
        if (editedMeanwhile && startInput.value.trim().length > 2048) {
          startMessage(LENGTH_ERROR, true);
        } else if (editedMeanwhile) {
          startMessage("", false);
        } else {
          startMessage(savedText(st), false);
        }
        if (window.RosewoodLog) window.RosewoodLog.add(startSaved ? "Changed the grokCHAT opening page" : "Reset the grokCHAT opening page", { source: "Rosewood OS" });
        return true;
      });
    }).catch(function (err) {
      startMessage(err && (err.status === 400 || err.status === 403) && err.message
        ? err.message : "Couldn't save the grokCHAT opening page. Please try again.", true);
      if (window.RosewoodRestart) {
        return window.RosewoodRestart.stale().then(function (info) {
          return info.needs ? restartNeeded() : false;
        });
      }
      return false;
    }).then(function (ok) { startSaving = null; savingValue = null; return ok; });
    return startSaving;
  }
  function savedText(st) {
    return st.url ? "Saved." : "Saved. grokCHAT will use the default page.";
  }

  function commitStart() {
    if (!startInput || !startEditable) return Promise.resolve(true);
    if (!startSaving) {
      return startDirty() ? saveStart(startInput.value) : Promise.resolve(true);
    }
    var pending = savingValue;
    return startSaving.then(function (ok) {
      var now = startInput.value.trim();
      if (!startDirty() && ok) return true;
      if (!ok && now === pending) return false;
      return startDirty() ? saveStart(now) : true;
    });
  }

  if (startInput && startDialog) {
    if (shell() && !window.__rosewoodShellHelper) {
      // Older desktop shells inject their own windows unless the desk declares this marker.
      // Use the desk's native grokCHAT, which reads the saved opening page.
      window.__rosewoodShellHelper = {
        native: true,
        rescan: function () {},
        openBrowser: function (url) {
          if (!window.RosewoodWeb || !/^https?:\/\//i.test(String(url || ""))) return null;
          var id = nextWebId();
          window.RosewoodWeb.open(id, { url: url });
          return id;
        },
        openGrok: function (url) {
          if (!window.RosewoodWeb) return null;
          var chosen = validGrokStart(startSaved);
          window.RosewoodWeb.open("cc.grk", !chosen && url ? { url: validGrokStart(url) || undefined } : undefined);
          return "cc.grk";
        },
        windows: function () { return window.RosewoodWeb ? window.RosewoodWeb.state() : []; }
      };
    }
    startInput.addEventListener("input", function () {
      var tooLong = startInput.value.trim().length > 2048;
      startMessage(tooLong ? LENGTH_ERROR : "", tooLong);
      paintStartControls();
    });
    startInput.addEventListener("paste", function (e) {
      var data = e.clipboardData || window.clipboardData;
      if (!data) return;
      var pasted = data.getData("text");
      var from = startInput.selectionStart, to = startInput.selectionEnd;
      if (from == null) from = startInput.value.length;
      if (to == null) to = from;
      var next = startInput.value.slice(0, from) + pasted + startInput.value.slice(to);
      if (next.trim().length > 2048) {
        e.preventDefault();
        // Keep the whole paste visible so it cannot be saved as a shortened address.
        startInput.value = next;
        startMessage(LENGTH_ERROR, true);
        paintStartControls();
      }
    });
    startInput.addEventListener("keydown", function (e) {
      if (e.key === "Tab" && startEditable && startDirty()) {
        saveStart(startInput.value, true);
        return;
      }
      if (e.key === "Enter" || ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s")) {
        e.preventDefault(); e.stopPropagation();
        if (startDirty()) saveStart(startInput.value);
      }
    });
    startInput.addEventListener("change", function () {
      if (startEditable && startDialog.open && startDirty() && !startSaving) saveStart(startInput.value, true);
    });
    startSaveBtn.addEventListener("click", function () { saveStart(startInput.value); });
    startResetBtn.addEventListener("click", function () {
      if (startSaving) {
        startSaving.then(function () { saveStart(""); });
      } else saveStart("");
    });
    new MutationObserver(function (list) {
      if (startDialog.open && list.some(function (m) { return m.oldValue === null; })) {
        startMessage("", false);
        startInput.value = startSaved;
        paintStartControls();
        loadStart();
      }
    }).observe(startDialog, { attributes: true, attributeFilter: ["open"], attributeOldValue: true });

    var leavingSettings = false;
    function leaveSettings(after) {
      if (leavingSettings) return;
      leavingSettings = true;
      commitStart().then(function (ok) {
        leavingSettings = false;
        if (ok && startInput && startDirty()) {
          ok = false;
        }
        if (!ok) {
          if (!startMsg.textContent || startMsg.hidden || !startMsg.classList.contains("is-error")) {
            startMessage("The grokCHAT opening page has changed. Save it or correct it before closing Settings.", true);
          }
          startMsg.scrollIntoView({ block: "nearest" });
          return;
        }
        if (startDialog.open) startDialog.close();
        if (after) after();
      }).catch(function () {
        leavingSettings = false;
        startMessage("Couldn't save the grokCHAT opening page. Please try again.", true);
      });
    }

    // Clicking Done blurs the field and may save first. Always handle Done here so that
    // closing Settings gives the same result whether or not a save is already running.
    var startForm = startDialog.querySelector("form");
    if (startForm) startForm.addEventListener("submit", function (e) {
      e.preventDefault();
      leaveSettings(null);
    });
    window.RosewoodSettingsLeave = leaveSettings;
  }

  function h(tag, attrs, html) {
    var el = document.createElement(tag);
    if (attrs) Object.keys(attrs).forEach(function (k) {
      if (k === "class") el.className = attrs[k]; else el.setAttribute(k, attrs[k]);
    });
    if (html != null) el.innerHTML = html;
    return el;
  }
  var ICON = {
    back: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M15 5l-7 7 7 7"/></svg>',
    fwd: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M9 5l7 7-7 7"/></svg>',
    reload: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M20 11a8 8 0 1 0-2.3 5.7"/><path d="M20 4v7h-7"/></svg>',
    stop: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18"/></svg>',
    minus: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M6 12h12"/></svg>',
    plus: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M12 6v12M6 12h12"/></svg>',
    out: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M14 4h6v6"/><path d="M20 4l-9 9"/><path d="M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/></svg>'
  };
  function toolBtn(cls, label, svg) {
    return '<button type="button" class="rws-btn ' + cls + '" aria-label="' + label + '" data-tip="' + label + '">' + svg + "</button>";
  }

  function normalizeUrl(text) {
    var s = String(text || "").trim();
    if (!s) return "";
    if (/^about:/i.test(s)) return s;
    if (/^https?:\/\//i.test(s)) return s;
    if (/^localhost(:\d+)?([\/?#]|$)/i.test(s) || /^127\.0\.0\.1(:\d+)?([\/?#]|$)/.test(s)) return "http://" + s;
    if (/^[a-z][a-z0-9+.-]*:/i.test(s) && !/^[^\s]+\.[^\s]+$/.test(s)) return "";
    if (/^[^\s]+\.[^\s]{2,}(\/.*)?$/.test(s) || /^[^\s]+\.[^\s]+:\d+/.test(s)) return "https://" + s;
    return "https://duckduckgo.com/?q=" + encodeURIComponent(s);
  }
  function prettyUrl(u) { return String(u || "").replace(/^https:\/\//, ""); }
  function hostOf(u) { try { return new URL(u).hostname.replace(/^www\./, ""); } catch (e) { return ""; } }
  function safeUrl(u, kind) { u = String(u || ""); return /^https?:\/\//i.test(u) ? u : homeFor(kind); }

  function guestReady(w) { try { return !!(w.view && w.view.getWebContentsId); } catch (e) { return false; } }
  function guestId(w) { try { return w.view.getWebContentsId(); } catch (e) { return w.guestId || 0; } }

  function titleFor(w) {
    if (w.kind === "grok") return w.pageTitle && !/^grok$/i.test(w.pageTitle) ? "grokCHAT · " + w.pageTitle : "grokCHAT";
    var host = hostOf(w.pageUrl);
    return host ? "roseWEB · " + host : "roseWEB";
  }
  function paintTitle(w) {
    var t = titleFor(w);
    if (w.titleEl) w.titleEl.textContent = t;
    w.el.setAttribute("aria-label", t);
    w.displayTitle = t;
  }

  // ---------- page zoom (interior) ----------
  function applyZoom(w, factor) {
    factor = Math.max(0.25, Math.min(5, +factor || 1));
    w.pageZoom = factor;
    if (w.view && w.view.tagName === "WEBVIEW" && guestReady(w)) { try { w.view.setZoomFactor(factor); } catch (e) {} }
    if (w.zoomLabel) w.zoomLabel.textContent = Math.round(factor * 100) + "%";
    D.remember();
  }
  function stepZoom(w, dir) {
    var cur = w.pageZoom || 1;
    if (dir === "reset") return applyZoom(w, 1);
    var i, next = cur;
    if (dir === "in") { for (i = 0; i < ZOOM_STEPS.length; i++) if (ZOOM_STEPS[i] > cur + 0.001) { next = ZOOM_STEPS[i]; break; } }
    else { for (i = ZOOM_STEPS.length - 1; i >= 0; i--) if (ZOOM_STEPS[i] < cur - 0.001) { next = ZOOM_STEPS[i]; break; } }
    applyZoom(w, next);
  }

  function navigate(w, url) {
    url = safeUrl(url, w.kind);
    w.pageUrl = url;
    if (w.view && w.view.tagName === "WEBVIEW") w.view.src = url;
    else paintFallback(w);
    if (w.urlInput && document.activeElement !== w.urlInput) w.urlInput.value = prettyUrl(url);
    paintTitle(w);
    D.remember();
  }

  function paintFallback(w) {
    var box = w.el.querySelector(".rws-fallback");
    if (!box) return;
    box.querySelector(".rws-fallback-url").textContent = prettyUrl(w.pageUrl);
  }

  function openOutside(w) {
    var u = w.pageUrl;
    try { if (w.view && w.view.tagName === "WEBVIEW" && guestReady(w)) u = w.view.getURL() || u; } catch (e) {}
    if (!/^https?:/i.test(u)) return;
    var s = shell();
    if (s && s.openExternal) s.openExternal(u);
    else window.open(u, "_blank", "noopener");
  }

  // ---------- build ----------
  // A freshly placed window stays out from under the docked cabinet when it fits beside it.
  function keepClearOfCabinet(w) {
    var cab = document.getElementById("cabdock");
    if (!cab || cab.hidden) return;
    var cr = cab.getBoundingClientRect();
    if (!(cr.width > 0)) return;
    var vr = D.vp.getBoundingClientRect(), z = D.view.z || 1, v = D.view;
    if (cr.left <= vr.left + vr.width / 2) return;
    var cabL = (cr.left - vr.left - v.x) / z - 12;
    var minL = -v.x / z + 12;
    if (w.x + w.w * (w.wz || 1) > cabL) {
      if (cabL - minL >= 320) w.w = Math.min(w.w, (cabL - minL) / (w.wz || 1));
      w.x = Math.max(minL, Math.min(w.x, cabL - w.w * (w.wz || 1)));
    }
  }

  function build(id, opts) {
    opts = opts || {};
    var kind = kindOf(id);
    var isGrok = kind === "grok";
    var mem = D.memoryRow(id) || {};
    var chosen = isGrok ? validGrokStart(startSaved) : "";
    var url = chosen && !opts.url ? chosen : safeUrl(opts.url || mem.url, kind);
    var size = isGrok ? { w: 560, h: 720 } : { w: 980, h: 680 };
    var spec = { id: id, title: isGrok ? "grokCHAT" : "roseWEB", chip: id, web: true, width: size.w, height: size.h };
    var w = {
      spec: spec, kind: kind, id: id,
      w: mem.w || size.w, h: mem.h || size.h,
      x: 0, y: 0, z: 0, wz: +mem.wz ? Math.max(0.25, Math.min(4, +mem.wz)) : 1,
      pageUrl: url, pageZoom: +mem.pageZoom ? +mem.pageZoom : 1, pageTitle: "", max: null
    };
    if (mem.w) { w.x = +mem.x || 0; w.y = +mem.y || 0; }

    var el = h("section", { class: "srf-win rws-win rws-" + kind, role: "region" });
    el.setAttribute("data-rom", id);
    el.innerHTML =
      '<header class="rw-win-bar" data-rw-win-bar="1">' +
        '<button type="button" class="rw-cart-btn" aria-haspopup="menu" aria-expanded="false" data-tip="' + spec.title + '"></button>' +
        '<span class="rw-win-title"></span>' +
        '<span class="rw-win-drag"></span>' +
        '<div class="rw-win-ctrls">' +
          '<button type="button" class="rw-win-ctrl" data-act="min" aria-label="Minimize" data-tip="Minimize"><svg viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><line x1="2" y1="6.5" x2="10" y2="6.5"/></svg></button>' +
          '<button type="button" class="rw-win-ctrl" data-act="max" aria-label="Maximize" data-tip="Maximize"><svg viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.4"><rect x="2.2" y="2.2" width="7.6" height="7.6" rx="1"/></svg></button>' +
          '<button type="button" class="rw-win-ctrl" data-act="close" aria-label="Close" data-tip="Close"><svg viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><line x1="2.5" y1="2.5" x2="9.5" y2="9.5"/><line x1="9.5" y1="2.5" x2="2.5" y2="9.5"/></svg></button>' +
        "</div>" +
      "</header>" +
      '<div class="rws-toolbar" role="toolbar" aria-label="' + (isGrok ? "grokCHAT controls" : "roseWEB controls") + '">' +
        (isGrok ? "" : toolBtn("rws-back", "Back (Alt+Left)", ICON.back) + toolBtn("rws-fwd", "Forward (Alt+Right)", ICON.fwd)) +
        toolBtn("rws-reload", "Reload (Ctrl+R)", ICON.reload) +
        (isGrok ? '<span class="rw-win-drag"></span>' :
          '<input class="rws-url" type="text" spellcheck="false" autocomplete="off" autocapitalize="off" placeholder="Search or enter address" aria-label="Address and search">') +
        '<span class="rws-sep"></span>' +
        toolBtn("rws-zout", "Zoom out (Ctrl+-)", ICON.minus) +
        '<button type="button" class="rws-zoom" aria-label="Reset zoom (Ctrl+0)" data-tip="Reset zoom (Ctrl+0)">100%</button>' +
        toolBtn("rws-zin", "Zoom in (Ctrl++)", ICON.plus) +
        '<span class="rws-sep"></span>' +
        toolBtn("rws-pop", "Open in your browser", ICON.out) +
      "</div>" +
      '<div class="rws-page"></div>' +
      '<div class="srf-win-grip" data-tip="Resize"></div>' +
      '<div class="srf-win-zoom" aria-hidden="true"><span class="srf-win-zoom-pct"></span></div>';
    w.el = el;
    w.startSetting = chosen;
    w.titleEl = el.querySelector(".rw-win-title");
    w.urlInput = el.querySelector(".rws-url");
    w.zoomLabel = el.querySelector(".rws-zoom");
    w.backBtn = el.querySelector(".rws-back");
    w.fwdBtn = el.querySelector(".rws-fwd");
    w.reloadBtn = el.querySelector(".rws-reload");
    w.displayTitle = spec.title;

    var page = el.querySelector(".rws-page");
    if (shell()) {
      var wv = document.createElement("webview");
      wv.setAttribute("partition", PARTITION);
      wv.setAttribute("allowpopups", "");
      wv.setAttribute("src", url);
      page.appendChild(wv);
      w.view = wv;
      wireView(w);
    } else {
      el.classList.add("rws-fallback-mode");
      var fb = h("div", { class: "rws-fallback" },
        '<div class="rws-fallback-card">' +
          '<div class="rws-fallback-name"></div>' +
          '<p class="rws-fallback-note">Live websites open inside the Rosewood desktop app. This window keeps its place, size and address for when you open Rosewood there.</p>' +
          '<div class="rws-fallback-url"></div>' +
          '<button type="button" class="rws-fallback-open">Open in your browser</button>' +
        "</div>");
      fb.querySelector(".rws-fallback-name").textContent = spec.title;
      fb.querySelector(".rws-fallback-open").addEventListener("click", function () { openOutside(w); });
      page.appendChild(fb);
      w.view = null;
      paintFallback(w);
    }
    if (w.urlInput) w.urlInput.value = prettyUrl(url);
    if (w.zoomLabel) w.zoomLabel.textContent = Math.round(w.pageZoom * 100) + "%";

    if (!mem.w) {
      var c = D.viewCenter();
      var vc = { x: (c.x - D.view.x) / D.view.z, y: (c.y - D.view.y) / D.view.z };
      var fitW = Math.max(280, window.innerWidth - 24), fitH = Math.max(200, window.innerHeight - 80);
      w.w = Math.min(w.w, fitW); w.h = Math.min(w.h, fitH);
      w.x = vc.x - w.w / 2 + (isGrok ? 160 : -120);
      w.y = vc.y - w.h / 2;
      D.placeNew(w);
      keepClearOfCabinet(w);
    }

    D.world.appendChild(el);
    D.wins[id] = w;
    w.chip = el.querySelector(".srf-win-zoom");
    w.pct = el.querySelector(".srf-win-zoom-pct");
    D.wireRwWinBar(w, el);
    wireChrome(w);
    paintTitle(w);
    D.place(w);
    D.front(w);
    if (mem.min && !opts.noMin) D.minimize(w);
    D.drawDock();
    D.remember();
    return w;
  }

  function paintNav(w) {
    if (!w.view || w.view.tagName !== "WEBVIEW" || !guestReady(w)) {
      if (w.backBtn) w.backBtn.hidden = true;
      if (w.fwdBtn) w.fwdBtn.hidden = true;
      return;
    }
    try {
      if (w.backBtn) w.backBtn.hidden = !w.view.canGoBack();
      if (w.fwdBtn) w.fwdBtn.hidden = !w.view.canGoForward();
    } catch (e) {}
  }

  function wireView(w) {
    var v = w.view;
    v.addEventListener("did-attach", function () {
      w.guestId = guestId(w);
      applyZoomQuiet(w);
      paintNav(w);
    });
    v.addEventListener("dom-ready", function () { w.guestId = guestId(w); applyZoomQuiet(w); paintNav(w); });
    v.addEventListener("did-start-loading", function () {
      w.loading = true;
      w.el.querySelector(".rws-page").classList.add("rws-loading");
      w.reloadBtn.innerHTML = ICON.stop;
      w.reloadBtn.setAttribute("data-tip", "Stop");
    });
    v.addEventListener("did-stop-loading", function () {
      w.loading = false;
      w.el.querySelector(".rws-page").classList.remove("rws-loading");
      w.reloadBtn.innerHTML = ICON.reload;
      w.reloadBtn.setAttribute("data-tip", "Reload (Ctrl+R)");
      applyZoomQuiet(w);
      scheduleZoomReapply();
      paintNav(w);
    });
    function nav(e) {
      if (e.isMainFrame === false) return;
      var u = e.url || "";
      try { u = u || v.getURL(); } catch (err) {}
      if (!/^https?:/i.test(u)) return;
      w.pageUrl = u;
      if (w.urlInput && document.activeElement !== w.urlInput) w.urlInput.value = prettyUrl(u);
      var err = w.el.querySelector(".rws-error"); if (err) err.hidden = true;
      paintTitle(w);
      paintNav(w);
      D.remember();
    }
    v.addEventListener("did-navigate", nav);
    v.addEventListener("did-navigate-in-page", nav);

    // On opening a saved deep link, allow one recovery if Grok returns to its home page
    // during startup. Later navigation by the person is left alone.
    w.initialGrokGuardUntil = Date.now() + 20000;
    var recovering = false, recovered = false, userInteracted = false;
    if (w.kind === "grok") {
      v.addEventListener("before-input-event", function () { userInteracted = true; });
      v.addEventListener("input-event", function () { userInteracted = true; });
      var checkInitial = function (e) {
        if (e.isMainFrame === false || recovered || recovering || userInteracted) return;
        var target = validGrokStart(w.startSetting);
        if (!target || Date.now() > w.initialGrokGuardUntil) return;
        var wanted, current;
        try { wanted = new URL(target); current = new URL(e.url || v.getURL()); } catch (err) { return; }
        if (wanted.pathname === "/" || current.origin !== "https://grok.com") return;
        if (current.pathname !== "/" && current.pathname !== "") return;
        recovering = true;
        setTimeout(function () {
          recovering = false;
          if (recovered || userInteracted || !v.isConnected || validGrokStart(w.startSetting) !== target) return;
          var now;
          try { now = new URL(v.getURL()); } catch (err) { return; }
          if (now.origin !== "https://grok.com" || (now.pathname !== "/" && now.pathname !== "")) return;
          recovered = true;
          var route = wanted.pathname + wanted.search + wanted.hash;
          var js = "(function(){var p=" + JSON.stringify(route) + ";" +
            "if(location.origin!=='https://grok.com')return false;" +
            "if(window.next&&window.next.router&&typeof window.next.router.push==='function'){window.next.router.push(p);return true;}" +
            "return false;})()";
          Promise.resolve().then(function () { return v.executeJavaScript(js); }).then(function (done) {
            if (!done && !userInteracted) return v.loadURL(target);
            return new Promise(function (resolve) { setTimeout(resolve, 1500); }).then(function () {
              try {
                var after = new URL(v.getURL());
                if (!userInteracted && after.origin === "https://grok.com" && (after.pathname === "/" || after.pathname === ""))
                  return v.loadURL(target);
              } catch (err) {}
            });
          }).catch(function () {});
        }, 1200);
      };
      v.addEventListener("did-navigate", checkInitial);
      v.addEventListener("did-navigate-in-page", checkInitial);
    }
    v.addEventListener("page-title-updated", function (e) { w.pageTitle = e.title || ""; paintTitle(w); });
    v.addEventListener("did-fail-load", function (e) {
      if (!e.isMainFrame || e.errorCode === -3) return;
      var page = w.el.querySelector(".rws-page");
      var box = page.querySelector(".rws-error");
      if (!box) {
        box = h("div", { class: "rws-error" }, '<div class="rws-error-msg">This page could not be opened.</div><small class="rws-error-detail"></small><button type="button" class="rws-btn rws-retry" aria-label="Try again" data-tip="Try again" style="width:auto;padding:0 12px">Try again</button>');
        box.querySelector(".rws-retry").addEventListener("click", function () { box.hidden = true; try { v.reload(); } catch (err) {} });
        page.appendChild(box);
      }
      box.hidden = false;
      box.querySelector(".rws-error-detail").textContent = e.validatedURL || w.pageUrl;
    });
    v.addEventListener("focus", function () { D.front(w); });
    paintNav(w);
  }
  function applyZoomQuiet(w) {
    if (w.view && w.view.tagName === "WEBVIEW" && guestReady(w)) { try { w.view.setZoomFactor(w.pageZoom || 1); } catch (e) {} }
  }
  // Chromium can settle a guest's zoom back to its default a moment after another <webview> in the
  // same persistent session finishes loading, so re-apply every web window's saved interior zoom
  // shortly after any guest load completes.
  function reapplyAllZooms() {
    if (!D) return;
    Object.keys(D.wins).forEach(function (k) {
      var w = D.wins[k];
      if (w && w.spec && w.spec.web) applyZoomQuiet(w);
    });
  }
  function scheduleZoomReapply() {
    [150, 600, 1500, 3000].forEach(function (ms) { setTimeout(reapplyAllZooms, ms); });
  }

  // Title-bar drag joins / leaves window groups like a ROM dragged by its caption.
  function wireGroupDrag(w) {
    var bar = w.el.querySelector(".rw-win-bar");
    if (!bar) return;
    bar.addEventListener("pointerdown", function (e) {
      if (e.button !== 0 || w.max) return;
      if (e.target.closest && e.target.closest("button")) return;
      D.loosen(w);
      function up() {
        window.removeEventListener("pointerup", up, true);
        window.removeEventListener("pointercancel", up, true);
        setTimeout(function () { D.settle(w); D.remember(); }, 0);
      }
      window.addEventListener("pointerup", up, true);
      window.addEventListener("pointercancel", up, true);
    }, true);
  }

  function wireChrome(w) {
    wireGroupDrag(w);
    D.dragger(w.el.querySelector(".srf-win-grip"), w, "size");
    w.el.addEventListener("pointerdown", function () { D.front(w); }, true);
    var q = function (sel) { return w.el.querySelector(sel); };
    if (w.backBtn) w.backBtn.addEventListener("click", function () { try { if (guestReady(w) && w.view.canGoBack()) w.view.goBack(); } catch (e) {} });
    if (w.fwdBtn) w.fwdBtn.addEventListener("click", function () { try { if (guestReady(w) && w.view.canGoForward()) w.view.goForward(); } catch (e) {} });
    w.reloadBtn.addEventListener("click", function () {
      if (!w.view || w.view.tagName !== "WEBVIEW" || !guestReady(w)) return;
      try { if (w.loading) w.view.stop(); else w.view.reload(); } catch (e) {}
    });
    q(".rws-zout").addEventListener("click", function () { stepZoom(w, "out"); });
    q(".rws-zin").addEventListener("click", function () { stepZoom(w, "in"); });
    w.zoomLabel.addEventListener("click", function () { stepZoom(w, "reset"); });
    q(".rws-pop").addEventListener("click", function () { openOutside(w); });
    if (w.urlInput) {
      w.urlInput.addEventListener("keydown", function (e) {
        if (e.key === "Enter") {
          var u = normalizeUrl(w.urlInput.value);
          if (u) navigate(w, u);
          w.urlInput.blur();
        } else if (e.key === "Escape") {
          w.urlInput.value = prettyUrl(w.pageUrl);
          w.urlInput.blur();
        }
        e.stopPropagation();
      });
      w.urlInput.addEventListener("focus", function () { w.urlInput.select(); });
    }
    w.el.addEventListener("keydown", function (e) {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "l" && w.urlInput) { e.preventDefault(); w.urlInput.focus(); }
    });
    // Alt + drag anywhere on this window's desk-side chrome pans the Rosewood desk.
    w.el.addEventListener("pointerdown", function (e) {
      if (!e.altKey || e.button !== 0) return;
      e.preventDefault(); e.stopPropagation();
      var sx = e.clientX, sy = e.clientY, vx = D.view.x, vy = D.view.y;
      function mv(ev) { D.view.x = vx + (ev.clientX - sx); D.view.y = vy + (ev.clientY - sy); repaint(); }
      function up() { window.removeEventListener("pointermove", mv, true); window.removeEventListener("pointerup", up, true); D.remember(); }
      window.addEventListener("pointermove", mv, true);
      window.addEventListener("pointerup", up, true);
    }, true);
    paintNav(w);
  }

  // The desk paints its camera transform in paint(); nudge it by re-dispatching a resize-free path.
  function repaint() {
    if (D.paint) D.paint();
  }

  var pendingStartOpen = null;
  function park(w) {
    if (!w || w.kind !== "grok") return false;
    if (w.el.contains(document.activeElement)) {
      try { document.activeElement.blur(); } catch (e) {}
    }
    // Keep the guest attached: moving or removing a <webview> destroys its webContents.
    startParked = w;
    w.el.hidden = true;
    w.el.inert = true;
    w.el.classList.remove("is-front", "is-sel");
    return true;
  }
  function unpark(id) {
    var w = startParked;
    startParked = null;
    if (!w.el.isConnected) D.world.appendChild(w.el);
    D.wins[id] = w;
    w.el.hidden = false;
    w.el.inert = false;
    var chosen = validGrokStart(startSaved);
    if (chosen !== w.startSetting) {
      w.startSetting = chosen;
      w.pageTitle = "";
      navigate(w, chosen || homeFor("grok"));
    }
    D.place(w);
    D.front(w);
    D.drawDock();
    D.remember();
    return w;
  }
  function open(id, opts) {
    if (!D || !isWebId(id)) return null;
    if (id === "cc.grk" && !startLoaded && !D.wins[id]) {
      if (!pendingStartOpen) {
        pendingStartOpen = true;
        startReady.then(function () { pendingStartOpen = null; open(id, opts); });
      }
      return null;
    }
    if (id === "cc.grk" && !D.wins[id] && startParked) {
      var kept = unpark(id);
      if (opts && opts.url) navigate(kept, opts.url);
      return kept;
    }
    var w = D.wins[id];
    if (w) {
      if (w.el.hidden) D.restore(w); else D.front(w);
      if (opts && opts.url) navigate(w, opts.url);
      return w;
    }
    return build(id, opts || {});
  }

  function nextWebId() {
    if (!D.wins["cc.web"]) return "cc.web";
    var n = 2;
    while (D.wins["cc.web~" + n]) n++;
    return "cc.web~" + n;
  }

  function winForGuest(gid) {
    var hit = null;
    Object.keys(D.wins).forEach(function (k) {
      var w = D.wins[k];
      if (w.spec && w.spec.web && (w.guestId === gid || guestId(w) === gid)) hit = w;
    });
    return hit;
  }
  function frontWeb() {
    var best = null;
    Object.keys(D.wins).forEach(function (k) {
      var w = D.wins[k];
      if (w.spec && w.spec.web && !w.el.hidden && (!best || w.z > best.z)) best = w;
    });
    return best;
  }

  function mapGuestPoint(w, p) {
    if (!w.view) return { x: null, y: null };
    var vr = w.view.getBoundingClientRect();
    return { x: vr.left + ((p.cx || 0) / (p.iw || 1)) * vr.width, y: vr.top + ((p.cy || 0) / (p.ih || 1)) * vr.height };
  }

  function bindShell() {
    var s = shell();
    if (!s) return;
    if (s.onGuestWheel) s.onGuestWheel(function (p) {
      var w = winForGuest(p.id);
      if (!w) return;
      var pt = mapGuestPoint(w, p);
      if (p.alt && p.kind === "pan") {
        D.view.x += (+p.dx || 0); D.view.y += (+p.dy || 0);
        repaint(); D.remember();
        return;
      }
      if (p.ctrl) {
        // Ctrl+scroll over the page scales ONLY this window.
        D.queueWinZoom(w, pt.x, pt.y, D.zoomLog(modePx(p.dy, p.mode), D.pinchK));
      } else if (p.shift) {
        var d = Math.abs(p.dy) >= Math.abs(p.dx) ? p.dy : p.dx;
        deskZoom(pt.x, pt.y, d, p.mode);
      }
    });
    if (s.onZoomKey) s.onZoomKey(function (p) {
      var w = winForGuest(p.id) || frontWeb();
      if (w) stepZoom(w, p.dir);
    });
    if (s.onOpenInBrowser) s.onOpenInBrowser(function (url) {
      if (!/^https?:/i.test(url)) return;
      var id = nextWebId();
      open(id, { url: url });
    });
  }
  function modePx(d, mode) { d = +d || 0; if (+mode === 1) d *= 33; else if (+mode === 2) d *= window.innerHeight || 800; return d; }
  function deskZoom(cx, cy, d, mode) {
    var target = D.vp;
    try {
      target.dispatchEvent(new WheelEvent("wheel", { bubbles: true, cancelable: true, shiftKey: true, deltaY: modePx(d, mode), deltaMode: 0, clientX: cx || 0, clientY: cy || 0 }));
    } catch (e) {}
  }

  // Ctrl+scroll on the window chrome is handled by the desk (winOf finds data-rom).
  // Guard: a Ctrl+wheel whose target is inside a web window must never reach desk zoom.
  window.addEventListener("wheel", function (e) {
    if (!(e.ctrlKey || e.metaKey) || e.altKey) return;
    var win = e.target && e.target.closest && e.target.closest(".srf-win.rws-win");
    if (!win) return;
    var id = win.getAttribute("data-rom");
    var w = D && D.wins[id];
    if (!w) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    D.queueWinZoom(w, e.clientX, e.clientY, D.zoomLog(D.wheelDelta(e, "y"), D.pinchK));
  }, { capture: true, passive: false });

  document.addEventListener("keydown", function (e) {
    if (!(e.ctrlKey || e.metaKey) || e.altKey) return;
    var k = e.key;
    var dir = (k === "+" || k === "=") ? "in" : (k === "-" || k === "_") ? "out" : k === "0" ? "reset" : null;
    if (!dir) return;
    var w = frontWeb();
    if (!w || !w.el.classList.contains("is-front")) return;
    e.preventDefault();
    stepZoom(w, dir);
  }, true);

  function attach() {
    D = window.RosewoodDesk;
    if (!D) return;
    bindShell();
    window.RosewoodWeb = {
      open: open,
      park: park,
      isWebId: isWebId,
      navigate: function (id, url) { var w = D.wins[id]; if (w) navigate(w, url); },
      state: function () {
        return Object.keys(D.wins).filter(function (k) { return D.wins[k].spec && D.wins[k].spec.web; }).map(function (k) {
          var w = D.wins[k];
          return { id: k, kind: w.kind, title: titleFor(w), url: w.pageUrl, pageZoom: w.pageZoom, wz: w.wz,
            x: w.x, y: w.y, w: w.w, h: w.h, minimized: !!w.el.hidden, guestId: w.view ? guestId(w) : 0,
            electron: !!shell(), tag: w.view ? w.view.tagName : "fallback" };
        });
      },
      zoom: function (id, dir) { var w = D.wins[id]; if (w) stepZoom(w, dir); return w ? w.pageZoom : null; },
      setRect: function (id, rc) {
        var w = D.wins[id]; if (!w) return false;
        if (rc.x != null) w.x = rc.x; if (rc.y != null) w.y = rc.y;
        if (rc.w != null) w.w = rc.w; if (rc.h != null) w.h = rc.h;
        if (rc.wz != null) w.wz = rc.wz;
        D.place(w); D.remember(); return true;
      }
    };
  }
  if (window.RosewoodDesk) attach();
  else document.addEventListener("rosewood:desk-ready", attach, { once: true });
})();
