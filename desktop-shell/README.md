# Rosewood OS desktop shell

The official Electron desktop app for Rosewood OS. It opens the Rosewood desk in a real Chromium window with `<webview>` enabled, so **roseWEB** and **grokCHAT** run as native desk windows with live websites inside them.

roseWEB and grokCHAT themselves live in Rosewood (`rom-surface/rom/rosewood-web.js`). They are ordinary desk windows: they appear in the Start Menu, get dock chips, can join window groups, and remember whether they were open, plus their position, size, window scale, interior page zoom and last address, across restarts.

## Run

Linux / macOS:

```bash
./desktop-shell/run.sh
ROSEWOOD_FULLSCREEN=1 ./desktop-shell/run.sh
```

Windows: double-click `desktop-shell\run.bat`.

The first run installs Electron with `npm install`. After that the launcher starts the sibling `../rom-surface` server on the first free port from 43177 and opens it. It never attaches to, restarts, or stops a Rosewood that is already running somewhere else.

To open a Rosewood that is already running instead:

```bash
ROSEWOOD_URL=http://127.0.0.1:8787 ./desktop-shell/run.sh
```

## Options

| Option | Environment | Default |
| --- | --- | --- |
| `--url` | `ROSEWOOD_URL` | none (start `../rom-surface`) |
| `--rosewood-dir` | `ROSEWOOD_DIR` | `../rom-surface` |
| `--port` | `ROSEWOOD_PORT` | first free port from 43177 |
| `--fullscreen` | `ROSEWOOD_FULLSCREEN=1` | windowed |
| `--browser-home` | `ROSEWOOD_BROWSER_HOME` | `https://alicebox.io/` |
| `--grok-url` | `ROSEWOOD_GROK_URL` | `https://grok.com/` |
| `--user-data` | `ROSEWOOD_SHELL_USER_DATA` | `~/.rosewood-shell-profile` |

The profile folder holds the persistent `persist:rosewood` session (cookies and sign-ins for roseWEB and grokCHAT). It lives outside the repository.

**Start Menu → Settings → grokCHAT opens to** saves a per-install opening page. Only `https://grok.com/` addresses are accepted. When saved, this page takes priority over the remembered last page. Without a saved page, grokCHAT remembers its last page and otherwise uses `--grok-url` / `ROSEWOOD_GROK_URL`, falling back to `https://grok.com/`. **Use default** clears the saved page.

Closing grokCHAT hides it and keeps its live page while Rosewood is running. Reopening it shows the same page without reloading, unless the opening-page setting changed. Refresh, zoom, and **Open in your browser** remain available.

## Keyboard and pointer

- **F11** toggles true fullscreen, even while focus is inside a roseWEB or grokCHAT page.
- **Ctrl + scroll** over a roseWEB or grokCHAT window scales only that window. It never zooms the desk or the page inside.
- **Shift + scroll** over a page zooms the Rosewood desk, and **Alt + drag** inside a page pans the desk.
- **Ctrl + / Ctrl - / Ctrl 0** change or reset the interior page zoom of the front roseWEB or grokCHAT window.

## In a plain browser

Without the desktop shell, `<webview>` does not exist. roseWEB and grokCHAT still open as desk windows and keep their place, size and address, and show a card with **Open in your browser**.

## Verify

```bash
cd desktop-shell
npm install
xvfb-run -a node verify/verify.js
```

The verification runs against a scratch copy of Rosewood, writes screenshots and `results.json` to `../rosewood-verify/desktop-shell/`, and prints a pass count.
