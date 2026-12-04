# Preflight Research & Environment Verification

Verified on **2026-12-04** via official documentation and read-only local Windows environment checks.

## 1. Read-Only Machine Probe (Sanitized)

| Check | Result | Notes |
| :--- | :--- | :--- |
| **Python runtime** | `Python 3.15.2` | Standard library `sqlite3` (`3.53.4`) present; `FTS5_OK` verified in-memory |
| **Git** | `git version 2.56.0.windows.4` | Available on `PATH` |
| **Claude Code CLI** | `2.1.332 (Claude Code)` | `claude mcp add` / `add-json` / `remove` available; `~/.claude` directory present |
| **Codex CLI** | `codex-cli 0.166.0` | `codex mcp add` / `remove` available; `hooks` feature flag is `stable true`; `~/.codex` directory present |
| **Antigravity** | Desktop/App config dir present (`~/.gemini/config`) | `agy` CLI not on `PATH` (desktop/IDE surface used); native plugin folder discovery verified in built-in docs |

## 2. Verified Agent Integration Matrix (2026-12-04)

| Surface | Antigravity | Claude Code | Codex CLI |
| :--- | :--- | :--- | :--- |
| **Docs Sources** | Built-in customization docs (`agy-customizations`: `rules.md`, `skills.md`, `hooks.md`, `mcp_servers.md`, `plugins.md`) | `code.claude.com/docs` (hooks, MCP, skills, memory) | `developers.openai.com` + `codex --help`, `codex mcp --help`, `codex features list` (`0.166.0`) |
| **Global Instructions** | Native plugin `rules/AGENTS.md` (or `~/.gemini/config/`), capped at 24 KB/file, 20k-token aggregate budget | `~/.claude/CLAUDE.md` | `~/.codex/AGENTS.md` |
| **Project Instructions** | `./AGENTS.md` / `./GEMINI.md` / `.agents/rules/*.md` | `./CLAUDE.md` (and `AGENTS.md` — live-verify in M1) | `./AGENTS.md` |
| **Skills (Progressive)** | `.agents/skills/<name>/SKILL.md` or plugin `skills/<name>/SKILL.md` | `~/.claude/skills/<name>/SKILL.md` or `.claude/skills/<name>/SKILL.md` | `~/.agents/skills/<name>/SKILL.md` or `.agents/skills/<name>/SKILL.md` |
| **MCP Servers** | Plugin `mcp_config.json` or `~/.gemini/config/mcp_config.json` (`mcpServers` stdio/Streamable HTTP) | `claude mcp add` / `.mcp.json` / `~/.claude.json` (`mcpServers`) | `codex mcp add` or `~/.codex/config.toml` (`[mcp_servers.<name>]`) |
| **Lifecycle Hooks** | Plugin root `hooks.json` or `.agents/hooks.json`. Events: `SessionStart` (`injectSteps`), `PreToolUse`, `PostToolUse`, `PreInvocation`, `PostInvocation`, `Stop` (blocks with `{"decision": "continue"}`, guard: `continuationActive`). **camelCase JSON** | `~/.claude/settings.json` / `.claude/settings.json`. Events: `SessionStart` (`startup\|resume\|compact`), `PreCompact`, `PostToolUse`, `Stop` (blocks via exit code `2`, guard: `stop_hook_active`). **snake_case JSON** | `~/.codex/hooks.json` / `.codex/hooks.json` (`hooks` flag `stable true` in `0.166.0`; requires trust verification unless `--dangerously-bypass-hook-trust`). **Whether `Stop` blocks completion is unverified — test live in M1; fallback to advisory if unsupported** |

## 3. Open Items Carried to M1 Live Verification

1. Live marker-rule test in fresh sessions of Antigravity, Claude Code, and Codex (isolated project test first).
2. Confirm Antigravity native plugin discovery path on this desktop surface (`~/.gemini/config/plugins/principal-engineer/`).
3. Confirm whether Codex `Stop` hook blocks completion on `0.166.0` or acts as post-turn notification only.
4. Confirm exact `claude mcp add` flags for user-scoped stdio MCP registration without hand-editing `~/.claude.json`.
