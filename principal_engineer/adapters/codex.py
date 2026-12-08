"""OpenAI Codex CLI adapter (`AGENTS.md`, `.agents/skills/`, `config.toml` MCP)."""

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
    build_codex_launcher_command,
    codex_launcher_path,
    mcp_args,
    render_codex_launcher,
    render_rules,
    render_skill_content,
    selected_skill_dirs,
)


def _toml_string(val: str) -> str:
    # ensure_ascii=False: JSON escapes characters outside the BMP as surrogate pairs, which TOML rejects.
    return json.dumps(val, ensure_ascii=False)


def _codex_hook_command(event: str, data_dir: Path) -> str:
    """Hook command for Codex: calls the stable launcher in the data dir (D018)."""
    return build_codex_launcher_command(data_dir, event)


class CodexAdapter(BaseAdapter):
    """Adapter for OpenAI Codex CLI."""

    name = "codex"
    tested_version = "codex-cli 0.174.0 (live-verified: project MCP, skills, AGENTS.md rules, hooks.json Stop block + SessionStart context; hooks need one-time trust)"
    doc_verified_date = "2026-12-06"
    enforcement_mode = "Hook-enforced"  # live-verified on 0.174.0; user must trust hooks once

    def _global_config_root(
        self, home_dir: Path, env: Mapping[str, str] | None = None
    ) -> Path:
        override = self._env_path(env, "CODEX_HOME")
        if override is not None:
            return override
        return home_dir / ".codex"

    def detect(
        self,
        home_dir: Path,
        project_dir: Path,
        env: Mapping[str, str] | None = None,
    ) -> AdapterStatus:
        global_root = self._global_config_root(home_dir, env)
        has_cli = shutil.which("codex") is not None
        present = global_root.exists() or (project_dir / ".codex").exists() or has_cli
        reason = (
            f"Found config at {global_root}"
            if global_root.exists()
            else ("Found `codex` CLI" if has_cli else "Not detected on machine")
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
            cfg_dir = project_dir / ".codex"
            rules_file = project_dir / "AGENTS.md"
            skills_root = project_dir / ".agents" / "skills"
        else:
            cfg_dir = self._global_config_root(home_dir, env)
            rules_file = cfg_dir / "AGENTS.md"
            skills_root = home_dir / ".agents" / "skills"
        return cfg_dir, rules_file, skills_root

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
        cfg_dir, rules_file, skills_root = self._base_dirs(home_dir, project_dir, scope, env)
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
                description="Upsert core bootstrap block in Codex AGENTS.md",
            )
        )

        for skill_name, skill_src in selected_skill_dirs(repo_root, enabled_features):
            rendered = render_skill_content(
                skill_name, skill_src.read_text(encoding="utf-8"), config
            )
            plan.file_ops.append(
                FileOperation(
                    path=skills_root / skill_name / "SKILL.md",
                    kind="copy_file",
                    content=rendered,
                    description=f"Install Codex skill {skill_name}",
                )
            )

        if "memory" in enabled_features:
            args_toml = ", ".join(
                [_toml_string(a) for a in mcp_args(MEMORY_MCP_MODULE, data_dir)]
            )
            toml_block = (
                "[mcp_servers.principal_memory]\n"
                f"command = {_toml_string(python_exe)}\n"
                f"args = [{args_toml}]\n"
            )
            plan.file_ops.append(
                FileOperation(
                    path=cfg_dir / "config.toml",
                    kind="marked_block",
                    content=toml_block,
                    block_id="mcp_memory",
                    marker_style="toml",
                    description="Register principal_memory MCP server in Codex config.toml",
                )
            )

        if "research" in enabled_features:
            res_args = ", ".join(
                [_toml_string(a) for a in mcp_args(RESEARCH_MCP_MODULE, data_dir)]
            )
            res_toml = (
                "[mcp_servers.principal_research]\n"
                f"command = {_toml_string(python_exe)}\n"
                f"args = [{res_args}]\n"
            )
            plan.file_ops.append(
                FileOperation(
                    path=cfg_dir / "config.toml",
                    kind="marked_block",
                    content=res_toml,
                    block_id="mcp_research",
                    marker_style="toml",
                    description="Register principal_research MCP server in Codex config.toml",
                )
            )

        hook_events = {"SessionStart": "session_start", "PostToolUse": "post_tool", "Stop": "stop"}
        hooks = {
            ev: [
                {
                    "_managed_by": "principal-engineer",
                    "hooks": [
                        {
                            "type": "command",
                            "command": _codex_hook_command(name, data_dir),
                            "timeout": 30,
                        }
                    ],
                }
            ]
            for ev, name in hook_events.items()
        }
        plan.file_ops.append(
            FileOperation(
                path=codex_launcher_path(data_dir),
                kind="copy_file",
                content=render_codex_launcher(python_exe, data_dir),
                description="Write the Codex hook launcher (holds the interpreter path, keeps hooks.json stable)",
            )
        )
        plan.file_ops.append(
            FileOperation(
                path=cfg_dir / "hooks.json",
                kind="json_merge",
                json_section="hooks",
                json_items=hooks,
                description="Merge Principal Engineer SessionStart/PostToolUse/Stop hooks into Codex hooks.json",
            )
        )
        plan.notes.append(
            "Codex Stop hook (hooks.json) blocks unverified completion; "
            "the git pre-commit hook remains as an agent-independent backstop."
        )
        return plan

    def plan_uninstall(
        self,
        *,
        home_dir: Path,
        project_dir: Path,
        scope: str,
        env: Mapping[str, str] | None = None,
    ) -> InstallPlan:
        cfg_dir, rules_file, skills_root = self._base_dirs(home_dir, project_dir, scope, env)
        plan = InstallPlan(agent=self.name)
        plan.file_ops.append(
            FileOperation(
                path=rules_file,
                kind="remove_block",
                block_id="core",
                marker_style="md",
                description="Remove Principal Engineer block from Codex AGENTS.md",
            )
        )
        for skill_name in ALL_SKILL_NAMES:
            plan.file_ops.append(
                FileOperation(
                    path=skills_root / skill_name / "SKILL.md",
                    kind="remove_file",
                    description=f"Remove Codex skill {skill_name}",
                )
            )
        # The launcher in <data_dir>/bin is shared by every project that uses this data dir, and the
        # manifest does not count projects, so uninstall leaves it (a few bytes in principal's own dir).
        plan.file_ops.append(
            FileOperation(
                path=cfg_dir / "hooks.json",
                kind="remove_json",
                json_section="hooks",
                json_remove_prefix="_managed_by:principal-engineer",
                description="Remove Principal Engineer hooks from Codex hooks.json",
            )
        )
        plan.file_ops.append(
            FileOperation(
                path=cfg_dir / "config.toml",
                kind="remove_block",
                block_id="mcp_memory",
                marker_style="toml",
                description="Remove principal_memory block from Codex config.toml",
            )
        )
        plan.file_ops.append(
            FileOperation(
                path=cfg_dir / "config.toml",
                kind="remove_block",
                block_id="mcp_research",
                marker_style="toml",
                description="Remove principal_research block from Codex config.toml",
            )
        )
        return plan
