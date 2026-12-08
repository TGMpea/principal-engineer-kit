# Architecture Decisions Log

Each decision is kept short (2–3 lines) with its rationale.

## D001: Single Runtime: Python 3.10+ (Standard Library Only)
**Decision:** Use Python 3.10+ stdlib only (`sqlite3`, `http.server`, `html.parser`, `pathlib`, `json`, `unittest`) with zero third-party packages.
**Reason:** One dependency-free runtime works identically across Windows, macOS, and Linux, avoids `node_modules` bloat, and verified `Python 3.15.2` + `SQLite 3.53.4` with `FTS5` locally.

## D002: Repository, Package, CLI, and Folder Naming + MIT License
**Decision:** Repo & PyPI distribution name `principal-engineer`, CLI `principal`, per-project folder `.principal/` (gitignored), license **MIT**.
**Reason:** `principal` is already taken on PyPI, whereas `principal-engineer` is available and matches the project goal clearly under a maximally permissive license.

## D003: Strictly Three v1 Agents
**Decision:** Support only **Claude Code**, **Codex CLI**, and **Antigravity** in v1 (no generic extra adapters yet).
**Reason:** Keeping v1 focused on the three primary targets prevents adapter sprawl while maintaining clean `BaseAdapter` boundaries for future community contributions.

## D004: Global-First Hybrid Default + Safe Test Order
**Decision:** End-user `principal install` defaults to global setup (one command, zero friction across projects) while project plans/handoffs live in `.principal/`. Development and pre-approval tests run strictly in temp dirs and `--scope project --dry-run` first.
**Reason:** Gives users minimal-click onboarding without risking accidental edits to live global configs during build/test.

## D005: Antigravity Native Plugin Bundle
**Decision:** Package Antigravity rules, skills, hooks, and MCP config as an isolated native plugin (`plugins/principal-engineer/`) rather than merging into user-owned `hooks.json` / `mcp_config.json`.
**Reason:** Built-in Antigravity plugin specs load `rules/AGENTS.md`, `skills/`, `hooks.json`, and `mcp_config.json` from one folder, making uninstall a single clean removal.

## D006: Custom Zero-Dependency SQLite + FTS5 MCP Server
**Decision:** Build our own ~250-line stdio MCP server (`principal_engineer/memory/mcp_server.py`) backed by one `~/.principal/memory.db` with `project`/`_global` tags, 4 tiny tools, secret refusal, and `setup_fact` priority.
**Reason:** Existing OSS memory candidates lack Antigravity verification and Windows guarantees; a tiny stdlib server guarantees 3-OS parity, ~300-token schema overhead, and 30-day/500-row `auto_capture` TTL pruning.

## D007: Safe Config Edits & Runtime Path Staleness Checks
**Decision:** Prefer `claude mcp add`/`remove` over editing `~/.claude.json` directly; for any direct JSON/TOML write, re-read immediately and commit atomically (`temp + os.replace`). Store resolved `sys.executable` and validate it in `principal status`.
**Reason:** Prevents race-condition clobbering on `~/.claude.json` and catches broken/moved Python paths cleanly instead of failing silently in hooks.

## D008: M2 Enforcement Guardrails & Deferred M3 Provider
**Decision:** Feasibility Gate ships with 3 selectable levels (`Occasionally`, `Usually [Recommended]`, `Always`); `patterns` check starts warn-only in M2 `Stop` hooks; M3 web search provider decision is deferred until right before M3; M5 Design Variety is deferred to a post-M4 plan.
**Reason:** Avoids false-positive `Stop` blocks in M2 and keeps M1/M2 100% offline.

## D009: Native Desktop Control Panel via Python `tkinter`
**Decision:** Build the M4 Control Panel as a compact native desktop window (`panel/app.py`) backed by a UI-independent `PanelController` (`panel/controller.py`) instead of a localhost HTTP server.
**Reason:** Eliminates open local ports, browser launches, and CSRF attack surface while staying 100% stdlib and fully testable in headless CI environments.

