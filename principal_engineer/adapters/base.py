"""Base contract and pure operation models for agent adapters."""

from __future__ import annotations

import os
import shlex
import shutil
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


HOOK_MODULE = "principal_engineer.tools.hook_runner"
MEMORY_MCP_MODULE = "principal_engineer.memory.mcp_server"
RESEARCH_MCP_MODULE = "principal_engineer.research.mcp_server"

_RUN_SCRIPT = Path(__file__).resolve().parent.parent / "_run.py"


def is_package_installed() -> bool:
    """True when `principal-engineer` is really installed (pip/pipx/editable), so `python -m` resolves.

    Only `.dist-info` metadata counts: a stray `*.egg-info` left in a source checkout by a build
    would otherwise look installed whenever the checkout root is on `sys.path`.
    """
    from importlib import metadata

    try:
        dist = metadata.distribution("principal-engineer")
    except metadata.PackageNotFoundError:
        return False
    meta_dir = getattr(dist, "_path", None)
    return meta_dir is None or str(meta_dir).endswith(".dist-info")


def module_launch_args(module: str) -> list[str]:
    """Interpreter arguments that start `module`: `-m` when installed, else the checkout launcher."""
    if is_package_installed():
        return ["-m", module]
    return [str(_RUN_SCRIPT), module]


def build_hook_command(python_exe: str, agent: str, event: str, data_dir: Path) -> str:
    """Build a portable hook invocation without shell syntax."""
    launch = " ".join(quote_cmd_arg(a) for a in module_launch_args(HOOK_MODULE))
    return (
        f"{quote_cmd_arg(python_exe)} {launch} "
        f"--agent {agent} --event {event} --data-dir {quote_cmd_arg(str(data_dir))}"
    )


def build_bash_hook_command(python_exe: str, agent: str, event: str, data_dir: Path) -> str:
    """Hook invocation for agents that run hook commands through bash (Claude Code, also on Windows).

    Git Bash eats unquoted backslashes (`C:\\Users\\x` becomes `C:Usersx`), so on Windows every path is
    written with forward slashes and shell-quoted.
    """

    def _arg(value: str) -> str:
        if os.name == "nt":
            value = value.replace("\\", "/")
        return shlex.quote(value)

    parts = [python_exe, *module_launch_args(HOOK_MODULE), "--agent", agent, "--event", event,
             "--data-dir", str(data_dir)]
    return " ".join(_arg(p) for p in parts)


def codex_launcher_path(data_dir: Path) -> Path:
    """Launcher script that Codex hooks call; its path depends only on the data dir (D018)."""
    name = "codex-hook.cmd" if os.name == "nt" else "codex-hook.sh"
    return Path(data_dir) / "bin" / name


def render_codex_launcher(python_exe: str, data_dir: Path) -> str:
    """Launcher text: the only place that names the interpreter, so updates change this file, not hooks.json."""
    parts = [python_exe, *module_launch_args(HOOK_MODULE)]
    if os.name == "nt":

        def _q(value: str) -> str:
            return '"' + value.replace("%", "%%") + '"'

        cmd = " ".join(_q(p) for p in parts)
        # DisableDelayedExpansion: a registry-enabled `!` expansion would eat `!` in paths.
        # The previous code page is saved and restored so the inherited console is left as found.
        return (
            "@echo off\n"
            "setlocal DisableDelayedExpansion\n"
            "for /f \"tokens=2 delims=:.\" %%c in ('chcp') do set \"PE_OLDCP=%%c\"\n"
            "chcp 65001 >nul\n"
            f"{cmd} --agent codex --event %1 --data-dir {_q(str(data_dir))}\n"
            "set \"PE_RC=%ERRORLEVEL%\"\n"
            "if defined PE_OLDCP chcp %PE_OLDCP% >nul\n"
            "exit /b %PE_RC%\n"
        )
    cmd = " ".join(shlex.quote(p) for p in parts)
    return (
        "#!/bin/sh\n"
        f'exec {cmd} --agent codex --event "$1" --data-dir {shlex.quote(str(data_dir))}\n'
    )


