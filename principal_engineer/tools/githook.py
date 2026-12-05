"""Agent-independent enforcement: a git `pre-commit` hook that runs `principal verify`."""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

from principal_engineer.adapters.base import module_launch_args
from principal_engineer.tools.file_ops import atomic_write_text, remove_marked_block, upsert_marked_block

BLOCK_ID = "pre-commit"
SHEBANG = "#!/bin/sh\n"
CHECKS = "evidence,patterns"


def _hook_path(project_dir: Path) -> Path:
    return project_dir / ".git" / "hooks" / "pre-commit"


def _command(python_exe: str, data_dir: Path | None) -> str:
    parts = [python_exe, *module_launch_args("principal_engineer.tools.cli")]
    if data_dir is not None:
        parts += ["--data-dir", str(data_dir)]
    parts += ["verify", "--checks", CHECKS]
    # Forward slashes work in Git for Windows' sh as well as on POSIX.
    return " ".join('"' + p.replace("\\", "/") + '"' if (" " in p or "\\" in p or "/" in p) else p for p in parts)


def install_git_hook(project_dir: Path, python_exe: str | None = None, data_dir: Path | None = None) -> Path:
    """Add (or refresh) the Principal Engineer block in `.git/hooks/pre-commit`."""
    if not (project_dir / ".git").is_dir():
        raise FileNotFoundError(f"{project_dir} is not a git repository (no .git directory).")
    path = _hook_path(project_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = path.read_text(encoding="utf-8") if path.exists() else SHEBANG
    if not existing.startswith("#!"):
        existing = SHEBANG + existing
    body = f"{_command(python_exe or sys.executable, data_dir)} || exit 1"
    atomic_write_text(path, upsert_marked_block(existing, BLOCK_ID, body, style="toml"))
    if os.name != "nt":
        path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def remove_git_hook(project_dir: Path) -> bool:
    """Remove the block; delete the file if only the shebang remains. Returns True if changed."""
    path = _hook_path(project_dir)
    if not path.exists():
        return False
    current = path.read_text(encoding="utf-8")
    cleaned = remove_marked_block(current, BLOCK_ID, style="toml")
    if cleaned == current:
        return False
    if cleaned.strip() in ("", SHEBANG.strip()):
        path.unlink()
    else:
        atomic_write_text(path, cleaned)
    return True
