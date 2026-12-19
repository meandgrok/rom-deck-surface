/* ROM Surface Desk · cc.srf · "Surface stopped" screen (sleep-fix)
 * When this page's own Surface server stops answering, cover the desk with one plain screen instead of a dead desk.
 * On this computer it offers Restart: the ROM Deck launcher (127.0.0.1:43170) starts Surface again, because
 * Surface cannot answer for itself while it is down. It also keeps trying by itself and reloads once Surface is back.
 * A LAN guest page gets no Restart button, only the retry.
 */
(function (root) {
  "use strict";

  var LAUNCHER = "http://127.0.0.1:43170";
  var PING_MS = 10000;   // the desk's keep-alive ping (it also keeps the server's idle watchdog fed)
  var QUICK_MS = 1500;   // one quick second try before calling it stopped
  var RETRY_MS = 4000;   // while stopped: ask again this often

  function create(o) {
    var fetchFn = o.fetch, setT = o.setTimeout, clearT = o.clearTimeout, now = o.now;
    var host = String(o.hostname || "");
    var local = host === "127.0.0.1" || host === "localhost" || host === "::1" || host === "[::1]";
    var laptop = !!o.linux;
    var st = { state: "up", fails: 0, msg: "", local: local, laptop: laptop, host: host };
    var quiet = 0, retryT = null, quickT = null;

    function render() { if (o.render) o.render(st); }
    function words() {
      var where = laptop ? "laptop" : "computer";
      if (!local) return { title: "Surface stopped answering",
        body: "The Surface this page comes from (" + host + ") stopped answering." };
      return { title: "This " + where + "\u2019s Surface stopped",
        body: "Only the Surface program on this " + where + " stopped" + (laptop ? ", not the LAN or Command Station." : ".") };
    }
    function retry() {
      clearT(retryT);
      retryT = setT(function () {
        fetchFn("/api/health", { cache: "no-store" }).then(function () {
          st.state = "back"; st.msg = "Surface is back. Reloading\u2026"; render(); o.reload();
        }, function () { retry(); });
      }, RETRY_MS);
    }
    function goDown() {
      if (st.state !== "up" || now() < quiet) return;
      st.state = "down";
      st.msg = "Trying again every few seconds. The desk reloads by itself when Surface is back.";
      render(); retry();
    }
    function ping() {
      if (st.state !== "up") return;
      fetchFn("/api/alive", { cache: "no-store" }).then(function () { st.fails = 0; }, function () {
        if (now() < quiet) return;
        st.fails += 1;
        if (st.fails >= 2) goDown();
        else { clearT(quickT); quickT = setT(ping, QUICK_MS); }
      });
    }
    function tick() { // the periodic ping (after a sleep the first late step pings right away)
      ping();
      setT(tick, PING_MS);
    }
    function wake() { if (st.state === "up") ping(); else if (st.state === "down") retry(); }
    function restart() {
      if (!local || st.state === "restarting" || st.state === "back") return Promise.resolve(st);
      st.state = "restarting"; st.msg = "Starting Surface again\u2026"; render();
      return fetchFn(LAUNCHER + "/api/surface/start", { method: "POST", mode: "cors", cache: "no-store",
        headers: { "Content-Type": "text/plain" }, body: "{}" })
        .then(function (r) { return r.json(); })
        .then(function (j) {
          st.state = "down";
          st.msg = j && j.ok ? "Surface is starting. The desk reloads in a moment\u2026"
            : "Restart didn\u2019t work: " + ((j && (j.message || j.error)) || "no answer") + ". Still trying by itself.";
          render(); retry(); return st;
        }, function () {
          st.state = "down";
          st.msg = "This page can\u2019t restart Surface by itself right now: the ROM Deck launcher isn\u2019t answering either. Still trying every few seconds.";
          render(); retry(); return st;
        });
    }
    function hush(ms) { quiet = now() + ms; } // the Update button restarts Surface on purpose: no stopped screen
    return { start: tick, ping: ping, wake: wake, restart: restart, hush: hush, words: words, state: st };
  }

  var api = { create: create, LAUNCHER: LAUNCHER, PING_MS: PING_MS, RETRY_MS: RETRY_MS };
  if (typeof module !== "undefined" && module.exports) module.exports = api;

  if (typeof document !== "undefined" && root && root.document === document) {
    var el = null;
    function paint(st) {
      if (st.state === "up") return;
      var w = down.words();
      if (!el) {
        el = document.createElement("div");
        el.className = "srf-down"; el.id = "srfDown";
        el.setAttribute("role", "alertdialog"); el.setAttribute("aria-live", "assertive");
        el.innerHTML = '<div class="srf-down-card"><h2 class="srf-down-title"></h2><p class="srf-down-body"></p>' +
          '<p class="srf-down-msg"></p><div class="srf-down-row">' +
          (st.local ? '<button type="button" class="srf-down-restart">Restart Surface</button>' : "") +
          '</div></div>';
        var b = el.querySelector(".srf-down-restart");
        if (b) b.addEventListener("click", function () { down.restart(); });
        document.body.appendChild(el);
      }
      el.querySelector(".srf-down-title").textContent = w.title;
      el.querySelector(".srf-down-body").textContent = w.body;
      el.querySelector(".srf-down-msg").textContent = st.msg;
      var btn = el.querySelector(".srf-down-restart");
      if (btn) btn.disabled = st.state !== "down";
    }
    var down = create({
      fetch: function (u, opt) { return root.fetch(u, opt); },
      setTimeout: function (f, ms) { return root.setTimeout(f, ms); },
      clearTimeout: function (t) { root.clearTimeout(t); },
      now: function () { return Date.now(); },
      hostname: root.location.hostname,
      linux: /Linux/.test(root.navigator.userAgent || "") && !/Android/.test(root.navigator.userAgent || ""),
      reload: function () { root.location.reload(); },
      render: paint
    });
    root.SRF_DOWN = down;
    document.addEventListener("visibilitychange", function () { if (!document.hidden) down.wake(); });
    root.addEventListener("online", down.wake);
    root.addEventListener("pageshow", down.wake);
    root.addEventListener("focus", down.wake);
  }
})(typeof window !== "undefined" ? window : (typeof global !== "undefined" ? global : this));
