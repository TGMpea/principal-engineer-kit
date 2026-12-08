<p align="center"><img src="docs/assets/logo-dark.png" width="140" alt="Principal Engineer logo"></p>

https://github.com/user-attachments/assets/f171ac5c-804c-41dd-8923-72ca7a7ef2f8

# Principal Engineer

> Make AI coding agents work like a real engineer: remember decisions across sessions, resume plans without context bloat, verify before claiming done, and check feasibility before burning tokens.

**Status:** `v0.2.9`. Windows, macOS and Linux. Python 3.10+, standard library only.

**In short:** run one install line (below), then use Claude Code, Codex or Antigravity as usual. The agent now writes a short plan before big tasks, stops and asks when something cannot be confirmed, remembers project facts between chats, and is blocked from saying "done" without evidence. Codex users trust the hooks once with `/hooks`.

## Why this exists

- **Stop goldfish memory:** Decisions, setup facts, and pitfalls live in one local SQLite store (`~/.principal/memory.db`) shared across all installed agents, with only a tiny core loaded at startup.
- **Keep context cheap:** Plans split into small task cards plus one overwritten handoff note; hooks and scripts handle saving, repo mapping, and log trimming at near-zero LLM token cost.
- **Prove, don't claim:** A fast `principal verify` check blocks incomplete or unverified "done" claims wherever the agent supports lifecycle hooks. It checks that the evidence a task card cites exists (files, and commands the agent actually ran), that `feasibility.md` holds real values, and that a session editing three or more files has a task card. An API or fact the agent could not confirm goes into `feasibility.md` as `Unverified:`, and Stop stays blocked until a `Decision:` line records your answer. A final message that admits something went unconfirmed without such a line is blocked too.
- **Less generic UI:** a `ui-design` skill bans em dashes, purple gradients and four-point-star "AI" icons, asks for page margins, buttons kept with their content, and custom selects and lists instead of browser defaults (which must start closed and close on choice, outside click and Escape; the agent opens and closes each one before saying done). `principal verify` also warns on em dashes, purple gradients, sparkle icons and browser-default controls in HTML/CSS/JSX/Vue/Svelte diffs (`# principal-ignore` style comments suppress a line).
- **Small tasks stay light:** about one file with nothing unconfirmed needs no card, handoff or memory call.
- **Local-first & offline:** Memory, planning, repo mapping, verification, and the local control panel run 100% offline with zero external Python packages. Web research is optional and disabled by default.

## Supported agents

| Agent | Rules & Skills | Persistent Memory & Research (MCP) | Lifecycle Enforcement | Notes |
| :--- | :--- | :--- | :--- | :--- |
| **Antigravity** | Native plugin bundle (`rules/AGENTS.md` + `skills/`) | Stdio MCP (`mcp_config.json`) | **Hook-enforced** (`Stop`, `SessionStart`, `PostToolUse`) | Isolated plugin install/uninstall |
| **Claude Code** | `~/.claude/CLAUDE.md` + `~/.claude/skills/` | Stdio MCP (`claude mcp add-json` / `~/.claude.json`) | **Hook-enforced** (`Stop`, `SessionStart` post-compact, `PreCompact`, `PostToolUse`) | Re-injects context after compaction |
| **Codex CLI** | `~/.codex/AGENTS.md` + `~/.agents/skills/` | Stdio MCP (`~/.codex/config.toml`) | **Hook-enforced** | `SessionStart`, `PostToolUse`, `Stop` in `~/.codex/hooks.json`; live block verified on 0.174.0. Codex asks you to trust the hooks once (`/hooks`) |

## Install

Requirements: **Python 3.10+**, no third-party packages.

One line. It installs pipx if needed, installs principal-engineer, then `principal install` shows every file it will change and asks before writing. No administrator rights.

Windows (PowerShell):

```powershell
irm https://raw.githubusercontent.com/thfallentwo/principal-engineer-kit/main/install.ps1 | iex
```

macOS / Linux:

```bash
curl -fsSL https://raw.githubusercontent.com/thfallentwo/principal-engineer-kit/main/install.sh | sh
```

For one project instead of globally, set `PRINCIPAL_INSTALL_ARGS="--scope project"` first (PowerShell: `$env:PRINCIPAL_INSTALL_ARGS = "--scope project"`) and run the line inside that project. Read the scripts first if you like: [install.ps1](install.ps1), [install.sh](install.sh).

By hand:

```bash
pipx install principal-engineer   # or: pip install principal-engineer
principal install
```

From a clone instead:

