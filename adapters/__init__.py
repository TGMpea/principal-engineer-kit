"""Cross-platform agent adapters for Principal Engineer."""

from adapters.antigravity import AntigravityAdapter
from adapters.base import AdapterStatus, BaseAdapter, CommandOperation, FileOperation, InstallPlan
from adapters.claude_code import ClaudeCodeAdapter
from adapters.codex import CodexAdapter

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
