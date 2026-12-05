"""Output-trimming command runner (saves full raw logs, prints failure highlights)."""

from __future__ import annotations

import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

from principal_engineer.tools.file_ops import atomic_write_text, normalize_lf

_FAILURE_RE = re.compile(
    r"(?i)\b(error|failed|failure|exception|traceback|assertionerror|fatal|panic)\b"
)


def _slugify_cmd(cmd: Sequence[str]) -> str:
    raw = "-".join(Path(part).stem for part in cmd[:2])
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "-", raw).strip("-").lower()
    return cleaned or "command"


def trim_output_text(
    raw_text: str,
    exit_code: int,
    log_path: Path,
    max_lines: int = 60,
    tail_lines: int = 20,
) -> str:
    """Condense raw command output to failing excerpts + tail within `max_lines`."""
    lines = normalize_lf(raw_text).splitlines()
    status = "PASS" if exit_code == 0 else "FAIL"
    out: list[str] = [
        f"[{status}] exit={exit_code} total_lines={len(lines)} full_log={log_path}"
    ]

    if exit_code != 0:
        highlights: list[str] = []
        seen: set[int] = set()
        for idx, line in enumerate(lines):
            if _FAILURE_RE.search(line):
                for ctx_i in range(max(0, idx - 1), min(len(lines), idx + 2)):
                    if ctx_i not in seen:
                        seen.add(ctx_i)
                        highlights.append(lines[ctx_i])
                if len(highlights) >= max_lines - tail_lines - 6:
                    break
        if highlights:
            out.append("--- Failure Excerpts ---")
            out.extend(highlights)

    tail = lines[-tail_lines:] if lines else []
    if tail:
        out.append(f"--- Last {len(tail)} Lines ---")
        out.extend(tail)

    if len(out) > max_lines:
        head_budget = max(2, max_lines - len(tail) - 2)
        out = out[:head_budget] + ["... (middle trimmed; read full_log for details) ..."] + out[-len(tail) - 1 :]

    return "\n".join(out[:max_lines]) + "\n"


def run_trimmed(
    cmd: Sequence[str],
    log_dir: str | Path,
    cwd: str | Path | None = None,
    max_lines: int = 60,
    tail_lines: int = 20,
) -> tuple[int, str, Path]:
    """Execute `cmd` with shell=False, write raw output to `log_dir`, return trimmed text."""
    if not cmd:
        raise ValueError("Command cannot be empty.")

    target_dir = Path(log_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    log_path = target_dir / f"{ts}-{_slugify_cmd(cmd)}.log"

    proc = subprocess.run(
        list(cmd),
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        shell=False,
        check=False,
    )
    raw = proc.stdout or ""
    atomic_write_text(log_path, raw)
    trimmed = trim_output_text(
        raw, proc.returncode, log_path, max_lines=max_lines, tail_lines=tail_lines
    )
    return proc.returncode, trimmed, log_path
