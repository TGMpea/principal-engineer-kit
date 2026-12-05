# Principal Engineer

> Make AI coding agents work like a real engineer — remember decisions across sessions, resume plans without context bloat, verify before claiming done, and check feasibility before burning tokens.

**Current Status:** `M4 Complete` (installer, offline SQLite+FTS5 memory MCP, context tools, discipline & 3-level feasibility gate skills, `principal verify`, optional cached web research MCP, and compact native desktop control panel implemented & tested; M6 docs/polish follows).

## Why This Exists

- **Stop goldfish memory:** Decisions, setup facts, and pitfalls live in one local SQLite store shared across all installed agents, with only a tiny core loaded at startup.
- **Keep context cheap:** Plans split into small task cards plus one overwritten handoff note; hooks and scripts handle saving, repo mapping, and log trimming at near-zero LLM token cost.
- **Prove, don't claim:** A fast `principal verify` check blocks incomplete or unverified "done" claims wherever the agent supports lifecycle hooks.
- **Local-first & offline:** Memory, planning, repo mapping, and output trimming run 100% offline with zero external Python packages.

## Supported Agents (v1)

| Agent | Rules & Skills | Persistent Memory (MCP) | Lifecycle Enforcement | Notes |
| :--- | :--- | :--- | :--- | :--- |
| **Antigravity** | Native plugin bundle (`rules/AGENTS.md` + `skills/`) | Stdio MCP (`mcp_config.json`) | **Hook-enforced** (`Stop`, `SessionStart`, `PreToolUse`, `PostToolUse`) | Isolated plugin install/uninstall |
| **Claude Code** | `~/.claude/CLAUDE.md` + `~/.claude/skills/` | Stdio MCP (`claude mcp add` / `~/.claude.json`) | **Hook-enforced** (`Stop`, `SessionStart` post-compact, `PreCompact`) | Re-injects context after compaction |
| **Codex CLI** | `~/.codex/AGENTS.md` + `~/.agents/skills/` | Stdio MCP (`~/.codex/config.toml`) | **Conditional / Advisory** (`hooks` flag verified in M0; live `Stop` blocking verified in M1) | Degrades cleanly to advisory if blocking is unsupported |

## Token Budget Targets

| Artifact | Target Budget |
| :--- | :--- |
| Always-loaded snippet per session | <= 350 tokens |
| Core memory file (`core.md`) | <= 20 lines/project + <= 15 lines global |
| Plan index (`index.md`) | <= 40 lines |
| Handoff note (`handoff.md`) | <= 30 lines (overwritten, never appended) |
| One memory search lookup | <= 400 tokens (max 5 short snippets) |

## Quick Start (M1/M2)

Requirements: **Python 3.10+** (standard library only, no `pip install` needed).

```bash
# Preview every file that would be touched
python principal.py install --dry-run

# Install once globally for all detected agents
python principal.py install

# Open the compact native desktop control panel (toggles, Feasibility Gate, memory, keys)
python principal.py panel

# Check per-agent status, enforcement mode, and runtime health
python principal.py status

# Verify token budgets, card evidence, forbidden patterns, and install integrity
python principal.py verify --checks all

# Cleanly revert every change using saved backups
python principal.py uninstall
```

## Guarantees

- **Idempotent & reversible:** First-edit backups, SHA-256 manifest, reference-counted shared paths, and one-command uninstall.
- **Never overwrites user text:** Generated blocks live inside explicit markers; everything outside is untouched.
- **Offline & private:** Zero telemetry, zero cloud memory, zero embedding APIs, and automatic refusal to store secrets in memory.

## License

[MIT](LICENSE)
