"""Pure-Python offline repository map generator with hard line cap."""

from __future__ import annotations

import ast
import fnmatch
import re
from pathlib import Path

from principal_engineer.tools.file_ops import atomic_write_text

DEFAULT_IGNORES = {
    ".git",
    ".principal",
    "__pycache__",
    "node_modules",
    ".venv",
    "venv",
    "dist",
    "build",
    ".pytest_cache",
}

_REGEX_EXTRACTORS: dict[str, re.Pattern[str]] = {
    ".js": re.compile(r"^(?:export\s+)?(?:async\s+)?(?:function|class)\s+([A-Za-z_][A-Za-z0-9_]*)"),
    ".jsx": re.compile(r"^(?:export\s+)?(?:async\s+)?(?:function|class)\s+([A-Za-z_][A-Za-z0-9_]*)"),
    ".ts": re.compile(r"^(?:export\s+)?(?:async\s+)?(?:function|class|interface|type)\s+([A-Za-z_][A-Za-z0-9_]*)"),
    ".tsx": re.compile(r"^(?:export\s+)?(?:async\s+)?(?:function|class|interface|type)\s+([A-Za-z_][A-Za-z0-9_]*)"),
    ".go": re.compile(r"^(?:func\s+(?:\([^)]+\)\s+)?|type\s+)([A-Za-z_][A-Za-z0-9_]*)"),
    ".rs": re.compile(r"^(?:pub\s+)?(?:async\s+)?(?:fn|struct|enum|trait)\s+([A-Za-z_][A-Za-z0-9_]*)"),
    ".cs": re.compile(r"^(?:public|private|internal|protected)?\s*(?:static\s+)?(?:class|struct|interface|enum)\s+([A-Za-z_][A-Za-z0-9_]*)"),
    ".lua": re.compile(r"^(?:local\s+)?function\s+([A-Za-z_][A-Za-z0-9_.:]*)"),
    ".luau": re.compile(r"^(?:local\s+|export\s+)?(?:function|type)\s+([A-Za-z_][A-Za-z0-9_.:]*)"),
}


def _load_gitignore_patterns(root: Path) -> list[str]:
    gi = root / ".gitignore"
    if not gi.exists():
        return []
    patterns: list[str] = []
    for raw in gi.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith("!"):
            continue
        patterns.append(line.rstrip("/"))
    return patterns


def _is_ignored(rel_posix: str, parts: tuple[str, ...], patterns: list[str]) -> bool:
    if any(part in DEFAULT_IGNORES for part in parts):
        return True
    for pat in patterns:
        if fnmatch.fnmatch(rel_posix, pat) or any(fnmatch.fnmatch(p, pat) for p in parts):
            return True
    return False


def _extract_python_symbols(path: Path) -> list[str]:
    try:
        source = path.read_text(encoding="utf-8", errors="replace")
        tree = ast.parse(source)
    except SyntaxError:
        return []
    symbols: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            symbols.append(f"class {node.name}")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            symbols.append(f"def {node.name}()")
    return symbols[:8]


def _extract_regex_symbols(path: Path) -> list[str]:
    pat = _REGEX_EXTRACTORS.get(path.suffix.lower())
    if pat is None:
        return []
    symbols: list[str] = []
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        match = pat.match(raw.strip())
        if match:
            symbols.append(match.group(1))
        if len(symbols) >= 8:
            break
    return symbols


def generate_repomap(
    project_dir: str | Path,
    output_path: str | Path | None = None,
    max_lines: int = 150,
) -> str:
    """Build a compact offline map of repository files and top-level symbols."""
    root = Path(project_dir)
    patterns = _load_gitignore_patterns(root)
    lines: list[str] = [f"# Repository Map: {root.name}", ""]

    entries: list[Path] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        if _is_ignored(rel.as_posix(), rel.parts, patterns):
            continue
        entries.append(path)

    for path in entries:
        if len(lines) >= max_lines - 1:
            lines.append(f"... (truncated at {max_lines} lines; {len(entries)} total files)")
            break
        rel_str = path.relative_to(root).as_posix()
        if path.suffix.lower() == ".py":
            syms = _extract_python_symbols(path)
        else:
            syms = _extract_regex_symbols(path)

        if syms:
            lines.append(f"- `{rel_str}`: {', '.join(syms)}")
        else:
            lines.append(f"- `{rel_str}`")

    rendered = "\n".join(lines[:max_lines]) + "\n"
    if output_path is not None:
        atomic_write_text(output_path, rendered)
    return rendered
