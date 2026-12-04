"""Base contract and pure operation models for agent adapters."""

from __future__ import annotations

import os
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping


@dataclass(frozen=True)
class AdapterStatus:
    """Detection and capability report for one agent on the host."""

    name: str
    present: bool
    reason: str
    tested_version: str
    doc_verified_date: str
    enforcement_mode: str  # "Hook-enforced" | "Advisory"
    config_root: Path


@dataclass(frozen=True)
class FileOperation:
    """Pure description of one install/uninstall file mutation."""

    path: Path
    kind: str  # "copy_file" | "marked_block" | "json_merge" | "remove_file" | "remove_block" | "remove_json"
    content: str = ""
    block_id: str = ""
    marker_style: str = "md"
    json_section: str = ""
    json_items: dict[str, Any] = field(default_factory=dict)
    json_remove_prefix: str = ""
    description: str = ""


@dataclass(frozen=True)
class CommandOperation:
    """Optional external CLI operation (e.g., `claude mcp add-json` / `remove`)."""

    args: tuple[str, ...]
    description: str
    fallback_file_op: FileOperation | None = None


@dataclass
class InstallPlan:
    """Pure plan produced by an adapter for `--dry-run` or execution."""

    agent: str
    file_ops: list[FileOperation] = field(default_factory=list)
    command_ops: list[CommandOperation] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def quote_cmd_arg(value: str) -> str:
    """Quote an executable or file path safely for shell-free JSON/command strings."""
    if any(ch in value for ch in (' ', '\t', '"')):
        escaped = value.replace('"', '\\"')
        return f'"{escaped}"'
    return value


def build_hook_command(python_exe: str, hook_runner: Path, agent: str, event: str, data_dir: Path) -> str:
    """Build a portable direct-runtime hook invocation without shell syntax."""
    return (
        f"{quote_cmd_arg(python_exe)} {quote_cmd_arg(str(hook_runner))} "
        f"--agent {agent} --event {event} --data-dir {quote_cmd_arg(str(data_dir))}"
    )


def selected_skill_dirs(repo_root: Path, enabled_features: list[str]) -> list[tuple[str, Path]]:
    """Return `(skill_folder_name, skill_md_path)` pairs enabled by config."""
    mapping = {
        "memory": ("principal-memory", repo_root / "features" / "memory" / "SKILL.md"),
        "plan-persistence": (
            "principal-plan-persistence",
            repo_root / "features" / "plan-persistence" / "SKILL.md",
        ),
    }
    out: list[tuple[str, Path]] = []
    for feat in enabled_features:
        item = mapping.get(feat)
        if item and item[1].exists():
            out.append(item)
    return out


class BaseAdapter(ABC):
    """Abstract adapter implemented once per supported coding agent."""

    name: str
    tested_version: str
    doc_verified_date: str
    enforcement_mode: str

    @abstractmethod
    def detect(
        self,
        home_dir: Path,
        project_dir: Path,
        env: Mapping[str, str] | None = None,
    ) -> AdapterStatus:
        """Detect if this agent is configured or installed on the machine."""

    @abstractmethod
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
    ) -> InstallPlan:
        """Produce pure install operations without touching disk."""

    @abstractmethod
    def plan_uninstall(
        self,
        *,
        home_dir: Path,
        project_dir: Path,
        scope: str,
        env: Mapping[str, str] | None = None,
    ) -> InstallPlan:
        """Produce pure uninstall operations without touching disk."""

    @staticmethod
    def _env_path(env: Mapping[str, str] | None, var: str) -> Path | None:
        source = env if env is not None else os.environ
        val = source.get(var, "").strip()
        return Path(val) if val else None
