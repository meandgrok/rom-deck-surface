/**
 * Pocket Go Out chrome — host-injected. Minimal v1.1:
 *   (1) thin title/drag strip with close
 *   (2) URL strip with ← back, → forward, ↻ refresh
 * Enter on URL navigates. No Go button, no Browser button, no cabinets/coats.
 * Visual language matches Deck Host caption (Pocket desk energy).
 * Idempotent: replaces #deck-go-out-chrome if already present.
 */
(function (startUrl, heightPx) {
  var H = heightPx || 68;
  var TITLE_H = 28;
  var URL_H = Math.max(28, H - TITLE_H);
  var START = String(startUrl || "").trim();

  function api() {
    return window.pywebview && window.pywebview.api;
  }

  function call(name, arg) {
    var a = api();
    if (!a || typeof a[name] !== "function") return;
    try {
      if (arguments.length > 1) return a[name](arg);
      return a[name]();
    } catch (e) {}
  }

  function setPad() {
    var v = H + "px";
    try {
      document.documentElement.style.setProperty("--go-out-chrome-h", v);
      document.documentElement.style.paddingTop = v;
      if (document.body) {
        document.body.style.setProperty("--go-out-chrome-h", v);
      }
    } catch (e) {}
  }

  function currentUrl() {
    var a = api();
    if (a && typeof a.go_out_current_url === "function") {
      try {
        var u = a.go_out_current_url();
        if (u && typeof u.then === "function") {
          u.then(function (v) {
            fillUrl(String(v || ""));
          });
          return START || location.href || "";
        }
        if (u) return String(u);
      } catch (e) {}
    }
    try {
      return location.href || START || "";
    } catch (e2) {
      return START || "";
    }
  }

  function fillUrl(v) {
    var input = document.getElementById("deck-go-out-url");
    if (input && document.activeElement !== input) {
      input.value = String(v || "");
    }
  }

  function goNow() {
    var input = document.getElementById("deck-go-out-url");
    var dest = input ? String(input.value || "").trim() : "";
    if (!dest) return;
    if (!/^https?:\/\//i.test(dest)) {
      dest = "https://" + dest.replace(/^\/+/, "");
    }
    call("go_out_navigate", dest);
  }

  var old = document.getElementById("deck-go-out-chrome");
  if (old && old.parentNode) old.parentNode.removeChild(old);

  setPad();
  if (!document.body) return "no-body";

  /* Pocket desk caption tokens — host-injected only, no coat load */
  var css =
    "#deck-go-out-chrome{position:fixed;top:0;left:0;right:0;height:" +
    H +
    "px;z-index:2147483001;display:flex;flex-direction:column;" +
    "box-sizing:border-box;color:#d8dee8;background:#0a0c12;" +
    "border-bottom:1px solid rgba(120,140,200,.28);" +
    "font:12px/1.2 system-ui,Segoe UI,sans-serif;" +
    "-webkit-app-region:no-drag;app-region:no-drag}" +
    "#deck-go-out-chrome .go-title{" +
    "height:" +
    TITLE_H +
    "px;display:flex;align-items:center;gap:6px;padding:0 6px 0 10px;" +
    "box-sizing:border-box;flex:0 0 auto;" +
    "-webkit-app-region:drag;app-region:drag;" +
    "border-bottom:1px solid rgba(120,140,200,.18)}" +
    "#deck-go-out-chrome .go-title *{-webkit-app-region:no-drag;app-region:no-drag}" +
    "#deck-go-out-chrome .go-title-drag{flex:1 1 auto;min-width:8px;align-self:stretch;" +
    "-webkit-app-region:drag;app-region:drag;cursor:grab}" +
    "#deck-go-out-chrome .go-title-label{flex:0 1 auto;opacity:.72;user-select:none;" +
    "letter-spacing:.04em;font-weight:500;white-space:nowrap;overflow:hidden;" +
    "text-overflow:ellipsis;max-width:46%;-webkit-app-region:drag;app-region:drag}" +
    "#deck-go-out-chrome .go-url-row{" +
    "height:" +
    URL_H +
    "px;display:flex;align-items:center;gap:6px;padding:0 8px;" +
    "box-sizing:border-box;flex:1 1 auto}" +
    "#deck-go-out-chrome button{height:26px;min-width:28px;padding:0 8px;margin:0;" +
    "border:1px solid rgba(120,140,200,.28);border-radius:6px;" +
    "background:rgba(255,255,255,.04);color:inherit;cursor:pointer;" +
    "font:inherit;white-space:nowrap}" +
    "#deck-go-out-chrome button:hover{background:rgba(106,140,255,.18)}" +
    "#deck-go-out-chrome button.go-close{" +
    "min-width:36px;border:0;background:transparent;border-radius:0;" +
    "height:100%;font-size:14px;opacity:.75}" +
    "#deck-go-out-chrome button.go-close:hover{background:#c42b1c;color:#fff;opacity:1}" +
    "#deck-go-out-chrome #deck-go-out-url{flex:1 1 auto;min-width:80px;height:26px;" +
    "padding:0 10px;border:1px solid rgba(120,140,200,.35);border-radius:6px;" +
    "background:#12151e;color:#e8eef8;outline:none;" +
    "font:12px/1.2 ui-monospace,Consolas,monospace}" +
    "#deck-go-out-chrome #deck-go-out-url:focus{border-color:rgba(106,140,255,.7)}";

  var style = document.getElementById("deck-go-out-chrome-style");
  if (!style) {
    style = document.createElement("style");
    style.id = "deck-go-out-chrome-style";
    (document.head || document.documentElement).appendChild(style);
  }
  style.textContent = css;

  var root = document.createElement("div");
  root.id = "deck-go-out-chrome";
  root.setAttribute("role", "navigation");
  root.setAttribute("aria-label", "Pocket Go Out");

  function mkBtn(label, title, fn, cls) {
    var b = document.createElement("button");
    b.type = "button";
    b.textContent = label;
    if (title) b.title = title;
    if (cls) b.className = cls;
    b.addEventListener("click", function (e) {
      e.preventDefault();
      e.stopPropagation();
      fn();
    });
    return b;
  }

  var title = document.createElement("div");
  title.className = "go-title";

  var lab = document.createElement("span");
  lab.className = "go-title-label";
  lab.textContent = "Pocket Go Out";
  title.appendChild(lab);

  var drag = document.createElement("div");
  drag.className = "go-title-drag pywebview-drag-region";
  title.appendChild(drag);

  title.appendChild(
    mkBtn("✕", "Close — return to Pocket desk", function () {
      call("go_out_close");
    }, "go-close")
  );
  root.appendChild(title);

  var row = document.createElement("div");
  row.className = "go-url-row";

  row.appendChild(
    mkBtn("←", "Back", function () {
      call("go_out_back");
    })
  );
  row.appendChild(
    mkBtn("→", "Forward", function () {
      call("go_out_forward");
    })
  );
  row.appendChild(
    mkBtn("↻", "Reload", function () {
      call("go_out_reload");
    })
  );

  var input = document.createElement("input");
  input.id = "deck-go-out-url";
  input.type = "text";
  input.spellcheck = false;
  input.autocomplete = "off";
  input.placeholder = "https://…";
  input.value = START || currentUrl();
  input.addEventListener("keydown", function (e) {
    if (e.key === "Enter") {
      e.preventDefault();
      goNow();
    }
  });
  row.appendChild(input);
  root.appendChild(row);

  document.body.insertBefore(root, document.body.firstChild);
  fillUrl(START || currentUrl());

  try {
    setTimeout(function () {
      fillUrl(currentUrl());
    }, 50);
    setTimeout(function () {
      fillUrl(currentUrl());
    }, 400);
  } catch (e3) {}

  return "go-out-chrome";
})(window.__DECK_GO_OUT_URL || "", window.__DECK_GO_OUT_H || 68);
