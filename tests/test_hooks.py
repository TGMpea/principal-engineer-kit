"""Tests for cross-platform hook normalization, capture, and loop guards."""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path

from principal_engineer.memory.core import CoreMemoryManager
from principal_engineer.memory.store import MemoryStore
from principal_engineer.tools.hook_runner import handle_hook_event


class TestHookRunner(unittest.TestCase):
    """Verify Antigravity camelCase and Claude Code snake_case hook handling."""

    def test_session_start_injection_formats(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            proj_dir = Path(tmp) / "demo-proj"
            (proj_dir / ".principal" / "plan").mkdir(parents=True)
            (proj_dir / ".principal" / "plan" / "handoff.md").write_text(
                "# Handoff Note\n- **Next Step:** Continue tests\n",
                encoding="utf-8",
            )
            CoreMemoryManager(data_dir).add_line("Prefer pure stdlib.", project="demo-proj")

            code_ag, out_ag = handle_hook_event(
                "antigravity",
                "session_start",
                {"workspacePaths": [str(proj_dir)]},
                data_dir,
            )
            self.assertEqual(code_ag, 0)
            self.assertIsInstance(out_ag, dict)
            injected = out_ag["injectSteps"][0]["systemMessage"]["systemMessage"]
            self.assertIn("Prefer pure stdlib.", injected)
            self.assertIn("Continue tests", injected)

            code_cc, out_cc = handle_hook_event(
                "claude-code",
                "session_start",
                {"cwd": str(proj_dir)},
                data_dir,
            )
            self.assertEqual(code_cc, 0)
            self.assertIsInstance(out_cc, str)
            self.assertIn("Prefer pure stdlib.", out_cc)

    def test_post_tool_auto_captures_errors_and_skips_secrets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            proj_dir = Path(tmp) / "demo-proj"
            proj_dir.mkdir()

            handle_hook_event(
                "antigravity",
                "post_tool",
                {
                    "cwd": str(proj_dir),
                    "toolCall": {"name": "run_command", "args": {"CommandLine": "pytest"}},
                    "error": "exit status 1",
                },
                data_dir,
            )
            # Secret-containing error must not be saved.
            handle_hook_event(
                "claude-code",
                "post_tool",
                {
                    "cwd": str(proj_dir),
                    "tool_name": "Bash",
                    "tool_input": {"command": "curl -H 'Authorization: Bearer secret_token_12345678901234567890'"},
                    "tool_error": "exit status 1",
                },
                data_dir,
            )

            store = MemoryStore(data_dir / "memory.db")
            rows = store.search("pytest", project="demo-proj", category="auto_capture")
            self.assertEqual(len(rows), 1)
            self.assertEqual(store.search("curl", project="demo-proj", category="auto_capture"), [])

    def test_pre_compact_and_stop_loop_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            proj_dir = Path(tmp) / "demo-proj"
            (proj_dir / ".principal" / "plan" / "cards").mkdir(parents=True)
            (proj_dir / ".principal" / "plan" / "cards" / "001.md").write_text(
                "# Card 1\n- **Status:** `in_progress`\n", encoding="utf-8"
            )

            handle_hook_event("claude-code", "pre_compact", {"cwd": str(proj_dir)}, data_dir)
            handoff = (proj_dir / ".principal" / "plan" / "handoff.md").read_text(encoding="utf-8")
            self.assertIn("001.md", handoff)

            # Done card without evidence must block Antigravity and Claude Code once, then allow via loop guard.
            (proj_dir / ".principal" / "plan" / "cards" / "002.md").write_text(
                "# Card 2\n- **Status:** `done`\n\n## Evidence\n- Pending\n",
                encoding="utf-8",
            )

            code_ag, out_ag = handle_hook_event(
                "antigravity",
                "stop",
                {"cwd": str(proj_dir), "continuationActive": False},
                data_dir,
            )
            self.assertEqual(code_ag, 0)
            self.assertEqual(out_ag["decision"], "continue")
            self.assertIn("002.md", out_ag["reason"])

            code_cc, out_cc = handle_hook_event(
                "claude-code",
                "stop",
                {"cwd": str(proj_dir), "stop_hook_active": False},
                data_dir,
            )
            self.assertEqual(code_cc, 2)
            self.assertIsNone(out_cc)

            # Loop guard prevents infinite re-blocking when continuation/stop_hook_active is True.
            code_ag_loop, out_ag_loop = handle_hook_event(
                "antigravity",
                "stop",
                {"cwd": str(proj_dir), "continuationActive": True},
                data_dir,
            )
            self.assertEqual(code_ag_loop, 0)
            self.assertEqual(out_ag_loop, {"decision": "allow"})

            code_cc_loop, _ = handle_hook_event(
                "claude-code",
                "stop",
                {"cwd": str(proj_dir), "stop_hook_active": True},
                data_dir,
            )
            self.assertEqual(code_cc_loop, 0)

    def test_stop_hook_patterns_are_warn_only_by_default(self) -> None:
        import subprocess

        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            proj_dir = Path(tmp) / "repo"
            proj_dir.mkdir()
            subprocess.run(["git", "init"], cwd=proj_dir, capture_output=True, check=True)
            subprocess.run(
                ["git", "config", "user.email", "t@example.com"],
                cwd=proj_dir,
                capture_output=True,
                check=True,
            )
            subprocess.run(
                ["git", "config", "user.name", "Tester"],
                cwd=proj_dir,
                capture_output=True,
                check=True,
            )
            f = proj_dir / "code.py"
            f.write_text("def ok():\n    return 1\n", encoding="utf-8")
            subprocess.run(["git", "add", "code.py"], cwd=proj_dir, capture_output=True, check=True)
            subprocess.run(["git", "commit", "-m", "init"], cwd=proj_dir, capture_output=True, check=True)

            # Introduce a TODO in diff: Stop must warn, NOT block by default.
            f.write_text("def ok():\n    # TODO: refactor\n    return 1\n", encoding="utf-8")
            code, out = handle_hook_event(
                "antigravity", "stop", {"cwd": str(proj_dir)}, data_dir
            )
            self.assertEqual(code, 0)
            self.assertEqual(out, {"decision": "allow"})


if __name__ == "__main__":
    unittest.main()


class TestConsecutiveBlockLimit(unittest.TestCase):
    """Agents that never send a loop flag (Antigravity) must not be blocked forever."""

    def _project(self, tmp: str) -> tuple[Path, Path]:
        data_dir = Path(tmp) / "data"
        proj_dir = Path(tmp) / "demo-proj"
        cards = proj_dir / ".principal" / "plan" / "cards"
        cards.mkdir(parents=True)
        (cards / "001.md").write_text(
            "# Card\n- **Status:** done\n\n## Evidence\nTBD\n", encoding="utf-8"
        )
        return data_dir, proj_dir

    def _stop(self, data_dir: Path, proj_dir: Path):
        return handle_hook_event("antigravity", "stop", {"cwd": str(proj_dir)}, data_dir)

    def test_allows_after_max_consecutive_blocks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, proj_dir = self._project(tmp)
            for _ in range(3):
                _, out = self._stop(data_dir, proj_dir)
                self.assertEqual(out["decision"], "continue")
            _, out = self._stop(data_dir, proj_dir)
            self.assertEqual(out, {"decision": "allow"})
            # counter reset: blocks again afterwards
            _, out = self._stop(data_dir, proj_dir)
            self.assertEqual(out["decision"], "continue")

    def test_passing_stop_resets_counter(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, proj_dir = self._project(tmp)
            card = proj_dir / ".principal" / "plan" / "cards" / "001.md"
            for _ in range(2):
                self._stop(data_dir, proj_dir)
            card.write_text("# Card\n- **Status:** done\n\n## Evidence\n`ok` ran 3 tests\n", encoding="utf-8")
            self.assertEqual(self._stop(data_dir, proj_dir)[1], {"decision": "allow"})
            card.write_text("# Card\n- **Status:** done\n\n## Evidence\nTBD\n", encoding="utf-8")
            for _ in range(3):
                self.assertEqual(self._stop(data_dir, proj_dir)[1]["decision"], "continue")

    def test_limit_is_configurable_and_codex_exits_zero_when_released(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, proj_dir = self._project(tmp)
            data_dir.mkdir()
            (data_dir / "config.json").write_text(
                '{"verify": {"max_consecutive_blocks": 1}}', encoding="utf-8"
            )
            code, _ = handle_hook_event("codex", "stop", {"cwd": str(proj_dir)}, data_dir)
            self.assertEqual(code, 2)
            code, out = handle_hook_event("codex", "stop", {"cwd": str(proj_dir)}, data_dir)
            self.assertEqual((code, out), (0, None))


class TestMultiFileSessionNeedsCard(unittest.TestCase):
    """>= card_required_min_files edited files in one session require a card + feasibility note."""

    def _edit(self, data_dir: Path, proj: Path, name: str, tool: str = "Write") -> None:
        handle_hook_event(
            "claude-code", "post_tool",
            {"cwd": str(proj), "tool_name": tool, "tool_input": {"file_path": str(proj / name)}}, data_dir,
        )

    def _stop(self, data_dir: Path, proj: Path):
        return handle_hook_event("codex", "stop", {"cwd": str(proj)}, data_dir)

    def _setup(self, tmp: str, cfg: str = '{"verify": {"feasibility_required": true}}') -> tuple[Path, Path]:
        data_dir, proj = Path(tmp) / "data", Path(tmp) / "my proj"
        proj.mkdir()
        data_dir.mkdir()
        (data_dir / "config.json").write_text(cfg, encoding="utf-8")
        handle_hook_event("claude-code", "session_start", {"cwd": str(proj), "source": "startup"}, data_dir)
        return data_dir, proj

    def test_three_edits_without_card_block_and_card_plus_note_release(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, proj = self._setup(tmp)
            self._edit(data_dir, proj, "a.py")
            self._edit(data_dir, proj, "b.py", tool="Edit")
            self._edit(data_dir, proj, "a.py")  # same file twice counts once
            self._edit(data_dir, proj, "README.md", tool="Read")  # reads never count
            self.assertEqual(self._stop(data_dir, proj)[0], 0)  # 2 files: fine
            self._edit(data_dir, proj, "tests/test_a.py")
            self._edit(data_dir, proj, ".principal/plan/x.md")  # plan files never count
            self.assertEqual(self._stop(data_dir, proj)[0], 2)
            plan = proj / ".principal" / "plan"
            (plan / "cards").mkdir(parents=True)
            (plan / "cards" / "001.md").write_text(
                "# C\n- **Status:** done\n\n## Evidence\n- `python -m unittest` ran 3 tests OK\n", encoding="utf-8")
            self.assertEqual(self._stop(data_dir, proj)[0], 2)  # still no feasibility note
            (plan / "feasibility.md").write_text(
                "Goal: validate input\nAssumptions: none\nRiskiest assumption: callers pass str\n"
                "Stop condition: more than one hour\nSize: small\n", encoding="utf-8")
            self.assertEqual(self._stop(data_dir, proj), (0, None))

    def test_new_session_resets_and_threshold_zero_disables(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, proj = self._setup(tmp)
            for n in ("a.py", "b.py", "c.py"):
                self._edit(data_dir, proj, n)
            handle_hook_event("claude-code", "session_start", {"cwd": str(proj), "source": "compact"}, data_dir)
            self.assertEqual(self._stop(data_dir, proj)[0], 2)  # compaction keeps the scope
            handle_hook_event("claude-code", "session_start", {"cwd": str(proj), "source": "startup"}, data_dir)
            self.assertEqual(self._stop(data_dir, proj)[0], 0)
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, proj = self._setup(tmp, '{"verify": {"card_required_min_files": 0}}')
            for n in ("a.py", "b.py", "c.py"):
                self._edit(data_dir, proj, n)
            self.assertEqual(self._stop(data_dir, proj)[0], 0)

    def test_files_written_by_shell_commands_count(self) -> None:
        """Live Codex run 2026-12-08: files were written with PowerShell Set-Content, no edit tool fired."""
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, proj = self._setup(tmp)
            for n in ("add.py", "sub.py"):
                (proj / n).write_text("x = 1\n", encoding="utf-8")
            (proj / ".principal" / "plan").mkdir(parents=True)
            (proj / ".principal" / "plan" / "handoff.md").write_text("h\n", encoding="utf-8")
            (proj / "node_modules").mkdir()
            (proj / "node_modules" / "dep.js").write_text("x\n", encoding="utf-8")
            self.assertEqual(self._stop(data_dir, proj)[0], 0)  # 2 files; plan and deps never count
            (proj / "mul.py").write_text("x = 1\n", encoding="utf-8")
            self.assertEqual(self._stop(data_dir, proj)[0], 2)

    def test_files_older_than_the_session_do_not_count(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, proj = Path(tmp) / "data", Path(tmp) / "my proj"
            proj.mkdir()
            data_dir.mkdir()
            (data_dir / "config.json").write_text('{"verify": {"feasibility_required": true}}', encoding="utf-8")
            for n in ("a.py", "b.py", "c.py"):
                (proj / n).write_text("x\n", encoding="utf-8")
                old = time.time() - 3600
                os.utime(proj / n, (old, old))
            handle_hook_event("claude-code", "session_start", {"cwd": str(proj), "source": "startup"}, data_dir)
            self.assertEqual(self._stop(data_dir, proj)[0], 0)

    def test_codex_apply_patch_paths_count(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, proj = self._setup(tmp)
            patch = "*** Begin Patch\n*** Add File: a.py\n+x\n*** Update File: b.py\n*** Add File: c.py\n*** End Patch"
            handle_hook_event(
                "codex", "post_tool", {"cwd": str(proj), "tool_name": "apply_patch", "tool_input": {"input": patch}},
                data_dir,
            )
            self.assertEqual(self._stop(data_dir, proj)[0], 2)


class TestHookLog(unittest.TestCase):
    def test_main_appends_to_hooks_log(self) -> None:
        import tempfile
        from pathlib import Path

        from principal_engineer.tools.hook_runner import main

        import io
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp, mock.patch("sys.stdin", io.StringIO("")):
            code = main(["--agent", "antigravity", "--event", "session_start", "--data-dir", tmp])
            self.assertEqual(code, 0)
            log = (Path(tmp) / "hooks.log").read_text(encoding="utf-8")
            self.assertIn("agent=antigravity event=session_start exit=0", log)


class TestCodexOutputContract(unittest.TestCase):
    """Live-verified against codex-cli 0.174.0: plain-text SessionStart stdout is rejected."""

    def test_codex_session_start_emits_hook_specific_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            code, out = handle_hook_event(
                "codex", "session_start", {"cwd": str(Path(tmp) / "p")}, Path(tmp) / "data"
            )
            self.assertEqual(code, 0)
            self.assertIsInstance(out, dict)
            spec = out["hookSpecificOutput"]
            self.assertEqual(spec["hookEventName"], "SessionStart")
            self.assertIn("Session context loaded", spec["additionalContext"])

    def test_codex_stop_blocks_with_exit_2_and_stderr(self) -> None:
        import contextlib
        import io

        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "p"
            cards = proj / ".principal" / "plan" / "cards"
            cards.mkdir(parents=True)
            (cards / "001.md").write_text(
                "# Card 1\n- **Status:** `done`\n\n## Evidence\n- Pending test run\n",
                encoding="utf-8",
            )
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code, _ = handle_hook_event("codex", "stop", {"cwd": str(proj)}, Path(tmp) / "data")
            self.assertEqual(code, 2)
            self.assertIn("Evidence", err.getvalue())


class TestCodexOutputContract(unittest.TestCase):
    """Live-verified against codex-cli 0.174.0: plain-text SessionStart stdout is rejected."""

    def test_codex_session_start_emits_hook_specific_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            code, out = handle_hook_event(
                "codex", "session_start", {"cwd": str(Path(tmp) / "p")}, Path(tmp) / "data"
            )
            self.assertEqual(code, 0)
            self.assertIsInstance(out, dict)
            spec = out["hookSpecificOutput"]
            self.assertEqual(spec["hookEventName"], "SessionStart")
            self.assertIn("Session context loaded", spec["additionalContext"])

    def test_codex_stop_blocks_with_exit_2_and_stderr(self) -> None:
        import contextlib
        import io

        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "p"
            cards = proj / ".principal" / "plan" / "cards"
            cards.mkdir(parents=True)
            (cards / "001.md").write_text(
                "# Card 1\n- **Status:** `done`\n\n## Evidence\n- Pending test run\n",
                encoding="utf-8",
            )
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code, _ = handle_hook_event("codex", "stop", {"cwd": str(proj)}, Path(tmp) / "data")
            self.assertEqual(code, 2)
            self.assertIn("Evidence", err.getvalue())


class TestClaudeHookCommandRunsThroughBash(unittest.TestCase):
    """Claude Code runs hook commands through bash, also on Windows (Git Bash eats backslashes)."""

    def test_installed_command_runs_in_bash_with_spaces_in_paths(self) -> None:
        import json
        import shutil
        import subprocess
        import tempfile

        from principal_engineer.tools.installer import Installer

        bash = shutil.which("bash")
        if bash is None:
            self.skipTest("bash not available")
        repo = Path(__file__).resolve().parent.parent / "principal_engineer"
        cfg = json.loads((repo / "config.example.json").read_text(encoding="utf-8"))
        for name, entry in cfg["agents"].items():
            entry["enabled"] = name == "claude-code"
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            home, proj, data = base / "home dir", base / "my proj", base / "data dir"
            (home / ".claude").mkdir(parents=True)
            proj.mkdir()
            Installer(repo, data_dir=data, home_dir=home, project_dir=proj, env={}).install(
                config=cfg, scope="project"
            )
            settings = json.loads((proj / ".claude" / "settings.json").read_text(encoding="utf-8"))
            for event in ("SessionStart", "Stop"):
                command = settings["hooks"][event][0]["hooks"][0]["command"]
                res = subprocess.run(
                    [bash, "-c", command], input=json.dumps({"cwd": str(proj)}),
                    capture_output=True, text=True, encoding="utf-8", timeout=60,
                )
                self.assertEqual(res.returncode, 0, msg=f"{event}: {res.stderr}")
            log = (data / "hooks.log").read_text(encoding="utf-8")
            self.assertIn("event=session_start", log)
            self.assertIn("event=stop", log)
