# AGENTS.md

Guidance for coding agents (Codex, Claude Code, Antigravity and others) working on this repository.

## What this is

`principal-engineer` (CLI: `principal`) is an installer + toolkit that makes coding agents (Claude Code, Codex CLI, Antigravity) behave like a disciplined engineer: shared persistent memory, small plan/handoff files, a feasibility gate, and a `verify` check that blocks unverified "done" claims. The repo itself is the product: it writes rules, skills, hooks and MCP registrations into *other* agents' config dirs. Release history is in `CHANGELOG.md`.

## Hard constraints (from CONTRIBUTING.md)

- Python 3.10+ **standard library only**. No third-party runtime deps.
- Cross-platform (Windows/macOS/Linux): use `pathlib`, `encoding="utf-8"`, LF endings. No shell-only syntax, no symlinks.
- Paths with spaces and non-ASCII must work.
- Adapters must record `tested_version` + `doc_verified_date` and label enforcement honestly (`Hook-enforced` vs `Advisory`).
- Borrowed code must be permissively licensed and listed in `docs/licenses.md`.

## Commands

```bash
python -m unittest discover -s tests -v                 # full suite (CI: 3 OS x py3.10/3.12)
python -m unittest tests.test_verify -v                 # one module
python -m unittest tests.test_verify.<Class>.<test> -v  # one test
python tests/evals/run_evals.py list                    # agent-compliance evals (see "Working task list" B6/C9); `run` spends real agent tokens
python scripts/smoke_install.py                         # e2e: temp venv + temp project install/uninstall (also in CI)
python -m principal_engineer.tools.plugin_sync          # regenerate skills/ after editing features/ (a test checks it)
claude plugin validate .                                # validate the Claude plugin manifests
pip install -e .                                        # optional: durable `python -m` hooks; otherwise _run.py launcher is used
principal install --dry-run                             # preview; test installs only in temp dirs / --scope project
principal status | doctor | verify | budgets | panel
```

All code lives in the `principal_engineer/` package (imports are `principal_engineer.<sub>`; `features/` and `config.example.json` are package data and the "repo root" passed to `Installer` is that package dir). Console script `principal` and the root `principal.py` shim both call `tools/cli.py:main`, which resolves a `_Ctx` and dispatches to one `_cmd_<name>` handler per command (`_COMMANDS`). Adapters emit `python -m principal_engineer.…` when a `.dist-info` install exists, else a `_run.py <module>` launcher path (`adapters/base.py:module_launch_args`; a stray `*.egg-info` does not count as installed). Global `--data-dir` / `--project-dir` flags override `~/.principal` and cwd; tests rely on these (and on injected `home_dir`/`env`) to avoid touching real configs. No linter/build step.

## Architecture

**Install pipeline (pure plan → apply).** `adapters/<agent>.py` subclass `BaseAdapter` (`adapters/base.py`) and implement `detect`, `plan_install`, `plan_uninstall`. They do no I/O; they return an `InstallPlan` of `FileOperation`s (`copy_file`, `marked_block`, `json_merge`, `remove_*`) and optional `CommandOperation`s (e.g. `claude mcp add-json`, with a file-op fallback). `tools/installer.py:Installer` applies plans, writes backups + `manifest.json` under the data dir, detects drift, and reverts on uninstall. This split is what makes `--dry-run` free. Register new adapters in `adapters/__init__.py:ALL_ADAPTERS`; see `docs/adding-an-adapter.md`.

**Safe-edit rules** (`tools/file_ops.py`, decision D007): managed content lives inside marked blocks or JSON entries tagged `_managed_by: "principal-engineer"` so user content is preserved on update/uninstall; writes are atomic (temp + `os.replace`); prefer `claude mcp add/remove` over editing `~/.claude.json`; the resolved `sys.executable` is stored and validated by `status`. The manifest stores a hash per owned fragment (D019), so drift ignores user edits outside them, and `update` removes what disabled features installed.

**Content shipped to agents** is in `features/<name>/SKILL.md` (memory, plan-persistence, discipline, feasibility-gate, research) plus `features/core-bootstrap/AGENTS.snippet.md` (always-loaded, ≤350 tokens). `SKILL_FEATURE_MAP` in `adapters/base.py` maps config feature names to skill names; `render_skill_content` fills `{{STRICTNESS_RULE}}` in the feasibility-gate skill from config.

