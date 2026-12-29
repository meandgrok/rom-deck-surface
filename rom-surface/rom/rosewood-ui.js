/* Rosewood OS · shared chrome: toasts, session log, Mira Terminal (~), tooltips and modals.
 *
 * ROMs seated on the desk reach the same toast through window.RosewoodToast (desk-embed.js),
 * a "rosewood:toast" CustomEvent, or postMessage({ desk: "cc.srf", t: "toast", message, kind }).
 */
(function () {
  "use strict";
  var TOAST_MS = 3600, TOAST_ERR_MS = 5200, TOAST_MAX = 3, LOG_MAX = 300;
  var KINDS = { info: 1, success: 1, warn: 1, error: 1, busy: 1, rec: 1 };
  var ICONS = {
    info: '<circle cx="12" cy="12" r="8.5"/><path d="M12 11v5"/><path d="M12 8h.01"/>',
    success: '<circle cx="12" cy="12" r="8.5"/><path d="m8.5 12.2 2.4 2.4 4.6-4.9"/>',
    warn: '<path d="M12 4 3.5 19h17L12 4Z"/><path d="M12 10v4"/><path d="M12 16.5h.01"/>',
    error: '<circle cx="12" cy="12" r="8.5"/><path d="m9.5 9.5 5 5M14.5 9.5l-5 5"/>',
    busy: '<path d="M20 12a8 8 0 1 1-2.3-5.7"/><path d="M20 4v5h-5"/>',
    rec: '<rect x="9" y="3.5" width="6" height="11" rx="3"/><path d="M6 11.5a6 6 0 0 0 12 0M12 17.5v3"/>',
    close: '<path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/>',
    term: '<path d="M16.5 4.5v15"/><path d="M7.5 5l9 7-9 7"/>',
    log: '<path d="M8 6.5h11M8 12h11M8 17.5h11"/><path d="M4.5 6.5h.01M4.5 12h.01M4.5 17.5h.01"/>',
    history: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5v5l3.2 2"/>'
  };
  function svg(name, cls) {
    return '<svg class="' + (cls || "rw-ic") + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">' + (ICONS[name] || ICONS.info) + "</svg>";
  }
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }
  function clean(v, n) { return String(v == null ? "" : v).replace(/\s+/g, " ").trim().slice(0, n || 280); }

  // Overlays ride in the top layer so they stay visible above an open modal dialog.
  function layer(node) {
    if (typeof node.showPopover === "function") {
      node.setAttribute("popover", "manual");
      try { if (node.matches(":popover-open")) node.hidePopover(); node.showPopover(); } catch (e) {}
    }
  }

  new MutationObserver(function (list) {
    for (var i = 0; i < list.length; i++) {
      var n = list[i].target;
      if (n.tagName === "DIALOG" && n.open && live.length) { layer(stack); return; }
    }
  }).observe(document.body, { subtree: true, attributes: true, attributeFilter: ["open"] });

  // ---------- session log (with disk persistence) ----------
  var entries = [];
  var logOn = true;
  try { logOn = localStorage.getItem("rosewood.sessionLog") !== "off"; } catch (e) {}
  function pad2(n) { return (n < 10 ? "0" : "") + n; }
  function stamp(t) {
    var d = new Date(t);
    return pad2(d.getHours()) + ":" + pad2(d.getMinutes()) + ":" + pad2(d.getSeconds());
  }
  function stampDate(t) {
    if (!t) return "";
    var d = new Date(t);
    var months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    return months[d.getMonth()] + " " + d.getDate() + " · " + pad2(d.getHours()) + ":" + pad2(d.getMinutes());
  }
  var sessionStartedAt = Date.now();
  var sessionId = (function () {
    var d = new Date(sessionStartedAt);
    var hex = Math.floor(Math.random() * 0xffff).toString(16);
    while (hex.length < 4) hex = "0" + hex;
    return d.getFullYear() + "-" + pad2(d.getMonth() + 1) + "-" + pad2(d.getDate()) + "_" +
      pad2(d.getHours()) + pad2(d.getMinutes()) + pad2(d.getSeconds()) + "_" + hex;
  })();
  var pendingPersist = [];
  var persistInFlight = false;
  function flushPersist() {
    if (persistInFlight || !pendingPersist.length) return;
    persistInFlight = true;
    var batch = pendingPersist.splice(0, 40);
    fetch("/api/mira/sessions/append", {
      method: "POST",
      credentials: "same-origin",
      keepalive: true,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: sessionId, started_at: sessionStartedAt, entries: batch })
    }).catch(function () {}).finally(function () {
      persistInFlight = false;
      if (pendingPersist.length) flushPersist();
    });
  }
  function persistEntry(e) {
    pendingPersist.push(e);
    flushPersist();
  }
  function record(message, o) {
    o = o || {};
    var msg = clean(message);
    if (!msg) return null;
    var last = entries[entries.length - 1];
    var src = clean(o.source || "Rosewood OS", 48);
    if (last && last.message === msg && last.source === src && Date.now() - last.at < 1500) return last;
    var e = { at: Date.now(), message: msg, source: src, kind: KINDS[o.kind] ? o.kind : "info", type: o.type || "action" };
    entries.push(e);
    if (entries.length > LOG_MAX) entries.shift();
    if (term && logOn) appendLog(e);
    paintLogToggle();
    if (!o.skipPersist) persistEntry(e);
    if (histOpen && histSelected === sessionId) renderHistDetail({ id: sessionId, started_at: sessionStartedAt, entries: entries });
    return e;
  }

  // ---------- toasts ----------
  var stack = el("div", "rw-toasts");
  stack.id = "rwToasts";
  stack.setAttribute("role", "status");
  stack.setAttribute("aria-live", "polite");
  document.body.appendChild(stack);
  var live = [];
  function drop(t) {
    var i = live.indexOf(t);
    if (i < 0) return;
    live.splice(i, 1);
    clearTimeout(t.timer);
    t.node.classList.add("is-leaving");
    setTimeout(function () { t.node.remove(); }, 220);
  }
  function arm(t) {
    clearTimeout(t.timer);
    if (t.sticky) return;
    t.timer = setTimeout(function () { drop(t); }, t.ms);
  }
  function toast(message, o) {
    if (typeof message === "object" && message) { o = message; message = o.message; }
    if (typeof o === "string") o = { kind: o };
    o = o || {};
    var msg = clean(message);
    if (!msg) return null;
    var kind = KINDS[o.kind] ? o.kind : "info";
    var src = clean(o.source || "", 48);
    if (o.key) live.filter(function (x) { return x.key === o.key; }).forEach(drop);
    var same = live.filter(function (x) { return x.msg === msg && x.kind === kind; })[0];
    if (same) { arm(same); return same; }
    var node = el("div", "rw-toast");
    node.setAttribute("data-kind", kind);
    var ic = el("span", "rw-toast-ic"); ic.innerHTML = svg(kind);
    var body = el("div", "rw-toast-body");
    if (src && src !== "Rosewood OS") body.appendChild(el("span", "rw-toast-src", src));
    body.appendChild(el("span", "rw-toast-msg", msg));
    var x = el("button", "rw-toast-x"); x.type = "button"; x.setAttribute("aria-label", "Dismiss"); x.innerHTML = svg("close");
    node.appendChild(ic); node.appendChild(body); node.appendChild(x);
    var t = { node: node, msg: msg, kind: kind, key: o.key || "", sticky: !!o.sticky || kind === "rec",
      ms: kind === "error" || kind === "warn" ? TOAST_ERR_MS : TOAST_MS };
    x.addEventListener("click", function () { drop(t); });
    node.addEventListener("mouseenter", function () { clearTimeout(t.timer); });
    node.addEventListener("mouseleave", function () { arm(t); });
    stack.insertBefore(node, stack.firstChild);
    live.push(t);
    while (live.length > TOAST_MAX) drop(live[0]);
    layer(stack);
    arm(t);
    if (o.log !== false) record(msg, { source: src || "Rosewood OS", kind: kind, type: "toast" });
    return t;
  }
  function dismiss(key) { live.filter(function (t) { return !key || t.key === key; }).forEach(drop); }

  // Desk status line: one slot, replaced by the next message, cleared by "".
  function status(msg, o) {
    o = o || {};
    if (!msg) { dismiss("status"); return; }
    var s = String(msg);
    var kind = o.kind || (/^(●|Listening)/.test(s) ? "rec"
      : /couldn|could not|failed|didn.t|did not|refused|not loaded|not saved|not removed|not changed|no mic|can.t|no sound/i.test(s) ? "error"
      : /(…|\.\.\.)$/.test(s) ? "busy" : "info");
    toast(s, { kind: kind, key: "status", source: o.source, sticky: kind === "rec" || (kind === "busy" && /writing/i.test(s)),
      log: kind !== "busy" && kind !== "rec" });
  }

  window.RosewoodToast = { show: toast, dismiss: dismiss, status: status, duration: TOAST_MS, errorDuration: TOAST_ERR_MS };
  window.RosewoodLog = { add: record, entries: function () { return entries.slice(); }, sessionId: function () { return sessionId; } };
  document.addEventListener("rosewood:toast", function (e) { if (e.detail) toast(e.detail); });
  document.addEventListener("rosewood:log", function (e) { if (e.detail) record(e.detail.message, e.detail); });
  // dsc-load.js notes (skin installs) join the same stack.
  window.DSC_NOTE = function (text) { status(text, { source: "Skins" }); };

  // ---------- modals ----------
  function modal(o) {
    o = o || {};
    return new Promise(function (resolve) {
      var opener = document.activeElement;
      var d = el("dialog", "srf-ask rw-dialog");
      d.setAttribute("aria-labelledby", "rwDialogTitle");
      var f = el("form"); f.method = "dialog";
      var h = el("p", "srf-ask-title", o.title || "Rosewood OS"); h.id = "rwDialogTitle";
      f.appendChild(h);
      if (o.message) f.appendChild(el("p", "rw-dialog-text", o.message));
      var inp = null;
      var inp2 = null;
      if (o.mode === "prompt") {
        inp = el("input"); inp.type = o.secret ? "password" : "text"; inp.value = o.value || "";
        inp.autocomplete = o.secret ? "new-password" : "off";
        if (o.secret) inp.spellcheck = false;
        inp.placeholder = o.placeholder || ""; inp.setAttribute("aria-label", o.message || o.title || "Value");
        f.appendChild(inp);
        if (o.secret && o.confirm) {
          inp2 = el("input"); inp2.type = "password"; inp2.autocomplete = "new-password"; inp2.spellcheck = false;
          inp2.placeholder = o.confirmPlaceholder || "Type it again"; inp2.setAttribute("aria-label", "Confirm passphrase");
          f.appendChild(inp2);
        }
        if (o.secret) {
          var err = el("p", "rw-dialog-text rw-dialog-err"); err.hidden = true; err.setAttribute("role", "alert");
          f.appendChild(err);
          f._err = err;
        }
      }
      var row = el("div", "srf-ask-row");
      var no = null;
      if (o.mode !== "alert") { no = el("button", "srf-ghost", o.cancel || "Cancel"); no.value = "cancel"; row.appendChild(no); }
      var ok = el("button", "srf-keep", o.ok || "OK"); ok.value = "ok"; row.appendChild(ok);
      f.appendChild(row); d.appendChild(f);
      function tryOk() {
        if (inp2 && inp.value !== inp2.value) {
          f._err.textContent = "The two passphrases don't match."; f._err.hidden = false; inp2.focus(); inp2.select();
          return;
        }
        d.close("ok");
      }
      if (inp) inp.addEventListener("keydown", function (e) { if (e.key === "Enter") { e.preventDefault(); if (inp2 && !inp2.value) { inp2.focus(); return; } tryOk(); } });
      if (inp2) inp2.addEventListener("keydown", function (e) { if (e.key === "Enter") { e.preventDefault(); tryOk(); } });
      if (o.secret) ok.addEventListener("click", function (e) { if (inp2 && inp.value !== inp2.value) { e.preventDefault(); tryOk(); } });
      d.addEventListener("keydown", function (e) { e.stopPropagation(); });
      d.addEventListener("close", function () {
        var yes = d.returnValue === "ok";
        var v = o.mode === "prompt" ? (yes ? inp.value : "") : o.mode === "alert" ? true : yes;
        d.remove();
        try { if (opener && opener.isConnected && opener.focus) opener.focus({ preventScroll: true }); } catch (e) {}
        resolve(v);
      });
      document.body.appendChild(d);
      d.showModal();
      if (inp) { inp.focus(); inp.select(); } else (o.danger && no ? no : ok).focus();
    });
  }
  function withMode(m, o, msg) { o = typeof o === "string" ? { message: o } : Object.assign({}, o || {}); if (msg) o.message = msg; o.mode = m; return modal(o); }
  window.RosewoodModal = {
    confirm: function (o, m) { return withMode("confirm", o, m); },
    alert: function (o, m) { return withMode("alert", o, m); },
    prompt: function (o, m) { return withMode("prompt", o, m); },
    secret: function (o, m) { o = typeof o === "string" ? { message: o } : Object.assign({}, o || {}); if (m) o.message = m; o.mode = "prompt"; o.secret = true; return modal(o); }
  };
  if (typeof window.DSC_ASK !== "function") {
    window.DSC_ASK = function (title, label) { return window.RosewoodModal.prompt({ title: title, message: label, ok: "Install" }); };
  }

  // ---------- tooltips ----------
  var tip = el("div", "rw-tip");
  tip.id = "rwTip"; tip.setAttribute("role", "tooltip"); tip.hidden = true;
  document.body.appendChild(tip);
  var tipFor = null, tipTimer = 0;
  function adopt(n) {
    if (!n || n.nodeType !== 1 || !n.hasAttribute("title")) return;
    var v = n.getAttribute("title");
    n.removeAttribute("title");
    if (n.tagName === "IFRAME") { if (v) n.setAttribute("aria-label", v); return; }
    if (v) {
      n.setAttribute("data-tip", v);
      if (!n.hasAttribute("aria-label") && !(n.textContent || "").trim() && /^(BUTTON|A|INPUT)$/.test(n.tagName)) n.setAttribute("aria-label", v);
    } else n.removeAttribute("data-tip");
  }
  function sweep(root) {
    if (!root || root.nodeType !== 1) return;
    adopt(root);
    var all = root.querySelectorAll("[title]");
    for (var i = 0; i < all.length; i++) adopt(all[i]);
  }
  sweep(document.body);
  new MutationObserver(function (list) {
    for (var i = 0; i < list.length; i++) {
      var m = list[i];
      if (m.type === "attributes") adopt(m.target);
      else for (var j = 0; j < m.addedNodes.length; j++) sweep(m.addedNodes[j]);
    }
  }).observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ["title"] });

  function hideTip() { clearTimeout(tipTimer); tipFor = null; tip.hidden = true; tip.classList.remove("is-on"); }
  function showTip(n) {
    var text = n.getAttribute("data-tip");
    if (!text || !n.isConnected) { hideTip(); return; }
    tipFor = n;
    tip.textContent = text;
    tip.hidden = false;
    layer(tip);
    var r = n.getBoundingClientRect(), w = tip.offsetWidth, h = tip.offsetHeight, gap = 7;
    var top = r.bottom + gap;
    if (top + h > innerHeight - 6) top = r.top - gap - h;
    var left = Math.max(6, Math.min(innerWidth - w - 6, r.left + r.width / 2 - w / 2));
    tip.style.left = Math.round(left) + "px";
    tip.style.top = Math.round(Math.max(6, top)) + "px";
    tip.classList.add("is-on");
  }
  function tipTarget(t) { return t && t.closest ? t.closest("[data-tip]") : null; }
  document.addEventListener("pointerover", function (e) {
    if (e.pointerType === "touch") return;
    var n = tipTarget(e.target);
    if (n === tipFor) return;
    hideTip();
    if (!n) return;
    tipFor = n;
    tipTimer = setTimeout(function () { if (tipFor === n) showTip(n); }, 420);
  }, true);
  document.addEventListener("pointerout", function (e) {
    if (tipFor && !(e.relatedTarget && tipFor.contains(e.relatedTarget))) hideTip();
  }, true);
  document.addEventListener("focusin", function (e) {
    var n = tipTarget(e.target);
    if (n && n.matches(":focus-visible") && !/^(INPUT|TEXTAREA|SELECT)$/.test(n.tagName)) { hideTip(); showTip(n); }
  }, true);
  document.addEventListener("focusout", hideTip, true);
  document.addEventListener("pointerdown", hideTip, true);
  document.addEventListener("keydown", hideTip, true);
  window.addEventListener("blur", hideTip);
  window.addEventListener("wheel", hideTip, { passive: true, capture: true });
  window.RosewoodTip = { show: showTip, hide: hideTip };

  // ---------- Mira Terminal (~) ----------
  var term = null, out = null, input = null, logBtn = null, hist = [], hi = -1;
  function host() { return window.RosewoodDesk || {}; }
  function line(text, kind) {
    String(text == null ? "" : text).split("\n").forEach(function (s) {
      out.appendChild(el("div", "rw-term-row is-" + (kind || "reply"), s.length ? s : " "));
    });
    out.scrollTop = out.scrollHeight;
  }
  function logRow(e, snap) {
    var r = el("div", "rw-term-row is-log" + (snap ? " is-snap" : " is-live"));
    r.setAttribute("data-kind", e.kind);
    r.appendChild(el("span", "rw-term-tag", "session"));
    r.appendChild(el("time", "rw-term-time", stamp(e.at)));
    r.appendChild(el("span", "rw-term-src", e.source));
    r.appendChild(el("span", "rw-term-msg", e.message));
    return r;
  }
  function appendLog(e) {
    var stick = out.scrollHeight - out.scrollTop - out.clientHeight < 40;
    out.appendChild(logRow(e));
    if (stick) out.scrollTop = out.scrollHeight;
  }
  function paintLogToggle() {
    if (!logBtn) return;
    logBtn.setAttribute("aria-pressed", logOn ? "true" : "false");
    logBtn.querySelector("span").textContent = "Session log" + (entries.length ? " · " + entries.length : "");
    logBtn.setAttribute("data-tip", logOn ? "Hide the live session log" : "Show the live session log");
  }
  function setLog(on) {
    logOn = !!on;
    try { localStorage.setItem("rosewood.sessionLog", logOn ? "on" : "off"); } catch (e) {}
    if (out) {
      Array.prototype.forEach.call(out.querySelectorAll(".is-log.is-live"), function (r) { r.remove(); });
      if (logOn) {
        entries.forEach(function (e) { out.appendChild(logRow(e)); });
        out.scrollTop = out.scrollHeight;
      }
    }
    paintLogToggle();
  }
  // ---------- posh readouts ----------
  function block(cls) {
    var b = el("div", "rw-term-block" + (cls ? " " + cls : ""));
    out.appendChild(b);
    return b;
  }
  function scrollEnd() { out.scrollTop = out.scrollHeight; }
  function chip(text) { return el("span", "rw-term-chip", text); }
  function table(rows) {
    var g = el("div", "rw-term-table");
    rows.forEach(function (r) {
      var c = chip(r[0]);
      if (r[2]) c.classList.add("is-quiet");
      g.appendChild(c);
      g.appendChild(el("span", "rw-term-desc", r[1]));
    });
    return g;
  }
  function group(parent, title, rows) {
    var h = el("div", "rw-term-group");
    h.appendChild(el("span", "rw-term-group-name", title));
    h.appendChild(el("span", "rw-term-rule"));
    parent.appendChild(h);
    parent.appendChild(table(rows));
  }
  var CLIS = null;
  function fetchClis() {
    return fetch("/api/mira/cli/list", { credentials: "same-origin" }).then(function (r) { return r.json(); })
      .then(function (d) { CLIS = (d && d.clis) || []; return CLIS; })
      .catch(function () { CLIS = CLIS || []; return CLIS; });
  }
  function cliRows(list) {
    if (!list.length) return [["cli list", "no ROM CLIs are installed on this desk yet", true]];
    return [["cli list", "ROM command lines installed on this desk"]].concat(list.map(function (c) {
      return [c.name + " …", c.description + (c.usage ? "  ·  " + c.usage : "")];
    }));
  }
  function lockStatus() {
    return fetch("/api/mira/lock", { credentials: "same-origin" }).then(function (r) { return r.json(); })
      .catch(function () { return { configured: false, locked: false }; });
  }
  function lockLabel(st) {
    if (!st || !st.configured) return "writes open · no passphrase set";
    return st.locked ? "writes locked" : "writes unlocked for this session";
  }
  function printHelp() {
    return Promise.all([fetchClis(), lockStatus()]).then(function (both) {
      var list = both[0], st = both[1];
      var b = block("rw-term-help");
      var head = el("div", "rw-term-head");
      head.appendChild(el("span", "rw-term-head-title", "Mira"));
      head.appendChild(el("span", "rw-term-head-sub", "words that live here"));
      b.appendChild(head);
      group(b, "Desk", [
        ["papers please", "what is in hand on the desk"],
        ["dress up list", "skins on this desk"],
        ["dress up <name>", "wear that skin"],
        ["open rom list", "ROMs on this desk"],
        ["open rom <name>", "open that ROM"]
      ]);
      group(b, "Session", [
        ["session", "print this session's changelog here"],
        ["session <N>", "only the last N entries, e.g. session 10"],
        ["session on / off", "show or hide the live session log"],
        ["history", "list saved sessions on disk"],
        ["history <N>", "print a saved session by number"],
        ["log", "same as session"]
      ]);
      group(b, "ROM CLIs", cliRows(list));
      group(b, "Terminal", [
        ["lock set", "set an optional passphrase for ROM CLI writes  ·  " + lockLabel(st)],
        ["unlock", "enter the passphrase and allow writes for this session"],
        ["lock", "lock ROM CLI writes again"],
        ["lock off", "remove the write passphrase (asks for it first)"],
        ["help", "this list"],
        ["clear", "wipe this terminal"],
        ["quit", "close the terminal"]
      ]);
      scrollEnd();
    });
  }
  function printPapers(lines) {
    lines = lines && lines.length ? lines : ["papers please · desk"];
    var b = block("rw-term-papers");
    var first = String(lines[0]);
    var head = el("div", "rw-term-papers-head");
    var dot = first.indexOf("·");
    head.appendChild(el("span", "rw-term-stamp", dot >= 0 ? first.slice(0, dot).trim() : first));
    if (dot >= 0) head.appendChild(el("span", "rw-term-papers-where", first.slice(dot + 1).trim()));
    b.appendChild(head);
    var g = el("div", "rw-term-papers-grid");
    lines.slice(1).forEach(function (ln) {
      var m = /^\s*(\S+)\s+(.*)$/.exec(String(ln));
      if (m) { g.appendChild(el("span", "rw-term-papers-key", m[1])); g.appendChild(el("span", "rw-term-papers-val", m[2])); }
      else g.appendChild(el("span", "rw-term-papers-val is-wide", String(ln).trim()));
    });
    if (g.childNodes.length) b.appendChild(g);
    scrollEnd();
  }
  function printSession(n) {
    var b = block("rw-term-session");
    var list = n ? entries.slice(-n) : entries.slice();
    var head = el("div", "rw-term-head");
    head.appendChild(el("span", "rw-term-head-title", "Session log"));
    var sub = !entries.length ? "nothing yet" : (n && list.length < entries.length ? "last " + list.length + " of " + entries.length : entries.length + (entries.length === 1 ? " entry" : " entries"));
    head.appendChild(el("span", "rw-term-head-sub", sub + " · live log " + (logOn ? "on" : "off")));
    b.appendChild(head);
    if (!list.length) b.appendChild(el("div", "rw-term-note", "nothing has happened this session yet"));
    list.forEach(function (e) { b.appendChild(logRow(e, true)); });
    scrollEnd();
  }
  function printCliList() {
    return fetchClis().then(function (list) {
      var b = block("rw-term-help");
      var head = el("div", "rw-term-head");
      head.appendChild(el("span", "rw-term-head-title", "ROM CLIs"));
      head.appendChild(el("span", "rw-term-head-sub", list.length ? "registered on this desk · sandboxed, never a shell" : "none installed yet"));
      b.appendChild(head);
      b.appendChild(table(cliRows(list)));
      if (list.length) b.appendChild(el("div", "rw-term-note", "type a name and its words, e.g. " + list[0].name + " --help"));
      scrollEnd();
    });
  }
  var BLOCKED = /^(rm|del|erase|rmdir|rd|bash|sh|zsh|fish|cmd|cmd\.exe|powershell|powershell\.exe|pwsh|python|python3|py|node|perl|ruby|curl|wget|sudo|su|chmod|chown|mv|cp|kill|taskkill|format|mkfs|dd|exec|eval|ssh|nc|git|pip|npm)$/;
  function printBlocked(word, why) {
    var b = block("rw-term-blocked");
    var head = el("div", "rw-term-head");
    head.appendChild(el("span", "rw-term-head-title is-warn", "Not allowed"));
    head.appendChild(chip(word));
    b.appendChild(head);
    b.appendChild(el("div", "rw-term-note", why || (word + " is not something Mira runs. Mira only runs registered ROM CLIs, never your system shell.")));
    b.appendChild(table([["cli list", "see the ROM CLIs Mira can run"]]));
    scrollEnd();
  }
  function printCliOutput(name, d) {
    var b = block("rw-term-cli" + (d && d.ok ? "" : " is-bad"));
    var head = el("div", "rw-term-head");
    head.appendChild(el("span", "rw-term-head-title" + (d && d.ok ? "" : " is-warn"), name));
    var status = d && d.ok ? "done" : d && d.timedOut ? "stopped" : d && d.code != null ? "exit " + d.code : "could not run";
    head.appendChild(el("span", "rw-term-head-sub", status));
    b.appendChild(head);
    var text = d && d.output ? String(d.output) : "";
    if (text) b.appendChild(el("pre", "rw-term-pre", text));
    if (d && d.error) b.appendChild(el("div", "rw-term-note is-warn", d.error));
    if (!text && !(d && d.error)) b.appendChild(el("div", "rw-term-note", "(no output)"));
    if (d && d.truncated) b.appendChild(el("div", "rw-term-note", "output trimmed at 64 KB"));
    scrollEnd();
  }
  function runCli(s, name) {
    line("running " + name + " …", "reply");
    var waitRow = out.lastChild;
    return fetch("/api/mira/cli", {
      method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ line: s })
    }).then(function (r) { return r.json().then(function (d) { d._status = r.status; return d; }); })
      .then(function (d) {
        if (waitRow && waitRow.parentNode) waitRow.remove();
        if (d && d.blocked) { printBlocked(name, d.error); return; }
        if (d && d.locked) { printLocked(d.error); return; }
        printCliOutput(name, d || {});
      })
      .catch(function () {
        if (waitRow && waitRow.parentNode) waitRow.remove();
        printCliOutput(name, { ok: false, error: "Mira could not reach the desk to run " + name });
      });
  }
  function printLocked(msg) {
    var b = block("rw-term-locked");
    var head = el("div", "rw-term-head");
    head.appendChild(el("span", "rw-term-head-title", "Write lock"));
    b.appendChild(head);
    b.appendChild(el("div", "rw-term-note", msg || "Write lock active — run 'unlock' to enter your Mira passphrase."));
    b.appendChild(table([["unlock", "enter your Mira passphrase"]]));
    scrollEnd();
  }
  function lockPost(action, passphrase, confirm) {
    var body = { action: action };
    if (passphrase != null) body.passphrase = passphrase;
    if (confirm != null) body.confirm = confirm;
    return fetch("/api/mira/lock", {
      method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body)
    }).then(function (r) { return r.json(); });
  }
  function refocus() { try { input.focus({ preventScroll: true }); } catch (e) {} }
  function runLock(low) {
    lockStatus().then(function (st) {
      if (low === "lock status") { line("write lock · " + lockLabel(st)); return; }
      if (low === "lock set" || low === "lock enable") {
        if (st.configured) { line("a Mira write passphrase is already set · use lock off to remove it"); return; }
        return window.RosewoodModal.secret({
          title: "Set a Mira write passphrase", message: "ROM CLI writes will ask for this passphrase. Reads always work.",
          placeholder: "New passphrase", confirm: true, ok: "Set & lock", cancel: "Cancel"
        }).then(function (v) {
          if (!v) { line("lock set cancelled"); refocus(); return; }
          return lockPost("set", v, v).then(function (d) { line(d.ok ? d.message : (d.error || "could not set the passphrase")); refocus(); });
        });
      }
      if (low === "unlock") {
        if (!st.configured) { line("no write passphrase is set · writes are open · run lock set to add one"); return; }
        if (!st.locked) { line("writes are already unlocked for this session"); return; }
        return window.RosewoodModal.secret({
          title: "Unlock Mira writes", message: "Enter your Mira passphrase to allow ROM CLI writes for this session.",
          placeholder: "Passphrase", ok: "Unlock", cancel: "Cancel"
        }).then(function (v) {
          if (!v) { line("unlock cancelled · writes stay locked"); refocus(); return; }
          return lockPost("unlock", v).then(function (d) { line(d.ok ? d.message : (d.error || "could not unlock")); refocus(); });
        });
      }
      if (low === "lock") {
        return lockPost("lock").then(function (d) { line(d.ok ? d.message : (d.error || "could not lock")); });
      }
      if (low === "lock off") {
        if (!st.configured) { line("no write passphrase is set"); return; }
        return window.RosewoodModal.secret({
          title: "Remove the Mira write passphrase", message: "Enter your current Mira passphrase to turn the write lock off.",
          placeholder: "Current passphrase", ok: "Turn off", cancel: "Cancel"
        }).then(function (v) {
          if (!v) { line("lock off cancelled"); refocus(); return; }
          return lockPost("off", v).then(function (d) { line(d.ok ? d.message : (d.error || "could not remove the passphrase")); refocus(); });
        });
      }
    }).catch(function () { line("Mira could not reach the desk to check the write lock"); });
  }
  function run(raw) {
    var s = String(raw || "").trim();
    if (!s) return;
    line("ʞ " + s, "echo");
    var low = s.toLowerCase().replace(/\s+/g, " ");
    var H = host();
    if (low === "help" || low === "?") { printHelp(); return; }
    if (low === "clear") { out.textContent = ""; return; }
    if (low === "quit") { closeTerm(); return; }
    if (low === "session on" || low === "session off") { setLog(low === "session on"); line("session log " + (logOn ? "on" : "off")); return; }
    var sm = /^(?:session|log)(?:\s+(\d+|on|off|all))?$/.exec(low);
    if (sm) {
      if (sm[1] === "on" || sm[1] === "off") { setLog(sm[1] === "on"); line("session log " + (logOn ? "on" : "off")); return; }
      printSession(sm[1] && sm[1] !== "all" ? Math.max(1, parseInt(sm[1], 10)) : 0);
      return;
    }
    if (/^(?:session|log)\s/.test(low)) { line("try: session · session 10 · session on · session off"); return; }
    if (low === "history" || low.indexOf("history ") === 0) {
      var hArg = low === "history" ? "" : s.slice(8).trim();
      runHistoryCmd(hArg);
      return;
    }
    if (low === "papers please") { printPapers(H.papers ? H.papers() : ["papers please · desk"]); return; }
    if (low === "dress up list") {
      Promise.resolve(H.skins ? H.skins() : []).then(function (list) {
        line(list.length ? list.map(function (k) { return (k.on ? "✓ " : "  ") + k.label; }).join("\n") : "no skins found");
      });
      return;
    }
    if (low.indexOf("dress up ") === 0) {
      var want = low.slice(9);
      Promise.resolve(H.skins ? H.skins() : []).then(function (list) {
        var k = list.filter(function (x) { return [x.label, x.name, x.code].some(function (v) { return String(v || "").toLowerCase().replace(/_/g, " ") === want.replace(/_/g, " "); }); })[0]
          || list.filter(function (x) { return String(x.label).toLowerCase().indexOf(want) >= 0; })[0];
        if (!k) { line("no skin called " + want); return; }
        H.useSkin(k.code); line("dressing up in " + k.label);
      });
      return;
    }
    if (low === "open rom list") {
      var rs = H.roms ? H.roms() : [];
      line(rs.length ? rs.map(function (r) { return "  " + r.label; }).join("\n") : "no ROMs on this desk yet");
      return;
    }
    if (low.indexOf("open rom ") === 0) {
      var q = low.slice(9), all = H.roms ? H.roms() : [];
      var r = all.filter(function (x) { return x.label.toLowerCase() === q || x.id.toLowerCase() === q; })[0]
        || all.filter(function (x) { return x.label.toLowerCase().indexOf(q) >= 0; })[0];
      if (!r) { line("no ROM called " + q); return; }
      H.openRom(r.id); line("opening " + r.label); return;
    }
    if (low === "cli list" || low === "clis" || low === "cli") { printCliList(); return; }
    if (low === "lock" || low === "unlock" || low === "lock set" || low === "lock enable" || low === "lock off" || low === "lock status") { runLock(low); return; }
    if (/^(lock|unlock)/.test(low)) { line("try: lock set · unlock · lock · lock off"); return; }
    var word = s.split(/\s+/)[0];
    var wlow = word.toLowerCase();
    if (BLOCKED.test(wlow)) { printBlocked(word); return; }
    var shellish = /[;|`<>]|&&|\$\(|\$\{/.test(s);
    if (shellish) { printBlocked(word, "Mira does not use a shell, so ; | & ` $ > < are not allowed here. Mira only runs registered ROM CLIs."); return; }
    fetchClis().then(function (list) {
      if (list.some(function (c) { return c.name === wlow; })) { runCli(s, wlow); return; }
      line("that word doesn't live here · try help");
    });
  }
  var histBtn = null, histPane = null, histListEl = null, histDetailEl = null;
  var histOpen = false, histSelected = "";
  var TERM_MIN_W = 360, TERM_MIN_H = 240, TERM_DOCK_H = 68;
  function beginTermGesture(node, pid, cls) {
    document.body.classList.add(cls);
    try { node.setPointerCapture(pid); } catch (err) {}
  }
  function endTermGesture() {
    document.body.classList.remove("rw-term-resizing");
    document.body.classList.remove("rw-term-dragging");
  }
  function raiseTerm() {
    if (!term) return;
    var z = (window.RosewoodHost && typeof window.RosewoodHost.nextZ === "function") ? window.RosewoodHost.nextZ() : 20;
    term.style.zIndex = String(Math.min(8999, Math.max(10, z)));
  }
  function saveTermRect() {
    if (!term || term.hidden) return;
    var r = term.getBoundingClientRect();
    if (r.width < 100 || r.height < 100) return;
    try {
      sessionStorage.setItem("rosewood.miraTermRect", JSON.stringify({
        left: Math.round(r.left), top: Math.round(r.top),
        width: Math.round(r.width), height: Math.round(r.height)
      }));
    } catch (e) {}
  }
  function clampTermRect(left, top, width, height) {
    var maxW = Math.max(TERM_MIN_W, innerWidth - 24);
    var maxH = Math.max(TERM_MIN_H, innerHeight - TERM_DOCK_H - 12);
    var w = Math.max(TERM_MIN_W, Math.min(maxW, Math.round(width)));
    var h = Math.max(TERM_MIN_H, Math.min(maxH, Math.round(height)));
    var l = Math.max(12, Math.min(innerWidth - w - 12, Math.round(left)));
    var t = Math.max(12, Math.min(innerHeight - h - TERM_DOCK_H, Math.round(top)));
    return { left: l, top: t, width: w, height: h };
  }
  function applyTermRect(rect) {
    if (!term || !rect) return;
    var c = clampTermRect(rect.left, rect.top, rect.width, rect.height);
    term.style.left = c.left + "px";
    term.style.top = c.top + "px";
    term.style.right = "auto";
    term.style.bottom = "auto";
    term.style.width = c.width + "px";
    term.style.height = c.height + "px";
  }
  function restoreTermRect() {
    try {
      var raw = sessionStorage.getItem("rosewood.miraTermRect");
      if (!raw) return;
      var r = JSON.parse(raw);
      if (r && r.width && r.height) applyTermRect(r);
    } catch (e) {}
  }
  function fetchSessions() {
    return fetch("/api/mira/sessions", { credentials: "same-origin", cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(function (d) { return (d && d.ok && Array.isArray(d.sessions)) ? d.sessions : []; })
      .catch(function () { return []; });
  }
  function fetchSessionDetail(id) {
    if (id === sessionId) return Promise.resolve({ id: sessionId, started_at: sessionStartedAt, entries: entries.slice() });
    return fetch("/api/mira/sessions/" + encodeURIComponent(id), { credentials: "same-origin", cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(function (d) { return (d && d.ok && d.session) ? d.session : null; })
      .catch(function () { return null; });
  }
  function runHistoryCmd(arg) {
    fetchSessions().then(function (list) {
      if (!arg) {
        var b = block("rw-term-session");
        var head = el("div", "rw-term-head");
        head.appendChild(el("span", "rw-term-head-title", "Saved sessions"));
        head.appendChild(el("span", "rw-term-head-sub", list.length ? list.length + (list.length === 1 ? " session on disk" : " sessions on disk") : "none saved yet"));
        b.appendChild(head);
        if (!list.length) {
          b.appendChild(el("div", "rw-term-empty", "Actions and toasts are saved automatically as you work."));
          scrollEnd();
          return;
        }
        list.slice(0, 15).forEach(function (s, idx) {
          var row = el("div", "rw-term-row is-log");
          row.appendChild(el("span", "rw-term-tag", "#" + (idx + 1)));
          row.appendChild(el("span", "rw-term-time", stampDate(s.started_at || s.updated_at)));
          row.appendChild(el("span", "rw-term-src", s.count + (s.count === 1 ? " entry" : " entries") + (s.id === sessionId ? " · live" : "")));
          row.appendChild(el("span", "rw-term-msg", s.preview || s.id));
          b.appendChild(row);
        });
        scrollEnd();
        return;
      }
      var target = null;
      if (/^#?d+$/.test(arg)) {
        var n = parseInt(arg.replace(/^#/, ""), 10);
        if (n >= 1 && n <= list.length) target = list[n - 1].id;
      } else {
        target = arg;
      }
      if (!target) { line("no saved session matching " + arg); return; }
      fetchSessionDetail(target).then(function (sess) {
        if (!sess) { line("session not found: " + arg); return; }
        var b = block("rw-term-session");
        var head = el("div", "rw-term-head");
        head.appendChild(el("span", "rw-term-head-title", "Session · " + stampDate(sess.started_at)));
        head.appendChild(el("span", "rw-term-head-sub", sess.entries.length + (sess.entries.length === 1 ? " entry" : " entries")));
        b.appendChild(head);
        sess.entries.forEach(function (e) {
          var row = el("div", "rw-term-row is-log");
          row.setAttribute("data-kind", e.kind || "info");
          row.appendChild(el("span", "rw-term-tag", e.type === "toast" ? "toast" : "desk"));
          row.appendChild(el("span", "rw-term-time", stamp(e.at)));
          row.appendChild(el("span", "rw-term-src", e.source || "Rosewood OS"));
          row.appendChild(el("span", "rw-term-msg", e.message || ""));
          b.appendChild(row);
        });
        scrollEnd();
      });
    });
  }
  function renderHistDetail(sess) {
    if (!histDetailEl) return;
    histDetailEl.textContent = "";
    if (!sess) {
      histDetailEl.appendChild(el("div", "rw-term-empty", "Select a session to inspect its log."));
      return;
    }
    var head = el("div", "rw-term-hist-head");
    var label = (sess.id === sessionId ? "Current session" : stampDate(sess.started_at)) + " · " + sess.entries.length + (sess.entries.length === 1 ? " entry" : " entries");
    head.appendChild(el("span", "rw-term-hist-title", label));
    histDetailEl.appendChild(head);
    if (!sess.entries.length) {
      histDetailEl.appendChild(el("div", "rw-term-empty", "No entries recorded in this session yet."));
      return;
    }
    sess.entries.forEach(function (e) {
      var row = el("div", "rw-term-row is-log");
      row.setAttribute("data-kind", e.kind || "info");
      row.appendChild(el("span", "rw-term-tag", e.type === "toast" ? "toast" : "desk"));
      row.appendChild(el("span", "rw-term-time", stamp(e.at)));
      row.appendChild(el("span", "rw-term-src", e.source || "Rosewood OS"));
      row.appendChild(el("span", "rw-term-msg", e.message || ""));
      histDetailEl.appendChild(row);
    });
  }
  function loadHistoryView() {
    if (!histListEl || !histDetailEl) return Promise.resolve();
    histListEl.textContent = "";
    histListEl.appendChild(el("div", "rw-term-empty", "Loading…"));
    return fetchSessions().then(function (saved) {
      histListEl.textContent = "";
      var merged = [];
      var hasCurrent = false;
      saved.forEach(function (s) {
        if (s.id === sessionId) { hasCurrent = true; merged.push(s); }
        else merged.push(s);
      });
      if (!hasCurrent) {
        merged.unshift({
          id: sessionId,
          started_at: sessionStartedAt,
          updated_at: entries.length ? entries[entries.length - 1].at : sessionStartedAt,
          count: entries.length,
          preview: entries.length ? entries[entries.length - 1].message : "Live session"
        });
      }
      if (!histSelected || !merged.some(function (x) { return x.id === histSelected; })) {
        histSelected = merged.length ? merged[0].id : sessionId;
      }
      merged.forEach(function (s) {
        var btn = el("button", "rw-term-hist-item" + (s.id === histSelected ? " is-active" : ""));
        btn.type = "button";
        btn.setAttribute("data-session-id", s.id);
        var top = el("div", "rw-term-hist-top");
        top.appendChild(el("span", "rw-term-hist-when", s.id === sessionId ? "Current session" : stampDate(s.started_at || s.updated_at)));
        top.appendChild(el("span", "rw-term-hist-cnt", String(s.count)));
        btn.appendChild(top);
        btn.appendChild(el("div", "rw-term-hist-prev", s.preview || "No entries yet"));
        btn.addEventListener("click", function () {
          histSelected = s.id;
          histListEl.querySelectorAll(".rw-term-hist-item").forEach(function (n) {
            n.classList.toggle("is-active", n.getAttribute("data-session-id") === s.id);
          });
          fetchSessionDetail(s.id).then(renderHistDetail);
        });
        histListEl.appendChild(btn);
      });
      return fetchSessionDetail(histSelected).then(renderHistDetail);
    });
  }
  function setHistoryOpen(on) {
    histOpen = !!on;
    if (histBtn) {
      histBtn.setAttribute("aria-expanded", histOpen ? "true" : "false");
      histBtn.setAttribute("aria-pressed", histOpen ? "true" : "false");
    }
    if (histPane) histPane.hidden = !histOpen;
    if (out) out.hidden = histOpen;
    if (histOpen) loadHistoryView();
  }
  function buildTerm() {
    term = el("section", "rw-term");
    term.id = "rwTerm";
    term.setAttribute("role", "dialog");
    term.setAttribute("aria-label", "Mira Terminal");
    term.hidden = true;
    var bar = el("header", "rw-term-bar");
    var mark = el("span", "rw-term-mark"); mark.innerHTML = svg("term");
    bar.appendChild(mark);
    bar.appendChild(el("span", "rw-term-title", "Mira Terminal"));
    bar.appendChild(el("span", "rw-term-ver", "ver. ʞ"));
    histBtn = el("button", "rw-term-log rw-term-hist"); histBtn.type = "button";
    histBtn.setAttribute("aria-expanded", "false");
    histBtn.setAttribute("aria-pressed", "false");
    histBtn.setAttribute("data-tip", "Browse saved session history");
    histBtn.innerHTML = svg("history") + "<span>History</span>";
    histBtn.addEventListener("click", function () { setHistoryOpen(!histOpen); });
    bar.appendChild(histBtn);
    logBtn = el("button", "rw-term-log"); logBtn.type = "button";
    logBtn.innerHTML = svg("log") + "<span></span>";
    logBtn.addEventListener("click", function () { setLog(!logOn); input.focus(); });
    bar.appendChild(logBtn);
    var x = el("button", "rw-term-x"); x.type = "button"; x.setAttribute("aria-label", "Close Mira Terminal"); x.setAttribute("data-tip", "Close (~)");
    x.innerHTML = svg("close");
    x.addEventListener("click", closeTerm);
    bar.appendChild(x);
    out = el("div", "rw-term-out"); out.setAttribute("role", "log"); out.setAttribute("aria-live", "polite");
    histPane = el("div", "rw-term-hist-pane"); histPane.hidden = true;
    histListEl = el("div", "rw-term-hist-list");
    histDetailEl = el("div", "rw-term-hist-detail");
    histPane.appendChild(histListEl);
    histPane.appendChild(histDetailEl);
    var form = el("form", "rw-term-line");
    var ps = el("span", "rw-term-ps");
    ps.setAttribute("aria-hidden", "true");
    ps.innerHTML = svg("term", "rw-ic rw-term-ps-ic");
    form.appendChild(ps);
    input = el("input", "rw-term-in"); input.type = "text"; input.autocomplete = "off"; input.spellcheck = false;
    input.setAttribute("aria-label", "Mira Terminal command"); input.placeholder = "help";
    form.appendChild(input);
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      if (histOpen) setHistoryOpen(false);
      var v = input.value; input.value = "";
      if (v.trim()) { hist.push(v); hi = hist.length; }
      run(v);
    });
    input.addEventListener("keydown", function (e) {
      if (e.key === "ArrowUp" && hist.length) { e.preventDefault(); hi = Math.max(0, hi - 1); input.value = hist[hi]; }
      else if (e.key === "ArrowDown" && hist.length) { e.preventDefault(); hi = Math.min(hist.length, hi + 1); input.value = hist[hi] || ""; }
    });
    term.appendChild(bar); term.appendChild(out); term.appendChild(histPane); term.appendChild(form);
    // Drag-resize handles (edges + corners) with viewport clamping
    ["n", "s", "e", "w", "ne", "nw", "se", "sw"].forEach(function (dir) {
      var h = el("div", "rw-term-rz rw-term-rz-" + dir);
      h.setAttribute("data-rz", dir);
      h.addEventListener("pointerdown", function (e) {
        if (e.button != null && e.button !== 0) return;
        e.preventDefault(); e.stopPropagation();
        raiseTerm();
        var r = term.getBoundingClientRect();
        var sx = e.clientX, sy = e.clientY;
        var sl = r.left, st = r.top, sw = r.width, sh = r.height;
        var pid = e.pointerId;
        function mv(ev) {
          if (ev.pointerId !== pid) return;
          var dx = ev.clientX - sx, dy = ev.clientY - sy;
          var nl = sl, nt = st, nw = sw, nh = sh;
          if (dir.indexOf("e") >= 0) nw = sw + dx;
          if (dir.indexOf("s") >= 0) nh = sh + dy;
          if (dir.indexOf("w") >= 0) {
            nw = Math.max(TERM_MIN_W, sw - dx);
            nl = sl + (sw - nw);
          }
          if (dir.indexOf("n") >= 0) {
            nh = Math.max(TERM_MIN_H, sh - dy);
            nt = st + (sh - nh);
          }
          applyTermRect({ left: nl, top: nt, width: nw, height: nh });
        }
        function done() {
          h.removeEventListener("pointermove", mv);
          h.removeEventListener("pointerup", done);
          h.removeEventListener("pointercancel", done);
          h.removeEventListener("lostpointercapture", done);
          removeEventListener("pointerup", done);
          removeEventListener("pointercancel", done);
          removeEventListener("blur", done);
          try { if (h.hasPointerCapture && h.hasPointerCapture(pid)) h.releasePointerCapture(pid); } catch (err) {}
          endTermGesture();
          saveTermRect();
        }
        beginTermGesture(h, pid, "rw-term-resizing");
        // Listen on the captured handle so moves keep arriving over seated ROM iframes.
        h.addEventListener("pointermove", mv);
        h.addEventListener("pointerup", done);
        h.addEventListener("pointercancel", done);
        h.addEventListener("lostpointercapture", done);
        addEventListener("pointerup", done);
        addEventListener("pointercancel", done);
        addEventListener("blur", done);
      });
      term.appendChild(h);
    });
    term.addEventListener("keydown", function (e) {
      if (e.key === "Escape") { e.preventDefault(); if (histOpen) setHistoryOpen(false); else closeTerm(); }
      e.stopPropagation();
    });
    term.addEventListener("pointerdown", function (e) { raiseTerm(); e.stopPropagation(); });
    term.addEventListener("wheel", function (e) { e.stopPropagation(); }, { passive: true });
    bar.addEventListener("pointerdown", function (e) {
      if (e.target.closest("button")) return;
      raiseTerm();
      var r = term.getBoundingClientRect(), ox = e.clientX - r.left, oy = e.clientY - r.top;
      var pid = e.pointerId;
      function mv(ev) {
        if (ev.pointerId !== pid) return;
        applyTermRect({ left: ev.clientX - ox, top: ev.clientY - oy, width: r.width, height: r.height });
      }
      function up() {
        bar.removeEventListener("pointermove", mv);
        bar.removeEventListener("pointerup", up);
        bar.removeEventListener("pointercancel", up);
        bar.removeEventListener("lostpointercapture", up);
        removeEventListener("pointerup", up);
        removeEventListener("pointercancel", up);
        removeEventListener("blur", up);
        try { if (bar.hasPointerCapture && bar.hasPointerCapture(pid)) bar.releasePointerCapture(pid); } catch (err) {}
        endTermGesture();
        saveTermRect();
      }
      beginTermGesture(bar, pid, "rw-term-dragging");
      bar.addEventListener("pointermove", mv);
      bar.addEventListener("pointerup", up);
      bar.addEventListener("pointercancel", up);
      bar.addEventListener("lostpointercapture", up);
      addEventListener("pointerup", up);
      addEventListener("pointercancel", up);
      addEventListener("blur", up);
    });
    window.addEventListener("resize", function () {
      if (!term || term.hidden || !term.style.left) return;
      var r = term.getBoundingClientRect();
      applyTermRect({ left: r.left, top: r.top, width: r.width, height: r.height });
    });
    document.body.appendChild(term);
    line("Mira is listening · say help", "reply");
    out.firstChild.classList.add("is-hello");
    if (logOn) entries.forEach(appendLog);
    paintLogToggle();
    restoreTermRect();
  }
  function isOpen() { return !!term && !term.hidden; }
  function syncDock() {
    var b = document.getElementById("dockTerm");
    if (b) { b.setAttribute("aria-expanded", isOpen() ? "true" : "false"); b.classList.toggle("is-on", isOpen()); }
  }
  function openTerm() {
    if (!term) buildTerm();
    term.hidden = false;
    raiseTerm();
    if (term.style.left) {
      applyTermRect({ left: term.offsetLeft, top: term.offsetTop, width: term.offsetWidth, height: term.offsetHeight });
    } else {
      var cab = document.getElementById("cabdock");
      var cabRight = (cab && !cab.hidden && cab.getBoundingClientRect().left > innerWidth * 0.5) ? cab.getBoundingClientRect().width : 0;
      if (cabRight > 0) {
        var tw = term.offsetWidth || 560, th = term.offsetHeight || 380;
        applyTermRect({ left: innerWidth - cabRight - tw - 18, top: innerHeight - TERM_DOCK_H - th - 4, width: tw, height: th });
      }
    }
    if (!histOpen) {
      out.scrollTop = out.scrollHeight;
      input.focus({ preventScroll: true });
    } else {
      loadHistoryView();
    }
    syncDock();
  }
  function closeTerm() {
    if (!term) return;
    term.hidden = true;
    syncDock();
    var b = document.getElementById("dockTerm");
    if (b && document.activeElement && term.contains(document.activeElement)) b.focus({ preventScroll: true });
    if (document.activeElement === input) input.blur();
  }
  function toggleTerm() { if (isOpen()) closeTerm(); else openTerm(); }
  function isTilde(e) { return e.code === "Backquote" || e.key === "~" || e.key === "`"; }
  document.addEventListener("keydown", function (e) {
    if (!isTilde(e) || e.altKey) return;
    var chord = e.ctrlKey || e.metaKey;
    var t = e.target;
    var typing = t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName || ""));
    if (!chord) {
      if (t === input) { if (input.value) return; }
      else if (typing) return;
    }
    if (document.querySelector("dialog[open]")) return;
    e.preventDefault(); e.stopPropagation();
    toggleTerm();
  }, true);
  var dockBtn = document.getElementById("dockTerm");
  if (dockBtn) dockBtn.addEventListener("click", toggleTerm);
  window.RosewoodTerminal = { open: openTerm, close: closeTerm, toggle: toggleTerm, isOpen: isOpen, setLog: setLog, setHistory: setHistoryOpen, loadHistory: loadHistoryView };
})();
