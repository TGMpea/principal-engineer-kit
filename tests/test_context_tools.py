"""Tests for handoff overwrite, 10+ card resume, repomap, trim_run, and budgets."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

from principal_engineer.memory.store import MemoryStore
from principal_engineer.tools.budgets import measure_token_report
from principal_engineer.tools.handoff import build_handoff
from principal_engineer.tools.repomap import generate_repomap
from principal_engineer.tools.trim_run import run_trimmed

PKG_ROOT = Path(__file__).resolve().parent.parent / "principal_engineer"


class TestContextTools(unittest.TestCase):
    """Verify near-zero token context engines and size budgets."""

    def test_handoff_overwrites_and_handles_ten_plus_cards(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "sample-proj"
            cards_dir = proj / ".principal" / "plan" / "cards"
            cards_dir.mkdir(parents=True, exist_ok=True)
            for i in range(1, 13):
                status = "done" if i <= 4 else ("in_progress" if i == 5 else "pending")
                (cards_dir / f"{i:03d}-task.md").write_text(
                    f"# Task {i}\n- **Status:** `{status}`\n",
                    encoding="utf-8",
                )

            store = MemoryStore(Path(tmp) / "mem.db")
            store.add("Layout rule", "Sources in src/", category="setup_fact", project="sample-proj")

            # Write twice to verify overwrite (never grows).
            path1 = build_handoff(proj, store=store, next_step="Finish card 005")
            len1 = len(path1.read_text(encoding="utf-8").splitlines())
            path2 = build_handoff(proj, store=store, next_step="Finish card 005", traps="Check cap")
            text2 = path2.read_text(encoding="utf-8")
            lines2 = text2.splitlines()

            self.assertLessEqual(len1, 30)
            self.assertLessEqual(len(lines2), 30)
            self.assertIn("005-task.md", text2)
            self.assertIn("Layout rule", text2)

    def test_repomap_respects_gitignore_and_max_lines(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp)
            (proj / ".gitignore").write_text("ignored_dir/\n", encoding="utf-8")
            (proj / "ignored_dir").mkdir()
            (proj / "ignored_dir" / "secret.py").write_text("def hidden(): pass\n", encoding="utf-8")

            (proj / "app.py").write_text(
                "class Engine:\n    pass\n\ndef run_app():\n    return 1\n",
                encoding="utf-8",
            )
            for i in range(40):
                (proj / f"mod_{i:02d}.ts").write_text(
                    f"export function fn_{i}() {{}}\n", encoding="utf-8"
                )

            out = generate_repomap(proj, max_lines=20)
            lines = out.splitlines()
            self.assertLessEqual(len(lines), 20)
            self.assertIn("class Engine", out)
            self.assertIn("def run_app()", out)
            self.assertNotIn("secret.py", out)

    def test_trim_run_condenses_long_failing_log(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log_dir = Path(tmp) / "logs"
            script = (
                "for i in range(2500):\n"
                "    print(f'noise line {i}')\n"
                "print('ERROR: assertion failed in widget_test.py:42')\n"
                "for i in range(2500):\n"
                "    print(f'trailing noise {i}')\n"
                "raise SystemExit(1)\n"
            )
            code, trimmed, log_path = run_trimmed(
                [sys.executable, "-c", script],
                log_dir=log_dir,
                max_lines=50,
                tail_lines=15,
            )
            self.assertEqual(code, 1)
            self.assertTrue(log_path.exists())
            self.assertGreater(len(log_path.read_text(encoding="utf-8").splitlines()), 4900)
            self.assertLessEqual(len(trimmed.splitlines()), 50)
            self.assertIn("ERROR: assertion failed", trimmed)

    def test_m1_token_budgets_pass(self) -> None:
        report = measure_token_report(PKG_ROOT)
        self.assertTrue(report["passed"], msg=report["failures"])
        self.assertLessEqual(report["metrics"]["always_on_tokens"], 350)
        self.assertLessEqual(report["metrics"]["sample_search_tokens"], 400)


if __name__ == "__main__":
    unittest.main()
