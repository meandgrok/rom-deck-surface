/* Fragments: right-click empty desk -> a small plain-text block, saved as .dxe.
   Self-contained: needs only #viewport, #world and the /api/frag/ routes. */
(function () {
  "use strict";
  var vp = document.getElementById("viewport"), world = document.getElementById("world");
  if (!vp || !world) return;

  function api(op, body) {
    return fetch("/api/frag/" + op, body ? {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body)
    } : {}).then(function (r) { return r.json(); });
  }
  function zoom() {
    var m = /scale\(([\d.]+)\)/.exec(world.style.transform || "");
    return m ? +m[1] : 1;
  }
  function toWorld(cx, cy) {
    var r = world.getBoundingClientRect(), z = zoom();
    return { x: (cx - r.left) / z, y: (cy - r.top) / z };
  }
  function btn(cls, label, title) {
    var b = document.createElement("button");
    b.type = "button"; b.className = "frag-btn " + cls; b.textContent = label; b.dataset.tip = title;
    return b;
  }

  function make(f, editing) {
    var el = document.createElement("div");
    el.className = "frag";
    el.style.left = f.x + "px"; el.style.top = f.y + "px";
    var bar = document.createElement("div"); bar.className = "frag-bar";
    var code = document.createElement("span"); code.className = "frag-code"; code.textContent = f.id;
    var edit = btn("frag-edit", "edit", "Edit"), save = btn("frag-save", "save", "Save (Ctrl+S / Ctrl+Enter)");
    var pin = btn("frag-pin", "\u25C6", "Pin to the desk"), x = btn("frag-x", "\u00D7", "Close (the file stays)");
    var ta = document.createElement("textarea");
    ta.className = "frag-text"; ta.spellcheck = true; ta.value = f.text || "";
    bar.append(code, save, edit, pin, x); el.append(bar, ta);
    world.appendChild(el);

    var pinned = !!f.pinned;
    function setPin(on) { pinned = on; el.classList.toggle("is-pinned", on); pin.dataset.tip = on ? "Unpin" : "Pin to the desk"; }
    function setEdit(on) {
      ta.readOnly = !on; el.classList.toggle("is-read", !on);
      if (on) ta.focus();
    }
    function doSave() {
      api("save", { id: f.id, text: ta.value }).then(function (r) { if (r.ok) setEdit(false); });
    }
    setPin(pinned); setEdit(editing);

    save.addEventListener("click", doSave);
    edit.addEventListener("click", function () { setEdit(true); });
    ta.addEventListener("keydown", function (e) {
      if (ta.readOnly) return;
      if ((e.ctrlKey || e.metaKey) && (e.key === "Enter" || e.key === "s" || e.key === "S")) { e.preventDefault(); doSave(); }
    });
    pin.addEventListener("click", function () {
      setPin(!pinned);
      api("pin", { id: f.id, pin: pinned, x: parseFloat(el.style.left), y: parseFloat(el.style.top) });
    });
    x.addEventListener("click", function () { el.remove(); });

    bar.addEventListener("pointerdown", function (e) {
      if (e.button !== 0 || e.target.closest(".frag-btn")) return;
      e.preventDefault(); e.stopPropagation();
      var sx = e.clientX, sy = e.clientY, ox = parseFloat(el.style.left), oy = parseFloat(el.style.top), z = zoom();
      bar.setPointerCapture(e.pointerId);
      function mv(ev) { el.style.left = ox + (ev.clientX - sx) / z + "px"; el.style.top = oy + (ev.clientY - sy) / z + "px"; }
      function up() {
        bar.removeEventListener("pointermove", mv); bar.removeEventListener("pointerup", up);
        if (pinned) api("move", { id: f.id, x: parseFloat(el.style.left), y: parseFloat(el.style.top) });
      }
      bar.addEventListener("pointermove", mv); bar.addEventListener("pointerup", up);
    });
    return el;
  }

  // Adds "Fragment" to the Surface's own desk right-click menu (.srf-ctx); spawns at the click point.
  // Hidden from that menu for now (set SHOW_IN_DESK_MENU to true to bring it back); everything below is kept as is.
  var SHOW_IN_DESK_MENU = false;
  var last = null;
  vp.addEventListener("contextmenu", function (e) {
    last = (e.target === vp || e.target === world) ? { x: e.clientX, y: e.clientY } : null;
  }, true);
  new MutationObserver(function (muts) {
    muts.forEach(function (m) {
      m.addedNodes.forEach(function (n) {
        if (!SHOW_IN_DESK_MENU || !last || !n.classList || !n.classList.contains("srf-ctx")) return;
        var at = last, b = document.createElement("button");
        b.type = "button"; b.textContent = "Fragment";
        b.addEventListener("click", function () {
          n.remove();
          var p = toWorld(at.x, at.y);
          api("new", {}).then(function (r) { if (r.ok) make({ id: r.id, text: "", x: p.x, y: p.y }, true); });
        });
        n.insertBefore(b, n.firstChild);
      });
    });
  }).observe(document.body, { childList: true });
  api("list").then(function (r) {
    (r.frags || []).forEach(function (f) { f.pinned = true; make(f, false); });
  });
})();
