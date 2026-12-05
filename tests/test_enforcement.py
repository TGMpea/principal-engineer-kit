import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from principal_engineer.tools.githook import install_git_hook, remove_git_hook

REPO_ROOT = Path(__file__).resolve().parent.parent
CARD_DONE_NO_EVIDENCE = "# Card 001\n\n- **Status:** `done`\n\n## Evidence\n\npending\n"
CARD_DONE_WITH_EVIDENCE = "# Card 001\n\n- **Status:** `done`\n\n## Evidence\n\n- `python -m unittest` -> 12 tests OK\n"


def _stop(agent: str, proj: Path, data: Path, payload: dict) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "principal_engineer.tools.hook_runner", "--agent", agent,
         "--event", "stop", "--data-dir", str(data)],
        input=json.dumps(payload), capture_output=True, text=True, cwd=REPO_ROOT,
    )


class TestStopHookBlocksEndToEnd(unittest.TestCase):
    def _project(self, base: Path, card: str) -> Path:
        proj = base / "proj"
        cards = proj / ".principal" / "plan" / "cards"
        cards.mkdir(parents=True)
        (cards / "001.md").write_text(card, encoding="utf-8")
        return proj

    def test_unverified_done_claim_is_blocked_on_every_hook_agent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            proj = self._project(base, CARD_DONE_NO_EVIDENCE)
            for agent in ("claude-code", "codex"):
                res = _stop(agent, proj, base / "d", {"cwd": str(proj)})
                self.assertEqual(res.returncode, 2, msg=f"{agent}: {res.stderr}")
                self.assertIn("evidence", res.stderr)
            res = _stop("antigravity", proj, base / "d", {"cwd": str(proj)})
            self.assertEqual(res.returncode, 0, msg=res.stderr)
            out = json.loads(res.stdout)
            self.assertEqual(out["decision"], "continue")
            self.assertIn("evidence", out["reason"])

    def test_loop_guard_and_real_evidence_allow_stop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            proj = self._project(base, CARD_DONE_NO_EVIDENCE)
            res = _stop("claude-code", proj, base / "d", {"cwd": str(proj), "stop_hook_active": True})
            self.assertEqual(res.returncode, 0, msg=res.stderr)
            res = _stop("antigravity", proj, base / "d", {"cwd": str(proj), "continuationActive": True})
            self.assertEqual(json.loads(res.stdout)["decision"], "allow")
            (proj / ".principal" / "plan" / "cards" / "001.md").write_text(CARD_DONE_WITH_EVIDENCE, encoding="utf-8")
            res = _stop("claude-code", proj, base / "d", {"cwd": str(proj)})
            self.assertEqual(res.returncode, 0, msg=res.stderr)


class TestGitPreCommitHook(unittest.TestCase):
    def _git(self, proj: Path, *args: str) -> subprocess.CompletedProcess:
        env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
        return subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
            cwd=proj, capture_output=True, text=True, env=env,
        )

    def test_precommit_blocks_todo_and_allows_clean_commit_and_removal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "my proj"  # space in path on purpose
            proj.mkdir()
            self._git(proj, "init", "-q")
            hook = install_git_hook(proj, data_dir=Path(tmp) / "d")
            self.assertIn("PRINCIPAL:BEGIN id=pre-commit", hook.read_text(encoding="utf-8"))
            (proj / "a.py").write_text("x = 1  # TODO: finish\n", encoding="utf-8")  # principal-ignore
            self._git(proj, "add", "a.py")
            blocked = self._git(proj, "commit", "-q", "-m", "wip")
            self.assertNotEqual(blocked.returncode, 0, msg=blocked.stdout + blocked.stderr)
            (proj / "a.py").write_text("x = 1\n", encoding="utf-8")
            self._git(proj, "add", "a.py")
            ok = self._git(proj, "commit", "-q", "-m", "clean")
            self.assertEqual(ok.returncode, 0, msg=ok.stdout + ok.stderr)
            self.assertTrue(remove_git_hook(proj))
            self.assertFalse(hook.exists())


if __name__ == "__main__":
    unittest.main()
