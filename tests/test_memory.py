"""Tests for offline SQLite WAL+FTS5 store, secrets, core caps, and stdio MCP server."""

from __future__ import annotations

import concurrent.futures
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from principal_engineer.memory.core import CoreMemoryManager
from principal_engineer.memory.secrets import SecretRefusedError
from principal_engineer.memory.store import AUTO_CAPTURE_MAX_ROWS, MemoryStore

PKG_ROOT = Path(__file__).resolve().parent.parent / "principal_engineer"


def _worker_write(db_path: str, idx: int) -> str:
    store = MemoryStore(db_path)
    res = store.add(
        title=f"Worker decision {idx}",
        body=f"Concurrent WAL write body number {idx}",
        category="decision",
        project="shared-proj",
    )
    return res["id"]


class TestMemoryQueryFallback(unittest.TestCase):
    def test_extra_query_word_still_finds_the_item(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = MemoryStore(Path(tmp) / "memory.db")
            store.add("Deployment setup", "Deploy with `make ship`. Port is 8081. No Docker.",
                      category="setup_fact", project="app")
            for query in ("deploy script", "deployment deploy target shipping", "make ship"):
                hits = store.search(query, project="app", category="setup_fact")
                self.assertEqual(len(hits), 1, msg=query)
            self.assertEqual(store.search("kubernetes helm", project="app"), [])


class TestMemoryEngine(unittest.TestCase):
    """Verify memory store behavior, concurrency, retention, and MCP stdio protocol."""

    def test_dedupe_supersede_setup_fact_priority_and_like_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "memory.db"
            store = MemoryStore(db_path)

            first = store.add("API base", "v1 endpoint", category="fact", project="app")
            second = store.add("  api   base ", "v2 endpoint", category="fact", project="app")
            self.assertEqual(first["id"], second["id"])
            self.assertEqual(second["action"], "updated")

            sup = store.supersede(first["id"], "API base v3", "v3 endpoint", reason="upgraded")
            self.assertNotEqual(sup["id"], first["id"])

            store.add("Build script", "Run scripts/build.py", category="setup_fact", project="app")
            store.add("Last failure", "script timeout", category="auto_capture", project="app")

            hits = store.search("script", project="app")
            self.assertGreaterEqual(len(hits), 2)
            self.assertEqual(hits[0]["category"], "setup_fact")
            self.assertEqual(hits[-1]["category"], "auto_capture")

            # Superseded item is hidden from default search.
            v2_hits = store.search("v2 endpoint", project="app")
            self.assertNotIn(first["id"], [h["id"] for h in v2_hits])

            # Simulated missing-FTS5 LIKE fallback works identically on the same DB.
            fallback_store = MemoryStore(db_path, force_no_fts5=True)
            self.assertFalse(fallback_store.fts5_enabled)
            like_hits = fallback_store.search("scripts/build.py", project="app")
            self.assertEqual(len(like_hits), 1)
            self.assertEqual(like_hits[0]["category"], "setup_fact")

    def test_secret_refusal_on_store_and_core(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = MemoryStore(Path(tmp) / "memory.db")
            core = CoreMemoryManager(tmp)

            for bad in (
                "AKIAIOSFODNN7EXAMPLE",
                "sk-ant-1234567890abcdefghijklmnop",
                "ghp_1234567890abcdefghijklmnopqrstuv",
                "Bearer abcdefghijklmnopqrstuvwxyz0123456789",
                "-----BEGIN RSA PRIVATE KEY-----\nMIIE...",
                "api_key=super_real_secret_value_12345",
            ):
                with self.assertRaises(SecretRefusedError):
                    store.add("Bad item", bad, category="fact")
                with self.assertRaises(SecretRefusedError):
                    core.add_line(bad)

            # Placeholder strings must still be permitted cleanly.
            ok = store.add("Env template", "api_key=<your_api_key>", category="setup_fact")
            self.assertEqual(ok["action"], "created")

    def test_auto_capture_ttl_and_max_rows_pruning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "memory.db"
            store = MemoryStore(db_path)

            # Seed 504 auto_capture rows + 1 expired (>30d) row in one transaction, then add 1 to trigger pruning.
            now = datetime.now(timezone.utc)
            old_ts = (now - timedelta(days=31)).isoformat(timespec="seconds")
            rows = [
                (
                    "expired0001",
                    "_global",
                    "auto_capture",
                    "Old err",
                    "old err",
                    "old fail",
                    "error",
                    "",
                    old_ts,
                    old_ts,
                )
            ]
            for i in range(AUTO_CAPTURE_MAX_ROWS + 4):
                ts = (now - timedelta(seconds=AUTO_CAPTURE_MAX_ROWS + 10 - i)).isoformat(
                    timespec="seconds"
                )
                rows.append(
                    (
                        f"auto{i:08d}",
                        "_global",
                        "auto_capture",
                        f"Err {i}",
                        f"err {i}",
                        f"failure {i}",
                        "error",
                        "",
                        ts,
                        ts,
                    )
                )
            with store._connect() as con:
                con.executemany(
                    """
                    INSERT INTO items (
                        id, project, category, title, title_norm, body, tags, source,
                        created_at, updated_at, retrieval_count, superseded_by
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, NULL)
                    """,
                    rows,
                )

            store.add("Err latest", "failure latest", category="auto_capture")

            stats = store.stats()
            self.assertEqual(stats["by_category"].get("auto_capture", 0), AUTO_CAPTURE_MAX_ROWS)
            self.assertEqual(store.search("old fail", category="auto_capture"), [])

    def test_core_line_cap_and_demotion(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            core = CoreMemoryManager(tmp, max_project_lines=3, max_global_lines=2)
            core.add_line("Rule 1", project="alpha")
            core.add_line("Rule 2", project="alpha")
            core.add_line("Rule 3", project="alpha")
            with self.assertRaises(ValueError):
                core.add_line("Rule 4", project="alpha")
            lines = core.add_line("Rule 4", project="alpha", demote_index=0)
            self.assertEqual(lines, ["Rule 2", "Rule 3", "Rule 4"])

    def test_concurrent_multiprocess_wal_writes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = str(Path(tmp) / "concurrent.db")
            MemoryStore(db_path)
            with concurrent.futures.ProcessPoolExecutor(max_workers=3) as pool:
                ids = list(pool.map(_worker_write, [db_path] * 9, range(9)))
            self.assertEqual(len(set(ids)), 9)
            self.assertEqual(MemoryStore(db_path).stats()["active_items"], 9)

    def test_mcp_stdio_jsonrpc_handshake_and_tools(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            requests = [
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "test"}},
                },
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "mem_add",
                        "arguments": {
                            "title": "Assets folder",
                            "body": "Static assets live under src/assets/",
                            "category": "setup_fact",
                            "project": "cross-agent",
                        },
                    },
                },
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {
                        "name": "mem_search",
                        "arguments": {"query": "assets", "project": "cross-agent"},
                    },
                },
            ]
            stdin_payload = "\n".join(json.dumps(r) for r in requests) + "\n"
            proc = subprocess.run(
                [sys.executable, "-m", "principal_engineer.memory.mcp_server", "--data-dir", tmp],
                cwd=PKG_ROOT.parent,
                input=stdin_payload,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            out_lines = [line for line in proc.stdout.splitlines() if line.strip()]
            # Exactly 4 responses (notification produces none), every line strictly valid JSON.
            self.assertEqual(len(out_lines), 4)
            responses = [json.loads(line) for line in out_lines]
            self.assertEqual(responses[0]["id"], 1)
            self.assertEqual(len(responses[1]["result"]["tools"]), 4)
            self.assertFalse(responses[2]["result"]["isError"])
            search_data = json.loads(responses[3]["result"]["content"][0]["text"])
            self.assertEqual(search_data["results"][0]["title"], "Assets folder")


if __name__ == "__main__":
    unittest.main()


class TestMcpDefaultProject(unittest.TestCase):
    """An omitted `project` means the current project, not `_global` (found by live evals)."""

    def _add(self, server, **args) -> None:
        resp = server.handle_message({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "mem_add", "arguments": {"title": "Style", "body": "tabs", **args}},
        })
        self.assertNotIn("error", resp)

    def test_omitted_project_uses_default_and_explicit_global_is_kept(self) -> None:
        from principal_engineer.memory.mcp_server import MemoryMCPServer, TOOL_SCHEMAS

        with tempfile.TemporaryDirectory() as tmp:
            server = MemoryMCPServer(tmp, default_project="demo-proj")
            self._add(server)
            self._add(server, title="Global", body="everywhere", project="_global")
            store = MemoryStore(Path(tmp) / "memory.db")
            self.assertEqual([r["title"] for r in store.search("tabs", project="demo-proj")], ["Style"])
            self.assertTrue(store.search("everywhere", project="_global"))
        add = next(s for s in TOOL_SCHEMAS if s["name"] == "mem_add")
        self.assertNotIn("default", add["inputSchema"]["properties"]["project"])