## D010: Agent-Independent Enforcement via Git Pre-Commit
**Decision:** Ship `principal verify --install-git-hook` (marked block in `.git/hooks/pre-commit`, checks `evidence,patterns`) and make the feasibility note a checkable file (`.principal/plan/feasibility.md`, warn-only unless `verify.feasibility_required`).
**Reason:** Codex has no verified blocking `Stop` hook, so prompt rules alone cannot be enforced there; a git hook enforces the same checks for any agent and is the honest fallback.

## D011: Codex Stop Hook, Blocking Feasibility Default
**Decision:** Codex adapter registers `Stop`/`SessionStart` in `hooks.json` (Codex `hooks` feature is stable). `verify.feasibility_required` now defaults to `true`. Codex stays labeled `Advisory` until a real block is observed live.
**Reason:** Closes the biggest enforcement gap without overclaiming; a warn-only gate was the main reason the feasibility area was capped at 50.

## D012: Consecutive Stop-Block Limit
**Decision:** `hook_runner` counts consecutive Stop blocks per project (`<data_dir>/stop_blocks.json`, reset on pass or after 10 idle minutes). After `verify.max_consecutive_blocks` (default 3) it allows the stop and prints the unresolved errors to stderr.
**Reason:** Live Antigravity test (2026-12-06) blocked correctly but looped forever: Antigravity sends no `stop_hook_active`, and the agent would not edit a card it considered out of scope. Enforcement must not become a hang.

## D013: Multi-File Sessions Need a Card
**Decision:** The `post_tool` hook records which project files each session edits (`<data_dir>/session_edits.json`; file-editing tools only, `.principal/` excluded; reset on a new session, kept across compact/resume). At Stop, `verify.check_session_scope` blocks when `verify.card_required_min_files` (default 3, `0` disables) or more files were edited and there is no task card, and then also requires a filled `feasibility.md` when `feasibility_required` is on.
**Reason:** First Claude Code evals (2026-12-06, 2 pilots) showed 0/4 card creation and 0/4 feasibility notes even with the skills installed: the feasibility check only ran for an existing active card, so nothing checked a session that skipped the card. The rule moves from skill text into code.

## D014: mem_add Defaults to the Current Project
**Decision:** The memory MCP server resolves an omitted `project` to its working-directory name (the same slug the hooks use) instead of `_global`, and the tool schema no longer advertises `_global` as the default. Agents can still pass `_global` explicitly for cross-project facts.
**Reason:** Claude Code evals (2026-12-06, 18 of 20 valid runs passed) failed twice because the agent saved a project-specific fact under `_global`, quoting the schema default. Codex did the same earlier; moving the default into code fixes it for every agent.

## D015: Antigravity Pins the Workspace for the Memory Server
**Decision:** The project-scope Antigravity install adds `--project-dir <workspace>` to the `principal-memory` MCP args; the server names its default project after that folder instead of its own cwd. Global scope is unchanged (no fixed workspace).
**Reason:** Antigravity eval run 1 (2026-12-06) saved both facts through `mem_add`, but under project `principal-engineer`: Antigravity starts MCP servers in a cwd that is not the open workspace, so D014's cwd default pointed at the wrong project. Claude Code and Codex start the server in the workspace and need no change.

## D016: Control Panel Becomes a Local Web UI (supersedes D009)
**Decision:** `principal panel` serves a small web UI from a stdlib HTTP server (`panel/server.py`) and opens it in an Edge/Chrome `--app` window or the default browser. The server binds 127.0.0.1 on a random port, requires a per-session token (header) on every `/api/` call including reads, rejects any `Host` other than 127.0.0.1/localhost with its own port, caps bodies at 2 MiB, guards static paths, and shuts down when the window stops sending heartbeats. `panel/controller.py` remains the only logic layer. `panel/web/*` ships as package data.
**Reason:** The tkinter window (D009) looked dated and needed the OS tkinter package. The cost D009 avoided, an open local port, is accepted with the controls above. Review on 2026-12-06 found that `GET /api/state` and `/api/memory` answered without a token (any local process, or a web page via DNS rebinding, could read the whole memory store); reads now need the token and the Host check was added. Anyone able to open connections to 127.0.0.1 on the same machine can still fetch the page, which embeds the token; this is a single-user developer tool.

