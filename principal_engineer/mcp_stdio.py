"""Newline-delimited JSON-RPC loop shared by the memory and research MCP servers.

One bad line must never end the server: the agent would lose the tools for the rest of the
session. Every line gets either a response or, for a notification, nothing.
"""

from __future__ import annotations

import json
import sys
from typing import Any, Callable

Handler = Callable[[dict[str, Any]], "dict[str, Any] | None"]


def configure_utf8_stdio() -> None:
    """MCP speaks UTF-8; Windows Python before 3.15 defaults pipes to the ANSI code page."""
    for stream in (sys.stdin, sys.stdout):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        except (AttributeError, ValueError, OSError):
            continue  # replaced by a test double or not reconfigurable


def error_response(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def params_of(msg: dict[str, Any]) -> dict[str, Any] | None:
    """The request's params as a dict, `{}` when absent, None when malformed."""
    params = msg.get("params")
    if params is None:
        return {}
    return params if isinstance(params, dict) else None


def respond(handle: Handler, line: str, log_name: str) -> dict[str, Any] | None:
    """Response for one input line (None for notifications)."""
    try:
        msg = json.loads(line)
    except json.JSONDecodeError as exc:
        return error_response(None, -32700, f"Parse error: {exc}")
    if not isinstance(msg, dict):
        return error_response(None, -32600, "Invalid request: expected a JSON object (batches are not supported)")
    req_id = msg.get("id")
    try:
        return handle(msg)
    except Exception as exc:  # never let one request end the server
        print(f"[{log_name}] error: {exc}", file=sys.stderr)
        if req_id is None:
            return None
        return error_response(req_id, -32603, f"Internal error: {exc}")


def serve_lines(handle: Handler, log_name: str) -> int:
    configure_utf8_stdio()
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        resp = respond(handle, line, log_name)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0
