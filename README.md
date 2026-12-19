![ROM DECK](header.png)

# ROM DECK

**Early-stage production — runs.**

By Dani and Grok · ALICE_BOX ([alicebox.io](https://alicebox.io), [dani@alicebox.io](mailto:dani@alicebox.io)), shared as part of [me & grok](https://github.com/meandgrok).

ROM DECK is the infinite-desk Pocket ROM Surface, together with its ROM Launcher
and the Deck Host window runtime. The Surface is a large canvas desk: ROMs open
on it as windows that you can move, resize, and arrange, and the desk pans and
zooms around them. The Launcher knows which ROMs are available and starts their
servers, and the Deck Host can open ROMs in their own real windows.

![The ROM DECK Surface with the ROM menu open, showing recent and all ROMs](screenshot.png)

![The ROM Launcher shelf with four ROM carts](screenshot-2.png)

ROM DECK is also where the shared Pocket ROM resources live. Its `.mypi/` folder
holds the libraries that ROMs share (such as the `accounts` helper and the
`colorpick` color picker), and its `skins/` folder holds the `.dsc` skins that
every ROM wears. When ROM DECK sits inside a wider Pocket ROMs tree, it uses the
parent tree's `.mypi/` first; a standalone clone uses its own bundled `.mypi/`.

## Adding ROMs

Drop any [me & grok](https://github.com/meandgrok) ROM repository into the
`roms/` folder at the root of this checkout. Any folder there that contains a
`rom.manifest` is discovered automatically and shows up as a tile on the
Surface and in the Launcher. You can also link a ROM folder that lives
elsewhere from the Launcher's link option in the UI.

The `roms/` folder ships empty.

## Skins

Two skins ship built in: **DEX_DARK** (`cc.dex`) and **DEX_LIGHT** (`cc.dxl`).

More downloadable `.dsc` skin packs live in the companion
**dsc-format** repository. To use one, open the Skins dialog on the Surface and
choose **Install .dsc…**, or choose **Install a theme…** from a ROM's Theme
menu.

## Quick start

Python 3.9 or newer. Everything runs on the Python standard library, so nothing
needs to be installed. Node.js is only needed for the JavaScript tests.

From the repository root:

```
python run-standalone.py
```

This starts the ROM Surface and opens [http://127.0.0.1:43177/](http://127.0.0.1:43177/)
in your browser. Use `python run-standalone.py --no-open` to start it without
opening a browser, and press Ctrl+C to stop it. On Windows, `run.bat` does the
same thing.

Set `SURFACE_PORT` to use a port other than 43177. The server listens on
loopback (`127.0.0.1`) only.

You can also start the Surface server directly:

```
python rom-surface/server.py
```

## Layout

| Path | Role |
|------|------|
| `rom-surface/` | The infinite-desk Surface (server and desk UI) |
| `rom-launcher/` | The ROM Launcher: tiles, seating, linking, and skin serving |
| `shell/` | The Deck Host window runtime |
| `skins/` | Built-in `DEX_DARK` and `DEX_LIGHT` skins, the `.dsc` loader, and spelling |
| `cases/` | `.romfit` case packs for Launcher tiles |
| `.mypi/` | Shared libraries (`accounts`, `colorpick`) for standalone clones |
| `roms/` | Drop folder for ROM repositories |
| `docs/` | Notes on the Deck Host and shipping model |

## Tests

```
PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s rom-surface/tests -p "test_*.py"
PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s rom-launcher/tests -p "test_*.py"
PYTHONDONTWRITEBYTECODE=1 python cases/test_case_styles.py

for f in rom-surface/tests/*.js; do node "$f"; done
```

Some tests skip when optional pieces are not present: the ROM CAT catalog
server, the DATBOX and CAB sources that sit beside ROM DECK in the full tree,
or ROM tiles for the guest allowlist check.