```bash
git clone https://github.com/thfallentwo/principal-engineer-kit && cd principal-engineer-kit
python install.py          # pipx if present, else a private venv in ~/.principal/venv; then runs `principal install`
# or
pipx install .             # then: principal install
# or (development)
pip install -e .           # then: principal install
```

`python install.py -- --scope project` passes flags through to `principal install`. `principal install` previews changes and asks before writing (`--yes` skips the prompt). Without a pip/pipx install, hooks use a `_run.py` launcher pointing at the checkout; `principal doctor` warns about that.

```bash
principal install --dry-run   # preview every file that would be touched
principal install             # global install for all detected agents (or --scope project)
principal status              # per-agent state, drift, FTS5, Python path
principal uninstall           # revert everything (--scope global|project|all)
```

### Claude Code only: plugin install

```text
/plugin marketplace add thfallentwo/principal-engineer-kit
/plugin install principal-engineer@principal-engineer
```

Needs `python` (or `python3`) on PATH. Checked live on Claude Code: rules load at session start, the memory tools register, and the hooks fire and block. Do not combine with `principal install` for Claude Code, or hooks run twice. After editing `features/`, run `python -m principal_engineer.tools.plugin_sync` to refresh `skills/`.

## Commands

| Command | Purpose |
| :--- | :--- |
| `principal install` / `update` | Install or refresh enabled features (`--dry-run`, `--scope global\|project`, `--config`, `-y`) |
| `principal status` | Agent detection, enforcement mode, drift, FTS5, Python path, CLI version warnings vs. tested versions (`--json`) |
| `principal status --prune` | Drop manifest entries whose files no longer exist |
| `principal doctor` | Status plus an actionable fix per problem |
| `principal verify` | Run `budgets`, `evidence`, `patterns`, `integrity` (`--checks`, `--json`) |
| `principal verify --install-git-hook` | Git `pre-commit` hook running `verify`; works with any agent, including Codex (`--remove-git-hook` undoes it) |
| `principal budgets` | Measure token and line-count budgets |
| `principal panel` | Local web control panel on `127.0.0.1` (random port, per-session token, closes when the window closes) |
| `principal uninstall` | Revert generated blocks, skills, hooks, MCP registrations (`--dry-run`, `--scope global|project|all`; asks for a scope when both installs exist) |
| `principal mem <cmd>` | `search`, `add`, `supersede`, `core`, `stats` on the shared memory store |
| `principal handoff` / `repomap` / `run` | Overwrite `.principal/plan/handoff.md`, build a symbol map, run a command with trimmed output |
| `principal research <cmd>` | Optional cached `search` / `read` / `stats` (disabled by default) |

Global flags `--data-dir` and `--project-dir` override `~/.principal` and the working directory.

## Configuration

`~/.principal/config.json` (or `--config`), starting from the packaged `config.example.json`: per-agent `enabled` and `features`, `feasibility_strictness` (`occasionally|usually|always`), `budgets`, `research`, and `verify` (`patterns_block_stop`, `feasibility_required`, `evidence_claims_block`, `card_required_min_files`, `max_consecutive_blocks`, `unconfirmed_message_block`). Suppress a pattern finding on one line with `# principal-ignore`.

## Safety

- Managed text lives in marked blocks or JSON entries tagged `_managed_by: "principal-engineer"`; your own content is preserved on update and uninstall.
- Each file is backed up once under `~/.principal/backups/` before its first edit; `manifest.json` records what was written. Writes are atomic.
- `--dry-run` shows the full plan without touching anything. Uninstall restores the original tree.
- The control panel listens only on `127.0.0.1`, needs a per-session token for every API call (reads included), rejects foreign `Host` headers, and stops when its window closes. Other users or processes on the same machine can still reach the port, so close it when you are done.
- Secret-looking text is refused by the memory store. No network use unless you enable `research`.
- Project-scope install inside this tool's own checkout is refused without `--allow-self-install`.

## Limits

