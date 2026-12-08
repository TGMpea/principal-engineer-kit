"""Cross-platform atomic file operations, marker blocks, and runtime checks."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any


def normalize_lf(text: str) -> str:
    """Normalize CRLF/CR line endings to LF."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def sha256_bytes(data: bytes) -> str:
    """Return hex SHA-256 digest of bytes."""
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    """Return hex SHA-256 digest of UTF-8 LF text."""
    return sha256_bytes(normalize_lf(text).encode("utf-8"))


def _read_umask() -> int:
    mask = os.umask(0)
    os.umask(mask)
    return mask


# Read once at import: os.umask can only be read by setting it, which is not thread-safe later.
_UMASK = _read_umask()


def _default_file_mode() -> int:
    """Mode a plain `open(path, "w")` would give a new file (0o666 minus the umask)."""
    return 0o666 & ~_UMASK


def atomic_write_text(path: str | Path, content: str) -> None:
    """Write UTF-8 LF text atomically via a same-directory temp file.

    A symlink is followed, so the link stays and its target gets the new text (dotfile managers).
    An existing file keeps its permission bits; a new file gets the umask default, not mkstemp's 0600.
    """
    target = Path(path)
    if target.is_symlink():
        target = Path(os.path.realpath(target))
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        mode = target.stat().st_mode & 0o7777
    except OSError:
        mode = _default_file_mode()
    normalized = normalize_lf(content)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp-", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(normalized)
        with contextlib.suppress(OSError):
            os.chmod(tmp_path, mode)
        os.replace(tmp_path, target)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def _marker_bounds(style: str, block_id: str) -> tuple[str, str]:
    if style == "md":
        return (
            f"<!-- PRINCIPAL:BEGIN id={block_id} -->",
            f"<!-- PRINCIPAL:END id={block_id} -->",
        )
    if style == "toml":
        return (
            f"# PRINCIPAL:BEGIN id={block_id}",
            f"# PRINCIPAL:END id={block_id}",
        )
    raise ValueError(f"Unsupported marker style: {style}")


def upsert_marked_block(
    existing: str, block_id: str, inner_content: str, style: str = "md"
) -> str:
    """Insert or replace a marked block while leaving all user text untouched."""
    begin, end = _marker_bounds(style, block_id)
    body = normalize_lf(inner_content).strip("\n")
    block = f"{begin}\n{body}\n{end}"
    text = normalize_lf(existing)

    pattern = re.compile(
        rf"{re.escape(begin)}\n.*?\n{re.escape(end)}",
        flags=re.DOTALL,
    )
    if pattern.search(text):
        updated = pattern.sub(lambda _m: block, text, count=1)
        return updated if updated.endswith("\n") else updated + "\n"

    stripped = text.rstrip("\n")
    if not stripped:
        return block + "\n"
    return f"{stripped}\n\n{block}\n"


def remove_marked_block(existing: str, block_id: str, style: str = "md") -> str:
    """Remove a marked block cleanly without altering surrounding user content."""
    begin, end = _marker_bounds(style, block_id)
    text = normalize_lf(existing)
    pattern = re.compile(
        rf"(?:\n\n)?{re.escape(begin)}\n.*?\n{re.escape(end)}(?:\n)?",
        flags=re.DOTALL,
    )
    cleaned = pattern.sub("\n", text).strip("\n")
    return (cleaned + "\n") if cleaned else ""


def extract_marked_block(existing: str, block_id: str, style: str = "md") -> str | None:
    """Return the exact marked block if present, else None."""
    begin, end = _marker_bounds(style, block_id)
    pattern = re.compile(
        rf"{re.escape(begin)}\n.*?\n{re.escape(end)}",
        flags=re.DOTALL,
    )
    match = pattern.search(normalize_lf(existing))
    return match.group(0) if match else None


def read_json_dict(path: Path) -> dict[str, Any]:
    """Read a JSON object from disk, or return an empty dict if missing."""
    if not path.exists():
        return {}
    raw = path.read_text(encoding="utf-8-sig").strip()
    if not raw:
        return {}
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {path}, got {type(data).__name__}")
    return data


def render_json_with_keys(
    existing_text: str, section_key: str, managed_items: dict[str, Any]
) -> str:
    """Merge namespaced keys under `section_key` in a JSON object without dropping user keys."""
    existing_text = existing_text.lstrip("﻿")
    data = json.loads(existing_text) if existing_text.strip() else {}
    if not isinstance(data, dict):
        raise ValueError("Root JSON value must be an object.")
    section = dict(data.get(section_key) or {})
    for key, val in managed_items.items():
        section[key] = val
    data[section_key] = section
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def remove_json_keys(
    existing_text: str, section_key: str, key_prefix: str
) -> str:
    """Remove keys starting with `key_prefix` under `section_key`."""
    if not existing_text.strip():
        return "{}\n"
    data = json.loads(existing_text.lstrip("﻿"))  # Notepad / PowerShell 5.1 add a BOM
    if not isinstance(data, dict):
        return existing_text
    section = data.get(section_key)
    if isinstance(section, dict):
        filtered = {k: v for k, v in section.items() if not k.startswith(key_prefix)}
        if filtered:
            data[section_key] = filtered
        else:
            data.pop(section_key, None)
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def is_venv_python(exe_path: str | None = None) -> bool:
    """Return True when the current interpreter runs inside a virtual environment."""
    if exe_path and Path(exe_path).resolve() != Path(sys.executable).resolve():
        return any(part.lower() in {".venv", "venv", "virtualenv"} for part in Path(exe_path).parts)
    return sys.prefix != getattr(sys, "base_prefix", sys.prefix)


def check_python_executable(exe_path: str) -> tuple[bool, str]:
    """Verify that a recorded Python executable path exists and runs `--version`."""
    target = Path(exe_path)
    if not target.exists():
        return False, f"Recorded Python path does not exist: {exe_path}"
    try:
        res = subprocess.run(
            [str(target), "--version"],
            capture_output=True,
            text=True,
            timeout=5,
            shell=False,
            check=False,
        )
    except OSError as exc:
        return False, f"Failed to execute {exe_path}: {exc}"
    if res.returncode != 0:
        return False, f"Python exited {res.returncode}: {res.stderr.strip()}"
    version_out = (res.stdout or res.stderr).strip()
    return True, version_out
