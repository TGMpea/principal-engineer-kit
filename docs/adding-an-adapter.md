# Adding a New Agent Adapter

Adding support for another AI coding agent takes one small class implementing `BaseAdapter` in `principal_engineer/adapters/base.py`.

## 1. Verify Official Docs First

Before writing code, document the target agent's current paths and capabilities (with links and verification date):
- Global and project instruction files (e.g., `AGENTS.md`, tool-specific `.md` rules)
- On-demand skills directory (progressive-disclosure `SKILL.md` support, if any)
- MCP configuration path and format (JSON `mcpServers`, TOML, or CLI command)
- Lifecycle hooks (whether `SessionStart`, `PreCompact`, `PostToolUse`, and `Stop` exist, and whether `Stop` can actually block completion)

## 2. Implement `BaseAdapter`

Create `principal_engineer/adapters/<agent_name>.py` and subclass `BaseAdapter`:

1. **Metadata:** Set `name`, `tested_version`, `doc_verified_date`, and `enforcement_mode` (`"Hook-enforced"` or `"Advisory"` — never overclaim enforcement).
2. **`detect(home_dir, project_dir, env)`:** Check standard config directories, environment overrides, and `shutil.which(...)`. Return `AdapterStatus(..., present=False)` cleanly when absent.
3. **`plan_install(...)`:** Return an `InstallPlan` of pure `FileOperation` and optional `CommandOperation` objects:
   - Use `kind="marked_block"` for instruction files or TOML configs so existing user text is never overwritten.
   - Use `kind="copy_file"` with `render_skill_content(...)` for enabled `SKILL.md` files (no symlinks).
   - Register `principal-memory` (and `principal-research` when `"research"` is enabled).
4. **`plan_uninstall(...)`:** Return matching `remove_block`, `remove_json`, and `remove_file` operations. Shared paths (like `.agents/skills/`) are reference-counted automatically by `Installer`.

## 3. Register & Test

1. Add an instance to `ALL_ADAPTERS` in `principal_engineer/adapters/__init__.py`.
2. Add isolated temp-directory tests in `tests/` verifying:
   - Absent agent skips cleanly without error
   - `--dry-run` performs zero writes
   - Second `install` reports zero changes (idempotent)
   - Pre-existing user rules/comments/hooks outside managed markers survive install and uninstall
   - Cross-platform paths (spaces and non-ASCII Unicode characters) work cleanly
3. Run `python -m unittest discover -s tests -v`.
