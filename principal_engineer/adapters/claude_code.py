"""Claude Code adapter (`CLAUDE.md`, skills, `settings.json` hooks, MCP CLI/JSON)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Mapping

from principal_engineer.adapters.base import (
    ALL_SKILL_NAMES,
    AdapterStatus,
    BaseAdapter,
    CommandOperation,
    FileOperation,
    InstallPlan,
    MEMORY_MCP_MODULE,
    RESEARCH_MCP_MODULE,
    build_bash_hook_command,
    mcp_args,
    render_rules,
    render_skill_content,
    selected_skill_dirs,
)

MCP_SERVER_NAME = "principal-memory"


class ClaudeCodeAdapter(BaseAdapter):
    """Adapter for Anthropic Claude Code CLI."""

    name = "claude-code"
    tested_version = "Claude Code 2.1.x"
    doc_verified_date = "2026-12-04"
    enforcement_mode = "Hook-enforced"

    def _global_config_root(
        self, home_dir: Path, env: Mapping[str, str] | None = None
    ) -> Path:
        override = self._env_path(env, "CLAUDE_CONFIG_DIR")
        if override is not None:
            return override
        return home_dir / ".claude"

    def detect(
        self,
        home_dir: Path,
        project_dir: Path,
        env: Mapping[str, str] | None = None,
    ) -> AdapterStatus:
        global_root = self._global_config_root(home_dir, env)
        has_cli = shutil.which("claude") is not None
        present = global_root.exists() or (project_dir / ".claude").exists() or has_cli
        reason = (
            f"Found config at {global_root}"
            if global_root.exists()
            else ("Found `claude` CLI" if has_cli else "Not detected on machine")
        )
        return AdapterStatus(
            name=self.name,
            present=present,
            reason=reason,
            tested_version=self.tested_version,
            doc_verified_date=self.doc_verified_date,
            enforcement_mode=self.enforcement_mode,
            config_root=global_root,
        )

    def _base_dirs(
        self, home_dir: Path, project_dir: Path, scope: str, env: Mapping[str, str] | None
    ) -> tuple[Path, Path, Path]:
        if scope == "project":
            cfg_dir = project_dir / ".claude"
            rules_file = project_dir / "CLAUDE.md"
            mcp_file = project_dir / ".mcp.json"
        else:
            cfg_dir = self._global_config_root(home_dir, env)
            rules_file = cfg_dir / "CLAUDE.md"
            # With CLAUDE_CONFIG_DIR set, Claude reads `.claude.json` from that dir, not from home.
            override = self._env_path(env, "CLAUDE_CONFIG_DIR")
            mcp_file = (override if override is not None else home_dir) / ".claude.json"
        return cfg_dir, rules_file, mcp_file

    def plan_install(
        self,
        *,
        repo_root: Path,
        data_dir: Path,
        home_dir: Path,
        project_dir: Path,
        scope: str,
        enabled_features: list[str],
        python_exe: str,
        env: Mapping[str, str] | None = None,
        config: Mapping[str, object] | None = None,
    ) -> InstallPlan:
        cfg_dir, rules_file, mcp_file = self._base_dirs(home_dir, project_dir, scope, env)
        snippet_text = (
            repo_root / "features" / "core-bootstrap" / "AGENTS.snippet.md"
        ).read_text(encoding="utf-8")
        snippet_text = render_rules(snippet_text, python_exe)

        plan = InstallPlan(agent=self.name)
        plan.file_ops.append(
            FileOperation(
                path=rules_file,
                kind="marked_block",
                content=snippet_text,
                block_id="core",
                marker_style="md",
                description="Upsert core bootstrap block in CLAUDE.md",
            )
        )

        for skill_name, skill_src in selected_skill_dirs(repo_root, enabled_features):
            rendered = render_skill_content(
                skill_name, skill_src.read_text(encoding="utf-8"), config
            )
            plan.file_ops.append(
                FileOperation(
                    path=cfg_dir / "skills" / skill_name / "SKILL.md",
                    kind="copy_file",
                    content=rendered,
                    description=f"Install Claude Code skill {skill_name}",
                )
            )

        hook_entries = {
            "SessionStart": [
                {
                    "matcher": "startup|resume|compact",
                    "hooks": [
                        {
                            "type": "command",
                            "command": build_bash_hook_command(
                                python_exe, self.name, "session_start", data_dir
                            ),
                        }
                    ],
                }
            ],
            "PreCompact": [
                {
                    "matcher": "",
                    "hooks": [
                        {
                            "type": "command",
                            "command": build_bash_hook_command(
                                python_exe, self.name, "pre_compact", data_dir
                            ),
                        }
                    ],
                }
            ],
            "PostToolUse": [
                {
                    "matcher": "",
                    "hooks": [
                        {
                            "type": "command",
                            "command": build_bash_hook_command(
                                python_exe, self.name, "post_tool", data_dir
                            ),
                        }
                    ],
                }
            ],
            "Stop": [
                {
                    "matcher": "",
                    "hooks": [
                        {
                            "type": "command",
                            "command": build_bash_hook_command(
                                python_exe, self.name, "stop", data_dir
                            ),
                        }
                    ],
                }
            ],
        }

        # Tag each matcher entry so uninstall/update touches only principal-engineer hooks.
        tagged_hooks = {}
        for event_name, groups in hook_entries.items():
            for grp in groups:
                grp["_managed_by"] = "principal-engineer"
            tagged_hooks[event_name] = groups

        plan.file_ops.append(
            FileOperation(
                path=cfg_dir / "settings.json",
                kind="json_merge",
                json_section="hooks",
                json_items=tagged_hooks,
                description="Merge Principal Engineer lifecycle hooks into settings.json",
            )
        )

        mcp_specs: dict[str, dict[str, object]] = {}
        if "memory" in enabled_features:
            mcp_specs[MCP_SERVER_NAME] = {
                "type": "stdio",
                "command": python_exe,
                "args": mcp_args(MEMORY_MCP_MODULE, data_dir),
            }
        if "research" in enabled_features:
            mcp_specs["principal-research"] = {
                "type": "stdio",
                "command": python_exe,
                "args": mcp_args(RESEARCH_MCP_MODULE, data_dir),
            }

        if mcp_specs:
            fallback_op = FileOperation(
                path=mcp_file,
                kind="json_merge",
                json_section="mcpServers",
                json_items=mcp_specs,
                description=f"Register {', '.join(mcp_specs)} atomically in {mcp_file.name}",
            )
            claude_bin = shutil.which("claude")
            # Prefer Claude's own CLI when operating on the real live user home.
            if claude_bin and home_dir.resolve() == Path.home().resolve() and scope == "global":
                for srv_name, srv_spec in mcp_specs.items():
                    # `add-json` refuses an existing name, which would send every update to the
                    # direct-file fallback; remove first (a no-op error when it is not registered).
                    plan.command_ops.append(
                        CommandOperation(
                            args=(claude_bin, "mcp", "remove", "--scope", "user", srv_name),
                            description=f"Unregister old {srv_name} before re-adding",
                        )
                    )
                    plan.command_ops.append(
                        CommandOperation(
                            args=(
                                claude_bin,
                                "mcp",
                                "add-json",
                                "--scope",
                                "user",
                                srv_name,
                                json.dumps(srv_spec),
                            ),
                            description=f"Register {srv_name} via `claude mcp add-json`",
                            fallback_file_op=fallback_op,
                        )
                    )
            else:
                plan.file_ops.append(fallback_op)

        return plan

    def plan_uninstall(
        self,
        *,
        home_dir: Path,
        project_dir: Path,
        scope: str,
        env: Mapping[str, str] | None = None,
    ) -> InstallPlan:
        cfg_dir, rules_file, mcp_file = self._base_dirs(home_dir, project_dir, scope, env)
        plan = InstallPlan(agent=self.name)
        plan.file_ops.append(
            FileOperation(
                path=rules_file,
                kind="remove_block",
                block_id="core",
                marker_style="md",
                description="Remove Principal Engineer block from CLAUDE.md",
            )
        )
        for skill_name in ALL_SKILL_NAMES:
            plan.file_ops.append(
                FileOperation(
                    path=cfg_dir / "skills" / skill_name / "SKILL.md",
                    kind="remove_file",
                    description=f"Remove Claude Code skill {skill_name}",
                )
            )
        plan.file_ops.append(
            FileOperation(
                path=cfg_dir / "settings.json",
                kind="remove_json",
                json_section="hooks",
                json_remove_prefix="_managed_by:principal-engineer",
                description="Remove Principal Engineer hooks from settings.json",
            )
        )
        fallback_rm = FileOperation(
            path=mcp_file,
            kind="remove_json",
            json_section="mcpServers",
            json_remove_prefix="principal-",
            description=f"Remove principal-* MCP servers from {mcp_file.name}",
        )
        claude_bin = shutil.which("claude")
        if claude_bin and home_dir == Path.home() and scope == "global":
            for srv_name in (MCP_SERVER_NAME, "principal-research"):
                plan.command_ops.append(
                    CommandOperation(
                        args=(claude_bin, "mcp", "remove", "--scope", "user", srv_name),
                        description=f"Remove {srv_name} via `claude mcp remove`",
                        fallback_file_op=fallback_rm,
                    )
                )
        else:
            plan.file_ops.append(fallback_rm)
        return plan
