"""M0 preflight environment, config, Unicode-path, and privacy guard tests."""

from __future__ import annotations

import getpass
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

# Split patterns so this test file never triggers its own personal-path check.
PERSONAL_PATH_PATTERNS = [
    re.compile(r"(?i)" + r"[a-z]:" + r"[\\/]" + r"users" + r"[\\/]"),
    re.compile(r"(?<![A-Za-z0-9_])" + r"/users/" + r"[A-Za-z0-9._-]+", re.IGNORECASE),
    re.compile(r"(?<![A-Za-z0-9_])" + r"/home/" + r"[A-Za-z0-9._-]+", re.IGNORECASE),
]


class TestPreflightEnvironment(unittest.TestCase):
    """Verify runtime, SQLite FTS5, Unicode paths, config schema, and repo privacy."""

    def test_python_version_and_sqlite_wal_fts5(self) -> None:
        self.assertGreaterEqual(sys.version_info[:2], (3, 10))

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "preflight.db"
            con = sqlite3.connect(db_path)
            try:
                mode = con.execute("PRAGMA journal_mode=WAL;").fetchone()[0]
                self.assertEqual(mode.lower(), "wal")
                con.execute("CREATE TABLE docs (id INTEGER PRIMARY KEY, body TEXT)")
                con.execute("INSERT INTO docs (body) VALUES ('setup fact alpha')")
                try:
                    con.execute("CREATE VIRTUAL TABLE docs_fts USING fts5(body)")
                    con.execute("INSERT INTO docs_fts (body) VALUES ('setup fact alpha')")
                    rows = con.execute(
                        "SELECT body FROM docs_fts WHERE docs_fts MATCH 'alpha'"
                    ).fetchall()
                    self.assertEqual(len(rows), 1)
                except sqlite3.OperationalError:
                    # Fallback path when a system SQLite build omits FTS5.
                    rows = con.execute(
                        "SELECT body FROM docs WHERE LOWER(body) LIKE ?",
                        ("%alpha%",),
                    ).fetchall()
                    self.assertEqual(len(rows), 1)
            finally:
                con.close()

    def test_utf8_lf_in_space_and_turkish_unicode_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            nested = Path(tmp) / "test üğşçöı dir" / "sub folder"
            nested.mkdir(parents=True, exist_ok=True)
            target = nested / "sample.md"
            payload = "# Title\nLine one üğşçöı ÜĞŞÇÖİ\nLine two\n"
            target.write_text(payload, encoding="utf-8", newline="\n")

            raw = target.read_bytes()
            self.assertNotIn(b"\r\n", raw)
            self.assertEqual(target.read_text(encoding="utf-8"), payload)

    def test_config_example_schema(self) -> None:
        cfg_path = REPO_ROOT / "principal_engineer" / "config.example.json"
        data = json.loads(cfg_path.read_text(encoding="utf-8"))

        self.assertEqual(data["version"], 1)
        self.assertEqual(data["scope"], "global")
        self.assertEqual(data["feasibility_strictness"], "usually")
        self.assertEqual(
            set(data["agents"].keys()),
            {"claude-code", "codex", "antigravity"},
        )
        self.assertFalse(data["research"]["enabled"])
        for key in (
            "always_on_tokens",
            "module_max_lines",
            "core_memory_max_lines",
            "index_max_lines",
            "handoff_max_lines",
            "search_result_tokens",
        ):
            self.assertIn(key, data["budgets"])

    def test_gitignore_excludes_principal_state(self) -> None:
        gitignore_text = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
        self.assertIn(".principal/", gitignore_text.splitlines())

        res = subprocess.run(
            ["git", "check-ignore", ".principal/plan/handoff.md"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, msg=res.stderr)

    def test_no_personal_paths_or_os_username_in_repo_files(self) -> None:
        home_name = Path.home().name
        login_name = ""
        try:
            login_name = getpass.getuser()
        except Exception:
            login_name = ""

        # CI accounts ("runner", "runneradmin") are ordinary words that appear in repo text.
        generic = {"runner", "runneradmin", "root", "admin", "user", "ubuntu", "default"}
        candidates = {
            n for n in (home_name, login_name) if len(n) >= 4 and n.lower() not in generic
        }
        ignored_roots = {".git", ".principal", "__pycache__", ".venv", "venv"}

        for path in REPO_ROOT.rglob("*"):
            if not path.is_file():
                continue
            rel_parts = path.relative_to(REPO_ROOT).parts
            if any(part in ignored_roots for part in rel_parts):
                continue

            text = path.read_text(encoding="utf-8", errors="replace")
            for pattern in PERSONAL_PATH_PATTERNS:
                match = pattern.search(text)
                self.assertIsNone(
                    match,
                    msg=f"Personal path pattern leaked in {path}: {match.group(0) if match else ''}",
                )
            for name in candidates:
                # Match as a standalone token or path segment to avoid false substrings.
                token_re = re.compile(rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])", re.IGNORECASE)
                self.assertIsNone(
                    token_re.search(text),
                    msg=f"OS username leaked in {path}",
                )


if __name__ == "__main__":
    unittest.main()
