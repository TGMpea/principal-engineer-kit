"""Cross-platform agent adapters for Principal Engineer."""

from principal_engineer.adapters.antigravity import AntigravityAdapter
from principal_engineer.adapters.base import AdapterStatus, BaseAdapter, CommandOperation, FileOperation, InstallPlan
from principal_engineer.adapters.claude_code import ClaudeCodeAdapter
from principal_engineer.adapters.codex import CodexAdapter

ALL_ADAPTERS: dict[str, BaseAdapter] = {
    "antigravity": AntigravityAdapter(),
    "claude-code": ClaudeCodeAdapter(),
    "codex": CodexAdapter(),
}

__all__ = [
    "ALL_ADAPTERS",
    "AdapterStatus",
    "AntigravityAdapter",
    "BaseAdapter",
    "ClaudeCodeAdapter",
    "CodexAdapter",
    "CommandOperation",
    "FileOperation",
    "InstallPlan",
]
