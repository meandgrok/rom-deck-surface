/* ROM Launcher · cc.lch */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const grid = $("grid");
  const sub = $("sub");
  const status = $("status");

  /** @type {any[]} */
  let allTiles = [];

  /** A short message at the bottom. action = { label, run } adds one button (kept up longer, e.g. Undo). */
  function toast(msg, action) {
    const el = $("toast");
    el.textContent = msg;
    if (action) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "rl-toast-btn";
      b.textContent = action.label;
      b.addEventListener("click", () => {
        el.hidden = true;
        clearTimeout(el._t);
        action.run();
      });
      el.appendChild(b);
    }
    el.hidden = false;
    clearTimeout(el._t);
    el._t = setTimeout(() => {
      el.hidden = true;
    }, action ? 8000 : 2200);
  }

  function esc(s) {
    return String(s ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function isLive(t) {
    return !!t.launchable && !t.broken && t.status !== "broken" && !t.coming_soon;
  }

  function makerName(t) {
    return String(t.producer || "").trim() || "unfiled";
  }

  function groupByMaker(tiles) {
    const map = new Map();
    for (const t of tiles) {
      const k = makerName(t);
      if (!map.has(k)) map.set(k, []);
      map.get(k).push(t);
    }
    const names = [...map.keys()].sort((a, b) => {
      if (a === "unfiled") return 1;
      if (b === "unfiled") return -1;
      return a.localeCompare(b, undefined, { sensitivity: "base" });
    });
    return names.map((name) => {
      const items = map.get(name).slice().sort((a, b) =>
        String(a.name || "").localeCompare(String(b.name || ""), undefined, {
          sensitivity: "base",
        })
      );
      const chip =
        items.find((t) => t.producer_chip)?.producer_chip || "";
      return { name, chip, items };
    });
  }

  async function loadTiles() {
    const r = await fetch("/api/tiles", { cache: "no-store" });
    const j = await r.json();
    if (!j.ok) throw new Error(j.error || "tiles failed");
    return j.tiles || [];
  }

  function render() {
    const tiles = allTiles.filter(isLive);

    sub.textContent =
      tiles.length === 0
        ? "ROM-E. CARTS EMPTY · NO ROMS ON THE SHELF"
        : "ROM-E. CARTS by CHESTER's IMPORTRIUM · APPLICABLE IMPORTS!";
    status.textContent = "Applicable ROMs on the shelf!";
    const keepFocus =
      document.activeElement && grid.contains(document.activeElement)
        ? document.activeElement.getAttribute("data-id")
        : null;

    if (!tiles.length) {
      grid.innerHTML = '<div class="rl-empty">no ROMs on the shelf</div>';
      return;
    }

    const fit = window.RomFit;
    if (fit) fit.need(tiles);
    const shelves = groupByMaker(tiles);
    grid.innerHTML = shelves
      .map((shelf) => {
        const chip = shelf.chip
          ? `<span class="rl-maker-chip">${esc(shelf.chip)}</span>`
          : "";
        const cases = shelf.items.map((t) => {
        // .romfit types other than the two carts (cubie, flowerpot, icon ...)
        if (fit && fit.isFit(t)) return fitCase(t, fit);
        // Identity from ROM Cat. Shell: classicboi | julie (+ julie_tint).
        const hue = esc(t.hue || "classic");
        const shell =
          t.case_shell === "julie" ? "julie" : "classicboi";
        const rawTint = String(t.julie_tint || "red").trim();
        const isHex = /^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$/.test(
          rawTint
        );
        const tintClass = isHex
          ? "tint-custom"
          : "tint-" + rawTint.replace(/[^a-z0-9_-]/gi, "") || "red";
        const broken = !!t.broken || t.status === "broken";
        const soonFlag = !broken && (t.coming_soon || !t.launchable);
        const warm = t.warm;
        const disabled = broken || soonFlag || !t.launchable;
        const cls = [
          "rl-case",
          `shell-${shell}`,
          shell === "julie" ? tintClass : "",
          `hue-${hue}`,
          soonFlag ? "is-soon" : "",
          broken ? "is-broken" : "",
          warm ? "is-warm" : "",
          fit ? fit.classes(t) : "",
        ]
          .filter(Boolean)
          .join(" ");
        // Face text only for exceptional states — never stamp "ready" on every cart.
        // Warm = glowing edge contacts (pins), not a word under the reader.
        const st = broken ? "broken" : soonFlag ? "soon" : "";
        // Short plate fragment from chip (dress-up identity), not generic "ROM"
        const plate = t.label || "ROM";
        const chip = t.chip_code || "";
        const skuShort = chip
          ? chip.length > 18
            ? chip.slice(0, 16) + "…"
            : chip
          : "";
        const titleBits = [
          t.name,
          chip,
          t.producer,
          shell,
          warm ? "warm" : "",
          t.description,
        ]
          .filter(Boolean)
          .join(" · ");
        // Shared face: shell · grip lip · well · badge · plate · sku · shutter · pins
        return (
          `<button type="button" class="${cls}" data-id="${esc(t.id)}" ` +
          `${disabled ? "disabled" : ""} title="${esc(titleBits)}" ` +
          `${shell === "julie" && isHex ? `data-julie-hex="${esc(rawTint)}"` : ""}>` +
          `<span class="rl-case-shell" aria-hidden="true"></span>` +
          `<span class="rl-case-notch" aria-hidden="true"></span>` +
          `<span class="rl-case-well" aria-hidden="true"></span>` +
          `<span class="rl-case-badge" title="short plate">${esc(plate)}</span>` +
          `<span class="rl-case-label" data-plate>` +
          `<span class="rl-case-label-main">${esc(t.name || plate)}</span>` +
          `</span>` +
          `<span class="rl-case-sku">${esc(skuShort)}</span>` +
          `<span class="rl-case-shutter" aria-hidden="true"></span>` +
          `<span class="rl-case-pins" aria-hidden="true" title="edge contacts"></span>` +
          (st
            ? `<span class="rl-case-status">${esc(st)}</span>`
            : "") +
          (fit ? fit.thirstHtml(t) : "") +
          `</button>`
        );
        }).join("");
        return (
          `<section class="rl-maker">` +
          `<h2 class="rl-maker-h">` +
          `<span class="rl-maker-name">${esc(shelf.name)}</span>` +
          chip +
          `</h2>` +
          `<div class="rl-maker-cases">${cases}</div>` +
          `</section>`
        );
      })
      .join("");

    // Apply Cat plate_css + custom julie hex onto cases
    grid.querySelectorAll(".rl-case").forEach((btn) => {
      const id = btn.getAttribute("data-id");
      const t = tiles.find((x) => x.id === id);
      const plateEl = btn.querySelector("[data-plate]");
      if (plateEl && t && t.plate_css) {
        plateEl.style.cssText = t.plate_css;
        plateEl.classList.add("has-custom-plate");
      }
      const hex = btn.getAttribute("data-julie-hex");
      if (hex) {
        btn.style.setProperty("--julie", hex);
      }
    });

    grid.querySelectorAll(".rl-case:not(:disabled)").forEach((btn) => {
      btn.addEventListener("click", () => launch(btn.getAttribute("data-id")));
    });
    if (keepFocus) {
      const again = grid.querySelector('.rl-case[data-id="' + CSS.escape(keepFocus) + '"]');
      if (again && !again.disabled) again.focus({ preventScroll: true });
    }
  }

  /* ---------- the launcher's own dialog (never the browser's alert / confirm) ---------- */
  let dlgDone = null;

  function restoreFocus(el) {
    if (!el) return;
    let t = el;
    if (!t.isConnected && el.getAttribute && el.getAttribute("data-id")) {
      t = grid.querySelector('.rl-case[data-id="' + CSS.escape(el.getAttribute("data-id")) + '"]');
    }
    if (t && t.focus) t.focus({ preventScroll: true });
  }

  /**
   * opts: { title, message, ok, cancel, danger }. Resolves true on OK, false on Cancel / Esc / backdrop.
   * cancel: null makes a one-button notice. A danger ask starts on Cancel.
   */
  function dialog(opts) {
    if (dlgDone) dlgDone(false);
    return new Promise((resolve) => {
      const opener = document.activeElement;
      const back = document.createElement("div");
      back.className = "rl-dlg-back";
      const box = document.createElement("div");
      box.className = "rl-dlg" + (opts.danger ? " is-danger" : "");
      box.setAttribute("role", "alertdialog");
      box.setAttribute("aria-modal", "true");
      box.setAttribute("aria-labelledby", "rlDlgTitle");
      box.setAttribute("aria-describedby", "rlDlgMsg");
      const h = document.createElement("h2");
      h.id = "rlDlgTitle";
      h.className = "rl-dlg-title";
      h.textContent = opts.title || "";
      const p = document.createElement("p");
      p.id = "rlDlgMsg";
      p.className = "rl-dlg-msg";
      p.textContent = opts.message || "";
      const row = document.createElement("div");
      row.className = "rl-dlg-row";
      const btns = [];
      const mk = (label, cls, val) => {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "rl-dlg-btn" + (cls ? " " + cls : "");
        b.textContent = label;
        b.addEventListener("click", () => finish(val));
        row.appendChild(b);
        btns.push(b);
        return b;
      };
      if (opts.cancel !== null) mk(opts.cancel || "Cancel", "", false);
      const ok = mk(opts.ok || "OK", "is-ok", true);
      box.append(h, p, row);
      back.appendChild(box);
      function finish(v) {
        if (dlgDone !== finish) return;
        dlgDone = null;
        document.removeEventListener("keydown", onKey, true);
        back.remove();
        restoreFocus(opener);
        resolve(v);
      }
      function onKey(e) {
        if (e.key === "Escape") {
          e.preventDefault();
          e.stopPropagation();
          finish(false);
        } else if (e.key === "Tab") {
          const i = btns.indexOf(document.activeElement);
          const n = e.shiftKey ? (i <= 0 ? btns.length - 1 : i - 1) : (i + 1) % btns.length;
          e.preventDefault();
          btns[n].focus();
        }
      }
      back.addEventListener("pointerdown", (e) => {
        if (e.target === back) finish(false);
      });
      dlgDone = finish;
      document.addEventListener("keydown", onKey, true);
      document.body.appendChild(back);
      (opts.danger && btns.length > 1 ? btns[0] : ok).focus();
    });
  }

  /* ---------- right-click / long-press / menu-key menus ---------- */
  let menuEl = null;
  let menuOpener = null;

  function closeMenu(restore) {
    if (!menuEl) return;
    menuEl.remove();
    menuEl = null;
    const o = menuOpener;
    menuOpener = null;
    if (restore) restoreFocus(o);
  }

  function onMenuKey(e) {
    const items = [...menuEl.querySelectorAll("button:not(:disabled)")];
    const i = items.indexOf(document.activeElement);
    let n = null;
    if (e.key === "ArrowDown") n = i < 0 ? 0 : (i + 1) % items.length;
    else if (e.key === "ArrowUp") n = i <= 0 ? items.length - 1 : i - 1;
    else if (e.key === "Home") n = 0;
    else if (e.key === "End") n = items.length - 1;
    else if (e.key === "Escape" || e.key === "Tab") {
      e.preventDefault();
      e.stopPropagation();
      closeMenu(true);
      return;
    }
    if (n === null || !items.length) return;
    e.preventDefault();
    items[n].focus();
  }

  /** items: [{ label, run, disabled } | { sep: true }]; pt: { x, y } in viewport px. */
  function openMenu(items, pt, label, opener) {
    closeMenu(false);
    menuOpener = opener || null;
    const m = document.createElement("div");
    m.id = "rlMenu";
    m.className = "rl-casemenu";
    m.setAttribute("role", "menu");
    m.setAttribute("aria-label", label);
    items.forEach((it) => {
      if (it.sep) {
        const s = document.createElement("div");
        s.className = "rl-casemenu-sep";
        s.setAttribute("role", "separator");
        m.appendChild(s);
        return;
      }
      const b = document.createElement("button");
      b.type = "button";
      b.className = "rl-casemenu-btn";
      b.setAttribute("role", "menuitem");
      b.textContent = it.label;
      if (it.disabled) b.disabled = true;
      b.addEventListener("click", () => {
        closeMenu(true);
        it.run();
      });
      m.appendChild(b);
    });
    m.addEventListener("keydown", onMenuKey);
    document.body.appendChild(m);
    menuEl = m;
    const w = m.offsetWidth;
    const h = m.offsetHeight;
    m.style.left = Math.max(4, Math.min(pt.x, window.innerWidth - w - 4)) + "px";
    m.style.top = Math.max(4, Math.min(pt.y, window.innerHeight - h - 4)) + "px";
    const first = m.querySelector("button:not(:disabled)");
    if (first) first.focus();
  }

  function caseMenuItems(id) {
    const t = allTiles.find((x) => x.id === id) || {};
    const name = t.name || id;
    const btn = grid.querySelector('.rl-case[data-id="' + CSS.escape(id) + '"]');
    return [
      { label: "Launch", disabled: !btn || btn.disabled, run: () => launch(id) },
      { label: "Open in ROM Cat", run: () => openInCat(id, false) },
      { label: "Change case\u2026", run: () => openInCat(id, true) },
      { sep: true },
      { label: "Hide", run: () => hideCart(id, name) },
    ];
  }

  function bgMenuItems() {
    const items = [
      { label: "Refresh cases", run: refresh },
      { label: "Install ROM\u2026", run: () => pickThenInstall("rom") },
      { label: "Link working folder\u2026", run: () => pickThenInstall("folder") },
      { sep: true },
    ];
    SHELLS.forEach((s) => {
      items.push({
        label: (currentShell() === s.id ? "\u25cf " : "\u25cb ") + "Shell: " + s.label,
        run: () => pickShell(s.id),
      });
    });
    items.push({ sep: true }, { label: "RESET\u2026", run: unstick });
    return items;
  }

  function menuPoint(ev, el) {
    if (ev && (ev.clientX || ev.clientY)) return { x: ev.clientX, y: ev.clientY };
    const r = el.getBoundingClientRect();
    return { x: r.left + Math.min(r.width / 2, 40), y: r.top + Math.min(r.height / 2, 40) };
  }

  function openMenuAt(el, pt) {
    const cs = el.closest(".rl-case");
    if (cs) openMenu(caseMenuItems(cs.getAttribute("data-id")), pt, "Cart menu", cs);
    else openMenu(bgMenuItems(), pt, "Launcher menu", document.activeElement);
  }

  /* long-press (touch / pen) opens the same menu; the press that opened it must not also launch */
  let lpTimer = 0;
  let lpFrom = null;
  let lpFired = 0;

  function lpCancel() {
    clearTimeout(lpTimer);
    lpFrom = null;
  }

  function wireMenus() {
    document.addEventListener("contextmenu", (ev) => {
      const el = ev.target instanceof Element ? ev.target : document.body;
      if (el.closest("#rlMenu, .rl-dlg-back")) {
        ev.preventDefault();
        return;
      }
      if (el.closest("input, textarea") || el.isContentEditable) return; // cc.spl: text fields keep their own menu
      ev.preventDefault();
      openMenuAt(el, menuPoint(ev, el));
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && menuEl) {
        closeMenu(true);
        return;
      }
      const wantsMenu = e.key === "ContextMenu" || (e.shiftKey && e.key === "F10");
      if (!wantsMenu || menuEl || document.querySelector(".rl-dlg-back")) return;
      const a = document.activeElement;
      const el = a && a !== document.documentElement ? a : document.body;
      if (el.closest("input, textarea") || el.isContentEditable) return;
      e.preventDefault();
      openMenuAt(el, menuPoint(null, el));
    });
    document.addEventListener(
      "pointerdown",
      (e) => {
        if (menuEl && !menuEl.contains(e.target)) closeMenu(false);
        if (e.pointerType === "mouse" || e.button > 0) return;
        const el = e.target instanceof Element ? e.target : null;
        if (!el || el.closest("#rlMenu, .rl-dlg-back, input, textarea") || el.isContentEditable) return;
        lpCancel();
        lpFrom = { x: e.clientX, y: e.clientY };
        lpTimer = setTimeout(() => {
          const at = lpFrom;
          lpFrom = null;
          if (!at) return;
          lpFired = Date.now();
          openMenuAt(el, at);
        }, 520);
      },
      true
    );
    document.addEventListener(
      "pointermove",
      (e) => {
        if (lpFrom && Math.hypot(e.clientX - lpFrom.x, e.clientY - lpFrom.y) > 10) lpCancel();
      },
      true
    );
    document.addEventListener("pointerup", lpCancel, true);
    document.addEventListener("pointercancel", lpCancel, true);
    document.addEventListener(
      "click",
      (e) => {
        if (Date.now() - lpFired < 700) {
          e.preventDefault();
          e.stopPropagation();
        }
      },
      true
    );
    grid.addEventListener("scroll", () => { lpCancel(); closeMenu(false); }, { passive: true });
    window.addEventListener("resize", () => closeMenu(false));
    window.addEventListener("blur", () => closeMenu(false));
  }

  /** Open ROM Cat on that rom's editor; wardrobe = scrolled to the Case wardrobe. */
  async function openInCat(id, wardrobe) {
    const hash = "#edit-r=" + encodeURIComponent(id) + (wardrobe ? "&wardrobe" : "");
    const api = hostApi();
    try {
      const r = await fetch("/api/launch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: "rom-cat" }),
      });
      const j = await r.json();
      if (!j.ok) {
        toast(j.error || "ROM Cat would not open");
        return;
      }
      if (j.shared && j.glass && api && typeof api.open_shared_glass === "function") {
        j.glass.url = String(j.glass.url || "").split("#")[0] + hash;
        const opened = await api.open_shared_glass(JSON.stringify(j.glass));
        if (typeof opened === "string" && opened.indexOf("err:") === 0) toast(opened);
        else toast((wardrobe ? "wardrobe \u00b7 " : "ROM Cat \u00b7 ") + id);
        return;
      }
      if (j.port && !api) {
        window.open("http://127.0.0.1:" + j.port + "/" + hash, "_blank");
        return;
      }
      toast("ROM Cat opened \u00b7 pick " + id);
    } catch (e) {
      console.error(e);
      toast("ROM Cat error");
    }
  }

  /** Hide = ROM Cat's own "Show on ROM Launcher" switch (POST /api/toggle). Undo flips it back. */
  async function setShow(id, show) {
    const r = await fetch("/api/toggle", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id, launcher_show: show }),
    });
    return r.json();
  }

  async function hideCart(id, name) {
    try {
      const j = await setShow(id, false);
      if (!j.ok) {
        toast(j.error === "rom not in catalog" ? "Only ROM Cat carts can be hidden" : j.error || "hide failed");
        return;
      }
      await refresh();
      toast("Hid " + name, {
        label: "Undo",
        run: async () => {
          try {
            const u = await setShow(id, true);
            if (!u.ok) toast(u.error || "undo failed");
            else {
              await refresh();
              toast(name + " is back");
            }
          } catch (e) {
            console.error(e);
            toast("undo error");
          }
        },
      });
    } catch (e) {
      console.error(e);
      toast("hide error");
    }
  }

  /** A non-cart .romfit case: same button, states and plate_css hook as a cart. */
  function fitCase(t, fit) {
    const broken = !!t.broken || t.status === "broken";
    const soonFlag = !broken && (t.coming_soon || !t.launchable);
    const st = broken ? "broken" : soonFlag ? "soon" : "";
    const type = fit.type(t);
    const cls = [
      "rl-case",
      `shell-${esc(type)}`,
      fit.classes(t),
      `hue-${esc(t.hue || "classic")}`,
      soonFlag ? "is-soon" : "",
      broken ? "is-broken" : "",
      t.warm ? "is-warm" : "",
    ]
      .filter(Boolean)
      .join(" ");
    const titleBits = [t.name, t.chip_code, t.producer, type, t.warm ? "warm" : "", t.description]
      .filter(Boolean)
      .join(" · ");
    return (
      `<button type="button" class="${cls}" data-id="${esc(t.id)}" ${fit.attrs(t)} ` +
      `${broken || soonFlag || !t.launchable ? "disabled" : ""} title="${esc(titleBits)}">` +
      fit.html(t, "data-plate", st ? `<span class="rl-case-status">${esc(st)}</span>` : "") +
      `</button>`
    );
  }

  async function launch(id) {
    status.textContent = `go ${id}`;
    try {
      const r = await fetch("/api/launch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id }),
      });
      const j = await r.json();
      if (!j.ok) {
        toast(j.error || "launch failed");
        status.textContent = "fail";
        return;
      }
      if (j.shared) {
        const api = window.pywebview && window.pywebview.api;
        if (!api || typeof api.open_shared_glass !== "function") {
          toast("reopen LAUNCH to share one window");
          status.textContent = "old host";
          return;
        }
        const opened = await api.open_shared_glass(JSON.stringify(j.glass));
        if (typeof opened === "string" && opened.indexOf("err:") === 0) {
          toast(opened);
          status.textContent = "fail";
          return;
        }
      }
      toast(j.message || "launched");
      status.textContent = j.already
        ? `warm${j.port ? " :" + j.port : ""}`
        : `pid ${j.pid || "—"}`;
      setTimeout(refresh, 1200);
    } catch (e) {
      console.error(e);
      toast("launch error");
    }
  }

  async function refresh() {
    try {
      allTiles = await loadTiles();
      if (window.RomFit) await window.RomFit.ready;
      render();
    } catch (e) {
      console.error(e);
      sub.textContent = "catalog fail";
      grid.innerHTML =
        '<div class="rl-empty">Could not read ROM Cat / recipes.</div>';
    }
  }

  async function unstick() {
    const go = await dialog({
      title: "RESET ROM servers?",
      message:
        "This stops every ROM server it finds running on the known ROM ports, plus stray ROM server.py processes. " +
        "That includes the Surface desk and anything open right now. This launcher stays up.",
      ok: "RESET",
      cancel: "Cancel",
      danger: true,
    });
    if (!go) return;
    status.textContent = "unstick…";
    try {
      const r = await fetch("/api/unstick", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      });
      const j = await r.json();
      if (!j.ok) {
        toast(j.error || "unstick failed");
        status.textContent = "unstick fail";
        return;
      }
      toast(j.message || "unstuck");
      status.textContent =
        j.count > 0
          ? `killed ${j.count}`
          : "all quiet";
      setTimeout(refresh, 600);
    } catch (e) {
      console.error(e);
      toast("unstick error");
      status.textContent = "unstick fail";
    }
  }

  function hostApi() {
    return window.pywebview && window.pywebview.api;
  }

  async function pickThenInstall(kind) {
    const a = hostApi();
    if (!a) {
      toast("open in Deck Host to install");
      return;
    }
    status.textContent = "install…";
    try {
      const path =
        kind === "folder"
          ? await a.pick_folder()
          : await a.pick_archive();
      if (!path) {
        status.textContent = "—";
        return;
      }
      const r = await fetch("/api/install", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path }),
      });
      const j = await r.json();
      if (!j.ok) {
        toast(j.error || "install failed");
        status.textContent = "install fail";
        return;
      }
      toast(j.message || "seated");
      status.textContent = j.id ? `seated ${j.id}` : "seated";
      setTimeout(refresh, 400);
    } catch (e) {
      console.error(e);
      toast("install error");
      status.textContent = "install fail";
    }
  }

  const LS_SHELL = "deck-launcher-shell";
  const SHELLS = [
    { id: "base", label: "Base" },
    { id: "lightclassic", label: "Light classic" },
  ];

  function currentShell() {
    try {
      const id = localStorage.getItem(LS_SHELL) || "base";
      return SHELLS.some((s) => s.id === id) ? id : "base";
    } catch (e) {
      return "base";
    }
  }

  function applyShell(id) {
    const skin = SHELLS.find((s) => s.id === id) || SHELLS[0];
    try {
      localStorage.setItem(LS_SHELL, skin.id);
    } catch (e) {}
    document.documentElement.setAttribute("data-launcher-shell", skin.id);
    let link = document.getElementById("launcher-shell-dsc");
    if (skin.id === "base") {
      if (link) link.remove();
      return;
    }
    const href = "/skins/launcher-" + skin.id + ".dsc";
    if (!link) {
      link = document.createElement("link");
      link.id = "launcher-shell-dsc";
      link.rel = "stylesheet";
      document.head.appendChild(link);
    }
    link.href = href;
  }

  function pickShell(id) {
    applyShell(id);
    const skin = SHELLS.find((s) => s.id === id);
    toast((skin && skin.label) || id);
  }

  window.DECK_ROM_MENU = [
    { label: "Refresh cases", run: refresh },
    { label: "Install ROM…", run: function () { pickThenInstall("rom"); } },
    { label: "Link working folder…", run: function () { pickThenInstall("folder"); } },
    {
      label: "Shell",
      items: SHELLS.map((s) => ({
        labelFn: function () {
          return (currentShell() === s.id ? "● " : "○ ") + s.label;
        },
        run: function () {
          pickShell(s.id);
        },
      })),
    },
    { sep: true },
    { label: "Unstick", run: unstick },
  ];

  applyShell(currentShell());

  wireMenus();

  $("btnRefresh").addEventListener("click", refresh);
  if ($("btnUnstick")) $("btnUnstick").addEventListener("click", unstick);
  if ($("btnInstall")) {
    $("btnInstall").addEventListener("click", () => pickThenInstall("rom"));
  }
  if ($("btnLink")) {
    $("btnLink").addEventListener("click", () => pickThenInstall("folder"));
  }
  refresh();
  setInterval(refresh, 8000);
})();
