# Principal Engineer

> Make AI coding agents work like a real engineer — remember decisions across sessions, resume plans without context bloat, verify before claiming done, and check feasibility before burning tokens.

**Status:** `v0.1.0` (`M0–M6 Complete` · Windows, macOS & Linux · Python 3.10+ standard library only)

## Why This Exists

- **Stop goldfish memory:** Decisions, setup facts, and pitfalls live in one local SQLite store (`~/.principal/memory.db`) shared across all installed agents, with only a tiny core loaded at startup.
- **Keep context cheap:** Plans split into small task cards plus one overwritten handoff note; hooks and scripts handle saving, repo mapping, and log trimming at near-zero LLM token cost.
- **Prove, don't claim:** A fast `principal verify` check blocks incomplete or unverified "done" claims wherever the agent supports lifecycle hooks.
- **Local-first & offline:** Memory, planning, repo mapping, verification, and the desktop control panel run 100% offline with zero external Python packages. Web research is optional and disabled by default.

## Supported Agents (v1)

| Agent | Rules & Skills | Persistent Memory & Research (MCP) | Lifecycle Enforcement | Notes |
| :--- | :--- | :--- | :--- | :--- |
| **Antigravity** | Native plugin bundle (`rules/AGENTS.md` + `skills/`) | Stdio MCP (`mcp_config.json`) | **Hook-enforced** (`Stop`, `SessionStart`, `PostToolUse`) | Isolated plugin install/uninstall |
| **Claude Code** | `~/.claude/CLAUDE.md` + `~/.claude/skills/` | Stdio MCP (`claude mcp add-json` / `~/.claude.json`) | **Hook-enforced** (`Stop`, `SessionStart` post-compact, `PreCompact`, `PostToolUse`) | Re-injects context after compaction |
| **Codex CLI** | `~/.codex/AGENTS.md` + `~/.agents/skills/` | Stdio MCP (`~/.codex/config.toml`) | **Advisory** | `Stop`/`SessionStart` in `~/.codex/hooks.json`; stays advisory until a live block is verified |

## 5-Minute Quick Start

Requirements: **Python 3.10+** (no third-party dependencies).

```bash
pipx install principal-engineer   # or: pip install principal-engineer / from a clone: pipx install .
```

No pipx? From a clone, `python install.py` installs the package (pipx if present, else a private venv in `~/.principal/venv`) and then runs `principal install`; add `-- --scope project` to pass flags through. `principal install` previews the changes and asks before writing; use `--yes` to skip the prompt.

```bash
# 1. Preview every file that would be touched
principal install --dry-run

# 2. Install once globally for all detected agents (or add --scope project)
principal install

# 3. Open the compact desktop control panel (toggles, Feasibility Gate, memory, keys)
principal panel

# 4. Check per-agent status, drift, FTS5 availability, and Python path health
principal status

# 5. Cleanly revert every change using saved backups
principal uninstall
```

### Claude Code only: plugin install

```text
/plugin marketplace add TGMpea/principal-engineer-kit
/plugin install principal-engineer@principal-engineer
```

Needs `python` (or `python3`) on PATH. Do not combine with `principal install` for Claude Code, or hooks run twice. Codex and Antigravity use `principal install`. After editing `features/`, run `python -m principal_engineer.tools.plugin_sync` to refresh `skills/` (a test fails if it is stale).

## CLI Commands

| Command | Purpose |
| :--- | :--- |
| `principal install` / `update` | Install or update enabled features (`--dry-run`, `--scope global\|project`, `--config`) |
| `principal status` | Inspect agent detection, enforcement mode, drift, FTS5, and Python path validity |
| `principal uninstall` | Revert generated blocks, skills, hooks, and MCP registrations cleanly |
| `principal panel` | Open the native `tkinter` desktop control panel (zero open ports) |
| `principal verify` | Check `budgets`, card `evidence`, git-diff `patterns`, and manifest `integrity` |
| `principal mem <cmd>` | CLI access to `search`, `add`, `supersede`, `core`, and `stats` |
| `principal handoff` / `repomap` / `run` | Overwrite `.principal/plan/handoff.md`, build symbol map, or trim long logs |
| `principal research <cmd>` | Optional cached `search`, SSRF-safe clean Markdown `read`, and `stats` |
| `principal verify --install-git-hook` | Add a git `pre-commit` hook running `verify` (works with every agent, including Codex) |
| `principal budgets` | Measure and verify token and line-count budgets |

## Token Budget Targets

| Artifact | Target Budget |
| :--- | :--- |
| Always-loaded snippet per session | <= 350 tokens |
| Core memory file (`core.md`) | <= 20 lines/project + <= 15 lines global |
| Plan index (`index.md`) | <= 40 lines |
| Handoff note (`handoff.md`) | <= 30 lines (overwritten, never appended) |
| One memory search lookup | <= 400 tokens (max 5 short snippets) |

## Documentation & Guides

- [Adding a New Agent Adapter](docs/adding-an-adapter.md)
- [Troubleshooting](docs/troubleshooting.md)
- [Architecture Decisions Log](docs/decisions.md)
- [Optional Config Examples](examples/README.md)
- [Contributing](CONTRIBUTING.md) · [Security Policy](SECURITY.md) · [Changelog](CHANGELOG.md)

## License

[MIT](LICENSE)
