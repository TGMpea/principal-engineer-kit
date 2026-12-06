"""Pure-Python JSON-RPC 2.0 stdio MCP server for Principal Engineer memory."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from principal_engineer.memory.core import CoreMemoryManager
from principal_engineer.memory.secrets import SecretRefusedError
from principal_engineer.memory.store import VALID_CATEGORIES, MemoryStore

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "principal-memory", "version": "0.2.0"}

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "name": "mem_search",
        "description": "Search shared local memory (setup_fact ranked first, max 5 short snippets).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search keywords"},
                "project": {"type": "string", "description": "Optional project slug"},
                "category": {
                    "type": "string",
                    "enum": list(VALID_CATEGORIES),
                    "description": "Optional category filter",
                },
                "limit": {"type": "integer", "minimum": 1, "maximum": 5, "default": 5},
            },
            "required": ["query"],
        },
    },
    {
        "name": "mem_add",
        "description": "Save or update a local memory entry (rejects secrets automatically).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "body": {"type": "string"},
                "category": {
                    "type": "string",
                    "enum": list(VALID_CATEGORIES),
                    "default": "fact",
                },
                "project": {"type": "string", "description": "Project slug. Defaults to the current project (working directory name); use `_global` only for facts that apply to every project."},
                "tags": {"type": "string", "default": ""},
            },
            "required": ["title", "body"],
        },
    },
    {
        "name": "mem_supersede",
        "description": "Replace an outdated memory item while preserving its lineage.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "old_id": {"type": "string"},
                "title": {"type": "string"},
                "body": {"type": "string"},
                "reason": {"type": "string", "default": ""},
            },
            "required": ["old_id", "title", "body"],
        },
    },
    {
        "name": "mem_core",
        "description": "Read the tiny always-relevant core memory lines for global and project scope.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project": {"type": "string", "description": "Project slug. Defaults to the current project (working directory name); use `_global` only for facts that apply to every project."},
            },
        },
    },
]


class MemoryMCPServer:
    """Handles MCP JSON-RPC requests against a MemoryStore and CoreMemoryManager."""

    def __init__(self, data_dir: str | Path, default_project: str | None = None) -> None:
        self.data_dir = Path(data_dir)
        # Agents launch the server in the project folder; an omitted `project` means that project,
        # not `_global` (live evals: agents saved project facts globally when the schema said so).
        self.default_project = default_project or Path.cwd().name or "_global"
        self.store = MemoryStore(self.data_dir / "memory.db")
        self.core = CoreMemoryManager(self.data_dir)

    def handle_message(self, msg: dict[str, Any]) -> dict[str, Any] | None:
        """Process one JSON-RPC message; return response dict or None for notifications."""
        method = msg.get("method")
        req_id = msg.get("id")
        params = msg.get("params") or {}

        if req_id is None:
            # Notifications (e.g. notifications/initialized) produce no response.
            return None

        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": SERVER_INFO,
                },
            }

        if method == "ping":
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}

        if method == "tools/list":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"tools": TOOL_SCHEMAS},
            }

        if method == "tools/call":
            return self._handle_tool_call(req_id, params)

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }

    def _handle_tool_call(self, req_id: Any, params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        args = params.get("arguments") or {}

        try:
            if name == "mem_search":
                results = self.store.search(
                    query=str(args.get("query", "")),
                    project=args.get("project"),
                    category=args.get("category"),
                    limit=int(args.get("limit", 5)),
                )
                payload = json.dumps({"results": results}, ensure_ascii=False)
            elif name == "mem_add":
                res = self.store.add(
                    title=str(args.get("title", "")),
                    body=str(args.get("body", "")),
                    category=str(args.get("category", "fact")),
                    project=str(args.get("project") or self.default_project),
                    tags=str(args.get("tags", "")),
                )
                payload = json.dumps(res, ensure_ascii=False)
            elif name == "mem_supersede":
                res = self.store.supersede(
                    old_id=str(args.get("old_id", "")),
                    title=str(args.get("title", "")),
                    body=str(args.get("body", "")),
                    reason=str(args.get("reason", "")),
                )
                payload = json.dumps(res, ensure_ascii=False)
            elif name == "mem_core":
                payload = self.core.show_core(str(args.get("project") or self.default_project))
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": f"Unknown tool: {name}"}],
                        "isError": True,
                    },
                }

            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": payload}],
                    "isError": False,
                },
            }
        except (SecretRefusedError, ValueError, KeyError) as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": str(exc)}],
                    "isError": True,
                },
            }
        except Exception as exc:  # pragma: no cover - defensive fallback
            print(f"[principal-memory] error: {exc}", file=sys.stderr)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": f"Internal error: {exc}"}],
                    "isError": True,
                },
            }


def serve_stdio(data_dir: Path, project_dir: Path | None = None) -> int:
    """Run blocking newline-delimited JSON-RPC loop over stdin/stdout."""
    default_project = project_dir.name if project_dir is not None else None
    server = MemoryMCPServer(data_dir, default_project=default_project)
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            err_resp = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }
            sys.stdout.write(json.dumps(err_resp) + "\n")
            sys.stdout.flush()
            continue

        resp = server.handle_message(msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Principal Engineer Memory MCP Server")
    parser.add_argument(
        "--data-dir",
        default=str(Path.home() / ".principal"),
        help="Directory holding memory.db and core memory files.",
    )
    parser.add_argument(
        "--project-dir",
        default=None,
        help="Workspace folder whose name is the default project (for hosts that start the server in another cwd).",
    )
    args = parser.parse_args(argv)
    return serve_stdio(Path(args.data_dir), Path(args.project_dir) if args.project_dir else None)


if __name__ == "__main__":
    raise SystemExit(main())
