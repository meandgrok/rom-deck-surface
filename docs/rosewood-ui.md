# Rosewood OS toasts, session log, tooltips and modals

Shared chrome lives in `rom-surface/rom/rosewood-ui.js` and `rosewood-ui.css`.

## Toasts from a ROM

Inside a ROM seated on Rosewood OS:

```js
window.RosewoodToast?.show("Saved", { kind: "success" });
document.dispatchEvent(new CustomEvent("rosewood:toast", { detail: { message: "Saved", kind: "success" } }));
window.RosewoodLog?.add("Opened notes.rosedoc"); // session log only
```

Kinds: `info`, `success`, `warn`, `error`, `busy`. Toasts sit at the top centre of the desk for 3.6 s (5.2 s for warnings and errors).

## Mira Terminal

`~` (or Ctrl+`~` from inside a ROM) and the dock terminal button open and close it. The Session log toggle shows or hides timestamped entries.

## Tooltips and modals

Use `data-tip="..."` instead of `title`. Use `RosewoodModal.confirm`, `.alert` or `.prompt`; each returns a Promise.
