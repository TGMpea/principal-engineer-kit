"""The bootstrap rules must give the agent a `principal` command that works when it is not on PATH."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from principal_engineer.adapters.base import CLI_NOTE_PLACEHOLDER, render_rules

SNIPPET = Path(__file__).resolve().parent.parent / "principal_engineer" / "features" / "core-bootstrap" / "AGENTS.snippet.md"


class TestRenderRules(unittest.TestCase):
    def test_snippet_has_the_placeholder(self) -> None:
        self.assertIn(CLI_NOTE_PLACEHOLDER, SNIPPET.read_text(encoding="utf-8"))

    def test_note_added_when_principal_not_on_path(self) -> None:
        out = render_rules("a\n" + CLI_NOTE_PLACEHOLDER + "\nb\n", "/py thon/python", on_path=False)
        self.assertNotIn("{{", out)
        self.assertIn("not on PATH", out)
        self.assertIn('"/py thon/python"', out)
        self.assertIn("principal_engineer", out)
        self.assertEqual(out.count("\n"), 3)

    def test_line_dropped_when_on_path_or_python_unknown(self) -> None:
        raw = "a\n" + CLI_NOTE_PLACEHOLDER + "\nb\n"
        self.assertEqual(render_rules(raw, "python", on_path=True), "a\nb\n")
        self.assertEqual(render_rules(raw, None, on_path=False), "a\nb\n")

    def test_rendered_command_really_runs(self) -> None:
        out = render_rules(CLI_NOTE_PLACEHOLDER + "\n", sys.executable, on_path=False)
        cmd = out.split("run it as `", 1)[1].split(" <args>`", 1)[0]
        import shlex

        argv = shlex.split(cmd, posix=False)
        argv = [a.strip('"') for a in argv]
        with tempfile.TemporaryDirectory() as tmp:
            res = subprocess.run([*argv, "--data-dir", tmp, "--help"], capture_output=True, text=True, timeout=60)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("principal", res.stdout.lower())


if __name__ == "__main__":
    unittest.main()