**Runtime pieces invoked by the agents** (not by the user):
- `tools/hook_runner.py`: single hook entry (`--agent --event --data-dir`), normalizes Antigravity camelCase vs Claude/Codex snake_case payloads; one handler per event (`_on_session_start`, `_on_pre_compact`, `_on_post_tool`, `_on_stop`) dispatched from `_EVENT_HANDLERS` through a `_HookCall` dataclass. `Stop` runs `tools/verify.py`. The Codex adapter installs SessionStart, PostToolUse and Stop (PostToolUse is what feeds the 3-file card rule and the command evidence).
- `memory/mcp_server.py` + `memory/store.py`: hand-written stdio MCP server over one SQLite+FTS5 DB (`~/.principal/memory.db`), `project`/`_global` scoping, `memory/secrets.py` refuses secret-looking writes, `memory/core.py` manages the tiny always-loaded `core.md`.
- `research/` (optional, off by default in `config.example.json`): MCP server, TTL cache, providers, SSRF-safe HTML→Markdown reader.
- `tools/verify.py`: four checks `budgets | evidence | patterns | integrity`. `patterns` scans git diff for stubs/TODOs/empty catches; suppress a line with `# principal-ignore`; warn-only unless `verify.patterns_block_stop` is true. `evidence` inspects task-card `## Evidence` sections.
- `tools/budgets.py`, `repomap.py`, `handoff.py`, `trim_run.py`: token/line budget measurement, offline symbol map, overwrite-only `.principal/plan/handoff.md`, trimmed command output.
- `panel/`: local web control panel (D016, supersedes the tkinter design of D009). `panel/server.py` is a stdlib `ThreadingHTTPServer` on 127.0.0.1 (random port, per-session token on every `/api/` call, `Host` check, static assets in `panel/web/`, which must stay in `pyproject.toml` package-data); `panel/app.py` opens it in an Edge/Chrome `--app` window or the default browser. All logic stays in UI-free `panel/controller.py`, tested headless.

**Config.** `Installer.load_config` resolves: `--config` → `<data_dir>/config.json` → repo `config.example.json`. It defines per-agent enabled features, `feasibility_strictness` (`occasionally|usually|always`), token/line `budgets`, `research`, and `verify`. Code-side fallbacks for missing `budgets`/`verify` keys live in `principal_engineer/defaults.py`; feature names come from `SKILL_FEATURE_MAP` (`FEATURE_NAMES`).

## Distribution surfaces

- **Python package** (`pyproject.toml`, console script `principal`) and `install.py` (stdlib bootstrap: pipx or private venv).
- **Claude Code plugin** at the repo root: `.claude-plugin/{plugin,marketplace}.json` (MCP is inline in `plugin.json`; never add a root `.mcp.json`, Claude loads it as a project MCP config), `hooks/hooks.json`, `bin/` launchers, and `skills/` **generated** from `principal_engineer/features/`. A plugin cannot ship CLAUDE.md, so `hook_runner --with-rules` injects the bootstrap rules at SessionStart. Do not combine plugin and `principal install` for Claude.
- **Antigravity**: plugin bundle written to `.agents/plugins/principal-engineer/` (project) or `~/.gemini/config/plugins/` (global). In project scope its rules go into the shared `AGENTS.md` block (`id=core`, owners ref-counted in the manifest) so Codex + Antigravity load them once.
- **Git pre-commit** (`tools/githook.py`, `verify --install-git-hook`): agent-independent enforcement, the backstop for Codex (its Stop hook is live-verified; hooks need one-time user trust).

## Conventions worth knowing

- Never run `install --scope project` inside this repo: it would overwrite tracked files (the installer refuses without `--allow-self-install`). Test installs in temp dirs or a scratch project.
- User-editable JSON is read with `utf-8-sig` (Windows BOMs). `installer.install` also supports `remove_file` cleanup ops; `uninstall` deletes files it created once empty/`{}`.
- Every hook call appends a line to `<data_dir>/hooks.log`; `principal doctor` shows the last ones. Tests that call `hook_runner.main` must patch `sys.stdin` or they hang.
- Stop blocking is capped: `hook_runner` counts consecutive blocks per project in `<data_dir>/stop_blocks.json` and allows the stop after `verify.max_consecutive_blocks` (default 3); reset on a passing Stop or 10 idle minutes. Delete that file before re-running a live block test.
- Live tests: global flags go before the subcommand (`python principal.py --project-dir <dir> install --scope project`); `principal` is not on PATH unless installed, so use `python principal.py` from a checkout. Antigravity refuses to re-add a project whose name it already stored, so use a fresh folder name per run.
- Codex loads project config, MCP and hooks only in trusted projects, and asks to trust hooks again whenever a hook command text changes (`/hooks`).
- Budgets are enforced by `principal verify`, so editing `features/*/SKILL.md`, the bootstrap snippet, or other shipped text can fail the `budgets`/`integrity` checks. Run `principal verify` after changing them.
- After a change: `python -m unittest discover -s tests -v` and `principal verify`.
- Releases: build only from `git archive HEAD` extracted into an empty temp dir, run `twine check`, compare the wheel file list with `git ls-files principal_engineer`, and see CI green before `twine upload`. PyPI versions are immutable.
- Design rationale is logged as short numbered entries in `docs/decisions.md`; add one for architectural changes.
- `.principal/` is gitignored local planning state (cards, handoff), not source.
