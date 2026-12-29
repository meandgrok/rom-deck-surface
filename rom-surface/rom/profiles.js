/* acct-p2: mindset switcher on the IOX OS chip, plus Desks & guests (owner only).
   Mindsets are profiles under one owner login: switching never asks for a password. */
(function () {
  "use strict";
  var chip = document.getElementById("osChip") || document.getElementById("bmMindsetBtn");
  var chipLabel = document.getElementById("bmBrandLabel") || chip;
  if (!chip) return;
  var cfg = null, menu = null, dlg = null;
  chip.classList.add("srf-chip-menu"); chip.setAttribute("aria-expanded", "false");

  function api(path, body) {
    var o = body === undefined ? { cache: "no-store" } : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
    return fetch(path, o).then(function (r) { return r.json().catch(function () { return { ok: false, error: "bad reply" }; }); });
  }
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }
  function btn(text, cls, fn) {
    var b = el("button", cls || "srf-ghost", text); b.type = "button";
    b.addEventListener("click", fn); return b;
  }
  function whisper(msg) {
    if (window.RosewoodToast) { window.RosewoodToast.status(msg || "", { source: "Mindsets" }); return; }
    var w = document.getElementById("whisper"); if (w) w.textContent = msg || "";
  }

  function label() {
    var base = (cfg && cfg.os_label) || "Rosewood OS";
    chipLabel.textContent = cfg && (cfg.accounts || cfg.mindsets) ? base + " \u00b7 " + (cfg.display || cfg.profile) : base;
    chip.dataset.tip = cfg && (cfg.accounts || cfg.mindsets) ? (cfg.role === "owner" ? "mindset: " + (cfg.display || cfg.profile) : "signed in as " + (cfg.account_display || cfg.account)) : "";
    chip.classList.add("srf-chip-menu");
  }

  function hideMenu() { if (menu) { menu.remove(); menu = null; chip.setAttribute("aria-expanded", "false"); } if (sub) { sub.remove(); sub = null; } }

  // the desk color of the skin on screen now: the veil's color for a mindset that has none of its own
  function deskColor() {
    try { return getComputedStyle(document.documentElement).getPropertyValue("--srf-desk").trim(); } catch (e) { return ""; }
  }
  // an <input type=color> only takes #rrggbb: turn what the page computed (#rgb, rgb(...)) into that
  function hexOf(v) {
    v = String(v || "").trim().toLowerCase();
    var m = /^#([0-9a-f])([0-9a-f])([0-9a-f])$/.exec(v);
    if (m) return "#" + m[1] + m[1] + m[2] + m[2] + m[3] + m[3];
    if (/^#[0-9a-f]{6}$/.test(v)) return v;
    m = /^rgba?\(\s*(\d+)[,\s]+(\d+)[,\s]+(\d+)/.exec(v);
    if (m) return "#" + [m[1], m[2], m[3]].map(function (n) { return ("0" + Math.min(255, +n).toString(16)).slice(-2); }).join("");
    return "#12151e";
  }

  var switching = false, nextPid = "";
  function sendSwitch(pid) {
    var V = window.SRF_MINDSET_VEIL;
    switching = true;
    api("/api/profile/switch", { profile: pid }).then(function (j) { return j; }, function () { return { ok: false, error: "the desk did not answer" }; })
      .then(function (j) {
        switching = false;
        if (nextPid) { var again = nextPid; nextPid = ""; sendSwitch(again); return; } // a second pick while the first was in flight: the last one wins
        if (!j.ok) {
          if (V && V.fail) V.fail();
          whisper(j.error || "couldn't switch");
          return;
        }
        if (window.RosewoodReloadDesk) window.RosewoodReloadDesk(); else location.reload(); // a mindset is a new desk: reload so layouts never merge
      });
  }

  function switchTo(pid) {
    hideMenu();
    if (dlg && dlg.open) dlg.close(); // a dialog sits above everything, the veil included
    var p = null, i;
    if (cfg && cfg.profiles) {
      for (i = 0; i < cfg.profiles.length; i++) {
        if (cfg.profiles[i] && cfg.profiles[i].id === pid) { p = cfg.profiles[i]; break; }
      }
    }
    var mine = (p && p.veil) || "";
    var V = window.SRF_MINDSET_VEIL;
    if (V && V.begin) V.begin({ bg: mine || deskColor(), auto: !mine });
    else whisper("switching desk\u2026");
    if (switching) { nextPid = pid; return; }
    sendSwitch(pid);
  }

  // A small Surface dialog (the About look): one text field or a yes/no. Enter = ok, Escape = cancel.
  // submit(value) may return a message (string, or a promise of one): it stays open and shows it.
  function askDialog(o) {
    var old = document.getElementById("srfAsk"); if (old) old.remove();
    var d = el("dialog", "srf-ask"); d.id = "srfAsk";
    var f = el("form"); f.method = "dialog";
    f.appendChild(el("p", "srf-ask-title", o.title));
    var inp = null;
    if (o.field) {
      inp = document.createElement("input"); inp.type = "text"; inp.maxLength = 40; inp.autocomplete = "off";
      inp.value = o.value || ""; inp.setAttribute("aria-label", o.field);
      f.appendChild(el("p", "srf-ask-note", o.field)); f.appendChild(inp);
    } else if (o.text) f.appendChild(el("p", "srf-ask-note", o.text));
    var note = el("p", "srf-ask-note srf-ask-err"); f.appendChild(note);
    var row = el("div", "srf-ask-row");
    var no = el("button", "srf-ghost", "Cancel"); no.type = "button";
    var ok = el("button", o.danger ? "srf-ghost" : "srf-keep", o.ok || "ok"); ok.type = "submit";
    row.appendChild(no); row.appendChild(ok); f.appendChild(row); d.appendChild(f);
    no.addEventListener("click", function () { d.close(); });
    f.addEventListener("submit", function (e) {
      e.preventDefault();
      var v = inp ? inp.value.trim() : "";
      if (inp && !v) { note.textContent = "Give it a name."; inp.focus(); return; }
      ok.disabled = true;
      Promise.resolve(o.submit(v)).then(function (msg) {
        if (msg) { note.textContent = msg; ok.disabled = false; if (inp) inp.focus(); } else d.close();
      });
    });
    d.addEventListener("close", function () { d.remove(); });
    document.body.appendChild(d);
    d.showModal();
    if (inp) { inp.focus(); inp.select(); } else (o.danger ? no : ok).focus();
  }

  // Styling is its own group in the chip menu (Skins + Edit desk style). One handler, so a later
  // skin and desk-style manager only has to be pointed here.
  function openStyling() { var ds = window.ROM_SURFACE_STYLE; if (ds) ds.open(); }
  function stylingOn() {
    var ds = window.ROM_SURFACE_STYLE;
    return !!(ds && cfg && (cfg.role === "owner" || ds.canEdit()));
  }

  // ---------- system menu (the chip): Reload Surface, Update, Skins, Mindsets >, About ----------
  // The chip is the desk's system menu whether or not accounts are on (a desk without accounts has no
  // Mindsets item). It opens by click, Enter or Space; Up/Down walk it, Right opens a submenu, Left/Escape close.
  var sub = null;
  function sys() { return window.SRF_SYS || {}; }
  function hideSub() { if (sub) { sub.remove(); sub = null; } }
  function hideAll() { hideSub(); hideMenu(); }
  function menuItem(text, fn, cls, hasSub) {
    var b = btn("", "srf-who-item" + (cls ? " " + cls : ""), fn);
    b.setAttribute("role", "menuitem");
    if (hasSub) {
      b.classList.add("has-sub"); b.setAttribute("aria-haspopup", "menu"); b.setAttribute("aria-expanded", "false");
      b.appendChild(el("span", "", text)); b.appendChild(el("span", "srf-who-arrow", "\u203a"));
    } else b.textContent = text;
    return b;
  }
  function walk(m, e) { // Up/Down/Home/End inside one menu
    var items = Array.prototype.slice.call(m.querySelectorAll("button.srf-who-item"));
    if (!items.length) return;
    var i = items.indexOf(document.activeElement);
    if (e.key === "ArrowDown") i = (i + 1) % items.length;
    else if (e.key === "ArrowUp") i = (i - 1 + items.length) % items.length;
    else if (e.key === "Home") i = 0;
    else if (e.key === "End") i = items.length - 1;
    else return;
    e.preventDefault(); items[i].focus();
  }

  // the Mindsets submenu: the mindset list and what lived in the chip menu before
  function fillMindsets(m) {
    m.appendChild(el("p", "srf-who-head", cfg.role === "owner" ? "Mindsets" : (cfg.account_display || cfg.account)));
    if (cfg.role === "owner") {
      (cfg.profiles || []).forEach(function (p) {
        var on = p.id === cfg.profile;
        m.appendChild(menuItem((on ? "\u2713 " : "") + (p.display || p.id), function () { if (!on) switchTo(p.id); else hideAll(); }, on ? "is-on" : ""));
      });
      m.appendChild(el("hr"));
      m.appendChild(menuItem("New mindset\u2026", function () {
        hideAll();
        askDialog({ title: "New mindset", field: "Name (letters, numbers, dashes)", ok: "Create", submit: function (name) {
          return api("/api/profile/new", { name: name }).then(function (j) {
            if (!j.ok) return j.error || "not added";
            switchTo(j.profile);
            return "";
          });
        } });
      }));
      // accounts on: guests and rom lists live in Desks & guests; accounts off: the same dialog, mindsets only
      m.appendChild(menuItem(cfg.accounts ? "Desks & guests\u2026" : "Manage mindsets\u2026", function () { hideAll(); openDesks(); }));
    } else {
      m.appendChild(el("p", "srf-who-note", "Guest desk"));
    }
    if (!cfg.local) {
      m.appendChild(el("hr"));
      m.appendChild(menuItem("Sign out", function () { location.href = "/__lan/logout"; }));
    }
  }
  function openSub(parentItem) {
    if (sub) { hideSub(); parentItem.setAttribute("aria-expanded", "false"); return; }
    sub = el("div", "srf-who-menu srf-who-sub"); sub.setAttribute("role", "menu");
    fillMindsets(sub);
    document.body.appendChild(sub);
    var pr = menu.getBoundingClientRect(), ir = parentItem.getBoundingClientRect(), sr = sub.getBoundingClientRect();
    var left = pr.right + 4;
    if (left + sr.width > window.innerWidth - 4) left = Math.max(4, pr.left - sr.width - 4);
    var top = Math.max(4, Math.min(ir.top - 6, window.innerHeight - sr.height - 4));
    sub.style.left = Math.round(left) + "px"; sub.style.top = Math.round(top) + "px";
    parentItem.setAttribute("aria-expanded", "true");
    sub.addEventListener("keydown", function (e) {
      if (e.key === "ArrowLeft") { e.preventDefault(); e.stopPropagation(); hideSub(); parentItem.setAttribute("aria-expanded", "false"); parentItem.focus(); }
      else walk(sub, e);
    });
    var f = sub.querySelector("button"); if (f) f.focus();
  }

  // About: name, version (the commit this Surface started on), platform
  function openAbout() {
    var a = (cfg && cfg.about) || {};
    var d = document.getElementById("srfAbout");
    if (d) d.remove();
    d = el("dialog", "srf-ask srf-about"); d.id = "srfAbout";
    var f = el("form"); f.method = "dialog";
    f.appendChild(el("p", "srf-ask-title", "Rosewood OS"));
    var rows = el("div", "srf-about-rows");
    [["Name", ((cfg && cfg.os_label) || "Rosewood OS") + " \u00b7 " + ((cfg && cfg.sku) || "cc.srf")],
     ["Version", a.commit || "\u2014"],
     ["Platform", a.platform || "\u2014"]].forEach(function (r) {
      rows.appendChild(el("span", "srf-about-k", r[0])); rows.appendChild(el("span", "srf-about-v", r[1]));
    });
    f.appendChild(rows);
    var row = el("div", "srf-ask-row"), ok = el("button", "srf-keep", "ok"); ok.value = "ok";
    row.appendChild(ok); f.appendChild(row); d.appendChild(f);
    d.addEventListener("close", function () { d.remove(); });
    document.body.appendChild(d);
    d.showModal();
  }

  function showMenu(viaKey) {
    if (menu) { hideAll(); return; }
    // The chip is purely the Mindset switcher: Skins, desk style, Reload and About live in the
    // Start Menu header/footer, so none of them are repeated here.
    menu = el("div", "srf-who-menu srf-who-root srf-who-mindsets"); menu.setAttribute("role", "menu");
    menu.setAttribute("aria-label", "Mindsets");
    if (cfg && (cfg.accounts || cfg.mindsets)) fillMindsets(menu);
    else {
      menu.appendChild(el("p", "srf-who-head", "Mindsets"));
      menu.appendChild(el("p", "srf-who-note", "Mindsets are off on this desk."));
    }
    menu.addEventListener("keydown", function (e) { if (e.target.parentNode === menu) walk(menu, e); });
    document.body.appendChild(menu);
    var r = chip.getBoundingClientRect(), mr = menu.getBoundingClientRect();
    var left = Math.max(4, Math.min(r.left, window.innerWidth - mr.width - 4));
    var top = (r.bottom + 6 + mr.height <= window.innerHeight - 4)
      ? (r.bottom + 6)
      : Math.max(4, r.top - mr.height - 6);
    menu.style.left = Math.round(left) + "px";
    menu.style.top = Math.round(top) + "px";
    chip.setAttribute("aria-expanded", "true");
    var first = menu.querySelector("button"); if (first) first.focus();
  }

  window.SRF_PROFILES = {
    openAbout: openAbout,
    openStyling: function () { if (stylingOn()) openStyling(); },
    openDesks: openDesks
  };
  chip.addEventListener("click", function () { showMenu(); });
  chip.addEventListener("contextmenu", function (e) { e.preventDefault(); if (!menu) showMenu(); }); // not the browser's own menu
  chip.addEventListener("keydown", function (e) { if (e.key === "Enter" || e.key === " " || e.key === "ArrowDown") { e.preventDefault(); showMenu(true); } });
  document.addEventListener("pointerdown", function (e) {
    if (!menu || menu.contains(e.target) || (sub && sub.contains(e.target)) || chip.contains(e.target)) return;
    hideAll();
  }, true);
  window.addEventListener("blur", function () { if (menu) hideAll(); }); // a click into a rom's frame never reaches this page's pointerdown
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Escape" || !menu) return;
    var had = menu.contains(document.activeElement) || (sub && sub.contains(document.activeElement));
    hideAll(); if (had) chip.focus();
  });

  // ---------- Desks & guests (owner) ----------
  function romPicker(all, chosen, emptyNote) {
    var box = el("div", "srf-who-roms");
    var set = {}; (chosen || []).forEach(function (r) { set[r] = true; });
    all.forEach(function (r) {
      var lab = el("label", "srf-who-rom");
      var cb = document.createElement("input"); cb.type = "checkbox"; cb.value = r.id; cb.checked = !!set[r.id];
      lab.appendChild(cb); lab.appendChild(el("span", "", r.title || r.id));
      box.appendChild(lab);
    });
    box.appendChild(el("p", "srf-ask-note", emptyNote));
    box.values = function () { return Array.prototype.map.call(box.querySelectorAll("input:checked"), function (c) { return c.value; }); };
    return box;
  }

  function applyDisplay(pid, display) {
    if (!cfg) return;
    if (cfg.profile === pid) cfg.display = display;
    (cfg.profiles || []).forEach(function (q) { if (q.id === pid) q.display = display; });
    label();
  }

  function repaint() { if (cfg && cfg.accounts) paintDesks(); else paintMindsets(); }

  function startRename(row, p) {
    var note = dlg.querySelector(".srf-who-msg");
    row.textContent = "";
    row.classList.add("is-rename");
    var inp = document.createElement("input");
    inp.type = "text";
    inp.value = p.display || p.id;
    inp.maxLength = 40;
    inp.autocomplete = "off";
    inp.setAttribute("aria-label", "New name for " + (p.display || p.id));
    function cancel() { if (note) note.textContent = ""; repaint(); }
    function save() {
      var name = inp.value.trim();
      if (!name) { if (note) note.textContent = "Give it a name."; inp.focus(); return; }
      api("/api/profile/rename", { profile: p.id, name: name }).then(function (j) {
        if (!j.ok) { if (note) note.textContent = j.error || "not renamed"; inp.focus(); return; }
        applyDisplay(p.id, j.display);
        whisper("renamed to " + j.display);
        if (note) note.textContent = "";
        repaint();
      });
    }
    row.appendChild(inp);
    row.appendChild(btn("Save", "srf-keep", save));
    row.appendChild(btn("Cancel", "srf-ghost", cancel));
    inp.addEventListener("keydown", function (e) {
      if (e.key === "Enter") { e.preventDefault(); save(); }
      if (e.key === "Escape") { e.preventDefault(); cancel(); }
    });
    inp.focus();
    inp.select();
  }

  // this mindset's loading-screen color: a color of its own, or none = follow the skin's desk color
  function startVeil(row, p) {
    var note = dlg.querySelector(".srf-who-msg");
    row.textContent = "";
    row.classList.add("is-rename", "is-veil");
    var pick = document.createElement("input");
    pick.type = "color";
    pick.value = hexOf(p.veil || deskColor());
    pick.setAttribute("aria-label", "Loading-screen color for " + (p.display || p.id));
    function cancel() { if (note) note.textContent = ""; repaint(); }
    function save(color) {
      api("/api/profile/veil", { profile: p.id, veil: color }).then(function (j) {
        if (!j.ok) { if (note) note.textContent = j.error || "not saved"; return; }
        (cfg && cfg.profiles || []).forEach(function (q) { if (q.id === p.id) q.veil = j.veil; });
        whisper(j.veil ? "veil color saved" : "veil follows the skin");
        if (note) note.textContent = "";
        repaint();
      });
    }
    row.appendChild(pick);
    row.appendChild(btn("Save", "srf-keep", function () { save(pick.value); }));
    row.appendChild(btn("Skin color", "srf-ghost", function () { save(""); }));
    row.appendChild(btn("Cancel", "srf-ghost", cancel));
    pick.focus();
  }

  function editRoms(title, account, profile, chosen, all, emptyNote) {
    var body = dlg.querySelector(".srf-who-body");
    body.textContent = "";
    body.appendChild(el("p", "srf-who-sub", title));
    var pick = romPicker(all, chosen, emptyNote);
    body.appendChild(pick);
    var row = el("div", "srf-ask-row");
    row.appendChild(btn("Back", "srf-ghost", paintDesks));
    row.appendChild(btn("Save roms", "srf-keep", function () {
      api("/api/profile/roms", { account: account, profile: profile, roms: pick.values() }).then(function (j) {
        whisper(j.ok ? "rom list saved" : (j.error || "not saved"));
        paintDesks();
      });
    }));
    body.appendChild(row);
  }

  function paintMindsets() {
    var body = dlg.querySelector(".srf-who-body");
    body.textContent = "";
    var list = (cfg && cfg.profiles) || [];
    body.appendChild(el("p", "srf-who-sub", "Your mindsets"));
    list.forEach(function (p) {
      var row = el("div", "srf-who-row");
      var on = p.id === cfg.profile;
      row.appendChild(el("span", "srf-who-name", (on ? "\u2713 " : "") + (p.display || p.id)));
      row.appendChild(btn("Rename", "srf-ghost", function () {
        askDialog({ title: "Rename mindset", field: "New name", value: p.display || p.id, ok: "Rename", submit: function (name) {
          return api("/api/profile/rename", { profile: p.id, name: name }).then(function (j) {
            if (!j.ok) return j.error || "not renamed";
            applyDisplay(p.id, j.display); whisper("renamed to " + j.display); repaint();
            return "";
          });
        } });
      }));
      var veilBtn = btn("Veil\u2026", "srf-ghost", function () { startVeil(row, p); });
      veilBtn.dataset.tip = "The loading-screen color shown while Surface switches to this mindset";
      row.appendChild(veilBtn);
      if (!on) row.appendChild(btn("Switch", "srf-ghost", function () { switchTo(p.id); }));
      var del = btn("Delete", "srf-ghost", function () {
        askDialog({ title: "Delete mindset", text: "Delete \u201c" + (p.display || p.id) + "\u201d and its desk layout? This can't be undone.", ok: "Delete", danger: true, submit: function () {
          return api("/api/profile/delete", { profile: p.id }).then(function (j) {
            if (!j.ok) return j.error || "not deleted";
            cfg.profiles = (cfg.profiles || []).filter(function (q) { return q.id !== p.id; });
            whisper("mindset deleted"); repaint();
            return "";
          });
        } });
      });
      if (!(on || p.id === "host" || list.length <= 1)) row.appendChild(del);
      body.appendChild(row);
    });
  }

  function paintDesks() {
    var body = dlg.querySelector(".srf-who-body"), note = dlg.querySelector(".srf-who-msg");
    body.textContent = "loading\u2026";
    api("/api/accounts").then(function (d) {
      body.textContent = "";
      if (!d.ok) { body.textContent = d.error || "owner only"; return; }
      body.appendChild(el("p", "srf-who-sub", "Your mindsets"));
      d.profiles.forEach(function (p) {
        var row = el("div", "srf-who-row");
        row.appendChild(el("span", "srf-who-name", (p.id === cfg.profile ? "\u2713 " : "") + p.display));
        row.appendChild(el("small", "", p.roms.length ? p.roms.length + " roms" : "all roms"));
        row.appendChild(btn("Rename", "srf-ghost", function () { startRename(row, p); }));
        row.appendChild(btn("Roms\u2026", "srf-ghost", function () {
          editRoms("Roms for " + p.display, "owner", p.id, p.roms, d.roms, "Nothing ticked = every rom (your normal desk).");
        }));
        var veilBtn = btn("Veil\u2026", "srf-ghost", function () { startVeil(row, p); });
        veilBtn.dataset.tip = "The loading-screen color shown while Surface switches to this mindset";
        row.appendChild(veilBtn);
        if (p.id !== cfg.profile) row.appendChild(btn("Switch", "srf-ghost", function () { switchTo(p.id); }));
        body.appendChild(row);
      });
      body.appendChild(el("p", "srf-who-sub", "Guests"));
      if (!d.guests.length) body.appendChild(el("p", "srf-ask-note", "No guests yet."));
      d.guests.forEach(function (g) {
        var row = el("div", "srf-who-row");
        row.appendChild(el("span", "srf-who-name", g.display));
        row.appendChild(el("small", "", g.roms.length ? g.roms.length + " roms" : "no roms"));
        row.appendChild(btn("Roms\u2026", "srf-ghost", function () {
          editRoms("Roms for guest " + g.display, g.name, g.name, g.roms, d.roms, "Nothing ticked = this guest sees no roms.");
        }));
        var styleBtn = btn(g.style === false ? "Style: off" : "Style: on", "srf-ghost", function () {
          api("/api/deskstyle/policy", { guest: g.name, allow: g.style === false }).then(function (j) {
            whisper(j.ok ? (j.allow ? g.display + " can style their desk" : g.display + "'s desk style is locked") : (j.error || "not changed"));
            paintDesks();
          });
        });
        styleBtn.dataset.tip = "May this guest edit their own desk style?";
        row.appendChild(styleBtn);
        row.appendChild(btn("Remove", "srf-ghost", function () {
          window.RosewoodModal.confirm({ title: "Remove guest " + g.display + "?", message: "Their desk layout file stays.", ok: "Remove", danger: true }).then(function (yes) {
            if (!yes) return;
            api("/api/accounts/delete", { name: g.name }).then(function (j) { whisper(j.ok ? "guest removed" : (j.error || "not removed")); paintDesks(); });
          });
        }));
        body.appendChild(row);
      });
      var form = el("div", "srf-who-new");
      var nm = document.createElement("input"); nm.placeholder = "guest name"; nm.maxLength = 24; nm.autocomplete = "off";
      var pw = document.createElement("input"); pw.type = "password"; pw.placeholder = "their password"; pw.autocomplete = "new-password";
      form.appendChild(nm); form.appendChild(pw);
      form.appendChild(btn("Add guest", "srf-keep", function () {
        if (!nm.value.trim() || !pw.value) { note.textContent = "Name and password, please."; return; }
        api("/api/accounts/guest", { name: nm.value, password: pw.value, roms: [] }).then(function (j) {
          pw.value = "";
          if (!j.ok) { note.textContent = j.error || "not added"; return; }
          note.textContent = "Guest added. Pick their roms next (they start with none).";
          paintDesks();
        });
      }));
      body.appendChild(form);
    });
  }

  function openDesks() {
    if (!dlg) {
      dlg = el("dialog", "srf-ask srf-who");
      var f = el("form"); f.method = "dialog";
      f.appendChild(el("p", "srf-ask-title", "Desks & guests"));
      f.appendChild(el("div", "srf-who-body"));
      f.appendChild(el("p", "srf-ask-note srf-who-msg"));
      var row = el("div", "srf-ask-row");
      var done = el("button", "srf-keep", "Done"); done.value = "cancel";
      row.appendChild(done); f.appendChild(row);
      dlg.appendChild(f);
      document.body.appendChild(dlg);
    }
    dlg.querySelector(".srf-who-msg").textContent = "";
    dlg.querySelector(".srf-ask-title").textContent = cfg && cfg.accounts ? "Desks & guests" : "Mindsets";
    repaint();
    dlg.showModal();
  }

  function syncStyleButtons() {
    var on = stylingOn();
    var b = document.getElementById("bmDeskStyleBtn"); if (b) b.hidden = !on;
    var s = document.getElementById("setDeskStyle"); if (s && s.parentNode) s.parentNode.hidden = !on;
  }
  api("/api/config").then(function (c) { cfg = c || {}; label(); syncStyleButtons(); });
  document.addEventListener("rosewood:style-ready", syncStyleButtons);
  window.ROM_SURFACE_WHO = { config: function () { return cfg; }, switchTo: switchTo };
})();