## D017: Stop Hook Reads the Final Message for Unconfirmed Claims
**Decision:** The Stop handler passes `last_assistant_message` (normalized as `norm["last_message"]`) to `verify.check_unconfirmed_message`. If it says something could not be confirmed ("could not confirm", "unverified", Turkish equivalents) and `feasibility.md` has no `Unverified:` line, Stop is blocked until the agent adds `Unverified: <what>` (then the existing Decision gate applies) or `Unverified: none`. Config `verify.unconfirmed_message_block` (default true) turns it off.
**Reason:** Eval `unverified-api-decision` was 0/3 with and without the skills: the agent admitted in chat that it could not confirm an API but wrote no note, so the Unverified/Decision gate never ran. Wording changes did not help, so the trigger moved into code. Field confirmed live on Claude Code 2.1.x (2026-12-07 probe: Stop payload carries `last_assistant_message`). Also confirmed live on Codex 0.174.0 (2026-12-07 probe, Stop payload carries `last_assistant_message`). Not yet confirmed for Antigravity: without the field the check is a no-op. Phrase list is a heuristic, so false positives (an honest "I could not run X") cost one extra feasibility line; the 3-block cap still releases the stop.

## D018: Codex Hooks Call a Stable Launcher
**Decision:** Codex `hooks.json` commands call `<data_dir>/bin/codex-hook.cmd` (Windows, through PowerShell `& cmd.exe /d /c '<path>' <event>`, `/d` so the user's cmd AutoRun does not run; `'` and the curly quotes U+2018..U+201B are doubled because PowerShell treats all of them as quotes) or `codex-hook.sh` (`sh '<path>' <event>`). The launcher holds the interpreter path and module arguments, so `principal update` after a venv move or a Python upgrade rewrites only the launcher and leaves the hook command text unchanged. The `.cmd` turns off delayed expansion, sets `chcp 65001` (and restores the previous code page on exit) and doubles `%` so paths with spaces and non-ASCII work; it is written with LF like every managed file (no labels or `goto`, so cmd.exe parses it fine). The launcher is shared by every project that uses the same data dir, so uninstall leaves it in place (the manifest does not count projects; deleting it from one project broke the other projects' hooks, found in review), and the last `install`/`update` decides which interpreter all of those projects' Codex hooks use.
**Reason:** Codex ties hook trust to the exact command text (C7, live-observed on 0.174.0); every changed command silently disables the hooks until the user re-trusts in `/hooks`. Cost: the 0.2.4 to 0.2.5 upgrade changes the command once, so Codex asks for trust one more time; a new data dir still changes it. Exit code and stdout pass through the launcher the same way as the old direct interpreter call (checked under PowerShell). Live-checked 2026-12-08 on Codex 0.174.0: hooks trusted once, `update` run with a different interpreter (a PyPI venv) rewrote only the launcher, hooks.json stayed byte-identical, and Codex ran SessionStart, PostToolUse and Stop again without asking for trust; after switching back, Stop blocked a 3-file session (exit 2).

## D019: Manifest Tracks Owned Fragments; Update Removes Disabled Features
**Decision:** Each manifest file entry stores `fragments`: a hash per part principal owns (`block:<style>:<id>` for a marked block, `json:<section>:<key>` for a JSON key, where `hooks` keys hash only the `_managed_by` entries, `file` for a whole file). Drift means one of those parts changed or vanished; entries without `fragments` (0.2.7 and earlier) fall back to the whole-file hash until the next `update` refreshes them. `install`/`update` also plans the adapter with every feature on and removes what the current config no longer installs: owned skill files (ref-counted), marked blocks, JSON keys, and CLI registrations through the adapter's own uninstall commands, in the same scope only. The manifest is saved in a `finally`, so a failed op leaves earlier writes recorded, and a backup file is never overwritten. A bare `uninstall` raises when both scopes have files only that scope's uninstall touches.
**Reason:** Pre-share review (2026-12-08): a user's own edit to a shared file showed as drift forever and failed `verify integrity`; turning a feature off left its skill and MCP entry behind; a failed install broke ref-counting and a rerun overwrote the pristine backup; global-then-project installs left the global one active after `uninstall`. Deriving disabled-feature cleanup from the adapters' own plans keeps adapters pure (no new adapter method).

