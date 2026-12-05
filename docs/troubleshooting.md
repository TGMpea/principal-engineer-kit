# Troubleshooting

## 1. `principal status` reports a broken or stale Python path
If you upgraded Python or deleted a virtual environment that `principal install` originally ran from, hooks and MCP servers will fail to launch.
- **Fix:** Run `principal doctor`, then `principal update` (re-install with `pipx install --force principal-engineer` if the interpreter moved). The installer updates `manifest.json` and all registered hook/MCP paths atomically.

## 2. Windows `python3` alias opens Microsoft Store
`principal-engineer` records `sys.executable` (the exact running Python binary) inside hook and MCP configs rather than relying on `python3` in `PATH`, and invokes scripts directly without shell syntax (`cmd`/`PowerShell`). If you ever see a Store prompt when typing `python` manually, install Python 3.10+ from python.org or disable the App Execution Alias in Windows Settings.

## 3. `principal panel` says `tkinter` is unavailable (minimal Linux)
Some minimal Linux distributions split `tkinter` into a separate OS package.
- **Fix (Debian/Ubuntu):** `sudo apt-get install python3-tk`
- **Fix (Fedora):** `sudo dnf install python3-tkinter`
- All CLI commands (`install`, `status`, `verify`, `mem`, `handoff`, `repomap`) still work without `tkinter`.

## 4. `principal status` shows `SQLite FTS5 unavailable; using LIKE fallback`
If your system's Python/SQLite build omits the FTS5 extension, `MemoryStore` automatically falls back to case-insensitive SQL `LIKE` search. Everything continues working offline with no extra action required.

## 5. `principal status` or `principal verify` reports drift
Drift means a generated skill copy or managed config file was edited by hand after installation.
- **Fix:** Re-run `principal install` (or click **Preview & Apply** in `principal panel`) to restore managed files cleanly, or inspect the diff first with `principal install --dry-run`.

## 6. Antigravity plugin changes not appearing
Antigravity loads plugins from `~/.gemini/config/plugins/principal-engineer/` (or `.agents/plugins/principal-engineer/` in `--scope project`).
- **Fix:** Start a fresh Antigravity session or toggle/reload the plugin in Antigravity's plugin settings after running `principal install`.

## 7. Codex hook trust prompt
Modern Codex CLI versions require one-time trust confirmation for local hooks. Confirm the prompt inside Codex TUI when shown; if your Codex setup does not run or block on `Stop` hooks, `principal status` already labels Codex as `Advisory` and memory/skills continue working normally.

## 8. Cleanly reverting everything
Run `principal uninstall` (add `--scope project` if installed at project scope). Every original file modified by the installer was backed up once under `~/.principal/backups/` before first edit.
