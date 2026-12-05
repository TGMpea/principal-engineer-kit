"""Local-first, zero-dependency persistent memory package."""

from principal_engineer.memory.core import CoreMemoryManager
from principal_engineer.memory.secrets import SecretRefusedError, detect_secret
from principal_engineer.memory.store import VALID_CATEGORIES, MemoryStore

__all__ = [
    "CoreMemoryManager",
    "MemoryStore",
    "SecretRefusedError",
    "VALID_CATEGORIES",
    "detect_secret",
]
