"""Built-in defaults for the `budgets` and `verify` config sections (one place for every fallback).

`config.example.json` may set stricter values (it turns `feasibility_required` on); these are what the
code uses when a key is missing from the user's config.
"""

from __future__ import annotations

from typing import Any, Mapping

BUDGET_DEFAULTS: dict[str, int] = {
    "always_on_tokens": 350,
    "module_max_lines": 40,
    "core_memory_max_lines": 20,
    "index_max_lines": 40,
    "handoff_max_lines": 30,
    "search_result_tokens": 400,
}

VERIFY_DEFAULTS: dict[str, Any] = {
    "patterns_block_stop": False,
    "feasibility_required": False,
    "evidence_claims_block": False,
    "card_required_min_files": 3,
    "max_consecutive_blocks": 3,
    "unconfirmed_message_block": True,
}


def budget_limit(budgets: Mapping[str, Any] | None, key: str) -> int:
    """Integer budget from a `budgets` section, falling back to BUDGET_DEFAULTS."""
    return int((budgets or {}).get(key, BUDGET_DEFAULTS[key]))


def verify_flag(config: Mapping[str, Any] | None, key: str) -> bool:
    """Boolean `verify.<key>` from a whole config, falling back to VERIFY_DEFAULTS."""
    section = (config or {}).get("verify") or {}
    return bool(section.get(key, VERIFY_DEFAULTS[key]))
