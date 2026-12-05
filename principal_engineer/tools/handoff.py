"""Overwritten handoff note generator (near-zero LLM token cost)."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any

from principal_engineer.memory.store import MemoryStore
from principal_engineer.tools.file_ops import atomic_write_text

_STATUS_RE = re.compile(r"(?im)^\s*-\s*\*\*Status:\*\*\s*`?([^`\n]+)`?")


def _parse_cards(cards_dir: Path) -> dict[str, list[str]]:
    buckets: dict[str, list[str]] = {"in_progress": [], "done": [], "pending": [], "blocked": []}
    if not cards_dir.exists():
        return buckets
    for card in sorted(cards_dir.glob("*.md")):
        text = card.read_text(encoding="utf-8", errors="replace")
        match = _STATUS_RE.search(text)
        raw_status = (match.group(1).strip().lower() if match else "pending").split()[0]
        key = raw_status if raw_status in buckets else "pending"
        buckets[key].append(card.name)
    return buckets


def _git_changes(project_dir: Path) -> list[str]:
    if not (project_dir / ".git").exists():
        return []
    try:
        res = subprocess.run(
            ["git", "status", "--short"],
            cwd=project_dir,
            capture_output=True,
            text=True,
            timeout=5,
            shell=False,
            check=False,
        )
        if res.returncode != 0:
            return []
        lines = [line.strip() for line in res.stdout.splitlines() if line.strip()]
        return lines[:6]
    except OSError:
        return []


def build_handoff(
    project_dir: str | Path,
    store: MemoryStore | None = None,
    project_slug: str | None = None,
    next_step: str = "",
    traps: str = "",
    max_lines: int = 30,
) -> Path:
    """Assemble and overwrite `.principal/plan/handoff.md` within `max_lines`."""
    root = Path(project_dir)
    plan_dir = root / ".principal" / "plan"
    handoff_path = plan_dir / "handoff.md"
    cards = _parse_cards(plan_dir / "cards")
    git_lines = _git_changes(root)
    slug = project_slug or root.name

    mem_items: list[dict[str, Any]] = []
    if store is not None:
        mem_items = store.recent(project=slug, limit=5)

    lines: list[str] = [
        "# Handoff Note",
        "",
        f"- **Active Cards:** {', '.join(cards['in_progress']) or 'none'}",
        f"- **Blocked Cards:** {', '.join(cards['blocked']) or 'none'}",
        f"- **Pending Cards:** {', '.join(cards['pending'][:5]) or 'none'}",
        f"- **Done Cards:** {', '.join(cards['done'][-3:]) or 'none'}",
    ]

    if git_lines:
        lines.append(f"- **Working Tree ({len(git_lines)} shown):** " + "; ".join(git_lines[:4]))
    else:
        lines.append("- **Working Tree:** clean or non-git directory")

    if mem_items:
        summary = "; ".join(f"[{m['category']}] {m['title']}" for m in mem_items[:4])
        lines.append(f"- **Recent Memory:** {summary}")

    clean_next = " ".join((next_step or "").split())
    clean_traps = " ".join((traps or "").split())
    lines.append(f"- **Next Step:** {clean_next or 'Read index.md and the active card.'}")
    if clean_traps:
        lines.append(f"- **Known Traps:** {clean_traps}")

    capped = lines[: max(5, max_lines)]
    atomic_write_text(handoff_path, "\n".join(capped) + "\n")
    return handoff_path
