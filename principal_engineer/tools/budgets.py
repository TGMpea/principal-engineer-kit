"""Offline token and line-count budget verification."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from principal_engineer.defaults import budget_limit
from principal_engineer.memory.core import CoreMemoryManager
from principal_engineer.memory.mcp_server import TOOL_SCHEMAS
from principal_engineer.memory.store import MemoryStore


def estimate_tokens(text: str) -> int:
    """Deterministic conservative offline token estimate (~4 chars per token)."""
    if not text:
        return 0
    return math.ceil(len(text) / 4)


def count_lines(text: str) -> int:
    """Count lines in LF-normalized text."""
    if not text:
        return 0
    return len(text.replace("\r\n", "\n").splitlines())


def measure_token_report(
    repo_root: str | Path,
    budgets: dict[str, int] | None = None,
    data_dir: str | Path | None = None,
    project_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Measure always-loaded text, module line caps, MCP schema, and search overhead."""
    root = Path(repo_root)
    proj = Path(project_dir) if project_dir else root
    cfg_budgets = dict(budgets or {})
    if not cfg_budgets and (root / "config.example.json").exists():
        cfg_budgets = json.loads(
            (root / "config.example.json").read_text(encoding="utf-8")
        ).get("budgets", {})

    always_on_limit = budget_limit(cfg_budgets, "always_on_tokens")
    module_max_lines = budget_limit(cfg_budgets, "module_max_lines")
    core_max_lines = budget_limit(cfg_budgets, "core_memory_max_lines")
    index_max_lines = budget_limit(cfg_budgets, "index_max_lines")
    handoff_max_lines = budget_limit(cfg_budgets, "handoff_max_lines")
    search_token_limit = budget_limit(cfg_budgets, "search_result_tokens")

    failures: list[str] = []

    snippet_path = root / "features" / "core-bootstrap" / "AGENTS.snippet.md"
    snippet_text = snippet_path.read_text(encoding="utf-8") if snippet_path.exists() else ""
    always_on_tokens = estimate_tokens(snippet_text)
    if always_on_tokens > always_on_limit:
        failures.append(
            f"Always-on snippet exceeds token cap: {always_on_tokens} > {always_on_limit}"
        )

    skill_lines: dict[str, int] = {}
    for skill_file in sorted((root / "features").glob("*/SKILL.md")):
        lines = count_lines(skill_file.read_text(encoding="utf-8"))
        rel = skill_file.relative_to(root).as_posix()
        skill_lines[rel] = lines
        if lines > module_max_lines:
            failures.append(f"{rel} exceeds module_max_lines: {lines} > {module_max_lines}")

    index_path = proj / ".principal" / "plan" / "index.md"
    index_lines = count_lines(index_path.read_text(encoding="utf-8", errors="replace")) if index_path.exists() else 0
    if index_lines > index_max_lines:
        failures.append(f"plan index.md exceeds cap: {index_lines} > {index_max_lines}")

    handoff_path = proj / ".principal" / "plan" / "handoff.md"
    handoff_lines = (
        count_lines(handoff_path.read_text(encoding="utf-8", errors="replace")) if handoff_path.exists() else 0
    )
    if handoff_lines > handoff_max_lines:
        failures.append(f"plan handoff.md exceeds cap: {handoff_lines} > {handoff_max_lines}")

    core_tokens = 0
    core_lines = 0
    if data_dir is not None:
        core_mgr = CoreMemoryManager(data_dir, max_project_lines=core_max_lines)
        core_lines = len(core_mgr.read_lines(proj.name))
        core_tokens = estimate_tokens(core_mgr.show_core(proj.name))
        if core_lines > core_max_lines:
            failures.append(f"core.md exceeds cap: {core_lines} > {core_max_lines}")

    mcp_schema_tokens = estimate_tokens(json.dumps(TOOL_SCHEMAS))

    sample_search_tokens = 0
    if data_dir is not None and (Path(data_dir) / "memory.db").exists():
        store = MemoryStore(Path(data_dir) / "memory.db")
        results = store.search(query="", project=proj.name, limit=5)
        sample_search_tokens = estimate_tokens(json.dumps(results))
    else:
        # Worst-case simulated 5-item search payload at 120-char snippet cap.
        worst_case = [
            {
                "id": "abcdef123456",
                "project": "sample-proj",
                "category": "setup_fact",
                "title": "Sample setup fact title",
                "snippet": "x" * 120,
            }
            for _ in range(5)
        ]
        sample_search_tokens = estimate_tokens(json.dumps(worst_case))

    if sample_search_tokens > search_token_limit:
        failures.append(
            f"Memory search payload exceeds cap: {sample_search_tokens} > {search_token_limit}"
        )

    return {
        "passed": len(failures) == 0,
        "failures": failures,
        "metrics": {
            "always_on_tokens": always_on_tokens,
            "always_on_limit": always_on_limit,
            "session_start_tokens": always_on_tokens + core_tokens,
            "mcp_schema_tokens": mcp_schema_tokens,
            "sample_search_tokens": sample_search_tokens,
            "search_result_limit": search_token_limit,
            "skill_lines": skill_lines,
            "index_lines": index_lines,
            "handoff_lines": handoff_lines,
            "core_lines": core_lines,
        },
    }
