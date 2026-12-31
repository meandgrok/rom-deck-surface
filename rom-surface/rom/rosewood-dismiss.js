/* Shared dismissal for the Start Menu and the Rosewood Store. */
(function () {
  "use strict";
  var entries = [];

  function pathOf(e) {
    if (e.composedPath) return e.composedPath();
    var out = [], n = e.target;
    while (n) { out.push(n); n = n.parentNode; }
    return out;
  }
  function isModalChild(e, root) {
    return Array.prototype.some.call(document.querySelectorAll("dialog[open]"), function (d) {
      return d !== root && pathOf(e).indexOf(d) !== -1;
    });
  }
  function outside(entry, e) {
    var path = pathOf(e);
    var panel = entry.panel();
    if (!panel) return false;
    var excluded = [panel].concat(entry.opener ? entry.opener() : []);
    if (entry.extra) excluded = excluded.concat(Array.prototype.slice.call(document.querySelectorAll(entry.extra)));
    for (var i = 0; i < excluded.length; i++) {
      if (excluded[i] && path.indexOf(excluded[i]) !== -1) return false;
    }
    if (entry.dialog && isModalChild(e, entry.dialog())) return false;
    return true;
  }

  document.addEventListener("pointerdown", function (e) {
    entries.forEach(function (entry) {
      entry.down = entry.isOpen() && outside(entry, e);
      entry.opening = false;
    });
  }, true);

  function dismiss(entry) {
    entry.down = false;
    if (entry.dismissInside && entry.dismissInside()) return;
    entry.close(false);
  }

  document.addEventListener("pointerup", function (e) {
    entries.forEach(function (entry) {
      if (e.button !== 0 && entry.down && entry.isOpen() && outside(entry, e)) dismiss(entry);
    });
  }, true);
  document.addEventListener("pointercancel", function () {
    entries.forEach(function (entry) { entry.down = false; });
  }, true);
  document.addEventListener("click", function (e) {
    entries.forEach(function (entry) {
      var down = entry.down;
      entry.down = false;
      if (down && entry.isOpen() && outside(entry, e)) dismiss(entry);
    });
  }, true);

  function closeFromFrame(target) {
    entries.forEach(function (entry) {
      if (!entry.isOpen()) return;
      var panel = entry.panel();
      if (target && panel && panel.contains(target)) return;
      dismiss(entry);
    });
  }
  window.addEventListener("blur", function () {
    setTimeout(function () {
      var active = document.activeElement;
      if (active && active.tagName === "IFRAME") closeFromFrame(active);
    }, 0);
  });
  window.addEventListener("message", function (e) {
    var d = e.data;
    if (!d || typeof d !== "object" || d.desk !== "cc.srf") return;
    if (d.t !== "dismiss-pointer" && d.t !== "esc") return;
    var frames = document.querySelectorAll("iframe");
    var frame = null;
    for (var i = 0; i < frames.length; i++) {
      if (frames[i].contentWindow === e.source) { frame = frames[i]; break; }
    }
    if (!frame) return;
    closeFromFrame(frame);
  });

  window.addEventListener("keydown", function (e) {
    if (e.key !== "Escape") return;
    for (var i = entries.length - 1; i >= 0; i--) {
      var entry = entries[i];
      if (!entry.isOpen()) continue;
      if (entry.escapeInside && entry.escapeInside()) {
        // A child menu handles this Escape itself when requested.
        if (!entry.deferChildEscape) {
          e.preventDefault();
          e.stopImmediatePropagation();
        }
        return;
      }
      var dialogs = document.querySelectorAll("dialog[open]");
      var other = false;
      for (var j = 0; j < dialogs.length; j++) {
        if (!entry.dialog || dialogs[j] !== entry.dialog()) other = true;
      }
      if (other) return;
      e.preventDefault();
      e.stopImmediatePropagation();
      entry.down = false;
      entry.close(true);
      return;
    }
  }, true);

  window.RosewoodDismiss = {
    register: function (entry) { entry.down = false; entries.push(entry); }
  };
})();
