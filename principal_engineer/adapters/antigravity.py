"""Antigravity adapter using isolated native plugin bundles (and project .agents/)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Mapping

from principal_engineer.adapters.base import (
    ALL_SKILL_NAMES,
    AdapterStatus,
    BaseAdapter,
    FileOperation,
    InstallPlan,
    MEMORY_MCP_MODULE,
    RESEARCH_MCP_MODULE,
    build_hook_command,
    mcp_args,
    render_rules,
    render_skill_content,
    selected_skill_dirs,
)

PLUGIN_DIR_NAME = "principal-engineer"


class AntigravityAdapter(BaseAdapter):
    """Adapter for Google Antigravity (IDE / App / CLI)."""

    name = "antigravity"
    tested_version = "Antigravity 2.x (live-verified: plugin discovery, SessionStart/Stop hooks incl. real Stop block + release, MCP memory)"
    doc_verified_date = "2026-12-06"
    enforcement_mode = "Hook-enforced"

    def _global_config_root(
        self, home_dir: Path, env: Mapping[str, str] | None = None
    ) -> Path:
        override = self._env_path(env, "ANTIGRAVITY_CONFIG_DIR")
        if override is not None:
            return override
        return home_dir / ".gemini" / "config"

    def detect(
        self,
        home_dir: Path,
        project_dir: Path,
        env: Mapping[str, str] | None = None,
    ) -> AdapterStatus:
        global_root = self._global_config_root(home_dir, env)
        project_agents = project_dir / ".agents"
        has_cli = shutil.which("agy") is not None
        present = global_root.exists() or project_agents.exists() or has_cli
        reason = (
            f"Found config at {global_root}"
            if global_root.exists()
            else ("Found `agy` CLI" if has_cli else "Not detected on machine")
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

    def _plugin_root(self, home_dir: Path, project_dir: Path, scope: str, env: Mapping[str, str] | None) -> Path:
        if scope == "project":
            return project_dir / ".agents" / "plugins" / PLUGIN_DIR_NAME
        return self._global_config_root(home_dir, env) / "plugins" / PLUGIN_DIR_NAME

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
        plugin_root = self._plugin_root(home_dir, project_dir, scope, env)
        snippet_text = (
            repo_root / "features" / "core-bootstrap" / "AGENTS.snippet.md"
        ).read_text(encoding="utf-8")
        snippet_text = render_rules(snippet_text, python_exe)

        plan = InstallPlan(agent=self.name)
        manifest_json = json.dumps(
            {
                "name": PLUGIN_DIR_NAME,
                "description": "Principal Engineer discipline, memory, and plan persistence.",
            },
            indent=2,
        ) + "\n"
        plan.file_ops.append(
            FileOperation(
                path=plugin_root / "plugin.json",
                kind="copy_file",
                content=manifest_json,
                description="Write Antigravity native plugin manifest",
            )
        )
        if scope == "project":
            # Antigravity reads the project-root AGENTS.md, which Codex also uses. Sharing one
            # marked block (id "core") keeps a single copy instead of loading the rules twice.
            plan.file_ops.append(
                FileOperation(
                    path=project_dir / "AGENTS.md",
                    kind="marked_block",
                    content=snippet_text,
                    block_id="core",
                    marker_style="md",
                    description="Upsert core bootstrap block in project AGENTS.md (shared with Codex)",
                )
            )
            plan.file_ops.append(
                FileOperation(
                    path=plugin_root / "rules" / "AGENTS.md",
                    kind="remove_file",
                    description="Remove duplicate plugin rules file (project AGENTS.md is used)",
                )
            )
        else:
            plan.file_ops.append(
                FileOperation(
                    path=plugin_root / "rules" / "AGENTS.md",
                    kind="copy_file",
                    content=snippet_text,
                    description="Write Antigravity plugin bootstrap rules",
                )
            )

        for skill_name, skill_src in selected_skill_dirs(repo_root, enabled_features):
            rendered = render_skill_content(
                skill_name, skill_src.read_text(encoding="utf-8"), config
            )
            plan.file_ops.append(
                FileOperation(
                    path=plugin_root / "skills" / skill_name / "SKILL.md",
                    kind="copy_file",
                    content=rendered,
                    description=f"Install Antigravity skill {skill_name}",
                )
            )

        mcp_servers: dict[str, object] = {}
        if "memory" in enabled_features:
            mcp_servers["principal-memory"] = {
                "command": python_exe,
                "args": [
                    *mcp_args(MEMORY_MCP_MODULE, data_dir),
                    # Antigravity starts MCP servers outside the workspace, so cwd is not the project.
                    *(["--project-dir", str(project_dir)] if scope == "project" else []),
                ],
            }
        if "research" in enabled_features:
            mcp_servers["principal-research"] = {
                "command": python_exe,
                "args": mcp_args(RESEARCH_MCP_MODULE, data_dir),
            }
        if mcp_servers:
            plan.file_ops.append(
                FileOperation(
                    path=plugin_root / "mcp_config.json",
                    kind="copy_file",
                    content=json.dumps({"mcpServers": mcp_servers}, indent=2) + "\n",
                    description="Register Antigravity plugin stdio MCP servers",
                )
            )

        hooks_cfg = {
            "principal-engineer": {
                "SessionStart": [
                    {
                        "type": "command",
                        "command": build_hook_command(
                            python_exe, self.name, "session_start", data_dir
                        ),
                        "timeout": 10,
                    }
                ],
                "PostToolUse": [
                    {
                        "matcher": "run_command",
                        "hooks": [
                            {
                                "type": "command",
                                "command": build_hook_command(
                                    python_exe, self.name, "post_tool", data_dir
                                ),
                                "timeout": 10,
                            }
                        ],
                    }
                ],
                "Stop": [
                    {
                        "type": "command",
                        "command": build_hook_command(
                            python_exe, self.name, "stop", data_dir
                        ),
                        "timeout": 15,
                    }
                ],
            }
        }
        plan.file_ops.append(
            FileOperation(
                path=plugin_root / "hooks.json",
                kind="copy_file",
                content=json.dumps(hooks_cfg, indent=2) + "\n",
                description="Write Antigravity plugin lifecycle hooks",
            )
        )
        return plan

    def plan_uninstall(
        self,
        *,
        home_dir: Path,
        project_dir: Path,
        scope: str,
        env: Mapping[str, str] | None = None,
        data_dir: Path | None = None,
    ) -> InstallPlan:
        plugin_root = self._plugin_root(home_dir, project_dir, scope, env)
        plan = InstallPlan(agent=self.name)
        rel_paths = [
            "plugin.json",
            "rules/AGENTS.md",
            "mcp_config.json",
            "hooks.json",
            *(f"skills/{skill_name}/SKILL.md" for skill_name in ALL_SKILL_NAMES),
        ]
        for rel in rel_paths:
            plan.file_ops.append(
                FileOperation(
                    path=plugin_root / rel,
                    kind="remove_file",
                    description=f"Remove Antigravity plugin file {rel}",
                )
            )
        if scope == "project":
            plan.file_ops.append(
                FileOperation(
                    path=project_dir / "AGENTS.md",
                    kind="remove_block",
                    block_id="core",
                    marker_style="md",
                    description="Remove shared Principal Engineer block from project AGENTS.md",
                )
            )
        return plan
