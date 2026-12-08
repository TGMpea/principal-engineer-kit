"""Plan persistence: cards -> handoff -> session start / compaction round trips."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from principal_engineer.tools.handoff import build_handoff
from principal_engineer.tools.hook_runner import handle_hook_event

_REPO = Path(__file__).resolve().parent.parent


def _card(proj: Path, name: str, status: str, extra: str = "") -> None:
    cards = proj / ".principal" / "plan" / "cards"
    cards.mkdir(parents=True, exist_ok=True)
    (cards / name).write_text(f"# {name}\n- **Status:** {status}\n{extra}", encoding="utf-8")


def _handoff(proj: Path) -> str:
    return (proj / ".principal" / "plan" / "handoff.md").read_text(encoding="utf-8")


class TestHandoffContent(unittest.TestCase):
    def test_status_variants_map_to_buckets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "p"
            _card(proj, "a.md", "in progress")
            _card(proj, "b.md", "`in-progress`")
            _card(proj, "c.md", "IN_PROGRESS")
            _card(proj, "d.md", "blocked")
            _card(proj, "e.md", "weird")
            build_handoff(proj)
            text = _handoff(proj)
            self.assertIn("**Active Cards:** a.md, b.md, c.md", text)
            self.assertIn("**Blocked Cards:** d.md", text)
            self.assertIn("**Pending Cards:** e.md", text)

    def test_overwrite_only_and_line_cap(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "p"
            for i in range(50):
                _card(proj, f"{i:03}.md", "pending")
            build_handoff(proj, next_step="first")
            build_handoff(proj, next_step="second")
            text = _handoff(proj)
            self.assertNotIn("first", text)
            self.assertIn("second", text)
            self.assertEqual(text.count("# Handoff Note"), 1)
            self.assertLessEqual(len(text.splitlines()), 30)

    def test_auto_refresh_keeps_agent_written_next_and_traps(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "p"
            _card(proj, "a.md", "in_progress")
            build_handoff(proj, next_step="Wire the parser", traps="Windows CRLF")
            _card(proj, "b.md", "blocked")
            build_handoff(proj)  # what Stop/PreCompact do
            text = _handoff(proj)
            self.assertIn("**Next Step:** Wire the parser", text)
            self.assertIn("**Known Traps:** Windows CRLF", text)
            self.assertIn("**Blocked Cards:** b.md", text)
            # An explicit call replaces both, including dropping stale traps.
            build_handoff(proj, next_step="Ship it")
            text = _handoff(proj)
            self.assertIn("Ship it", text)
            self.assertNotIn("Windows CRLF", text)

    def test_default_next_step_not_treated_as_agent_text(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "p"
            _card(proj, "a.md", "pending")
            build_handoff(proj)
            build_handoff(proj)
            self.assertEqual(_handoff(proj).count("Read index.md and the active card."), 1)

    def test_corrupt_previous_handoff_does_not_crash(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "p"
            _card(proj, "a.md", "pending")
            (proj / ".principal" / "plan" / "handoff.md").write_bytes(b"\xff\xfe\x00bad")
            build_handoff(proj)
            self.assertIn("# Handoff Note", _handoff(proj))


def _feasibility(proj: Path) -> None:
    """An active card needs a filled feasibility note (the packaged config requires it)."""
    plan = proj / ".principal" / "plan"
    plan.mkdir(parents=True, exist_ok=True)
    (plan / "feasibility.md").write_text(
        "Goal: ship the task\nAssumptions: none\nRiskiest assumption: the API exists\n"
        "Stop condition: tests pass\nSize: small\n",
        encoding="utf-8",
    )


class TestPlanCycle(unittest.TestCase):
    def test_full_cycle_stop_then_session_start(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "data"
            proj = Path(tmp) / "demo-proj"
            _card(proj, "001-task.md", "in_progress")
            _feasibility(proj)

            code, _ = handle_hook_event("claude-code", "stop", {"cwd": str(proj)}, data)
            self.assertEqual(code, 0)
            self.assertIn("001-task.md", _handoff(proj))

            code, out = handle_hook_event(
                "claude-code", "session_start", {"cwd": str(proj), "source": "startup"}, data
            )
            self.assertEqual(code, 0)
            self.assertIn("001-task.md", out)

    def test_stop_without_plan_dir_creates_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "bare"
            proj.mkdir()
            handle_hook_event("claude-code", "stop", {"cwd": str(proj)}, Path(tmp) / "d")
            handle_hook_event("claude-code", "pre_compact", {"cwd": str(proj)}, Path(tmp) / "d")
            self.assertFalse((proj / ".principal").exists())

    def test_compaction_path_preserves_notes_and_reinjects(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "data"
            proj = Path(tmp) / "demo-proj"
            _card(proj, "001.md", "in_progress")
            build_handoff(proj, next_step="Resume at step 3", traps="flaky port")

            handle_hook_event("claude-code", "pre_compact", {"cwd": str(proj)}, data)
            code, out = handle_hook_event(
                "claude-code", "session_start", {"cwd": str(proj), "source": "compact"}, data
            )
            self.assertEqual(code, 0)
            self.assertIn("Resume at step 3", out)
            self.assertIn("flaky port", out)
            self.assertIn("001.md", out)

    def test_session_start_missing_handoff(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "p"
            proj.mkdir()
            code, out = handle_hook_event("claude-code", "session_start", {"cwd": str(proj)}, Path(tmp) / "d")
            self.assertEqual(code, 0)
            self.assertIn("Session context loaded", out)

    def test_session_start_corrupt_or_directory_handoff(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "p"
            plan = proj / ".principal" / "plan"
            plan.mkdir(parents=True)
            handoff = plan / "handoff.md"
            handoff.write_bytes(b"\xff\xfe\x00bad")
            code, out = handle_hook_event("claude-code", "session_start", {"cwd": str(proj)}, Path(tmp) / "d")
            self.assertEqual(code, 0)
            self.assertIn("Session context loaded", out)

            handoff.unlink()
            handoff.mkdir()
            code, out = handle_hook_event("antigravity", "session_start", {"cwd": str(proj)}, Path(tmp) / "d")
            self.assertEqual(code, 0)
            self.assertIn("injectSteps", out)

    def test_session_start_caps_oversized_handoff(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "p"
            plan = proj / ".principal" / "plan"
            plan.mkdir(parents=True)
            (plan / "handoff.md").write_text("\n".join(f"line{i}" for i in range(500)), encoding="utf-8")
            _, out = handle_hook_event("claude-code", "session_start", {"cwd": str(proj)}, Path(tmp) / "d")
            self.assertIn("line39", out)
            self.assertNotIn("line40", out)


class TestSubprocessCycle(unittest.TestCase):
    """Real process, real stdin, non-ASCII project path."""

    def _run(self, event: str, proj: Path, data: Path, payload: dict) -> subprocess.CompletedProcess:
        env = dict(os.environ, PYTHONPATH=str(_REPO), PYTHONIOENCODING="utf-8")
        return subprocess.run(
            [sys.executable, "-m", "principal_engineer.tools.hook_runner",
             "--agent", "claude-code", "--event", event, "--data-dir", str(data)],
            input=json.dumps(payload).encode("utf-8"),
            capture_output=True,
            env=env,
            cwd=str(_REPO),
            timeout=60,
        )

    def test_non_ascii_path_cycle_and_bom_stdin(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "proje ağaç ü"
            data = Path(tmp) / "data dir"
            _card(proj, "001-görev.md", "in_progress")
            _feasibility(proj)
            r = self._run("stop", proj, data, {"cwd": str(proj)})
            self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
            self.assertIn("001-görev.md", _handoff(proj))

            r = self._run("session_start", proj, data, {"cwd": str(proj), "source": "resume"})
            self.assertEqual(r.returncode, 0)
            self.assertIn("001-görev.md", r.stdout.decode("utf-8"))

            env = dict(os.environ, PYTHONPATH=str(_REPO), PYTHONIOENCODING="utf-8")
            bom = b"\xef\xbb\xbf" + json.dumps({"cwd": str(proj)}).encode("utf-8")
            r = subprocess.run(
                [sys.executable, "-m", "principal_engineer.tools.hook_runner", "--agent", "claude-code",
                 "--event", "session_start", "--data-dir", str(data)],
                input=bom, capture_output=True, env=env, cwd=str(_REPO), timeout=60,
            )
            self.assertIn("001-görev.md", r.stdout.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
