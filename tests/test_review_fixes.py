"""Regression tests for the 2026-12-08 pre-share review (memory, research, panel, verify, hooks, adapters)."""

from __future__ import annotations

import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from principal_engineer.adapters.claude_code import ClaudeCodeAdapter
from principal_engineer.adapters.codex import _toml_string
from principal_engineer.mcp_stdio import respond
from principal_engineer.memory.mcp_server import MemoryMCPServer
from principal_engineer.memory.secrets import detect_secret
from principal_engineer.memory.store import MemoryStore
from principal_engineer.research.cache import cache_key
from principal_engineer.research.reader import validate_public_url
from principal_engineer.tools import hook_runner, verify
from principal_engineer.tools.file_ops import remove_json_keys

PKG = Path(__file__).resolve().parent.parent / "principal_engineer"


def _card(proj: Path, text: str) -> None:
    d = proj / ".principal" / "plan" / "cards"
    d.mkdir(parents=True, exist_ok=True)
    (d / "a.md").write_text(text, encoding="utf-8")


def _feas(proj: Path, text: str) -> None:
    d = proj / ".principal" / "plan"
    d.mkdir(parents=True, exist_ok=True)
    (d / "feasibility.md").write_text(text, encoding="utf-8")


class TestMemoryAndMcp(unittest.TestCase):
    def test_search_defaults_to_current_project(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            server = MemoryMCPServer(tmp, default_project="projA")
            server.store.add(title="deploy", body="projB deploys with make ship", category="fact", project="projB")
            server.store.add(title="deploy", body="projA deploys with tox", category="fact", project="projA")
            resp = server.handle_message({"id": 1, "method": "tools/call",
                                          "params": {"name": "mem_search", "arguments": {"query": "deploy"}}})
            results = json.loads(resp["result"]["content"][0]["text"])["results"]
            self.assertEqual({r["project"] for r in results}, {"projA"})

    def test_malformed_requests_get_errors_not_a_crash(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            handle = MemoryMCPServer(tmp, default_project="p").handle_message
            codes = [
                respond(handle, line, "t")["error"]["code"]
                for line in ("[]", "5", '{"id":2,"method":"tools/call","params":[1]}',
                             '{"id":3,"method":"tools/call","params":{"name":"mem_search","arguments":[1]}}')
            ]
            self.assertEqual(codes, [-32600, -32600, -32602, -32602])

    def test_secret_filter_catches_common_forms_and_spares_paths(self) -> None:
        for text in ("DB_PASSWORD=Sup3rSecretValue", "OPENAI_API_KEY=abcd1234efgh5678",
                     '{"password": "hunter2hunter2"}', "postgres://admin:S3cretPassw0rd@db.internal:5432/app"):
            self.assertIsNotNone(detect_secret(text), text)
        for text in ("D:/tools/x/AppData/Local/Programs/Python/Python312/python.exe",
                     "https://github.com/anthropics/claude-code/blob/main/CHANGELOG.md",
                     "Password: required for staging login"):
            self.assertIsNone(detect_secret(text), text)

    def test_non_ascii_search_and_literal_percent(self) -> None:
        for no_fts in (False, True):
            with tempfile.TemporaryDirectory() as tmp:
                store = MemoryStore(Path(tmp) / "m.db", force_no_fts5=no_fts)
                store.add(title="Über uns", body="Seite", category="fact", project="p")
                store.add(title="other", body="plain", category="fact", project="p")
                self.assertEqual([r["title"] for r in store.search("ÜBER", project="p")], ["Über uns"])
                self.assertEqual(store.search("%", project="p"), [])


class TestResearch(unittest.TestCase):
    def test_url_cache_key_keeps_case(self) -> None:
        self.assertNotEqual(cache_key("read", "reader", "https://e.com/Foo?id=AbC"),
                            cache_key("read", "reader", "https://e.com/foo?id=abc"))
        self.assertEqual(cache_key("search", "ddg", "Python"), cache_key("search", "ddg", "python"))

    def test_ssrf_literal_forms_blocked(self) -> None:
        for url in ("http://localhost.:8080/", "http://foo.localhost/", "http://100.64.0.1/",
                    "http://2130706433/", "http://127.1/", "http://0177.0.0.1/", "http://[::ffff:127.0.0.1]/"):
            with self.assertRaises(ValueError, msg=url):
                validate_public_url(url)
        self.assertEqual(validate_public_url("https://example.com/x"), "https://example.com/x")


class TestVerifyParsing(unittest.TestCase):
    def test_bold_or_empty_status_does_not_crash(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp)
            _card(proj, "Status: **done**\n")
            self.assertTrue(verify._check_evidence(proj))
            _card(proj, "Status:   \n")
            self.assertEqual(verify._check_evidence(proj), [])
            self.assertEqual(verify._check_feasibility(proj), [])

    def test_empty_field_does_not_take_next_line(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp)
            _card(proj, "Status: in_progress\n")
            _feas(proj, "Goal:\nAssumptions:\nRiskiest assumption:\nStop condition:\nSize:\n")
            self.assertIn("Goal, Assumptions", verify._check_feasibility(proj)[0])
            _feas(proj, "Unverified: X\nDecision:\nNotes: later\n")
            self.assertTrue(verify._check_unverified(proj))

    def test_inline_placeholder_evidence_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp)
            _card(proj, "Status: done\nEvidence: TBD\nNext Step: none\n")
            self.assertTrue(verify._check_evidence(proj))

    def test_hedge_ignores_plain_negatives(self) -> None:
        for msg in ("I didn't find any other callers of parse().",
                    "This is not a breaking change; check the diff below."):
            self.assertIsNone(verify._HEDGE_RE.search(msg), msg)
        self.assertIsNotNone(verify._HEDGE_RE.search("I could not confirm that the API exists."))

    def test_short_recorded_command_does_not_cover_cited_one(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj, data = Path(tmp) / "p", Path(tmp) / "d"
            _card(proj, "Status: done\n## Evidence\n- `python -m pytest tests/test_tools.py`\n")
            data.mkdir()
            (data / verify.COMMAND_LOG).write_text(
                json.dumps({"project": str(proj.resolve()), "command": "ls"}) + "\n", encoding="utf-8")
            with mock.patch.object(verify, "_recorded_commands", return_value=["ls"]):
                self.assertTrue(verify._check_evidence_claims(proj, data))

    def test_untracked_and_non_ascii_files_are_scanned(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp)
            if subprocess.run(["git", "init", "-q"], cwd=proj, check=False).returncode != 0:
                self.skipTest("git not available")
            (proj / "değer.py").write_text("def g(): pass\n", encoding="utf-8")
            found = verify._check_patterns(proj)
            self.assertTrue(any(f.startswith("patterns: değer.py:1") for f in found), found)


class TestHooksAndAdapters(unittest.TestCase):
    def test_hook_reads_stdin_bytes_as_utf8(self) -> None:
        payload = json.dumps({"cwd": "C:/proj é名"}, ensure_ascii=False).encode("utf-8")
        fake = io.TextIOWrapper(io.BytesIO(payload), encoding="cp1252")
        with mock.patch.object(sys, "stdin", fake):
            self.assertEqual(hook_runner._read_stdin_payload()["cwd"], "C:/proj é名")

    def test_runtime_config_falls_back_to_packaged_example(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = hook_runner._load_runtime_config(Path(tmp))
            self.assertTrue(cfg["verify"]["feasibility_required"])

    def test_remove_json_keys_accepts_bom(self) -> None:
        text = "\ufeff" + json.dumps({"mcpServers": {"principal-memory": {}, "mine": {}}})
        self.assertEqual(json.loads(remove_json_keys(text, "mcpServers", "principal-")), {"mcpServers": {"mine": {}}})

    def test_toml_string_outside_bmp_parses(self) -> None:
        try:
            import tomllib
        except ImportError:  # Python 3.10
            self.skipTest("tomllib needs Python 3.11+")
        value = "C:/py\U0001F600/python.exe"
        self.assertEqual(tomllib.loads(f"a = {_toml_string(value)}")["a"], value)

    def test_global_mcp_file_follows_claude_config_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_dir = Path(tmp) / "cfg"
            _cfg, _rules, mcp_file = ClaudeCodeAdapter()._base_dirs(
                Path(tmp) / "home", Path(tmp) / "proj", "global", {"CLAUDE_CONFIG_DIR": str(cfg_dir)})
            self.assertEqual(mcp_file, cfg_dir / ".claude.json")

    def test_panel_escapes_server_values(self) -> None:
        js = (PKG / "panel" / "web" / "app.js").read_text(encoding="utf-8")
        templates = re.findall(r"innerHTML\s*=\s*`([^`]*)`", js)
        raw = [m for tpl in templates for m in re.findall(r"\$\{(item\.\w+|c\.\w+|fileName)\b", tpl)]
        self.assertEqual(raw, [], "server values must go through esc() in innerHTML")


if __name__ == "__main__":
    unittest.main()
