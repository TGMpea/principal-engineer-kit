"""Offline mocked tests for M3 web research cache, reader, providers, MCP, and adapters."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from principal_engineer.research.mcp_server import ResearchMCPServer
from principal_engineer.research.providers import parse_duckduckgo_html, search_provider
from principal_engineer.research import reader
from principal_engineer.research.reader import fetch_clean_page, validate_public_url
from principal_engineer.tools.installer import Installer

PKG_ROOT = Path(__file__).resolve().parent.parent / "principal_engineer"


class TestResearchModule(unittest.TestCase):
    """Verify M3 web research without making any live outbound network calls."""

    def test_clean_reader_reduces_noisy_html_and_respects_focus_query(self) -> None:
        noisy_nav = "".join(f"<li><a href='/nav{i}'>Menu Item {i}</a></li>" for i in range(60))
        noisy_script = "const x = '" + ("abcdef" * 400) + "';"
        raw_html = (
            "<html><head><title>Python Docs</title>"
            "<style>.nav{color:red;}</style>"
            f"<script>{noisy_script}</script></head>"
            f"<body><nav><ul>{noisy_nav}</ul></nav>"
            "<main><h1>SQLite WAL Mode</h1>"
            "<p>Use PRAGMA journal_mode=WAL for concurrent readers and writers.</p>"
            "<p>Another unrelated paragraph about historical releases.</p>"
            "</main><footer>Copyright Example</footer></body></html>"
        )

        res = fetch_clean_page(
            "https://example.org/docs/sqlite",
            focus_query="WAL concurrent",
            fetcher=lambda _u, _t: raw_html,
        )
        self.assertEqual(res["title"], "Python Docs")
        self.assertIn("PRAGMA journal_mode=WAL", res["markdown"])
        self.assertNotIn("Menu Item", res["markdown"])
        self.assertNotIn("abcdef", res["markdown"])
        self.assertGreaterEqual(res["reduction_pct"], 80.0)

    def test_unmatched_focus_query_returns_page_start_not_a_stub(self) -> None:
        body = "".join(f"<p>Paragraph number {i} about unrelated gardening topics and soil.</p>" for i in range(200))
        html = f"<html><body><h3>Navigation</h3>{body}</body></html>"
        _title, md = reader.html_to_clean_markdown(html, focus_query="quantum", max_chars=800)
        self.assertGreater(len(md), 400)
        self.assertIn("no passage matched 'quantum'", md)
        self.assertIn("Paragraph number 0", md)

    def test_ssrf_url_validation_blocks_local_and_private_targets(self) -> None:
        self.assertEqual(
            validate_public_url("https://docs.python.org/3/library/sqlite3.html"),
            "https://docs.python.org/3/library/sqlite3.html",
        )
        for bad in (
            "file:///etc/passwd",
            "http://localhost:8080/admin",
            "http://127.0.0.1/secret",
            "http://169.254.169.254/latest/meta-data/",
            "http://192.168.1.1/",
        ):
            with self.assertRaises(ValueError):
                validate_public_url(bad)

    def test_duckduckgo_parser_and_preferred_source_ranking(self) -> None:
        sample_ddg = (
            '<div class="result">'
            '<a class="result__a" href="https://blog.example.com/guide">Blog Guide</a>'
            '<a class="result__snippet">Third-party overview.</a>'
            '</div>'
            '<div class="result">'
            '<a class="result__a" href="https://docs.python.org/3/library/sqlite3.html">Official SQLite3 Docs</a>'
            '<a class="result__snippet">Python standard library sqlite3 reference.</a>'
            '</div>'
        )
        parsed = parse_duckduckgo_html(sample_ddg)
        self.assertEqual(len(parsed), 2)
        ranked = search_provider(
            "sqlite3 docs",
            provider="duckduckgo",
            preferred_sources=["docs.python.org"],
            http_call=lambda _u, _h, _b, _t: sample_ddg,
        )
        self.assertEqual(ranked[0]["url"], "https://docs.python.org/3/library/sqlite3.html")

    def test_cache_hit_tos_safe_brave_strip_and_task_cap(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            cfg = {
                "research": {
                    "enabled": True,
                    "provider": "duckduckgo",
                    "max_requests_per_task": 2,
                    "cache_ttl_hours": 24,
                }
            }
            (data_dir / "config.json").write_text(json.dumps(cfg), encoding="utf-8")

            calls = 0
            sample_ddg = (
                '<a class="result__a" href="https://example.org/a">Result A</a>'
                '<a class="result__snippet">Snippet A</a>'
            )

            def fake_http(_u: str, _h: dict, _b: bytes | None, _t: int) -> str:
                nonlocal calls
                calls += 1
                return sample_ddg

            srv = ResearchMCPServer(data_dir, http_call=fake_http)
            r1 = srv.web_search("query one", task_id="task-1")
            r2 = srv.web_search("query one", task_id="task-1")
            self.assertFalse(r1["cached"])
            self.assertTrue(r2["cached"])
            self.assertEqual(calls, 1)

            # Second distinct query hits 2/2 cap; third distinct query is blocked.
            srv.web_search("query two", task_id="task-1")
            with self.assertRaises(RuntimeError):
                srv.web_search("query three", task_id="task-1")

            # Brave ToS-safe cache strips raw snippets before storing.
            srv.cache.put(
                "brave-key-1",
                "search",
                "brave",
                [{"title": "Brave Doc", "url": "https://example.com", "snippet": "raw body"}],
            )
            cached_brave = srv.cache.get("brave-key-1")
            self.assertTrue(cached_brave[0]["metadata_only"])
            self.assertNotIn("snippet", cached_brave[0])

    def test_empty_search_is_not_cached_and_explains_itself(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            (data_dir / "config.json").write_text(
                json.dumps({"research": {"enabled": True, "provider": "duckduckgo"}}), encoding="utf-8"
            )
            pages = ["<html>blocked</html>", '<a class="result__a" href="https://example.org/a">A</a>']

            def fake_http(_u: str, _h: dict, _b: bytes | None, _t: int) -> str:
                return pages.pop(0)

            srv = ResearchMCPServer(data_dir, http_call=fake_http)
            first = srv.web_search("same query")
            self.assertEqual(first["results"], [])
            self.assertIn("search failed", first["note"])
            second = srv.web_search("same query")  # would be a stale empty hit if the first were cached
            self.assertFalse(second["cached"])
            self.assertEqual(len(second["results"]), 1)

    def test_research_memory_requires_source_urls(self) -> None:
        from principal_engineer.memory.store import MemoryStore

        with tempfile.TemporaryDirectory() as tmp:
            store = MemoryStore(Path(tmp) / "memory.db")
            with self.assertRaises(ValueError):
                store.add("Lib version", "Latest is 2.3", category="research")
            with self.assertRaises(ValueError):  # one source, not marked unverified
                store.add("Lib version", "Latest is 2.3 https://a.example/x", category="research")
            store.add("Lib version", "Latest is 2.3 https://a.example/x (unverified)", category="research")
            store.add(
                "Lib API", "Call foo() https://a.example/doc and https://b.example/ref", category="research"
            )
            store.add("Other", "plain fact, no url needed", category="fact")

    def test_research_mcp_stdio_handshake_and_adapter_registration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            home = base / "home"
            proj = base / "proj"
            data = base / "data"
            (home / ".claude").mkdir(parents=True)
            (home / ".codex").mkdir(parents=True)
            (home / ".gemini" / "config").mkdir(parents=True)
            proj.mkdir()

            # 1. MCP stdio initialize + tools/list check.
            reqs = [
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "t"}},
                },
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            ]
            proc = subprocess.run(
                [sys.executable, "-m", "principal_engineer.research.mcp_server", "--data-dir", str(data)],
                cwd=PKG_ROOT.parent,
                input="\n".join(json.dumps(r) for r in reqs) + "\n",
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
            self.assertEqual(len(lines), 2)
            tools = json.loads(lines[1])["result"]["tools"]
            self.assertEqual([t["name"] for t in tools], ["web_search", "web_read"])

            # 2. Enabling `research` registers skill + MCP across all 3 agents, and uninstall removes cleanly.
            cfg = json.loads((PKG_ROOT / "config.example.json").read_text(encoding="utf-8"))
            for agent_cfg in cfg["agents"].values():
                agent_cfg["features"].append("research")

            inst = Installer(PKG_ROOT, data_dir=data, home_dir=home, project_dir=proj, env={})
            inst.install(config=cfg, scope="global", dry_run=False)

            ag_mcp = json.loads(
                (home / ".gemini" / "config" / "plugins" / "principal-engineer" / "mcp_config.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertIn("principal-research", ag_mcp["mcpServers"])
            cc_mcp = json.loads((home / ".claude.json").read_text(encoding="utf-8"))
            self.assertIn("principal-research", cc_mcp["mcpServers"])
            codex_toml = (home / ".codex" / "config.toml").read_text(encoding="utf-8")
            self.assertIn("[mcp_servers.principal_research]", codex_toml)

            inst.uninstall(scope="global", dry_run=False)
            self.assertNotIn("principal_research", (home / ".codex" / "config.toml").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
