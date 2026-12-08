# Changelog

All notable changes to `principal-engineer` will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Fixed
- The panel window no longer comes up unstyled and empty when Edge/Chrome hand the window to an already running instance of the same profile: the server no longer shuts down when the launched browser process exits, only when the page stops sending heartbeats.

### Changed
- The control panel shows the project logo above its title and uses it as the page icon (`/logo.png` is served from `panel/web/`).

## [0.2.9] - 2026-12-08

### Changed
- The repository moved to `thfallentwo/principal-engineer-kit` (GitHub redirects the old `TGMpea` address). Install lines, `git clone`, the marketplace command and the PyPI homepage use the new address; the README has the logo.
- The discipline skill has a new rule: before using a method, class, file or API the prompt names, check that it exists in the code, and if it does not, say so and ask instead of writing code that calls it (a clean Codex eval showed an agent wiring a call to a method that did not exist).

## [0.2.8] - 2026-12-08

### Fixed
- A failed install (for example a settings.json that is not valid JSON) now still saves the manifest, so the files written before the failure stay recorded; an existing backup is never overwritten (a second one is written next to it).
- Drift is measured on the parts principal owns (its marked blocks and JSON entries), so your own edits elsewhere in CLAUDE.md, AGENTS.md, settings.json or config.toml no longer show as drift or fail `verify integrity`. Manifests from 0.2.7 and earlier are upgraded by the next `principal update`.
- Turning a feature off in config and running `principal update` now removes what it installed: its skill files, its MCP blocks and keys, and its `claude mcp` registration. Your own keys stay.
- `principal uninstall` without `--scope` stops and asks for `--scope global`, `project` or `all` when both a global and a project install exist (it used to remove only the scope of the last install). `--scope all` is new.
- File writes follow symlinks (dotfile managers keep their link) and keep the file's permission bits; new files get the normal umask mode instead of 0600.
- On Windows, install refuses a data dir whose path contains `&` or `^` when Codex is enabled: the Codex hook command cannot pass those through `cmd /c`. The hook command itself is unchanged, so nobody has to re-trust Codex hooks.
- The multi-file rule (3+ files edited in one session need a task card) also counts files changed on disk since SessionStart, so files an agent writes with shell commands count too. A live Codex run wrote three files with PowerShell `Set-Content` and Stop did not block, because only edit-tool paths were counted.
- Plugin hooks check that `python3` actually runs before using it, so the Windows Store `python3` alias no longer swallows every hook.
- `principal run -- git diff -- a.py` keeps the inner `--`; hooks.log records the workspace for Antigravity (`workspacePaths`); "My App" and "my-app" get separate core memory files (old files are still read).

### Changed
- Config fallbacks for `budgets` and `verify` live in one place (`principal_engineer/defaults.py`); the panel's feature list comes from the adapters' feature map. `principal handoff --update` is documented as accepted for compatibility (the file is always overwritten).

## [0.2.7] - 2026-12-08

### Security
- Control panel: memory items and file names are HTML-escaped before display (a memory entry written by a prompt-injected agent could run script in the panel and use its token).
- `mem_search` without `project` now searches the current project plus `_global`, not every project.
- Research reader: hosts are resolved and every address must be public; redirects are re-checked; `localhost.`, `*.localhost`, CGNAT and legacy IPv4 forms (`127.1`, `2130706433`) are refused. A DNS answer that changes between check and connect is still not covered (research is off by default).
- Secret filter catches `DB_PASSWORD=...`, `OPENAI_API_KEY=...`, JSON `"password": "..."` and credentials in URLs, and no longer refuses long file paths, URLs or "Password: required".

### Fixed
- MCP servers answer malformed JSON-RPC lines (`[]`, non-object params) with an error instead of exiting, and use UTF-8 stdio on every Python version.
- Hooks decode stdin as UTF-8 (non-ASCII project paths were not found on Python 3.10-3.14 on Windows); the CLI prints UTF-8.
- Stop hook uses the packaged config when `<data_dir>/config.json` is missing (plugin installs), matching `principal verify`; `feasibility_required` was silently off there.
- `verify`: `Status: **done**` and empty Status lines no longer crash the Stop hook; an empty `Goal:` (or `Decision:`) no longer takes its value from the next line; inline `Evidence: TBD` followed by another field fails; a short recorded command (`ls`) no longer "covers" a cited one; untracked new files and non-ASCII file names are scanned; "I didn't find any other callers" no longer counts as an unconfirmed claim.
- Memory search finds non-ASCII words (`über`) and treats `%` and `_` literally; SQLite lock errors no longer raise "generator didn't stop after throw()".
- Research cache keys keep URL case; failed research requests count toward the per-task cap.
- Handoff and budgets tolerate non-UTF-8 files and non-ASCII git paths.
- Claude Code global install removes and re-adds its MCP servers through `claude mcp` (re-adding failed and fell back to editing `~/.claude.json`); with `CLAUDE_CONFIG_DIR` set, the fallback writes that dir's `.claude.json`.
- Uninstall accepts a BOM in JSON files; Codex `config.toml` accepts paths with characters outside the BMP.
- The one-line installers refuse to install unattended without a terminal unless `--yes` or `--dry-run` is given.

