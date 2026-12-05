"""Secret detection to prevent storing credentials in local memory."""

from __future__ import annotations

import math
import re

SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("OpenAI/Stripe-style API key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")),
    ("GitHub token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("GitHub fine-grained PAT", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("Bearer token", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{20,}")),
    (
        "PEM private key",
        re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
    ),
    (
        "Credential assignment",
        re.compile(
            r"(?i)\b(?:password|passwd|pwd|api[_-]?key|secret|access[_-]?token|auth[_-]?token|private[_-]?key)\b\s*[:=]\s*['\"]?([^\s'\"]{8,})['\"]?"
        ),
    ),
]

_PLACEHOLDER_HINTS = {
    "changeme",
    "placeholder",
    "example",
    "your_api_key",
    "your-api-key",
    "redacted",
    "<token>",
    "<secret>",
}

_LONG_TOKEN_RE = re.compile(r"\b[A-Za-z0-9+/_-]{32,}=*\b")


class SecretRefusedError(ValueError):
    """Raised when memory input contains suspected secrets."""


def _shannon_entropy(value: str) -> float:
    if not value:
        return 0.0
    counts: dict[str, int] = {}
    for ch in value:
        counts[ch] = counts.get(ch, 0) + 1
    length = len(value)
    return -sum((c / length) * math.log2(c / length) for c in counts.values())


def _is_high_entropy_token(token: str) -> bool:
    if len(token) < 32:
        return False
    # Ignore obvious hex digests or lowercase identifiers without mixed classes.
    has_upper = any(c.isupper() for c in token)
    has_lower = any(c.islower() for c in token)
    has_digit = any(c.isdigit() for c in token)
    if (has_upper + has_lower + has_digit) < 2:
        return False
    return _shannon_entropy(token) >= 4.2


def detect_secret(text: str) -> str | None:
    """Return a safe reason label if `text` appears to contain a secret, else None."""
    if not text:
        return None
    for label, pattern in SECRET_PATTERNS:
        match = pattern.search(text)
        if not match:
            continue
        if match.lastindex:
            captured = match.group(1).strip().lower()
            if captured in _PLACEHOLDER_HINTS or captured.startswith("<"):
                continue
        return label

    for token in _LONG_TOKEN_RE.findall(text):
        if _is_high_entropy_token(token):
            return "high-entropy token"
    return None
