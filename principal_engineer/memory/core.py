"""Core memory file manager with strict line caps."""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from pathlib import Path

from principal_engineer.memory.secrets import SecretRefusedError, detect_secret

_SLUG_RE = re.compile(r"[^a-z0-9._-]+")


def _legacy_slug(project: str) -> str:
    """Slug used up to 0.2.7: "My App" and "my-app" both became "my-app"."""
    cleaned = _SLUG_RE.sub("-", (project or "_global").strip().lower()).strip("-")
    return cleaned or "_global"


def slugify_project(project: str) -> str:
    """Normalize a project identifier to a filesystem-safe lowercase slug.

    Names that are already safe keep their plain slug. When characters had to be replaced, a short
    hash of the name is appended, so "My App" and "my-app" get different core files.
    """
    name = (project or "_global").strip().lower()
    slug = _legacy_slug(project)
    if slug == name or slug == "_global":
        return slug
    return f"{slug}-{hashlib.sha256(name.encode('utf-8')).hexdigest()[:6]}"


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
        os.replace(tmp_path, path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


class CoreMemoryManager:
    """Manages tiny always-loaded core memory markdown files."""

    def __init__(
        self,
        data_dir: str | Path,
        max_project_lines: int = 20,
        max_global_lines: int = 15,
    ) -> None:
        self.data_dir = Path(data_dir)
        self.max_project_lines = max_project_lines
        self.max_global_lines = max_global_lines

    def global_path(self) -> Path:
        """Return path to the global core memory file."""
        return self.data_dir / "core_global.md"

    def project_path(self, project: str) -> Path:
        """Return path to a project's core memory file."""
        slug = slugify_project(project)
        if slug == "_global":
            return self.global_path()
        return self.data_dir / "projects" / slug / "core.md"

    def read_lines(self, project: str = "_global") -> list[str]:
        """Read non-empty core lines for global or a project."""
        path = self.project_path(project)
        if not path.exists():
            # Core files written before 0.2.8 live under the old slug; read them until the next write
            # moves the lines to the new path.
            legacy = self.data_dir / "projects" / _legacy_slug(project) / "core.md"
            if _legacy_slug(project) == "_global" or not legacy.exists():
                return []
            path = legacy
        text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
        return [line for line in text.splitlines() if line.strip()]

    def add_line(
        self, line: str, project: str = "_global", demote_index: int | None = None
    ) -> list[str]:
        """Add a line to core memory, enforcing the hard line cap."""
        cleaned = " ".join((line or "").strip().splitlines()).strip()
        if not cleaned:
            raise ValueError("Core memory entry cannot be empty.")
        secret_reason = detect_secret(cleaned)
        if secret_reason:
            raise SecretRefusedError(f"Refused core write: detected {secret_reason}.")

        is_global = slugify_project(project) == "_global"
        cap = self.max_global_lines if is_global else self.max_project_lines
        lines = self.read_lines(project)

        if cleaned in lines:
            return lines

        if len(lines) >= cap:
            if demote_index is None:
                raise ValueError(
                    f"Core memory is at cap ({len(lines)}/{cap} lines). "
                    "Pass demote_index to replace an existing line."
                )
            if not (0 <= demote_index < len(lines)):
                raise IndexError(f"demote_index {demote_index} out of range 0..{len(lines) - 1}.")
            lines.pop(demote_index)

        lines.append(cleaned)
        _atomic_write(self.project_path(project), "\n".join(lines) + "\n")
        return lines

    def remove_line(self, index: int, project: str = "_global") -> list[str]:
        """Remove a line from core memory by zero-based index."""
        lines = self.read_lines(project)
        if not (0 <= index < len(lines)):
            raise IndexError(f"Index {index} out of range 0..{len(lines) - 1}.")
        lines.pop(index)
        content = ("\n".join(lines) + "\n") if lines else ""
        _atomic_write(self.project_path(project), content)
        return lines

    def show_core(self, project: str = "_global") -> str:
        """Render global + project core memory within a compact text block."""
        sections: list[str] = []
        global_lines = self.read_lines("_global")
        if global_lines:
            sections.append("## Global Core\n" + "\n".join(global_lines))

        if slugify_project(project) != "_global":
            proj_lines = self.read_lines(project)
            if proj_lines:
                sections.append(f"## Project Core ({slugify_project(project)})\n" + "\n".join(proj_lines))

        return "\n\n".join(sections) if sections else "(Core memory is empty.)"
