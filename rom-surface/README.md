# ROM Surface Desk · cc.srf

> status: **draft, needs review** · v0 · 2026-10-15

The ROM Launcher (cc.lch), but it opens an infinite desk. Roms open on the
desk as windows at their normal size, in their usual Deck Host chrome.

## Run

```bat
cd rom-deck-surface\rom-surface
run.bat
```

Opens full screen in the Deck Host (desk profile, uses the host's own
`DECK_HOST_FULLSCREEN`). `set SURFACE_FULLSCREEN=0` first for a maximized
window instead. The ROM Launcher can open it too (it is in launches.json
and links.json as `rom-surface`).

Server only (any browser): `python server.py` → http://127.0.0.1:43177/

## v0 (what is here)

- **Strip** across the top with the **IOX OS** chip. The label is one value:
  `config.json` → `os_label`.
- **Infinite canvas**: drag empty space to pan; wheel or pinch zooms toward
  the cursor; a soft grid; **reset view** (or key `0`).
- **Load** menu, using the ROM Launcher's own code (its `server.py` is
  imported, not copied): *Load a .rom cart* (`install_cart`, seats it on
  `%LOCALAPPDATA%\DeckHost\roms`), *Point at a dev folder* (`link_cart`,
  writes links.json), and the **installed roms** list (`merge_tiles`: catalog
  + recipes + seated/linked carts). The Deck Host file pickers are used when
  present; otherwise you type the path.
- **Rom windows**: choosing a rom starts its server quietly if it is cold
  (same recipe / manifest / spawn the launcher uses) and seats its local URL
  in a window at its normal launch size (`rom.manifest` width × height, else
  the Deck Host profile size). Chrome follows the Deck Host caption (36px,
  gem, title, chip). Drag by the title bar, resize from the corner, reload,
  ↗ open in its own window (the launcher's normal launch), close.
  Windows pan and zoom with the canvas.
- **Memory**: window spots, sizes, open/closed and the view live in
  `data/layout.json`; open windows come back on start.
- Styling is `--srf-*` vars in `rom/app.css` (plum strip, cream desk, gold chip).

Port **43177** (43171/43172 are taken by ava-desk / key-desk recipes).

## Not yet (next)

- Closing a window does not stop that rom's server (unstick still lives in the launcher).
- Roms that call `window.pywebview.api` (picker, window size) get no host API inside the desk window.
- Ctrl+wheel over a rom window zooms the rom, not the desk (iframes eat it).
- No snapping, minimizing, desk groups, or saved desks.
- Carts with a `run_script` that does not match the shared shape only open in their own window (↗).
- The IOX OS chip does nothing yet (a menu later?).
- Port is fixed in config.json / rom.manifest / run-in-deck-host.py (keep them in step).

## Files

| | |
|--|--|
| `server.py` | stdlib server; imports `../rom-launcher/prod/launch_sys/server.py` |
| `rom/` | the desk page (`index.html`, `app.css`, `app.js`) |
| `config.json` | `os_label`, `port` |
| `rom.manifest` | cart identity (`cc.srf`) |
| `run.bat`, `run-in-deck-host.py` | Deck Host launch (full screen) |
| `data/layout.json` | window memory (made on first use) |
| `data/launch.log` | quiet rom server starts |
