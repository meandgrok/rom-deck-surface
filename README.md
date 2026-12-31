<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/meandgrok/meandgrok/main/docs/banner/rosewood-hero-dark.png">
  <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/meandgrok/meandgrok/main/docs/banner/rosewood-hero-light.png">
  <img alt="Rosewood OS: A small, luxurious desk for Pocket ROMs." src="https://raw.githubusercontent.com/meandgrok/meandgrok/main/docs/banner/rosewood-hero-light.png" width="100%">
</picture>

# Rosewood OS

By Dani and Grok · ALICE_BOX ([alicebox.io](https://alicebox.io), [dani@alicebox.io](mailto:dani@alicebox.io)), shared as part of [me & grok](https://github.com/meandgrok).

Rosewood OS is a small, luxurious desktop built with Grok. Its apps and games,
called Pocket ROMs, open as windows on an infinite desk that you can move,
resize, pan, and zoom. The Rosewood Store installs and updates them.

![Rosewood OS with the Start menu, emsVOYNICH, and roseWEB open](docs/screenshots/rosewood-desk.jpg)

![The Rosewood Store featuring clueSTUDIO](docs/screenshots/rosewood-store.jpg)

| ROM | What it does |
| --- | --- |
| [fileCAB](https://github.com/meandgrok/file-cabinet-tool) | Your files, letters and books in one cabinet. |
| [emsVOYNICH](https://github.com/meandgrok/ems-voynich-bench) | A reading bench for the Voynich manuscript and your notes. |
| [clueSTUDIO](https://github.com/meandgrok/investigate-studio) | A studio for point-and-click mysteries and courtroom testimony. |
| [firstCOLONY](https://github.com/meandgrok/first-colony-v2) | Build a tiny colony on Mars. |
| [grokCHAT](https://github.com/meandgrok/grokchat-tool) | Keep Grok open beside every ROM on your desk. |

See the full [me & grok directory](https://github.com/meandgrok) for everything
else, or the [Rosewood OS handbook](https://github.com/meandgrok/rosewood-hig)
to learn how to build a ROM.

Rosewood OS is also where the shared Pocket ROM resources live. Its `.mypi/` folder
holds the libraries that ROMs share (such as the `accounts` helper and the
`colorpick` color picker), and its `skins/` folder holds the `.dsc` skins that
every ROM wears. When Rosewood OS sits inside a wider Pocket ROMs tree, it uses the
parent tree's `.mypi/` first; a standalone clone uses its own bundled `.mypi/`.

## Quick start

Python 3.9 or newer. Everything runs on the Python standard library, so nothing
needs to be installed. Node.js is only needed for the JavaScript tests.

From the repository root:

```
python run-standalone.py
```

This starts Rosewood OS and opens [http://127.0.0.1:43177/](http://127.0.0.1:43177/)
in your browser. Use `python run-standalone.py --no-open` to start it without
opening a browser, and press Ctrl+C to stop it. On Windows, `run.bat` does the
same thing.

Set `SURFACE_PORT` to use a port other than 43177. The server listens on
loopback (`127.0.0.1`) only.

You can also start the Surface server directly:

```
python rom-surface/server.py
```

## Adding ROMs

Drop any [me & grok](https://github.com/meandgrok) ROM repository into the
`roms/` folder at the root of this checkout. Any folder there that contains a
`rom.manifest` is discovered automatically and shows up as a tile on the
Surface and in the Launcher. You can also link a ROM folder that lives
elsewhere from the Launcher's link option in the UI.

The `roms/` folder ships empty.

## Skins

Rosewood OS comes with two skins: **Orbital Obsidian** (dark) and **Solar Alabaster** (light).

More downloadable `.dsc` skin packs live in the companion
**[dsc-format](https://github.com/meandgrok/dsc-format)** repository. To use one, open the Skins dialog on the Surface and
choose **Install .dsc…**, or choose **Install a theme…** from a ROM's Theme
menu.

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
server, the DATBOX and CAB sources that sit beside Rosewood OS in the full tree,
or ROM tiles for the guest allowlist check.