### Changed
- Em dashes removed from docs and the control panel.
- `CONTRIBUTING.md` lists every file a new adapter or skill touches; `config.example.json` includes `unconfirmed_message_block`.

### Added
- One-line installers: `install.ps1` (Windows, `irm ... | iex`) and `install.sh` (macOS/Linux, `curl ... | sh`). They find Python 3.10+, install pipx for the user if missing, install or upgrade principal-engineer and run `principal install`, which previews and asks before writing. `PRINCIPAL_INSTALL_ARGS` passes flags (for example `--scope project`).

## [0.2.6] - 2026-12-08

Includes everything in 0.2.5, which was built but never published to PyPI. Codex users upgrading from 0.2.4 or earlier trust the hooks in `/hooks` once more (the hook command changed).

### Fixed
- Windows Codex hook command: curly apostrophes (U+2018..U+201B) in the data dir path are doubled like `'`, because PowerShell treats them as quote marks; the launcher now runs through `cmd.exe /d /c`, so a cmd AutoRun (conda, clink) no longer runs on every hook and cannot corrupt hook output. This changes the hook command once: trust the hooks in Codex `/hooks` again after upgrading.
- The `.cmd` launcher turns off delayed expansion (`!` in a path no longer breaks when it is on in the registry) and restores the console code page it changed to 65001.
- `verify patterns` native-control check: `data-type="date"` is no longer read as `type`; attributes holding `=>` before `type` and inputs split across lines are seen; upper-case `<SELECT>` is caught in `.html`/`.htm`; controls inside HTML and JSX comments are ignored.
- The Codex hook-trust note appears only when a hook command changed, not on any rewrite of `hooks.json`.

### Changed
- `ui-design` skill: custom popovers must start closed, allow one open at a time and close on choice, outside click and Escape (with a note on CSS cascade overrides of `display:none`); the done check now opens and closes every custom control. Found in a demo run where a later `.option-list{display:grid}` kept two listboxes always open.
- `plan_uninstall` no longer takes the unused `data_dir` argument.

## [0.2.5] - 2026-12-08

### Added
- `verify patterns` warns on browser-default form controls in UI markup (HTML, JSX/TSX, Vue, Svelte, Astro): `<select>`, `<datalist>` and `<input type=date|datetime-local|month|week|time|color|range|file>`. Components such as `<Select>` and CSS files are not flagged; a `principal-ignore` comment suppresses a line (for example a hidden native select kept for accessibility).

### Changed
- Codex hooks call a stable launcher (`<data_dir>/bin/codex-hook.cmd` or `codex-hook.sh`) that holds the interpreter path, so `principal update` after a venv move or Python upgrade no longer changes the hook command and Codex does not ask for hook trust again (D018). Upgrading from 0.2.4 changes the command once: trust the hooks in Codex `/hooks` one more time.

## [0.2.4] - 2026-12-07

### Added
- `ui-design` skill (`principal-ui-design`, on by default in `config.example.json`): no em dashes, no purple gradients, no four-point-star/sparkle icons, page margins, buttons kept with their content, custom selects/lists/controls instead of browser defaults.
- `verify patterns` scans HTML, CSS/SCSS, JSX/TSX, Vue, Svelte and Astro diffs for em dashes, purple gradients (hex, hsl, named colors, Tailwind) and sparkle icons. Warn-only unless `verify.patterns_block_stop` is true; suppress a line with a `principal-ignore` comment (`<!-- -->` and `/* */` work too).

## [0.2.3] - 2026-12-07

### Fixed
- Memory search: a query with one word the stored item does not contain (for example `deploy script` against "Deploy with `make ship`...") returned nothing, so an agent in a new chat did not find a saved setup fact. Search now retries with OR terms (still ranked by bm25) when the AND query finds nothing. Found in a live Codex run.

## [0.2.2] - 2026-12-07

