# Troubleshooting

## 1. `principal status` reports a broken or stale Python path
If you upgraded Python or deleted a virtual environment that `principal install` originally ran from, hooks and MCP servers will fail to launch.
- **Fix:** Run `principal doctor`, then `principal update` (re-install with `pipx install --force principal-engineer` if the interpreter moved). The installer updates `manifest.json` and all registered hook/MCP paths atomically.

## 2. Windows `python3` alias opens Microsoft Store
`principal-engineer` records `sys.executable` (the exact running Python binary) inside hook and MCP configs rather than relying on `python3` in `PATH`, and invokes scripts directly without shell syntax (`cmd`/`PowerShell`). If you ever see a Store prompt when typing `python` manually, install Python 3.10+ from python.org or disable the App Execution Alias in Windows Settings.

## 3. `principal panel` opens nothing or shows a blank page
The panel is a local web page served on `127.0.0.1`. It opens in an Edge/Chrome/Brave app window if one is installed, otherwise in your default browser.
- Check that a browser is installed and that nothing blocks `127.0.0.1` (some proxies or security tools do).
- A page that loads but shows errors usually means the session token expired: close the window and run `principal panel` again.
- All CLI commands (`install`, `status`, `verify`, `mem`, `handoff`, `repomap`) work without the panel.

## 4. `principal status` shows `SQLite FTS5 unavailable; using LIKE fallback`
If your system's Python/SQLite build omits the FTS5 extension, `MemoryStore` automatically falls back to case-insensitive SQL `LIKE` search. Everything continues working offline with no extra action required.

## 5. `principal status` or `principal verify` reports drift
Drift means a generated skill copy or managed config file was edited by hand after installation.
- **Fix:** Re-run `principal install` (or click **Preview & Apply** in `principal panel`) to restore managed files cleanly, or inspect the diff first with `principal install --dry-run`.

## 6. Antigravity plugin changes not appearing
Antigravity loads plugins from `~/.gemini/config/plugins/principal-engineer/` (or `.agents/plugins/principal-engineer/` in `--scope project`).
- **Fix:** Start a fresh Antigravity session or toggle/reload the plugin in Antigravity's plugin settings after running `principal install`.

## 7. Codex hook trust prompt
Codex requires one-time trust confirmation for local hooks; confirm the prompt in the Codex TUI. The Stop hook is written to `~/.codex/hooks.json`, but a live block has not been verified, so `principal status` labels Codex `Advisory`. For real enforcement run `principal verify --install-git-hook` in the project. Memory and skills work regardless.

## 8. Cleanly reverting everything
Run `principal uninstall`. If both a global and a project install exist it asks you to choose `--scope global`, `--scope project` or `--scope all`. Every original file modified by the installer was backed up once under `~/.principal/backups/` before first edit.

## 9. `principal status` warns about a CLI version
The adapter records the agent version it was tested against. A newer or older agent triggers a warning only; nothing is blocked. If an agent's config layout changed, run `principal install --dry-run` and check the plan before applying.

## 10. Manifest lists files that no longer exist
If you deleted project folders that were installed with `--scope project`, run `principal status --prune` to drop the stale manifest entries.

## 11. Hooks use `_run.py` instead of `python -m principal_engineer`
This means the package is not pip/pipx installed (running from a clone). Hooks then break if the clone moves. Run `pipx install .` or `pip install -e .`, then `principal update`.
