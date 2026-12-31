/* Rosewood Store v2 — luxury Store window (Discover, Installed, Product page, Updates).
   Replaces the developer-facing ROM Store & Updates dialog. Uses the same backend routes:
   GET /api/store, POST /api/store/install, POST /api/store/uninstall,
   GET /api/surface/update-status, POST /api/surface/update-apply. */
(function () {
  "use strict";
  var dlg = document.getElementById("romStore");
  if (!dlg) return;
  var host = window.RosewoodHost || {};

  var ICON = {
    store: '<path d="M6 7h12l1 13H5L6 7z"/><path d="M9 7V5a3 3 0 0 1 6 0v2"/>',
    discover: '<circle cx="12" cy="12" r="8.5"/><path d="m15.2 8.8-1.9 4.5-4.5 1.9 1.9-4.5z"/>',
    installed: '<rect x="5" y="3.5" width="14" height="17" rx="2.5"/><path d="M9 3.5v4.5h6V3.5"/><path d="m9.3 14.2 2 2 3.6-3.8"/>',
    updates: '<path d="M12 4v10.5"/><path d="m7.75 10.25 4.25 4.25 4.25-4.25"/><path d="M5 19.5h14"/>',
    again: '<path d="M20 12a8 8 0 1 1-2.3-5.7"/><path d="M20 4v5h-5"/>',
    back: '<path d="M19 12H5"/><path d="m11 6-6 6 6 6"/>',
    search: '<circle cx="11" cy="11" r="6.5"/><path d="m20 20-4.2-4.2"/>',
    more: '<circle cx="5.5" cy="12" r="1.6" fill="currentColor" stroke="none"/><circle cx="12" cy="12" r="1.6" fill="currentColor" stroke="none"/><circle cx="18.5" cy="12" r="1.6" fill="currentColor" stroke="none"/>',
    check: '<path d="m4.75 12.5 4.75 4.75L19.25 7"/>',
    pause: '<path d="M9.5 5.5v13M14.5 5.5v13"/>',
    trash: '<path d="M4 7h16"/><path d="M9.5 7V4.5h5V7"/><path d="M6.5 7l1 13h9l1-13"/><path d="M10 11v5.5M14 11v5.5"/>',
    open: '<path d="M14 4h6v6"/><path d="M20 4l-9 9"/><path d="M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/>',
    file: '<rect x="5" y="3" width="14" height="18" rx="2"/><path d="M9 3v5h6V3M9 17h6"/>',
    folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    backup: '<path d="M12 4v10"/><path d="m8 10 4 4 4-4"/><path d="M5 19h14"/>',
    min: null
  };
  function svg(name, cls) {
    return '<svg class="ic ' + (cls || "") + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + ICON[name] + "</svg>";
  }
  var WIN = {
    min: '<svg viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"><path d="M2.5 6h7"/></svg>',
    max: '<svg viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"><rect x="2.75" y="2.75" width="6.5" height="6.5" rx="1"/></svg>',
    close: '<svg viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"><path d="m3 3 6 6M9 3l-6 6"/></svg>'
  };

  var SHELVES = ["Core OS", "Rose Suite", "Planning & Vaults", "Media & Skins", "Studios", "Toys & Games", "Research"];
  var SHELF_ORDER = {};
  SHELVES.forEach(function (s, i) { SHELF_ORDER[s] = i; });

  // Curated human copy (fallback when the catalog has no curated fields yet).
  var COPY = {
    "cc.tfc": { name: "fileCAB", icon: "fileCAB", pitch: "Your files, letters and books in one quiet cabinet." },
    "cc.cab": { name: "sideCAB", icon: "sideCAB", pitch: "Notes and clues that stay beside the file you have open." },
    "cc.fnd": { name: "fileFIND", icon: "fileFIND", pitch: "One calm search across all your folders and cabinets." },
    "cc.rdm": { name: "roseDOC", icon: "roseDOC", pitch: "A word processor where you write directly on the page." },
    "cc.sht": { name: "roseCELL", icon: "roseCELL", pitch: "A small, tidy spreadsheet that keeps your notes beside your tables." },
    "cc.skb": { name: "roseIMG", icon: "roseIMG", pitch: "A pocket sketchbook with one good pen and lovely paper." },
    "cc.dbx": { name: "datBOX", icon: "datBOX", pitch: "Notes arranged as bins you can browse like cards." },
    "bb.gtd": { name: "planBIN", icon: "planBIN", pitch: "Index cards for what you mean to do, and the next step." },
    "bb.grm": { name: "roadMAP", icon: "roadMAP", pitch: "A calm production board for titles, phases and the people on them." },
    "cc.rom": { name: "romCAT", icon: "romCAT", pitch: "A catalog of ROM makers and the ROMs they make." },
    "cc.spt": { name: "SPOT", icon: "callSPOT", pitch: "A pocket hi-fi player with synced lyrics for your desk.",
      shots: [["compact", "Compact player"], ["lyrics", "Synced lyrics"], ["wide", "Two-column library"]] },
    "elle.evb": { name: "emsVOYNICH", icon: "emsVOYNICH", pitch: "A reading bench for the Voynich manuscript and your notes." },
    "elle.fc2": { name: "firstCOLONY", icon: "firstCOLONY", pitch: "Build a tiny colony on Mars, one greenhouse at a time." },
    "smh.kd1": { name: "clueSTUDIO", icon: "clueSTUDIO", pitch: "A studio for point-and-click mysteries and courtroom testimony." },
    "elle.cty": { name: "casinoTYCOON", icon: "casinoTYCOON", pitch: "Run your own casino floor, from placing cabinets to reading the day." },
    "edde.ems": { name: "emsGENESIS", icon: "emsGENESIS", pitch: "A translation bench for Genesis, with your notes beside the text." }
  };
  var DETAIL = {
    "cc.tfc": {
      "about": "fileCAB keeps your files, letters and books in one quiet cabinet. Follow folder connections, preview a file, and pop it onto the desk beside your work.",
      "highlights": [
        "Folder connections you can follow at a glance",
        "Quick previews and pop-out reading",
        "A calm place for letters and books"
      ],
      "whats_new_summary": "A calmer layout, quiet icon buttons, and a reading mode for popped-out notes.",
      "whats_new": [
        "A calmer layout that is easier to read.",
        "Quiet icon buttons for everyday actions.",
        "A reading mode for popped-out notes.",
        "Connector color swatches look right in dark mode."
      ]
    },
    "cc.cab": {
      "about": "sideCAB keeps notes and clues beside the file you have open. It reads and writes through fileCAB, so your notes stay with the right file.",
      "highlights": [
        "Notes that follow the file you are on",
        "Works hand in hand with fileCAB",
        "Your glossary and helper notes stay safe"
      ],
      "whats_new_summary": "The first release of sideCAB for Rosewood OS.",
      "whats_new": [
        "The first release of sideCAB.",
        "Your glossary and helper notes are kept safe when it updates."
      ]
    },
    "cc.fnd": {
      "about": "fileFIND is one calm search across your folders, banks and cabinet bins. Narrow things down with advanced search. It only reads, so nothing is changed.",
      "highlights": [
        "Search everything from one place",
        "Advanced search for finer results",
        "Read-only, so your files stay as they are"
      ],
      "whats_new_summary": "The first release of fileFIND for Rosewood OS.",
      "whats_new": [
        "The first release of fileFIND.",
        "It dresses in your Rosewood skin wherever it is installed.",
        "Your search choices are remembered after updates."
      ]
    },
    "cc.rdm": {
      "about": "roseDOC is a word processor where you write directly on the rendered page. What you see is what your document looks like.",
      "highlights": [
        "Write directly on the page",
        "Dresses in your Rosewood skin",
        "Your papers stay safe when it updates"
      ],
      "whats_new_summary": "The first release of roseDOC for Rosewood OS.",
      "whats_new": [
        "The first release of roseDOC.",
        "Polished Rosewood skin support.",
        "Your papers and shelf stay safe when it updates."
      ]
    },
    "cc.sht": {
      "about": "roseCELL is a small, tidy spreadsheet. Your sheets are plain CSV files in the file cabinet, with notes kept beside your tables.",
      "highlights": [
        "Plain CSV sheets in your file cabinet",
        "Notes beside your tables",
        "Your sheets stay safe when it updates"
      ],
      "whats_new_summary": "The first release of roseCELL for Rosewood OS.",
      "whats_new": [
        "The first release of roseCELL.",
        "The Pocket Ledger redesign.",
        "Your sheets and settings stay safe when it updates."
      ]
    },
    "cc.skb": {
      "about": "roseIMG is a pocket sketchbook with one good pen, pressure and smoothing, and themed paper and ink. Export your sketches as SVG or PNG.",
      "highlights": [
        "One good pen with pressure and smoothing",
        "Themed paper and ink",
        "SVG and PNG export"
      ],
      "whats_new_summary": "The first release of roseIMG for Rosewood OS.",
      "whats_new": [
        "The first release of roseIMG.",
        "Your sketches and exports are kept safe when it updates."
      ]
    },
    "cc.dbx": {
      "about": "datBOX arranges your notes as decks of bins in columns. Pick a bin, open a card, and read or edit it.",
      "highlights": [
        "Bins laid out in columns",
        "Open a card to read or edit",
        "Your decks and cards stay safe"
      ],
      "whats_new_summary": "The first release of datBOX for Rosewood OS.",
      "whats_new": [
        "The first release of datBOX.",
        "A narrow header that wraps neatly.",
        "Your decks and cards stay safe when it updates."
      ]
    },
    "bb.gtd": {
      "about": "planBIN keeps what you mean to do on index cards in bins. Pull out the to-dos and mark the next step.",
      "highlights": [
        "Bins of index cards",
        "Pull out your to-dos",
        "Mark the next step"
      ],
      "whats_new_summary": "The first release of planBIN for Rosewood OS.",
      "whats_new": [
        "The first release of planBIN.",
        "Your bins, cards and profiles stay safe when it updates."
      ]
    },
    "bb.grm": {
      "about": "roadMAP is a calm production board for titles, phases, gates and the people on them. The board starts empty, ready for your plan.",
      "highlights": [
        "Titles, phases and gates",
        "See who is on each piece",
        "Your roadmaps stay safe"
      ],
      "whats_new_summary": "The first release of roadMAP for Rosewood OS.",
      "whats_new": [
        "The first release of roadMAP.",
        "Your roadmaps stay safe when it updates."
      ]
    },
    "cc.rom": {
      "about": "romCAT is a catalog of ROM makers and the ROMs they make, so you can see who made what.",
      "highlights": [
        "Browse ROM makers",
        "See the ROMs each maker makes",
        "Your catalog stays safe"
      ],
      "whats_new_summary": "The first release of romCAT for Rosewood OS.",
      "whats_new": [
        "The first release of romCAT.",
        "Your catalog stays safe when it updates."
      ]
    },
    "cc.spt": {
      "about": "SPOT is a small, jewel-like music player that lives on your Rosewood desk. Keep it pocket-sized beside your work, or widen it and it opens into a calm two-column library with your playlists and search.",
      "highlights": [
        "Synced lyrics that keep the album cover in view",
        "Playlists, liked songs and search in one quiet drawer",
        "Choose which speaker plays from a single icon"
      ],
      "whats_new_summary": "Tidier wide-window lyrics, a playlist browser, and a more reliable queue.",
      "whats_new": [
        "Wide windows now show one tidy set of lyrics and album art.",
        "Browse your playlists, open one, and play a track with a single click.",
        "Adding songs to the queue is more reliable.",
        "Speakers that can't be controlled are handled gently, with a quiet note."
      ]
    },
    "elle.evb": {
      "about": "emsVOYNICH is a reading bench for the Voynich manuscript. Browse the Yale MS 408 folios and the EVA transcription, and keep your notes and vellum drawings beside them.",
      "highlights": [
        "All the Yale MS 408 folios",
        "The EVA transcription beside each page",
        "Your notes and vellum drawings stay yours"
      ],
      "whats_new_summary": "The first release of emsVOYNICH for Rosewood OS.",
      "whats_new": [
        "The first release of emsVOYNICH.",
        "It dresses in your Rosewood skin wherever it is installed."
      ]
    },
    "elle.fc2": {
      "about": "firstCOLONY is a tiny city builder on Mars: one top-down landing zone with roads, power, habitats, greenhouses and orders from Earth.",
      "highlights": [
        "Roads, power and habitats",
        "Greenhouses and Earth orders",
        "A small TerraFab mini-game"
      ],
      "whats_new_summary": "The first release of firstCOLONY for Rosewood OS.",
      "whats_new": [
        "The first release of firstCOLONY.",
        "The Mission Control view.",
        "Smoother astronaut spawning and building rotation."
      ]
    },
    "smh.kd1": {
      "about": "clueSTUDIO is a studio for point-and-click mysteries and courtroom testimony. Read story decks, walk through rooms, and question witnesses.",
      "highlights": [
        "Point-and-click rooms",
        "Courtroom testimony scenes",
        "Story decks you can read and play"
      ],
      "whats_new_summary": "Creating a new case works again on a fresh install.",
      "whats_new": [
        "Creating a new case works again on a fresh install.",
        "The starter Missing Meow deck is ready to play.",
        "Your existing cases are kept when it updates."
      ]
    },
    "elle.cty": {
      "about": "casinoTYCOON lets you run your own casino floor: buy, place and rotate cabinets, set the odds and bets, run the day, and read how it went.",
      "highlights": [
        "Buy, place and rotate cabinets",
        "Set odds and bets",
        "Run the day and read the results"
      ],
      "whats_new_summary": "The first release of casinoTYCOON for Rosewood OS.",
      "whats_new": [
        "The first release of casinoTYCOON.",
        "Live carpet previews and an On the floor tab.",
        "Your saves, exports and custom art stay safe when it updates."
      ]
    },
    "edde.ems": {
      "about": "emsGENESIS is a translation bench for Genesis. Read the Hebrew and Strong's references, and keep your notes beside the text.",
      "highlights": [
        "Genesis in Hebrew",
        "Strong's references to read",
        "Your notes stay beside the text"
      ],
      "whats_new_summary": "The first release of emsGENESIS for Rosewood OS.",
      "whats_new": [
        "The first release of emsGENESIS.",
        "Your notes stay safe when it updates."
      ]
    }
  };
  var JARGON = /(DECK_BUILTIN_SKINS|flat-install|First Cartridge release|\.rom package|Maker_|prod\/|store\/|\/skins\/|Alice Case|working name|[0-9a-f]{7,40}\b|NameError|\/home\/)/;

  var state = {
    view: "discover", shelf: "All", query: "", roms: [], os: null,
    product: null, productFrom: "discover", expanded: {}, busy: {}, allBusy: false,
    checkedNote: "", pausedDismissed: false, loaded: false
  };

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function tone() {
    var de = document.documentElement;
    var scheme = de.getAttribute("data-scheme");
    if (scheme === "light" || scheme === "dark") return scheme;
    var code = de.getAttribute("data-dsc-skin") || "";
    return (code === "cc.dxl" || code === "cc.vos") ? "light" : "dark";
  }
  function copyOf(rom) { var c = COPY[rom.id] || {}; var d = DETAIL[rom.id] || {}; var o = {}; Object.keys(c).forEach(function (k) { o[k] = c[k]; }); Object.keys(d).forEach(function (k) { if (o[k] == null) o[k] = d[k]; }); return o; }
  function nameOf(rom) { return rom.display_name || copyOf(rom).name || rom.title || rom.id; }
  function iconOf(rom) {
    var c = copyOf(rom);
    if (c.icon) return c.icon;
    var t = rom.title || "";
    return t;
  }
  function iconImg(rom, alt) {
    var ic = iconOf(rom);
    if (!ic) return "";
    return '<img data-store-icon="' + esc(ic) + '" src="assets/icons/' + tone() + "/" + encodeURIComponent(ic) + '_64.png" alt="' + esc(alt || "") + '" onerror="this.style.visibility=\'hidden\'" />';
  }
  function shelfOf(rom) {
    var c = String(rom.category || "").trim();
    if (c === "Catalogs, Media & Skins") return "Media & Skins";
    if (SHELVES.indexOf(c) >= 0) return c;
    return c || "Other";
  }
  function pitchOf(rom) {
    if (rom.pitch) return rom.pitch;
    if (copyOf(rom).pitch) return copyOf(rom).pitch;
    var d = String(rom.description || "").trim();
    var first = d.split(/(?<=\.)\s/)[0] || "";
    if (first && !JARGON.test(first)) return first;
    return "A small tool for your Rosewood desk.";
  }
  function aboutOf(rom) {
    if (rom.about) return rom.about;
    if (copyOf(rom).about) return copyOf(rom).about;
    var d = String(rom.description || "").trim();
    if (d && !JARGON.test(d)) return d;
    return pitchOf(rom);
  }
  function highlightsOf(rom) { if (Array.isArray(rom.highlights) && rom.highlights.length) return rom.highlights.filter(Boolean); return copyOf(rom).highlights || []; }
  function notesOf(rom) {
    if (Array.isArray(rom.whats_new) && rom.whats_new.length) return rom.whats_new;
    if (copyOf(rom).whats_new) return copyOf(rom).whats_new;
    var c = String(rom.changelog || "");
    if (c && !JARGON.test(c)) {
      return c.split(/(?<=\.)\s+/).map(function (s) { return s.trim(); }).filter(Boolean).slice(0, 5);
    }
    return ["Improvements and fixes."];
  }
  function summaryOf(rom) {
    if (rom.whats_new_summary) return rom.whats_new_summary;
    if (copyOf(rom).whats_new_summary) return copyOf(rom).whats_new_summary;
    return notesOf(rom)[0] || "Improvements and fixes.";
  }
  function semver(v) {
    var m = /^\s*v?(\d+)(?:\.(\d+))?(?:\.(\d+))?/.exec(String(v || ""));
    return m ? [+(m[1] || 0), +(m[2] || 0), +(m[3] || 0)] : null;
  }
  function newer(a, b) {
    var x = semver(a), y = semver(b);
    if (!x || !y) return String(a || "") !== String(b || "");
    for (var i = 0; i < 3; i++) { if (x[i] !== y[i]) return x[i] > y[i]; }
    return false;
  }
  function isInstalled(rom) {
    return rom.status === "installed" || rom.status === "update" || rom.status === "linked" || rom.desk === "managed" || rom.desk === "shelf" || rom.desk === "link";
  }
  function hasUpdate(rom) {
    if (!isInstalled(rom) || rom.status === "linked" || rom.desk === "link") return false;
    if (rom.status !== "update") return false;
    if (rom.installed_version && rom.latest && semver(rom.installed_version) && semver(rom.latest)) return newer(rom.latest, rom.installed_version);
    return true;
  }
  function byShelf(a, b) {
    var d = (SHELF_ORDER[shelfOf(a)] == null ? 99 : SHELF_ORDER[shelfOf(a)]) - (SHELF_ORDER[shelfOf(b)] == null ? 99 : SHELF_ORDER[shelfOf(b)]);
    return d;
  }
  function installedRoms() { return state.roms.filter(isInstalled); }
  function pendingRoms() { return state.roms.filter(hasUpdate).sort(byShelf); }
  function osStatus() { return (state.os && state.os.status) || ""; }
  function osReady() {
    var s = osStatus();
    return s === "update_available" || s === "dirty" || s === "diverged";
  }
  function osPaused() { var s = osStatus(); return s === "dirty" || s === "diverged"; }
  function badgeCount() { return pendingRoms().length + (osReady() ? 1 : 0); }
  function findRom(id) { for (var i = 0; i < state.roms.length; i++) if (state.roms[i].id === id) return state.roms[i]; return null; }

  function paintDockBadge() {
    var n = badgeCount();
    var b = document.getElementById("dockStoreBadge");
    if (b) {
      if (n > 0) { b.textContent = String(n); b.hidden = false; b.setAttribute("aria-label", n + (n === 1 ? " update available" : " updates available")); }
      else { b.textContent = ""; b.hidden = true; b.removeAttribute("aria-label"); }
    }
    var dot = document.getElementById("dockStartDot");
    if (dot) dot.hidden = !(n > 0);
  }

  // ---------- shell ----------
  dlg.className = "rw-store";
  dlg.innerHTML =
    '<div class="rw-win" data-view="discover">' +
      '<div class="rw-win-bar">' +
        '<div class="rw-bar-l">' +
          '<button type="button" class="rw-cart-btn" id="rwStoreCart" aria-label="Store menu" data-tip="Store menu" aria-haspopup="menu" aria-expanded="false">' + svg("store") + "</button>" +
          '<span class="rw-win-title">Rosewood Store</span>' +
        "</div>" +
        '<div class="rw-win-ctrls">' +
          '<button type="button" data-win="min" aria-label="Minimize Store" data-tip="Minimize">' + WIN.min + "</button>" +
          '<button type="button" data-win="max" aria-label="Maximize Store" data-tip="Maximize">' + WIN.max + "</button>" +
          '<button type="button" data-win="close" aria-label="Close Store" data-tip="Close">' + WIN.close + "</button>" +
        "</div>" +
      "</div>" +
      '<div class="rw-body">' +
        '<aside class="rw-rail">' +
          '<label class="rw-rail-search">' + svg("search") + '<input id="rwStoreSearch" type="search" placeholder="Search ROMs…" spellcheck="true" autocomplete="off" aria-label="Search ROMs" /></label>' +
          '<div class="rail-label">STORE</div>' +
          '<nav class="nav" aria-label="Store">' +
            '<button type="button" class="nav-item" data-nav="discover">' + svg("discover") + "<span>Discover</span></button>" +
            '<button type="button" class="nav-item" data-nav="installed">' + svg("installed") + '<span>Installed</span><span class="count" id="rwInstalledCount"></span></button>' +
            '<button type="button" class="nav-item" data-nav="updates">' + svg("updates") + '<span>Updates</span><span class="badge" id="rwUpdatesBadge" hidden></span></button>' +
          "</nav>" +
          '<div class="rail-foot"><img class="os-img" src="assets/surface_128.png" alt="" /><div><b>Rosewood OS</b><span class="os-state" id="rwOsState"></span></div></div>' +
        "</aside>" +
        '<main class="rw-canvas" id="rwCanvas"></main>' +
      "</div>" +
      '<div class="rw-menu" id="rwCartMenu" role="menu" hidden></div>' +
      '<div class="rw-menu" id="rwMoreMenu" role="menu" hidden></div>' +
      '<div class="rw-modal-back" id="rwStoreModal" hidden><div class="rw-modal" role="dialog" aria-modal="true"></div></div>' +
    "</div>";

  var win = dlg.querySelector(".rw-win");
  var canvas = dlg.querySelector("#rwCanvas");
  var cartMenu = dlg.querySelector("#rwCartMenu");
  var moreMenu = dlg.querySelector("#rwMoreMenu");
  var searchInput = dlg.querySelector("#rwStoreSearch");

  function toast(msg, isErr) {
    if (window.RosewoodToast) window.RosewoodToast.show(msg, { kind: isErr ? "error" : "success", source: "Rosewood Store" });
  }
  function showModal(title, text) {
    var back = dlg.querySelector("#rwStoreModal");
    back.querySelector(".rw-modal").innerHTML = "<h3>" + esc(title) + "</h3><p>" + esc(text) + '</p><div class="acts"><button type="button" class="btn btn-primary" data-modal-close>Got it</button></div>';
    back.hidden = false;
    back.querySelector("[data-modal-close]").focus();
  }
  function closeMenus() {
    cartMenu.hidden = true;
    moreMenu.hidden = true;
    dlg.querySelector("#rwStoreCart").setAttribute("aria-expanded", "false");
    var mb = dlg.querySelector("#rwMoreBtn");
    if (mb) mb.setAttribute("aria-expanded", "false");
  }

  // ---------- data ----------
  function loadCatalog(fresh) {
    return fetch("/api/store" + (fresh ? "?fresh=1&force=1" : ""), { cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (d && d.ok && Array.isArray(d.roms)) { state.roms = d.roms.filter(Boolean); state.source = d.source; state.loaded = true; }
        else if (!state.loaded) { state.loadError = true; }
        return d;
      })
      .catch(function () { if (!state.loaded) state.loadError = true; return null; });
  }
  function loadOs(check) {
    return fetch("/api/surface/update-status" + (check ? "?check=1" : ""), { cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(function (j) { if (j) state.os = j; return j; })
      .catch(function () { return null; });
  }

  // ---------- pieces ----------
  function ctaFor(rom, where) {
    var busy = state.busy[rom.id];
    if (busy) return '<button type="button" class="btn btn-open" disabled>' + esc(busy) + "</button>";
    if (!isInstalled(rom)) return '<button type="button" class="btn btn-primary" data-act="get" data-id="' + esc(rom.id) + '">Get</button>';
    if (hasUpdate(rom)) return '<button type="button" class="btn btn-update" data-act="update" data-id="' + esc(rom.id) + '">Update</button>';
    return '<button type="button" class="btn btn-open" data-act="open" data-id="' + esc(rom.id) + '">Open</button>';
  }
  function cardHtml(rom) {
    return '<div class="rom-card" role="link" tabindex="0" data-product="' + esc(rom.id) + '">' +
      '<span class="cart">' + iconImg(rom, nameOf(rom) + " cartridge") + "</span>" +
      '<div class="meta"><div class="rom-name"><b>' + esc(nameOf(rom)) + "</b><span>" + esc(shelfOf(rom)) + "</span></div>" +
      '<div class="rom-pitch">' + esc(pitchOf(rom)) + "</div></div>" +
      ctaFor(rom) + "</div>";
  }
  function matches(rom) {
    var q = state.query.trim().toLowerCase();
    if (!q) return true;
    return (nameOf(rom) + " " + pitchOf(rom) + " " + shelfOf(rom) + " " + (rom.title || "")).toLowerCase().indexOf(q) >= 0;
  }

  function featuredRom(list) {
    var published = list.filter(function (r) {
      return r && r.id && r.latest && r.visibility === "public" &&
        (r.download_url || r.asset_path) && r.published !== false;
    });
    if (!published.length) return null;
    for (var i = 0; i < published.length; i++) {
      if (published[i].id === state.featured) return published[i];
    }
    var choices = published.filter(function (r) { return r.id !== state.previousFeatured; });
    if (!choices.length) choices = published;
    var chosen = choices[Math.floor(Math.random() * choices.length)];
    state.featured = chosen.id;
    return chosen;
  }
  function heroArt(rom) {
    var c = copyOf(rom);
    if (c.shots) return '<img class="a1" src="assets/store/spot-' + tone() + '-wide.png" alt="' + esc(nameOf(rom)) + ' window" />';
    return '<div class="preview-card">' + iconImg(rom) + "<b>" + esc(nameOf(rom)) + "</b><span>" + esc(pitchOf(rom)) + "</span></div>";
  }
  function heroCta(rom) {
    var busy = state.busy[rom.id];
    if (busy) return '<button type="button" class="btn btn-primary" disabled>' + esc(busy) + "</button>";
    if (!isInstalled(rom)) return '<button type="button" class="btn btn-primary" data-act="get" data-id="' + esc(rom.id) + '">Get</button>';
    if (hasUpdate(rom)) return '<button type="button" class="btn btn-primary" data-act="update" data-id="' + esc(rom.id) + '">Update</button>';
    return '<button type="button" class="btn btn-primary" data-act="open" data-id="' + esc(rom.id) + '">Open</button>';
  }

  function renderDiscover() {
    var searching = !!state.query.trim();
    var pool = state.roms.filter(matches).filter(function (r) { return state.shelf === "All" || shelfOf(r) === state.shelf; });
    var html = '<section class="view view-discover">' +
      '<div class="page-head"><div><div class="eyebrow">Rosewood Store</div>' +
      '<h1 class="page-title">' + (searching ? "Search" : "Discover") + "</h1>" +
      '<p class="page-sub">' + (searching ? esc(pool.length + (pool.length === 1 ? " ROM matches “" : " ROMs match “") + state.query.trim() + "”") : "Small, beautiful tools for your desk.") + "</p></div></div>" +
      '<div class="pills" role="tablist">' + ["All"].concat(SHELVES).map(function (s) {
        return '<button type="button" class="pill' + (s === state.shelf ? " is-active" : "") + '" data-shelf="' + esc(s) + '" role="tab" aria-selected="' + (s === state.shelf) + '">' + esc(s) + "</button>";
      }).join("") + "</div>";
    if (!state.loaded) {
      html += '<div class="empty">' + (state.loadError ? "The Store can't be reached right now. Please try again in a moment." : "Opening the Store…") + "</div></section>";
      return html;
    }
    var feat = (!searching && state.shelf === "All") ? featuredRom(state.roms) : null;
    if (feat) {
      html += '<div class="hero"><div class="hero-copy"><div class="hero-kicker"><span class="cart">' + iconImg(feat, nameOf(feat) + " cartridge") + "</span>" +
        '<span class="eyebrow">Featured · ' + esc(shelfOf(feat)) + "</span></div>" +
        "<h2>" + esc(nameOf(feat)) + "</h2><p>" + esc(pitchOf(feat)).replace(" with synced lyrics", "<br />with synced lyrics") + "</p>" +
        '<div class="hero-actions">' + heroCta(feat) + '<button type="button" class="hero-link" data-product="' + esc(feat.id) + '">' + (hasUpdate(feat) ? "See what’s new →" : "See details →") + "</button></div></div>" +
        '<div class="hero-art">' + heroArt(feat) + "</div></div>";
    }
    var grid = pool.filter(function (r) { return !feat || r.id !== feat.id; });
    html += '<div class="sec-head"><h3>' + (feat ? "The collection" : (state.shelf === "All" ? "All ROMs" : esc(state.shelf))) + "</h3><span>" + pool.length + (pool.length === 1 ? " ROM" : " ROMs") + "</span></div>";
    if (!grid.length) html += '<div class="empty">' + (searching ? "No ROMs match your search." : "No ROMs here yet.") + '</div>';
    else html += '<div class="grid">' + grid.map(cardHtml).join("") + "</div>";
    html += "</section>";
    return html;
  }

  function renderInstalled() {
    var list = installedRoms().filter(matches).sort(byShelf);
    var html = '<section class="view view-installed" style="display:flex">' +
      '<div class="page-head"><div><div class="eyebrow">Rosewood Store</div><h1 class="page-title">Installed</h1>' +
      '<p class="page-sub">' + (list.length === 1 ? "1 ROM on this desk." : list.length + " ROMs on this desk.") + "</p></div></div>";
    if (!list.length) html += '<div class="empty">' + (state.query.trim() ? "No installed ROMs match your search." : "Nothing installed yet. Visit Discover to find something lovely.") + "</div>";
    else html += '<div class="installed-list">' + list.map(function (rom) {
      var linked = rom.status === "linked" || rom.desk === "link";
      var ver = rom.installed_version && semver(rom.installed_version) ? '<span class="ver">' + esc(String(rom.installed_version).replace(/^v/, "")) + "</span>" : "";
      var acts = "";
      if (state.busy[rom.id]) acts += '<button type="button" class="btn btn-open" disabled>' + esc(state.busy[rom.id]) + "</button>";
      else if (hasUpdate(rom)) acts += '<button type="button" class="btn btn-update" data-act="update" data-id="' + esc(rom.id) + '">Update</button>';
      acts += '<button type="button" class="btn btn-open" data-act="open" data-id="' + esc(rom.id) + '">Open</button>';
      return '<div class="inst-row" role="link" tabindex="0" data-product="' + esc(rom.id) + '"><span class="cart">' + iconImg(rom) + "</span>" +
        '<div class="meta"><div class="rom-name"><b>' + esc(nameOf(rom)) + "</b><span>" + esc(shelfOf(rom)) + (linked ? " · Linked folder" : "") + "</span>" + ver + "</div>" +
        '<div class="rom-pitch">' + esc(pitchOf(rom)) + "</div></div>" +
        '<div class="inst-actions">' + acts + "</div></div>";
    }).join("") + "</div>";
    return html + "</section>";
  }

  function galleryHtml(rom) {
    var c = copyOf(rom);
    var shots = [];
    if (c.shots) shots = c.shots.map(function (s) { return { src: "assets/store/spot-" + tone() + "-" + s[0] + ".png", cap: s[1] }; });
    else if (Array.isArray(rom.screenshots)) shots = rom.screenshots.filter(function (s) { return /^(assets\/|\/assets\/)/.test(s); }).map(function (s) { return { src: s, cap: "" }; });
    if (!shots.length) {
      return '<div class="gallery is-preview"><figure class="shot"><div class="frame"><div class="preview-card">' + iconImg(rom) + "<b>" + esc(nameOf(rom)) + "</b><span>" + esc(pitchOf(rom)) + "</span></div></div></figure></div>";
    }
    return '<div class="gallery"' + (shots.length !== 3 ? ' style="grid-template-columns:repeat(' + shots.length + ',1fr)"' : "") + ">" + shots.map(function (s) {
      return '<figure class="shot"><div class="frame"><img src="' + esc(s.src) + '" alt="' + esc(s.cap || nameOf(rom)) + '" onerror="this.parentNode.innerHTML=\'\'" /></div>' + (s.cap ? "<figcaption>" + esc(s.cap) + "</figcaption>" : "") + "</figure>";
    }).join("") + "</div>";
  }

  function renderProduct() {
    var rom = findRom(state.product);
    if (!rom) { state.view = "discover"; return renderDiscover(); }
    var from = state.productFrom === "installed" ? "Installed" : state.productFrom === "updates" ? "Updates" : "Discover";
    var inst = isInstalled(rom), upd = hasUpdate(rom);
    var st = !inst ? "Available" : upd ? "Update available" : (rom.status === "linked" || rom.desk === "link") ? "Linked folder" : "Installed";
    var busy = state.busy[rom.id];
    var cta = "";
    if (busy) cta = '<button type="button" class="btn btn-primary btn-lg" disabled>' + esc(busy) + "</button>";
    else if (!inst) cta = '<button type="button" class="btn btn-primary btn-lg" data-act="get" data-id="' + esc(rom.id) + '">Get</button>';
    else if (upd) cta = '<button type="button" class="btn btn-primary btn-lg" data-act="update" data-id="' + esc(rom.id) + '">Update</button><button type="button" class="btn btn-open btn-lg" data-act="open" data-id="' + esc(rom.id) + '">Open</button>';
    else cta = '<button type="button" class="btn btn-primary btn-lg" data-act="open" data-id="' + esc(rom.id) + '">Open</button>';
    var desk = rom.desk || (inst ? "managed" : "");
    var canRemove = inst && rom.id !== "cc.srf" && (desk === "managed" || desk === "shelf" || desk === "link" || !rom.desk);
    if (canRemove) cta += '<button type="button" class="icon-btn lg" id="rwMoreBtn" aria-label="More" aria-haspopup="menu" aria-expanded="false">' + svg("more") + "</button>";
    var hl = highlightsOf(rom);
    var ver = String(rom.latest || "").replace(/^v/, "");
    return '<section class="view view-product">' +
      '<div class="crumb"><button type="button" data-back>' + svg("back") + "<b>" + from + "</b></button><span>/</span><span>" + esc(shelfOf(rom)) + "</span></div>" +
      '<div class="prod-hero"><span class="cart">' + iconImg(rom, nameOf(rom) + " cartridge") + "</span>" +
      '<div><h1>' + esc(nameOf(rom)) + '</h1><div class="tag">' + esc(pitchOf(rom)) + "</div>" +
      '<div class="prod-meta"><span>' + esc(shelfOf(rom)) + '</span><span class="sep">·</span><span class="mono">Version ' + esc(ver) + '</span><span class="sep">·</span><span class="state">' + st + "</span></div></div>" +
      '<div class="prod-cta">' + cta + "</div></div>" +
      galleryHtml(rom) +
      '<div class="prod-cols"><div class="about"><div class="col-title">About this ROM</div><p>' + esc(aboutOf(rom)) + "</p>" +
      (hl.length ? '<ul class="hl">' + hl.map(function (h) { return "<li>" + svg("check") + "<span>" + esc(h) + "</span></li>"; }).join("") + "</ul>" : "") + "</div>" +
      '<div class="whatsnew"><div class="col-title">What’s new ' + (ver ? '<span class="mono">Version ' + esc(ver) + "</span>" : "") + "</div>" +
      '<ul class="notes">' + notesOf(rom).map(function (n) { return "<li>" + esc(n) + "</li>"; }).join("") + "</ul></div></div>" +
      "</section>";
  }

  function osCardHtml() {
    var s = osStatus();
    if (!osReady()) return "";
    var paused = osPaused() && !state.pausedDismissed;
    var head = '<div class="os-emblem"><img src="assets/surface_128.png" alt="" /></div>';
    if (osPaused()) {
      return '<div class="os-card is-paused"><div class="os-emblem"><img src="assets/surface_128.png" alt="" /></div>' +
        "<div><h2>Rosewood OS <small>A new system update is ready</small></h2>" +
        '<ul class="os-list"><li>A refreshed Store, with clear pages for every ROM.</li><li>Smoother cartridge updates and general desk polish.</li></ul></div>' +
        (paused ? '<div class="paused-inline"><span class="pi">' + svg("pause") + "</span>" +
          "<div><b>Paused — you have custom tweaks saved locally.</b><p>Back them up before updating so nothing is overwritten.</p></div>" +
          '<div class="acts"><button type="button" class="btn btn-open" data-act="backup">Back up first</button><button type="button" class="btn-ghost" data-act="paused-later">Not now</button></div></div>'
          : '<div class="paused-inline"><span class="pi">' + svg("pause") + '</span><div><b>Paused — you have custom tweaks saved locally.</b><p>Back them up before updating so nothing is overwritten.</p></div><div class="acts"><button type="button" class="btn btn-open" data-act="backup">Back up first</button></div></div>') +
        "</div>";
    }
    return '<div class="os-card">' + head +
      "<div><h2>Rosewood OS <small>A new system update is ready</small></h2>" +
      '<ul class="os-list"><li>A refreshed Store, with clear pages for every ROM.</li><li>Smoother cartridge updates and general desk polish.</li></ul></div>' +
      '<div class="os-actions"><button type="button" class="btn btn-primary btn-lg" data-act="os-update"' + (state.osBusy ? " disabled" : "") + ">" + (state.osBusy ? "Updating…" : "Update &amp; restart") + "</button>" +
      "<small>Your ROMs and files stay as they are.</small></div></div>";
  }

  function renderUpdates() {
    var pend = pendingRoms();
    var current = installedRoms().filter(function (r) { return !hasUpdate(r); }).sort(byShelf);
    var osN = osReady() ? 1 : 0;
    var total = pend.length + osN;
    var parts = [];
    if (pend.length) parts.push(pend.length + (pend.length === 1 ? " ROM update" : " ROM updates"));
    if (osN) parts.push("Rosewood OS update ready");
    var sub = total ? parts.join(" · ") : "Everything is up to date";
    var html = '<section class="view view-updates"><div class="page-head"><div><div class="eyebrow">Rosewood Store</div><h1 class="page-title">Updates</h1>' +
      '<p class="page-sub">' + esc(sub) + "</p></div>" +
      '<div style="display:flex;align-items:center;gap:6px">' + (state.checkedNote ? '<span class="checked-note">' + esc(state.checkedNote) + "</span>" : "") +
      '<button type="button" class="btn-ghost" data-act="check"' + (state.checking ? " disabled" : "") + ">" + svg("again", "ic-16") + (state.checking ? "Checking…" : "Check again") + "</button>" +
      (total >= 2 ? '<button type="button" class="btn btn-primary" data-act="update-all"' + (state.allBusy ? " disabled" : "") + ">" + (state.allBusy ? "Updating…" : "Update all") + "</button>" : "") +
      "</div></div>";
    if (state.allProgress) html += '<p class="progress-line" style="margin-top:10px">' + esc(state.allProgress) + "</p>";
    html += osCardHtml();
    if (pend.length) {
      html += '<div class="sec-head"><h3>ROM updates</h3><span>' + pend.length + " ready</span></div><div class=\"upd-list\">" + pend.map(function (rom) {
        var open = !!state.expanded[rom.id];
        var from = rom.installed_version && semver(rom.installed_version) ? esc(String(rom.installed_version).replace(/^v/, "")) + " <span>→</span> " : "";
        return '<div class="upd-row' + (open ? " is-open" : "") + '"><span class="cart">' + iconImg(rom) + "</span><div>" +
          '<div class="upd-title"><b>' + esc(nameOf(rom)) + '</b><span class="ver">' + from + '<span class="to">' + esc(String(rom.latest || "").replace(/^v/, "")) + "</span></span></div>" +
          '<div class="upd-sum">' + esc(summaryOf(rom)) + '<button type="button" data-notes="' + esc(rom.id) + '" aria-expanded="' + open + '">' + (open ? "Hide notes" : "Release notes") + "</button></div>" +
          (open ? '<ul class="notes relnotes">' + notesOf(rom).map(function (n) { return "<li>" + esc(n) + "</li>"; }).join("") + "</ul>" : "") +
          '</div><div class="upd-actions">' + (state.busy[rom.id] ? '<button type="button" class="btn btn-update" disabled>' + esc(state.busy[rom.id]) + "</button>" : '<button type="button" class="btn btn-update" data-act="update" data-id="' + esc(rom.id) + '">Update</button>') + "</div></div>";
      }).join("") + "</div>";
    }
    if (current.length) {
      html += '<div class="current"><div class="sec-head" style="margin-top:0"><h3>Up to date</h3><span>' + current.length + (current.length === 1 ? " ROM" : " ROMs") + "</span></div>" +
        '<div class="current-list">' + current.map(function (rom) {
          var v = rom.installed_version && semver(rom.installed_version) ? esc(String(rom.installed_version).replace(/^v/, "")) : "";
          return '<div class="cur" role="link" tabindex="0" data-product="' + esc(rom.id) + '">' + iconImg(rom) + "<b>" + esc(nameOf(rom)) + '</b><span class="ver">' + v + '</span><span class="ok">' + svg("check") + "Up to date</span></div>";
        }).join("") + "</div></div>";
    }
    if (!total && !current.length && state.loaded) html += '<div class="empty">Nothing installed yet.</div>';
    return html + "</section>";
  }

  function render() {
    closeMenus();
    win.setAttribute("data-view", state.view);
    var nav = state.view === "product" ? state.productFrom : state.view;
    dlg.querySelectorAll(".nav-item").forEach(function (b) { b.classList.toggle("is-active", b.getAttribute("data-nav") === nav); });
    var inst = installedRoms().length;
    dlg.querySelector("#rwInstalledCount").textContent = String(inst);
    var badge = dlg.querySelector("#rwUpdatesBadge");
    var n = badgeCount();
    badge.hidden = n === 0;
    badge.textContent = n ? String(n) : "";
    var osEl = dlg.querySelector("#rwOsState");
    if (osReady()) osEl.innerHTML = '<i class="dot"></i>Update ready';
    else if (state.os) osEl.innerHTML = '<i class="dot ok"></i>Up to date';
    else osEl.innerHTML = "";
    var html = state.view === "installed" ? renderInstalled() : state.view === "updates" ? renderUpdates() : state.view === "product" ? renderProduct() : renderDiscover();
    canvas.innerHTML = html;
    var portWarnings = state.portWarnings || {};
    var warningIds = Object.keys(portWarnings);
    if (warningIds.length) {
      var notices = document.createElement("div");
      notices.className = "rw-port-warnings";
      warningIds.forEach(function (id) {
        var row = document.createElement("div");
        row.className = "srf-port-warning";
        row.setAttribute("role", "alert");
        var text = document.createElement("span");
        text.textContent = portWarnings[id];
        var dismiss = document.createElement("button");
        dismiss.type = "button";
        dismiss.textContent = "Dismiss";
        dismiss.addEventListener("click", function () { delete portWarnings[id]; render(); });
        row.appendChild(text); row.appendChild(dismiss);
        notices.appendChild(row);
      });
      canvas.insertBefore(notices, canvas.firstChild);
    }
    paintDockBadge();
  }

  // ---------- actions ----------
  function refreshTiles() { if (typeof host.refreshTiles === "function") return host.refreshTiles(); return Promise.resolve(); }

  function installRom(rom, quiet) {
    var updating = hasUpdate(rom) || isInstalled(rom);
    state.busy[rom.id] = updating ? "Updating…" : "Getting…";
    render();
    return fetch("/api/store/install", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: rom.id }) })
      .then(function (r) { return r.json().catch(function () { return { ok: false }; }); })
      .then(function (res) {
        delete state.busy[rom.id];
        if (res && res.ok) {
          state.portWarnings = state.portWarnings || {};
          if (res.warning) state.portWarnings[rom.id] = res.warning;
          else delete state.portWarnings[rom.id];
          if (!quiet) toast(nameOf(rom) + (res.action === "update" || updating ? " updated." : " installed."));
          return refreshTiles().then(function () { return loadCatalog(false); }).then(function () { render(); return true; });
        }
        if (!quiet) toast("Couldn’t " + (updating ? "update " : "install ") + nameOf(rom) + " right now. Please try again in a moment.", true);
        render();
        return false;
      })
      .catch(function () {
        delete state.busy[rom.id];
        if (!quiet) toast("Couldn’t " + (updating ? "update " : "install ") + nameOf(rom) + " right now. Please try again in a moment.", true);
        render();
        return false;
      });
  }

  function openRomById(rom) {
    if (dlg.open) dlg.close();
    if (typeof host.openRom === "function") host.openRom(rom.tile_id || rom.id);
  }

  function applyOs(quiet) {
    state.osBusy = true;
    render();
    return fetch("/api/surface/update-apply", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" })
      .then(function (r) { return r.json().catch(function () { return { ok: false }; }); })
      .then(function (j) {
        state.osBusy = false;
        if (!j || !j.ok) {
          if (j && (j.status === "dirty" || j.status === "diverged")) {
            state.os = Object.assign({}, state.os || {}, { status: j.status });
            state.pausedDismissed = false;
          } else if (!quiet) toast("Couldn’t update Rosewood OS right now. Please try again in a moment.", true);
          render();
          return false;
        }
        state.osApplyResult = j;
        return !!(j.changed || j.restart_required);
      })
      .catch(function () { state.osBusy = false; if (!quiet) toast("Couldn’t update Rosewood OS right now. Please try again in a moment.", true); render(); return false; });
  }

  function restartDesk() {
    window.RosewoodRestart.applied(state.osApplyResult);
  }

  var allApproved = false;
  function updateAll() {
    if (state.allBusy) return;
    if (!allApproved && osReady() && !osPaused()) {
      window.RosewoodRestart.beforeUpdate().then(function (go) {
        if (!go) return;
        allApproved = true;
        try { updateAll(); } finally { allApproved = false; }
      });
      return;
    }
    state.allBusy = true;
    var list = pendingRoms();
    var i = 0, failed = 0;
    function next() {
      if (i >= list.length) return Promise.resolve();
      var rom = list[i++];
      state.allProgress = "Updating " + nameOf(rom) + " (" + i + " of " + list.length + ")…";
      render();
      return installRom(rom, true).then(function (ok) { if (!ok) failed++; return next(); });
    }
    render();
    next().then(function () {
      if (osReady() && !osPaused()) {
        state.allProgress = "Updating Rosewood OS…";
        render();
        return applyOs(true).then(function (changed) { return changed; });
      }
      return false;
    }).then(function (osChanged) {
      state.allBusy = false;
      state.allProgress = "";
      if (failed) toast(failed === 1 ? "One ROM couldn’t be updated right now." : failed + " ROMs couldn’t be updated right now.", true);
      else if (!osChanged) toast("Everything is up to date.");
      render();
      if (osChanged) restartDesk();
    });
  }

  function checkAgain() {
    if (state.checking) return;
    state.checking = true;
    state.checkedNote = "";
    render();
    Promise.all([loadCatalog(true), loadOs(true)]).then(function () {
      state.checking = false;
      state.checkedNote = "Checked just now";
      render();
      setTimeout(function () { state.checkedNote = ""; if (dlg.open) render(); }, 3000);
    });
  }

  function openProduct(id) {
    if (state.view !== "product") state.productFrom = state.view;
    state.product = id;
    state.view = "product";
    render();
  }

  function setView(v) {
    state.view = v;
    if (v !== "discover") { /* keep query for installed */ }
    render();
  }

  // ---------- events ----------
  dlg.addEventListener("click", function (e) {
    var t = e.target;
    if (t.closest("[data-modal-close]") || t === dlg.querySelector("#rwStoreModal")) { dlg.querySelector("#rwStoreModal").hidden = true; return; }

    var wb = t.closest("[data-win]");
    if (wb) {
      var w = wb.getAttribute("data-win");
      if (w === "max") { win.classList.toggle("is-max"); dlg.classList.toggle("is-max", win.classList.contains("is-max")); }
      else dlg.close();
      return;
    }
    var cart = t.closest("#rwStoreCart");
    if (cart) {
      var wasOpen = !cartMenu.hidden;
      closeMenus();
      if (!wasOpen) {
        cartMenu.innerHTML =
          '<button type="button" role="menuitem" data-cart="rom">' + svg("file") + "<span>Install a ROM from a file…</span></button>" +
          '<button type="button" role="menuitem" data-cart="dev">' + svg("folder") + "<span>Link a local folder…</span></button>";
        cartMenu.style.left = "12px";
        cartMenu.style.top = "44px";
        cartMenu.hidden = false;
        cart.setAttribute("aria-expanded", "true");
      }
      return;
    }
    var cartAct = t.closest("[data-cart]");
    if (cartAct) {
      closeMenus();
      var kind = cartAct.getAttribute("data-cart");
      dlg.close();
      var p = kind === "rom" ? (host.installFile && host.installFile()) : (host.linkFolder && host.linkFolder());
      Promise.resolve(p).then(function () { loadCatalog(false).then(render); });
      return;
    }
    var more = t.closest("#rwMoreBtn");
    if (more) {
      var open = !moreMenu.hidden;
      closeMenus();
      if (!open) {
        var rom = findRom(state.product);
        var link = rom && (rom.status === "linked" || rom.desk === "link");
        moreMenu.innerHTML = '<button type="button" role="menuitem" data-act="uninstall" data-id="' + esc(rom.id) + '">' + svg(link ? "folder" : "trash") + "<span>" + (link ? "Remove link" : "Uninstall") + "</span></button>";
        var wr = win.getBoundingClientRect(), mr = more.getBoundingClientRect();
        moreMenu.hidden = false;
        moreMenu.style.top = (mr.bottom - wr.top + 6) + "px";
        moreMenu.style.left = Math.max(8, mr.right - wr.left - moreMenu.offsetWidth) + "px";
        more.setAttribute("aria-expanded", "true");
      }
      return;
    }
    if (!t.closest(".rw-menu")) closeMenus();

    var nav = t.closest("[data-nav]");
    if (nav) { state.query = ""; searchInput.value = ""; setView(nav.getAttribute("data-nav")); return; }
    var pill = t.closest("[data-shelf]");
    if (pill) { state.shelf = pill.getAttribute("data-shelf"); render(); return; }
    if (t.closest("[data-back]")) { state.view = state.productFrom || "discover"; render(); return; }
    var notes = t.closest("[data-notes]");
    if (notes) { var nid = notes.getAttribute("data-notes"); state.expanded[nid] = !state.expanded[nid]; render(); return; }

    var act = t.closest("[data-act]");
    if (act) {
      e.stopPropagation();
      var a = act.getAttribute("data-act");
      var rom = findRom(act.getAttribute("data-id"));
      if ((a === "get" || a === "update") && rom) { installRom(rom, false); return; }
      if (a === "open" && rom) { openRomById(rom); return; }
      if (a === "uninstall" && rom) {
        closeMenus();
        if (typeof host.askUninstall === "function") host.askUninstall(Object.assign({}, rom, { title: nameOf(rom) }), rom.desk || (rom.status === "linked" ? "link" : "managed"));
        return;
      }
      if (a === "check") { checkAgain(); return; }
      if (a === "update-all") { updateAll(); return; }
      if (a === "os-update") {
        window.RosewoodRestart.beforeUpdate().then(function (go) { return go ? applyOs(false) : false; }).then(function (changed) {
          if (changed) restartDesk();
          else loadOs(false).then(render);
        });
        return;
      }
      if (a === "backup") { showModal("Back up first", "Copy your Rosewood folder somewhere safe, such as an external drive or another folder. Once your tweaks are backed up, the Rosewood OS update can go ahead without overwriting them."); return; }
      if (a === "paused-later") { state.pausedDismissed = true; render(); return; }
    }
    var prod = t.closest("[data-product]");
    if (prod) { openProduct(prod.getAttribute("data-product")); }
  });

  // The same outside-click and Escape handling is used by the Start Menu.
  // Both press and release must land outside, so a drag from inside never closes it.
  window.RosewoodDismiss.register({
    panel: function () { return win; },
    dialog: function () { return dlg; },
    opener: function () { return Array.prototype.slice.call(document.querySelectorAll('[data-act="store"], #storeBtn, #dockStore')); },
    isOpen: function () { return !!dlg.open; },
    close: function (restoreFocus) {
      closeMenus();
      dlg.close();
      if (restoreFocus) {
        var opener = document.getElementById("dockBurger");
        if (opener) opener.focus();
      }
    },
    dismissInside: function () {
      var back = dlg.querySelector("#rwStoreModal");
      if (back && !back.hidden) { back.hidden = true; return true; }
      return false;
    },
    escapeInside: function () {
      if (!cartMenu.hidden || !moreMenu.hidden) { closeMenus(); return true; }
      var back = dlg.querySelector("#rwStoreModal");
      if (back && !back.hidden) { back.hidden = true; return true; }
      return false;
    }
  });

  dlg.addEventListener("keydown", function (e) {
    if (e.key === "Escape") {
      if (!cartMenu.hidden || !moreMenu.hidden) { e.preventDefault(); e.stopPropagation(); closeMenus(); return; }
      var back = dlg.querySelector("#rwStoreModal");
      if (!back.hidden) { e.preventDefault(); e.stopPropagation(); back.hidden = true; return; }
    }
    if ((e.key === "Enter" || e.key === " ") && e.target.matches && e.target.matches("[data-product][tabindex]")) {
      e.preventDefault();
      openProduct(e.target.getAttribute("data-product"));
    }
  });

  searchInput.addEventListener("input", function () {
    state.query = searchInput.value;
    if (state.view === "product" || state.view === "updates") state.view = "discover";
    render();
    searchInput.focus();
  });

  document.addEventListener("dsc:change", function () {
    dlg.querySelectorAll("img[data-store-icon]").forEach(function (im) {
      im.src = "assets/icons/" + tone() + "/" + im.getAttribute("data-store-icon") + "_64.png";
    });
    if (dlg.open) render();
  });

  var uninstallDlg = document.getElementById("uninstallAsk");
  if (uninstallDlg) uninstallDlg.addEventListener("close", function () {
    if (dlg.open) loadCatalog(false).then(function () { if (state.view === "product" && !findRom(state.product)) state.view = "discover"; render(); });
  });

  function open(shelf) {
    if (!dlg.open) {
      state.previousFeatured = state.featured || state.previousFeatured || null;
      state.featured = null;
    }
    var map = { "Catalogs, Media & Skins": "Media & Skins" };
    var s = map[shelf] || shelf;
    state.shelf = (typeof s === "string" && SHELVES.indexOf(s) >= 0) ? s : "All";
    state.view = "discover";
    state.query = "";
    searchInput.value = "";
    state.pausedDismissed = false;
    render();
    if (!dlg.open) dlg.showModal();
    // Live catalog from GitHub on every open, with the bundled index as the offline fallback.
    Promise.all([loadCatalog(true), loadOs(true)]).then(render);
  }

  window.RosewoodStore = { open: open, render: render, state: state };

  // Quiet boot check lights the dock Store badge (ROM updates + a Rosewood OS update).
  Promise.all([loadCatalog(false), loadOs(false)]).then(paintDockBadge);
})();