### Fixed
- The rules tell agents to run `principal ...`, but the command is not on PATH after a checkout install. The installed rules (and the Claude plugin's SessionStart rules) now carry a one-line, working launcher command when `principal` is not on PATH.

### Changed
- Small tasks (about one file, nothing unconfirmed) no longer need a feasibility note, task card, handoff or memory calls; the project root is the working directory and the setup question is only asked when a path or setup is unknown. In a measured Codex run the same task dropped from 366k to 202k tokens and from 9:05 to 6:29 (single runs, direction only).
- The feasibility-gate skill tells agents to end the turn after asking a question instead of polling (a polling run re-sent the context 22 times).

### Added
- `feasibility.md` may carry `Unverified: <what>`; Stop is blocked until a `Decision:` line records the owner's answer.
- Stop hook reads the agent's final message (`last_assistant_message`, present in Claude Code and Codex Stop payloads). If it says something could not be confirmed and `feasibility.md` has no `Unverified:` line, Stop is blocked until one is added (`Unverified: none` also satisfies it). Heuristic phrase match; turn off with `verify.unconfirmed_message_block: false`.
- Evals: `run_evals.py usage <folder>` reads a Codex session's time and tokens, summaries show a with/without time ratio, and two new scenarios (`small-task-no-ceremony`, `unverified-api-decision`). On Claude Code the second one passes 0/3 with and without the rules: the agent says it could not confirm the API but writes no `Unverified:` line for a one-function task.

## [0.2.1] - 2026-12-07

### Fixed
- Codex: the adapter now also installs a `PostToolUse` hook. Before, only `SessionStart` and `Stop` were installed, so the "three edited files need a task card" rule and the command-evidence check never saw Codex edits. Existing Codex users: run `principal update`, then trust the changed hooks once in Codex (`/hooks` in the CLI; Codex Desktop honors that stored trust).

### Changed
- Internal cleanup with no behavior change: `principal` command handling, hook events and `Installer.install` are split into small functions.
- README: code layout section; claims about the plugin install and pipx path match what was tested.

### Added
- Pull request template.

## [0.2.0] - 2026-12-06

### Changed
- `principal panel` is now a local web UI (stdlib HTTP server on 127.0.0.1, opened in an Edge/Chrome app window or your default browser) instead of a tkinter window. tkinter is no longer needed (D016, supersedes D009).
- Every panel API call, reads included, needs the per-session token, and requests with a foreign `Host` header are rejected.

### Fixed
- The panel's web assets (`panel/web/*`) are now part of the wheel and sdist.
- `web_read` returns the start of the page with a "no passage matched" note when the focus query matches nothing, instead of a near-empty result.
- Empty web searches are no longer cached and carry an explanatory note.

## [0.1.2] - 2026-12-06

### Fixed
- Release 0.1.1 on PyPI was built from a working tree that held unfinished, uncommitted control-panel code (`panel/server.py`, a changed `panel/app.py`, no `web/` assets). 0.1.2 contains the same changes as 0.1.1 minus that code; use 0.1.2 and skip 0.1.1.

## [0.1.1] - 2026-12-06 (yanked: contained unfinished panel code)

### Added
- `verify` checks done-card evidence: cited paths must exist and cited commands must appear in the commands recorded by the `post_tool` hook (warn-only unless `verify.evidence_claims_block`).
- `verify` rejects placeholder values (TBD, n/a, none) in `feasibility.md` goal, riskiest assumption and stop condition.
- Research notes saved with `mem_add(category="research")` must carry source URLs (two domains unless marked `unverified`).
- Stop blocks a session that edited 3 or more files without a task card (`verify.card_required_min_files`, D013).
- Consecutive Stop blocks are capped (`verify.max_consecutive_blocks`, default 3, D012) so agents that never send `stop_hook_active` cannot loop forever.
- `principal install`/`status`/`doctor` warn when Codex hooks need to be trusted again.
- Agent-compliance eval harness in `tests/evals/` (9 scenarios, `run`, `prepare`, `score`).

### Fixed
- Claude Code hook commands are quoted for bash on Windows (they failed with exit 127 before).
- `mem_add` defaults to the current project instead of `_global` (D014).
- Antigravity project-scope install pins the workspace for the memory server (`--project-dir`, D015); Antigravity starts MCP servers outside the workspace.
- Task cards with plain `Status: done` / `Evidence:` lines are no longer skipped.

### Added
- Codex adapter writes `hooks.json` (`Stop` + `SessionStart`); label stays Advisory until a live block is seen.
- `principal status` warns when an installed agent CLI differs from the tested major.minor; `status --prune` drops manifest entries for vanished files.

### Changed
- `verify.feasibility_required` defaults to `true`: an active task card without a filled `feasibility.md` now blocks Stop.
- Code now lives in the installable `principal_engineer/` package (`pyproject.toml`, console script `principal`).
- Hooks and MCP servers register as `python -m principal_engineer.<module>`, so installs survive deleting the clone.

### Fixed
- Codex SessionStart hook emits `hookSpecificOutput` JSON (plain text was rejected by Codex 0.174).
- Handoff: Stop/PreCompact no longer overwrite the agent's Next Step/Traps; corrupt handoff and BOM stdin no longer crash hooks.
- Project-scope install now refuses to run inside the tool's own checkout (`--allow-self-install` overrides).
- `uninstall` removes files it created that become empty (`{}`), restoring the pre-install tree.
- Root `.mcp.json` removed; Claude Code loaded it as a project MCP config and failed on `${CLAUDE_PLUGIN_ROOT}`.

### Added
- `principal verify --install-git-hook` / `--remove-git-hook`: agent-independent git pre-commit enforcement (`evidence`, `patterns`) that also covers Codex.
- Feasibility gate leaves a checkable `.principal/plan/feasibility.md`; `verify` warns when active cards lack it (`verify.feasibility_required` makes it blocking).
- End-to-end tests: Stop hook blocks unverified done claims for Claude Code, Codex and Antigravity; pre-commit hook blocks/permits real commits; memory top-1 recall within the 400-token budget.
- `principal install` previews and asks for confirmation on a terminal (`--yes` skips it).
- `install.py` single-file bootstrap and `scripts/smoke_install.py` end-to-end smoke test (run in CI on all three OSes).
- Claude Code plugin + single-plugin marketplace (`.claude-plugin/` incl. inline `mcpServers`, `hooks/`, `bin/`, generated `skills/`); `claude plugin validate .` passes.
- `principal doctor`: status checks with an actionable fix per problem.

## [0.1.0] - 2026-12-05

### Added (M6 - Polish, Docs & Examples)
- Added [docs/adding-an-adapter.md](docs/adding-an-adapter.md) and [docs/troubleshooting.md](docs/troubleshooting.md).
- Added [examples/](examples/README.md) with a clean customizable config template (`game-engine-config.example.json`).
- Polished `README.md` with full CLI reference, 5-minute quick start, and honest per-agent matrix.
- Sped up the `auto_capture` TTL/max-row pruning test using single-transaction seeding.

### Added (M4 - Native Desktop Control Panel)
- Compact native `tkinter` desktop window (`principal panel`) with zero open ports or web dependencies (`panel/app.py`).
- UI-independent `PanelController` (`panel/controller.py`) for Feature × Agent toggling, 3-level Feasibility Gate selector (`Occasionally`, `Usually [Recommended]`, `Always`), one-click Preview & Apply, memory search/promote/delete, and masked API key management (`secrets.json`).

### Added (M3 - Optional Web Research MCP)
- Canonical `principal-research` skill (`features/research/SKILL.md`, 12 lines).
- Stdlib-only `research/` package: `ResearchCache` (SQLite WAL + 24h SHA-256 cache + ToS-safe metadata-only mode for Brave + per-task request cap), SSRF-safe clean HTML-to-Markdown `reader.py`, keyless DuckDuckGo default + optional Exa/Brave/Tavily `providers.py`, and `principal-research` stdio MCP server (`web_search`, `web_read`).
- Adapter & CLI integration (`principal research <search|read|stats>`).

### Added (M2 - Engineering Discipline, Feasibility Gate & Verify)
- Canonical `principal-discipline` and `principal-feasibility-gate` skills (`<= 40` lines each), with 3-level strictness rendering (`occasionally`, `usually`, `always`).
- Modular `principal verify` CLI (`budgets`, `evidence`, `patterns`, `integrity`) with `# principal-ignore` opt-out and git-diff line scanning.
- `Stop` hook enforcement in `tools/hook_runner.py` with max-retry loop guard (`continuationActive`/`stop_hook_active`) and warn-only default for `patterns`.

### Added (M1 - Installer, Memory MCP & Context Engine)
- Pure-Python stdlib `principal` CLI (`install`, `update`, `status`, `uninstall`, `mem`, `handoff`, `repomap`, `run`, `budgets`).
- Dynamic cross-platform adapters (`antigravity`, `claude-code`, `codex`) with backups, SHA-256 manifest, reference-counted shared paths, and runtime path validation.
- Offline SQLite WAL+FTS5 memory store (`LIKE` fallback, secret refusal, `setup_fact` priority, `auto_capture` 30d/500-row TTL) and 4-tool stdio MCP server.

### Added (M0 - Preflight & Foundation)
- Initial open-source repository skeleton (`LICENSE`, `README.md`, `CONTRIBUTING.md`, `SECURITY.md`, `config.example.json`).
- Cross-platform GitHub Actions CI matrix (Linux, macOS, Windows on Python 3.10 and 3.12).
- Preflight documentation (`docs/preflight-research.md`, `docs/decisions.md`, `docs/licenses.md`, `docs/baseline.md`).
- Preflight environment, Unicode-path, config validation, and personal-path leak guard tests (`tests/test_preflight_env.py`).
