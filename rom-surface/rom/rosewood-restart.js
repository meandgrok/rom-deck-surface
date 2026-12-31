/* Rosewood OS · reconnect the desk only after a new Surface server has started. */
(function () {
  "use strict";
  var initialBoot = null;
  var active = false;
  var dialog = null, heading, detail, actions, warning = null;

  function getHealth() {
    var opt = { cache: "no-store" };
    var timer;
    if (window.AbortController) {
      var c = new AbortController();
      opt.signal = c.signal;
      timer = setTimeout(function () { c.abort(); }, 3000);
    }
    return fetch("/api/health", opt).then(function (r) {
      if (!r.ok) throw new Error("health");
      return r.json();
    }).finally(function () { clearTimeout(timer); });
  }
  function sleep(ms) { return new Promise(function (resolve) { setTimeout(resolve, ms); }); }
  function hush() {
    if (window.SRF_DOWN && window.SRF_DOWN.hush) window.SRF_DOWN.hush(10000);
  }
  var ready = getHealth().then(function (h) {
    initialBoot = h && h.boot_id || null;
    return h;
  }).catch(function () { return null; });

  function button(label, fn) {
    var b = document.createElement("button");
    b.type = "button";
    b.className = "srf-ghost";
    b.textContent = label;
    b.addEventListener("click", fn);
    return b;
  }
  function show(title, text, buttons) {
    if (!dialog) {
      dialog = document.createElement("dialog");
      dialog.id = "rosewoodRestart";
      dialog.className = "rosewood-restart";
      dialog.setAttribute("aria-labelledby", "rosewoodRestartTitle");
      dialog.setAttribute("aria-describedby", "rosewoodRestartDetail");
      var card = document.createElement("div");
      card.className = "rosewood-restart-card";
      heading = document.createElement("h2");
      heading.id = "rosewoodRestartTitle";
      detail = document.createElement("p");
      detail.id = "rosewoodRestartDetail";
      detail.setAttribute("role", "status");
      detail.setAttribute("aria-live", "polite");
      actions = document.createElement("div");
      actions.className = "rosewood-restart-actions";
      card.appendChild(heading); card.appendChild(detail); card.appendChild(actions);
      dialog.appendChild(card);
      dialog.addEventListener("cancel", function (e) { e.preventDefault(); });
      document.body.appendChild(dialog);
    }
    heading.textContent = title;
    detail.textContent = text;
    actions.textContent = "";
    (buttons || []).forEach(function (b) { actions.appendChild(b); });
    dialog.classList.toggle("is-busy", !(buttons && buttons.length));
    if (!dialog.open) {
      if (dialog.showModal) dialog.showModal(); else dialog.setAttribute("open", "");
    }
  }
  function dismiss() {
    if (dialog && dialog.open) dialog.close();
    active = false;
  }

  async function prepare() {
    if (window.RosewoodConfirmRestart) return window.RosewoodConfirmRestart();
    return true;
  }

  function failed(message) {
    show("Rosewood has not restarted", message, [
      button("Check again", function () { recheck(); }),
      button("Restart Rosewood", function () { active = false; restart(); }),
      button("Back to desk", dismiss)
    ]);
  }

  function reload() {
    if (window.RosewoodReloadAfterRestart) window.RosewoodReloadAfterRestart();
    else location.reload();
  }

  async function finish() {
    show("Restarting Rosewood…", "Rosewood is back. Reconnecting your desk…");
    var sh = window.rosewoodShell;
    if (sh && sh.isElectron && typeof sh.restartIfUpdated === "function") {
      var result;
      try { result = await sh.restartIfUpdated(); }
      catch (e) { result = { ok: false, error: "The Rosewood desktop app did not answer." }; }
      if (!result || !result.ok) {
        show("Rosewood desktop app needs a restart",
          "The Rosewood server restarted, but the desktop app did not. Close and reopen the Rosewood desktop app to finish updating.",
          [button("Reload desk", reload)]);
        return;
      }
      if (result.restarting) {
        show("Restarting Rosewood…", "The Rosewood desktop app is reopening with the update…");
        setTimeout(function () {
          show("Rosewood desktop app has not restarted",
            "The Rosewood server is updated. Close and reopen the Rosewood desktop app to finish updating.",
            [button("Reload desk", reload)]);
        }, 15000);
        return;
      }
    }
    if (window.RosewoodHasUnsavedWork) {
      var dirty = [];
      try { dirty = await window.RosewoodHasUnsavedWork(); } catch (e) {}
      if (dirty && dirty.length && !approvedDiscard) {
        show("Rosewood restarted", "Rosewood is running the updated version. Some windows have unsaved edits.",
          [button("Reload desk", function () {
            if (window.RosewoodReloadDesk) window.RosewoodReloadDesk(); else reload();
          })]);
        return;
      }
    }
    reload();
  }

  var approvedDiscard = false;
  var waitingFor = null;

  async function wait(previous) {
    active = true;
    waitingFor = previous;
    show("Restarting Rosewood…", "Your desk will reconnect automatically when Rosewood is back.");
    var token = {};
    wait.token = token;
    var deadline = Date.now() + 45000;
    try {
      while (Date.now() < deadline && active && wait.token === token) {
        hush();
        var h = null;
        try { h = await getHealth(); } catch (e) {}
        if (!active || wait.token !== token) return;
        if (h && h.ok && h.service === "rom-surface" && h.boot_id &&
            h.boot_id !== previous && !h.restart_required) {
          await finish();
          return;
        }
        if (h && h.boot_id === previous && h.restart_error) {
          failed(h.restart_error);
          return;
        }
        await sleep(400);
      }
      if (active && wait.token === token) {
        failed("The updated Rosewood server did not answer. The desk has not reloaded. Try restarting again, or close and reopen Rosewood with its launcher.");
      }
    } catch (e) {
      failed("Rosewood could not confirm the restart. The desk has not reloaded.");
    }
  }

  async function recheck() {
    try {
      var h = await getHealth();
      if (h && h.boot_id && waitingFor && h.boot_id !== waitingFor && !h.restart_required) {
        active = true;
        await finish();
        return;
      }
    } catch (e) {}
    failed("The updated Rosewood server still has not answered. Close and reopen Rosewood with its launcher to finish updating.");
  }

  async function restart(options) {
    options = options || {};
    if (active) return;
    active = true;
    if (!options.preapproved) {
      var go = false;
      try { go = await prepare(); } catch (e) { go = false; }
      if (!go) { active = false; return; }
    }
    approvedDiscard = true;
    await ready;
    show("Restarting Rosewood…", "Your desk will reconnect automatically when Rosewood is back.");
    hush();
    var previous = initialBoot;
    try {
      var current = await getHealth();
      if (current && current.boot_id) previous = current.boot_id;
    } catch (e) {}
    try {
      var r = await fetch("/api/surface/restart", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(previous ? { boot_id: previous } : {})
      });
      var j = await r.json().catch(function () { return {}; });
      if (r.status === 404) {
        show("Rosewood needs a full restart to finish updating",
          "The running Rosewood is too old to restart itself. Close it and start Rosewood again with its launcher. Your saved files stay as they are.",
          [button("Back to desk", dismiss)]);
        return;
      }
      if (r.status === 409 && j.already_restarted) {
        await wait(previous);
        return;
      }
      if (!r.ok || !j.ok || !j.restarting) {
        failed(j.error || "Rosewood did not accept the restart. The previous server is still running.");
        return;
      }
      await wait(j.boot_id || previous);
    } catch (e) {
      // The connection may close as the old server exits. Only a new boot proves success.
      await wait(previous);
    }
  }

  function applied(j) {
    if (!j) return;
    approvedDiscard = true;
    if (j.restarting) {
      active = true;
      wait(j.boot_id || initialBoot);
      return;
    }
    if (j.boot_id && j.restart_error) {
      active = true;
      waitingFor = j.boot_id;
      failed(j.restart_error);
      return;
    }
    // A response without a restart acknowledgement must not be presented as a restart.
    active = true;
    waitingFor = j.boot_id || initialBoot;
    getHealth().then(function (h) {
      if (!h.boot_id) {
        show("Rosewood needs a full restart to finish updating",
          "The update is downloaded, but the previous Rosewood is still running. Close it and start Rosewood again with its launcher.",
          [button("Back to desk", dismiss)]);
      } else if (h.boot_id !== waitingFor && !h.restart_required) {
        finish();
      } else {
        active = false;
        restart({ preapproved: true });
      }
    }).catch(function () { wait(waitingFor); });
  }

  function stale(status) {
    return getHealth().then(function (h) {
      var changed = initialBoot && h.boot_id && initialBoot !== h.boot_id;
      var needs = !!h.restart_required || !!h.shell_restart_required || !!changed || (!h.boot_id && (status === 404 || status === 405));
      if (!h.boot_id && status === undefined) needs = true;
      var shellOnly = !!h.shell_restart_required && !h.restart_required && !changed;
    return { needs: needs, canRestart: !!h.boot_id, owner: !!h.owner || (!h.boot_id && isLocal()), shellOnly: shellOnly };
    }).catch(function () {
      return { needs: status === 404, canRestart: false, owner: isLocal() };
    });
  }
  function isLocal() {
    return ["127.0.0.1", "localhost", "::1", "[::1]"].includes(location.hostname);
  }
  function clearWarning() {
    if (warning) { warning.remove(); warning = null; }
  }
  function warn(info) {
    if (active || warning) return;
    warning = document.createElement("div");
    warning.id = "rosewoodRestartWarning";
    warning.className = "rosewood-restart-warning";
    warning.setAttribute("role", "status");
    var p = document.createElement("p");
    p.textContent = "Rosewood needs a full restart to finish updating";
    warning.appendChild(p);
    var host = document.getElementById("settings");
    if (info.shellOnly) {
      var shellNote = document.createElement("small");
      shellNote.textContent = info.owner
        ? "Close Rosewood and start it again from your desktop with its launcher. Your current desktop window is still open."
        : "Ask the owner of this Rosewood to restart it.";
      warning.appendChild(shellNote);
    } else if (info.owner && info.canRestart) {
      warning.appendChild(button("Restart Rosewood", function () { restart(); }));
    } else {
      var note = document.createElement("small");
      note.textContent = info.owner
        ? "Close and start Rosewood again with its launcher."
        : "Ask the owner of this Rosewood to restart it.";
      warning.appendChild(note);
    }
    (host && host.open ? host : document.body).appendChild(warning);
  }

  async function beforeUpdate() {
    if (active) return false;
    var go = await prepare();
    if (go) approvedDiscard = true;
    return go;
  }

  window.RosewoodRestart = {
    beforeUpdate: beforeUpdate,
    applied: applied,
    wait: function (previous) { active = true; approvedDiscard = true; return wait(previous === undefined ? initialBoot : previous); },
    restart: restart,
    stale: stale,
    warn: warn,
    clearWarning: clearWarning,
    prepare: prepare,
    active: function () { return active; }
  };


  function checkStale(status) {
    if (active) return;
    stale(status).then(function (info) { if (info.needs) warn(info); else clearWarning(); });
  }

  // Notice missing host endpoints after an update without changing the response the caller receives.
  var originalFetch = window.fetch;
  if (originalFetch) {
    window.fetch = function (input, init) {
      var result = originalFetch.apply(this, arguments);
      try {
        var raw = typeof input === "string" ? input : (input && input.url) || String(input);
        var u = new URL(raw, location.href);
        if (u.origin === location.origin && u.pathname.indexOf("/api/") === 0 && u.pathname !== "/api/health") {
          result.then(function (r) {
            if (r.status === 404 || r.status === 405) checkStale(r.status);
          }).catch(function () {});
        }
      } catch (e) {}
      return result;
    };
  }

  function init() {
    ready.then(function (h) {
      if (h && (!h.boot_id || h.restart_required || h.shell_restart_required)) checkStale();
    });
    setInterval(function () {
      if (!document.hidden && !active) checkStale();
    }, 15000);
    var settings = document.getElementById("settings");
    if (settings) new MutationObserver(function () {
      if (!warning) return;
      var parent = settings.open ? settings : document.body;
      if (warning.parentNode !== parent) parent.appendChild(warning);
    }).observe(settings, { attributes: true, attributeFilter: ["open"] });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
