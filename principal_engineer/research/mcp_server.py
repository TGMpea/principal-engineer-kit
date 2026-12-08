"""Pure-Python JSON-RPC 2.0 stdio MCP server for cached, trimmed web research."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from principal_engineer.research.cache import ResearchCache, cache_key
from principal_engineer.research.providers import HttpCaller, load_api_key, search_provider
from principal_engineer.research.reader import FetcherFn, fetch_clean_page, validate_public_url

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "principal-research", "version": "0.2.6"}

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "name": "web_search",
        "description": "Search the web via cached provider (returns up to 5 compact title/url/snippet items).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "max_results": {"type": "integer", "minimum": 1, "maximum": 5, "default": 5},
                "task_id": {"type": "string", "default": "default"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "web_read",
        "description": "Fetch a public URL and extract clean, query-trimmed Markdown (no raw HTML).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string"},
                "focus_query": {"type": "string", "default": ""},
                "task_id": {"type": "string", "default": "default"},
            },
            "required": ["url"],
        },
    },
]


class ResearchMCPServer:
    """Cached, rate-capped web research MCP server."""

    def __init__(
        self,
        data_dir: str | Path,
        *,
        http_call: HttpCaller | None = None,
        page_fetcher: FetcherFn | None = None,
    ) -> None:
        self.data_dir = Path(data_dir)
        cfg = self._load_research_cfg()
        self.provider = str(cfg.get("provider") or "duckduckgo").lower()
        self.max_requests_per_task = int(cfg.get("max_requests_per_task", 10))
        self.preferred_sources = list(cfg.get("preferred_sources") or [])
        ttl_hours = int(cfg.get("cache_ttl_hours", 24))
        self.cache = ResearchCache(self.data_dir / "research_cache.db", ttl_hours=ttl_hours)
        self.http_call = http_call
        self.page_fetcher = page_fetcher

    def _load_research_cfg(self) -> dict[str, Any]:
        cfg_path = self.data_dir / "config.json"
        if not cfg_path.exists():
            return {}
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
            return dict(data.get("research") or {})
        except Exception:
            return {}

    def web_search(
        self, query: str, max_results: int = 5, task_id: str = "default"
    ) -> dict[str, Any]:
        clean_q = (query or "").strip()
        if not clean_q:
            raise ValueError("Query cannot be empty.")

        key = cache_key("search", self.provider, clean_q, str(max_results))
        cached = self.cache.get(key)
        if cached is not None:
            return {"cached": True, "provider": self.provider, "results": cached}

        used = self.cache.count_task_requests(task_id)
        if used >= self.max_requests_per_task:
            raise RuntimeError(
                f"Research request cap reached ({used}/{self.max_requests_per_task}) for task '{task_id}'."
            )

        api_key = load_api_key(self.data_dir, self.provider)
        results = search_provider(
            clean_q,
            provider=self.provider,
            api_key=api_key,
            max_results=max_results,
            preferred_sources=self.preferred_sources,
            http_call=self.http_call,
        )
        self.cache.record_request(task_id, self.provider, "search", key[:12])
        if not results:
            # Never cache an empty answer: a blocked or changed page would otherwise look
            # like "no results" for the whole TTL.
            hint = (
                "Search returned no parsable results. DuckDuckGo's HTML endpoint can block "
                "automated requests or change markup; if this repeats, set research.provider to "
                "brave, tavily or exa with an API key in <data_dir>/secrets.json. "
                "Do not treat this as 'nothing exists': say the search failed."
                if self.provider == "duckduckgo"
                else "Search returned no results for this query."
            )
            return {"cached": False, "provider": self.provider, "results": [], "note": hint}
        self.cache.put(key, "search", self.provider, results)
        return {"cached": False, "provider": self.provider, "results": results}

    def web_read(
        self, url: str, focus_query: str = "", task_id: str = "default"
    ) -> dict[str, Any]:
        safe_url = validate_public_url(url)
        key = cache_key("read", "reader", safe_url, focus_query)
        cached = self.cache.get(key)
        if cached is not None:
            return {"cached": True, **cached}

        used = self.cache.count_task_requests(task_id)
        if used >= self.max_requests_per_task:
            raise RuntimeError(
                f"Research request cap reached ({used}/{self.max_requests_per_task}) for task '{task_id}'."
            )

        page = fetch_clean_page(
            safe_url, focus_query=focus_query, fetcher=self.page_fetcher
        )
        self.cache.record_request(task_id, "reader", "read", key[:12])
        self.cache.put(key, "read", "reader", page)
        return {"cached": False, **page}

    def handle_message(self, msg: dict[str, Any]) -> dict[str, Any] | None:
        method = msg.get("method")
        req_id = msg.get("id")
        params = msg.get("params") or {}

        if req_id is None:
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
            return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOL_SCHEMAS}}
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
            if name == "web_search":
                out = self.web_search(
                    query=str(args.get("query", "")),
                    max_results=int(args.get("max_results", 5)),
                    task_id=str(args.get("task_id", "default")),
                )
            elif name == "web_read":
                out = self.web_read(
                    url=str(args.get("url", "")),
                    focus_query=str(args.get("focus_query", "")),
                    task_id=str(args.get("task_id", "default")),
                )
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
                    "content": [
                        {"type": "text", "text": json.dumps(out, ensure_ascii=False)}
                    ],
                    "isError": False,
                },
            }
        except Exception as exc:
            print(f"[principal-research] error: {exc}", file=sys.stderr)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": str(exc)}],
                    "isError": True,
                },
            }


def serve_stdio(data_dir: Path) -> int:
    server = ResearchMCPServer(data_dir)
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            sys.stdout.write(
                json.dumps(
                    {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(exc)}}
                )
                + "\n"
            )
            sys.stdout.flush()
            continue
        resp = server.handle_message(msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Principal Engineer Research MCP Server")
    parser.add_argument("--data-dir", default=str(Path.home() / ".principal"))
    args = parser.parse_args(argv)
    return serve_stdio(Path(args.data_dir))


if __name__ == "__main__":
    raise SystemExit(main())