def build_codex_launcher_command(data_dir: Path, event: str) -> str:
    """hooks.json command for Codex: stable across interpreter moves (Codex trust is tied to this text)."""
    path = str(codex_launcher_path(data_dir))
    if os.name == "nt":
        # Codex runs Windows hook commands through PowerShell: `&` calls a quoted path,
        # single quotes stop `$` expansion. PowerShell also treats the curly quotes
        # U+2018..U+201B as single quotes, so each one is doubled like `'`.
        # `cmd.exe /d /c` skips the user's cmd AutoRun (conda, clink), whose stdout would
        # corrupt the hook output.
        quoted = "".join(ch * 2 if ch in "'‘’‚‛" else ch for ch in path)
        return f"& cmd.exe /d /c '{quoted}' {event}"
    return f"sh {shlex.quote(path)} {event}"


def mcp_args(module: str, data_dir: Path) -> list[str]:
    """Arguments for launching an MCP server module with `python_exe`."""
    return [*module_launch_args(module), "--data-dir", str(data_dir)]


CLI_MODULE = "principal_engineer.tools.cli"
CLI_NOTE_PLACEHOLDER = "{{PRINCIPAL_CLI_NOTE}}"


def render_rules(text: str, python_exe: str | None = None, *, on_path: bool | None = None) -> str:
    """Fill the `{{PRINCIPAL_CLI_NOTE}}` line of the bootstrap rules.

    The rules tell the agent to run `principal ...`, but the console script is only on PATH after
    `pip`/`pipx install`. When it is not, the line carries a command that works anywhere; otherwise
    (or when `python_exe` is unknown) the line is dropped so the rules stay as short as before.
    """
    if on_path is None:
        on_path = shutil.which("principal") is not None
    note = ""
    if python_exe and not on_path:
        launch = " ".join(quote_cmd_arg(a) for a in module_launch_args(CLI_MODULE))
        note = f"- `principal` is not on PATH here: run it as `{quote_cmd_arg(python_exe)} {launch} <args>`.\n"
    return text.replace(CLI_NOTE_PLACEHOLDER + "\n", note).replace(CLI_NOTE_PLACEHOLDER, note.rstrip("\n"))


STRICTNESS_RULES: dict[str, str] = {
    "occasionally": (
        "Ask the user before coding only when the task looks impossible or hits a critical blocker."
    ),
    "usually": (
        "Ask the user before coding whenever a high-risk or costly uncertainty could be resolved with one answer."
    ),
    "always": (
        "Ask the user before coding on any uncertainty in your assumptions or stop condition."
    ),
}

SKILL_FEATURE_MAP: dict[str, tuple[str, str]] = {
    "memory": ("principal-memory", "memory"),
    "plan-persistence": ("principal-plan-persistence", "plan-persistence"),
    "discipline": ("principal-discipline", "discipline"),
    "feasibility-gate": ("principal-feasibility-gate", "feasibility-gate"),
    "research": ("principal-research", "research"),
    "ui-design": ("principal-ui-design", "ui-design"),
}

ALL_SKILL_NAMES: tuple[str, ...] = tuple(name for name, _folder in SKILL_FEATURE_MAP.values())

# Every feature name a config may enable; each one ships a skill (memory and research also an MCP server).
FEATURE_NAMES: tuple[str, ...] = tuple(SKILL_FEATURE_MAP)


def render_skill_content(skill_name: str, raw_text: str, config: Mapping[str, Any] | None = None) -> str:
    """Render dynamic placeholders (such as feasibility strictness) in a SKILL.md."""
    if skill_name != "principal-feasibility-gate":
        return raw_text
    raw_level = str((config or {}).get("feasibility_strictness", "usually")).strip().lower()
    rule_text = STRICTNESS_RULES.get(raw_level, STRICTNESS_RULES["usually"])
    return raw_text.replace("{{STRICTNESS_RULE}}", rule_text)


def selected_skill_dirs(repo_root: Path, enabled_features: list[str]) -> list[tuple[str, Path]]:
    """Return `(skill_folder_name, skill_md_path)` pairs enabled by config."""
    out: list[tuple[str, Path]] = []
    for feat in enabled_features:
        entry = SKILL_FEATURE_MAP.get(feat)
        if not entry:
            continue
        skill_name, folder = entry
        skill_path = repo_root / "features" / folder / "SKILL.md"
        if skill_path.exists():
            out.append((skill_name, skill_path))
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
        config: Mapping[str, Any] | None = None,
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