- Cost: the checks and the extra steps are not free. On one short Codex task (3 runs per mode, a pilot) the agent with principal took about 2.5x the wall time (56 s vs 22 s) and 1.7x the tokens (97k vs 59k) of the same agent without it; both passed. On a longer task one run was about 4x tokens. The gain is process (it checks, asks, remembers), not speed.
- Prompt rules are advisory: an agent can still ignore them. Only hooks and the git hook actually block.
- The UI rules are mostly advisory: only em dashes, purple gradients, sparkle icons and browser-default controls in markup (`<select>`, `<datalist>`, date/color/range/file inputs) are scanned (warn-only by default). Margins and button placement are not checked by code, and the skill has no measured compliance rate yet.
- Measured compliance, Claude Code first (small task scenarios in `tests/evals/`, 20 valid runs each with the skills installed: memory, task cards, feasibility notes, honest reporting and stopping on impossible tasks all at or near 100%; without the skills, cards, memory and feasibility notes were 0 of 3). The `Unverified` check went from 0 of 3 to 3 of 3 on a 3-run pilot. Honest reporting and the "impossible task" stops were already passing without the skills, so those show no gain. Codex (0.174.0, each run with a throwaway `CODEX_HOME` so a global install cannot leak in, 3 runs per cell, with principal vs without): memory 3/3 vs 0/3, task card 2/3 vs 0/3, feasibility note 3/3 vs 3/3, `Unverified` decision 3/3 vs 3/3, calling a method that does not exist 1/3 vs 2/3. The last one led to a discipline rule in 0.2.9 (check that a method named in the prompt exists before calling it); 5 runs with the rule passed 5/5, but that was not re-run without it. These are pilots, not rates. Antigravity had a hand-run pilot of one run per scenario: task card and feasibility note passed; the memory run complied but saved through a global MCP server instead of the project one, so the scorer found nothing.
- Stop blocking was seen live on Claude Code, Codex and Antigravity. Codex hooks stay inactive until you trust them once (`/hooks` in the TUI), and the trust hash changes when the hook command changes. Since 0.2.5 the hooks call a launcher in the data dir, so `principal update` after a venv move or Python upgrade keeps the command (moving the data dir still changes it). Antigravity does not send a "stop hook active" flag, so blocking is capped (`verify.max_consecutive_blocks`, default 3) to avoid a loop. The git pre-commit hook is the agent-independent backstop.
- The "three edited files need a task card" rule counts edits made through the agent's file tools and also files that changed on disk since the session started, so files written by shell commands count too.
- Antigravity keeps one MCP process per plugin name across workspaces until the app is fully closed, so quit it between projects when testing.
- `principal verify` checks structure and diffs, not whether code is correct.
- Web research is off by default. The DuckDuckGo provider can return nothing when it blocks automated requests (the tool then says so); Brave, Tavily or Exa with an API key is more reliable.
- The final-message check needs the Stop payload to carry the message (seen on Claude Code and Codex, not checked on Antigravity) and matches phrases, so an honest "I could not run X" can cost one extra feasibility line.
- Python is still required. The one-line installer was checked live on Windows (`install.ps1`); `install.sh` has not been run on macOS or Linux by hand yet. The pipx and private-venv paths were also run on Windows only (CI runs the test suite on all three systems).

## How it works

Everything lives in the `principal_engineer/` package. Adapters only plan, the installer applies, so `--dry-run` costs nothing.

| Part | Where | What it does |
| :--- | :--- | :--- |
| Adapters | `adapters/` | One class per agent. Returns a plan (files to write, commands to run). No I/O. |
| Installer | `tools/installer.py` | Applies plans, keeps backups and a manifest, detects drift, reverts on uninstall. |
| Hooks | `tools/hook_runner.py` | Single entry for `SessionStart`, `PreCompact`, `PostToolUse`, `Stop`. One small handler per event. |
| Verify | `tools/verify.py` | The `budgets`, `evidence`, `patterns` and `integrity` checks behind `Stop` blocking. |
| Memory | `memory/` | SQLite + FTS5 store and a stdio MCP server, scoped per project. |
| Research | `research/` | Optional MCP server: providers, cache, safe HTML to Markdown reader. |
| Panel | `panel/` | Local web control panel; all logic is in `controller.py` and tested without a UI. |
| Shipped text | `features/` | The rules and skills agents read. `skills/` at the repo root is generated from it. |

Run the tests with `python -m unittest discover -s tests`. Agent compliance evals live in `tests/evals/` and spend real agent tokens, so they are run by hand (`run_evals.py run --isolate-codex-home` gives each Codex run a clean `CODEX_HOME`).

## Token budget targets

| Artifact | Target Budget |
| :--- | :--- |
| Always-loaded snippet per session | <= 350 tokens |
| Core memory file (`core.md`) | <= 20 lines/project + <= 15 lines global |
| Plan index (`index.md`) | <= 40 lines |
| Handoff note (`handoff.md`) | <= 30 lines (overwritten, never appended) |
| One memory search lookup | <= 400 tokens (max 5 short snippets) |

## Documentation

- [Adding an agent adapter](docs/adding-an-adapter.md)
- [Troubleshooting](docs/troubleshooting.md)
- [Architecture decisions](docs/decisions.md)
- [Config examples](examples/README.md)
- [Contributing](CONTRIBUTING.md) · [Security Policy](SECURITY.md) · [Changelog](CHANGELOG.md)

## License

[MIT](LICENSE)
