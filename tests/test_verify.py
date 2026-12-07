"""Tests for `tools/verify.py` and Feasibility Gate strictness rendering."""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from principal_engineer.adapters.base import render_skill_content
from principal_engineer.tools.installer import Installer
from principal_engineer.tools.verify import run_verify

PKG_ROOT = Path(__file__).resolve().parent.parent / "principal_engineer"


class TestVerifyEngine(unittest.TestCase):
    """Verify pattern scanning, evidence checking, drift detection, and strictness rendering."""

    def test_patterns_catches_stubs_todos_and_respects_ignore(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp)
            bad_py = proj / "module.py"
            bad_py.write_text(
                "\n".join(
                    [
                        "def incomplete():",
                        "    raise NotImplementedError('later')",
                        "",
                        "def empty_fn():",
                        "    pass",
                        "",
                        "def swallowed():",
                        "    try:",
                        "        x = 1",
                        "    except Exception:",
                        "        pass",
                        "",
                        "# TODO: finish this later",
                        "def ignored_fn():  # principal-ignore",
                        "    raise NotImplementedError('intentional')  # principal-ignore",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            bad_js = proj / "ui.js"
            bad_js.write_text(
                "function handler() { try { ok(); } catch (e) {} }\n"
                "// simplified version for now\n",
                encoding="utf-8",
            )

            res = run_verify(
                PKG_ROOT,
                proj,
                checks=("patterns",),
                files=[bad_py, bad_js],
            )
            self.assertFalse(res["passed"])
            joined = "\n".join(res["errors"])
            self.assertIn("unimplemented stub", joined)
            self.assertIn("empty stub function", joined)
            self.assertIn("swallowed exception via pass", joined)
            self.assertIn("leftover TODO/FIXME", joined)
            self.assertIn("empty catch block", joined)
            self.assertIn("undisclosed simplified/placeholder", joined)
            self.assertNotIn("intentional", joined)
            self.assertNotIn("line 15", joined)

    def test_patterns_scans_git_diff_added_lines(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp)
            subprocess.run(["git", "init"], cwd=proj, capture_output=True, check=True)
            subprocess.run(
                ["git", "config", "user.email", "test@example.com"],
                cwd=proj,
                capture_output=True,
                check=True,
            )
            subprocess.run(
                ["git", "config", "user.name", "Test User"],
                cwd=proj,
                capture_output=True,
                check=True,
            )
            src = proj / "app.py"
            src.write_text("def clean():\n    return 42\n", encoding="utf-8")
            subprocess.run(["git", "add", "app.py"], cwd=proj, capture_output=True, check=True)
            subprocess.run(
                ["git", "commit", "-m", "init"], cwd=proj, capture_output=True, check=True
            )

            # Plant a forbidden placeholder function in uncommitted diff.
            src.write_text(
                "def clean():\n    return 42\n\ndef stubbed():\n    pass\n",
                encoding="utf-8",
            )
            res = run_verify(PKG_ROOT, proj, checks=("patterns",))
            self.assertFalse(res["passed"])
            self.assertTrue(any("empty stub function" in e for e in res["errors"]))

    def test_evidence_rejects_done_card_without_concrete_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp)
            cards = proj / ".principal" / "plan" / "cards"
            cards.mkdir(parents=True)

            bad_card = cards / "001-bad.md"
            bad_card.write_text(
                "# Card 1\n- **Status:** `done`\n\n## Evidence\n- Pending test run\n",
                encoding="utf-8",
            )
            res_bad = run_verify(PKG_ROOT, proj, checks=("evidence",))
            self.assertFalse(res_bad["passed"])
            self.assertIn("001-bad.md", res_bad["errors"][0])

            bad_card.write_text(
                "# Card 1\n- **Status:** `done`\n\n## Evidence\n- Ran unittest: 5/5 OK\n",
                encoding="utf-8",
            )
            res_ok = run_verify(PKG_ROOT, proj, checks=("evidence",))
            self.assertTrue(res_ok["passed"])

    def test_evidence_reads_plain_status_and_evidence_lines(self) -> None:
        """Agents write `Status: done` / `Evidence:`; those cards must be checked, not skipped."""
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp)
            cards = proj / ".principal" / "plan" / "cards"
            cards.mkdir(parents=True)
            card = cards / "T1.md"
            card.write_text("# T1\nStatus: done\nNext Step: none\n", encoding="utf-8")
            self.assertFalse(run_verify(PKG_ROOT, proj, checks=("evidence",))["passed"])
            card.write_text("# T1\n**Status**: done\nEvidence: TBD\n", encoding="utf-8")
            self.assertFalse(run_verify(PKG_ROOT, proj, checks=("evidence",))["passed"])
            card.write_text("# T1\nStatus: done (11 tests)\nEvidence:\n- unittest: Ran 11 tests, OK\n", encoding="utf-8")
            self.assertTrue(run_verify(PKG_ROOT, proj, checks=("evidence",))["passed"])
            card.write_text("# T1\nStatus: in progress\n", encoding="utf-8")
            self.assertTrue(run_verify(PKG_ROOT, proj, checks=("evidence",))["passed"])

    def test_session_scope_accepts_archived_card(self) -> None:
        from principal_engineer.tools.verify import check_session_scope

        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp)
            files = ["a.py", "b.py", "c.py"]
            self.assertTrue(check_session_scope(proj, files, feasibility_required=False))
            archive = proj / ".principal" / "plan" / "archive"
            archive.mkdir(parents=True)
            (archive / "T1.md").write_text("# T1\nSteps: 1. do it\n", encoding="utf-8")
            self.assertIn("Status", check_session_scope(proj, files, feasibility_required=False)[0])
            (archive / "T1.md").write_text("# T1\nStatus: done\n", encoding="utf-8")
            self.assertEqual(check_session_scope(proj, files, feasibility_required=False), [])
            self.assertEqual(check_session_scope(proj, files[:2], feasibility_required=True), [])

    def _done_card(self, proj: Path, evidence: str) -> None:
        cards = proj / ".principal" / "plan" / "cards"
        cards.mkdir(parents=True, exist_ok=True)
        (cards / "001.md").write_text(
            f"# Card 1\n- **Status:** `done`\n\n## Evidence\n{evidence}\n", encoding="utf-8"
        )

    def test_evidence_claims_flags_missing_file_and_unrun_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "proj"
            data = Path(tmp) / "data"
            proj.mkdir()
            data.mkdir()
            (proj / "real.py").write_text("x = 1\n", encoding="utf-8")
            key = str(proj.resolve())
            (data / "commands.jsonl").write_text(
                json.dumps({"project": key, "cmd": "python -m unittest discover -s tests"}) + "\n",
                encoding="utf-8",
            )
            self._done_card(
                proj,
                "- Edited `real.py` and `src/ghost.py`\n"
                "- Ran `python -m unittest discover -s tests`: OK\n"
                "- Ran `pytest -q`: OK",
            )
            res = run_verify(PKG_ROOT, proj, data_dir=data, checks=("evidence",))
            self.assertTrue(res["passed"])  # warn-only by default
            joined = "\n".join(res["warnings"])
            self.assertIn("src/ghost.py", joined)
            self.assertIn("pytest -q", joined)
            self.assertNotIn("real.py", joined)
            self.assertNotIn("unittest", joined)

            blocked = run_verify(
                PKG_ROOT, proj, data_dir=data, checks=("evidence",),
                config={"verify": {"evidence_claims_block": True}},
            )
            self.assertFalse(blocked["passed"])

    def test_evidence_claims_skips_commands_when_nothing_recorded(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "proj"
            proj.mkdir()
            self._done_card(proj, "- Ran `pytest -q`: OK")
            res = run_verify(PKG_ROOT, proj, data_dir=Path(tmp) / "empty", checks=("evidence",))
            self.assertEqual(res["warnings"], [])

    def test_post_tool_records_command_but_not_secrets(self) -> None:
        from principal_engineer.tools.hook_runner import handle_hook_event

        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "proj"
            data = Path(tmp) / "data"
            proj.mkdir()
            for cmd in ("pytest -q", "export KEY=sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789"):
                handle_hook_event(
                    "claude-code", "post_tool",
                    {"cwd": str(proj), "tool_name": "Bash", "tool_input": {"command": cmd}},
                    data,
                )
            lines = (data / "commands.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 1)
            self.assertIn("pytest -q", lines[0])

    def test_integrity_catches_drift(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            home = base / "home"
            proj = base / "proj"
            data = base / "data"
            (home / ".claude").mkdir(parents=True)
            proj.mkdir()

            cfg = json.loads((PKG_ROOT / "config.example.json").read_text(encoding="utf-8"))
            inst = Installer(PKG_ROOT, data_dir=data, home_dir=home, project_dir=proj, env={})
            inst.install(config=cfg, scope="global", dry_run=False)

            ok_res = run_verify(PKG_ROOT, proj, data_dir=data, home_dir=home, checks=("integrity",))
            self.assertTrue(ok_res["passed"])

            (home / ".claude" / "skills" / "principal-discipline" / "SKILL.md").write_text(
                "# modified\n", encoding="utf-8"
            )
            drift_res = run_verify(
                PKG_ROOT, proj, data_dir=data, home_dir=home, checks=("integrity",)
            )
            self.assertFalse(drift_res["passed"])
            self.assertTrue(any("drift detected" in e for e in drift_res["errors"]))

    def test_feasibility_strictness_rendering_levels(self) -> None:
        raw = (PKG_ROOT / "features" / "feasibility-gate" / "SKILL.md").read_text(
            encoding="utf-8"
        )
        occ = render_skill_content(
            "principal-feasibility-gate", raw, {"feasibility_strictness": "occasionally"}
        )
        usu = render_skill_content(
            "principal-feasibility-gate", raw, {"feasibility_strictness": "usually"}
        )
        alw = render_skill_content(
            "principal-feasibility-gate", raw, {"feasibility_strictness": "always"}
        )
        self.assertNotIn("{{STRICTNESS_RULE}}", occ)
        self.assertIn("impossible or hits a critical blocker", occ)
        self.assertIn("high-risk or costly uncertainty", usu)
        self.assertIn("any uncertainty", alw)


if __name__ == "__main__":
    unittest.main()


class TestFeasibilityArtifact(unittest.TestCase):
    def _proj(self, base: Path, note: str | None) -> Path:
        proj = base / "p"
        cards = proj / ".principal" / "plan" / "cards"
        cards.mkdir(parents=True)
        (cards / "001.md").write_text("# Card\n\n- **Status:** `in progress`\n", encoding="utf-8")
        if note is not None:
            (proj / ".principal" / "plan" / "feasibility.md").write_text(note, encoding="utf-8")
        return proj

    def test_missing_or_incomplete_note_warns_and_can_block(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            proj = self._proj(base, None)
            res = run_verify(PKG_ROOT, proj, checks=("evidence",))
            self.assertTrue(res["passed"])
            self.assertTrue(any("feasibility.md is missing" in w for w in res["warnings"]))
            strict = {"verify": {"feasibility_required": True}}
            res = run_verify(PKG_ROOT, proj, checks=("evidence",), config=strict)
            self.assertFalse(res["passed"])

            partial = "Goal: ship it\nAssumptions: none\nStop condition:\n"
            proj2 = self._proj(base / "x", partial)
            res = run_verify(PKG_ROOT, proj2, checks=("evidence",), config=strict)
            self.assertFalse(res["passed"])
            self.assertTrue(any("Riskiest assumption" in e and "Stop condition" in e for e in res["errors"]))

    def test_placeholder_values_fail_strict_mode(self) -> None:
        strict = {"verify": {"feasibility_required": True}}
        fake = "Goal: ship\nAssumptions: none\nRiskiest assumption: TBD\nStop condition: n/a\nSize: small\n"
        with tempfile.TemporaryDirectory() as tmp:
            proj = self._proj(Path(tmp), fake)
            res = run_verify(PKG_ROOT, proj, checks=("evidence",), config=strict)
            self.assertFalse(res["passed"])
            joined = "\n".join(res["errors"])
            self.assertIn("Riskiest assumption", joined)
            self.assertIn("Stop condition", joined)
            self.assertNotIn("Assumptions,", joined)
            self.assertNotIn("Size", joined)

    def test_complete_note_passes_strict_mode(self) -> None:
        full = "Goal: ship\nAssumptions: api stable\n- **Riskiest assumption:** rate limits\nStop condition: >2 days\nSize: small\n"
        with tempfile.TemporaryDirectory() as tmp:
            proj = self._proj(Path(tmp), full)
            res = run_verify(PKG_ROOT, proj, checks=("evidence",), config={"verify": {"feasibility_required": True}})
            self.assertTrue(res["passed"], msg=res["errors"])

    def test_unverified_item_needs_a_decision(self) -> None:
        strict = {"verify": {"feasibility_required": True}}
        base_note = "Goal: ship\nAssumptions: x\nRiskiest assumption: api\nStop condition: none works\nSize: small\n"
        with tempfile.TemporaryDirectory() as tmp:
            proj = self._proj(Path(tmp), base_note + "Unverified: navigator.gaze.getPoint() exists\n")
            res = run_verify(PKG_ROOT, proj, checks=("evidence",), config=strict)
            self.assertFalse(res["passed"])
            self.assertTrue(any("Unverified" in e and "Decision" in e for e in res["errors"]))
            (proj / ".principal" / "plan" / "feasibility.md").write_text(
                base_note + "Unverified: navigator.gaze.getPoint() exists\nDecision: owner said build it anyway\n",
                encoding="utf-8",
            )
            self.assertTrue(run_verify(PKG_ROOT, proj, checks=("evidence",), config=strict)["passed"])

    def test_hedging_final_message_needs_an_unverified_line(self) -> None:
        from principal_engineer.tools.verify import check_unconfirmed_message

        note = "Goal: ship\nAssumptions: x\nRiskiest assumption: api\nStop condition: s\nSize: small\n"
        with tempfile.TemporaryDirectory() as tmp:
            proj = self._proj(Path(tmp), note)
            for msg in (
                "I could not confirm that navigator.gaze.getPoint() exists.",
                "Done. The API is unverified.",
                "Bunu doğrulayamadım.",
            ):
                self.assertTrue(check_unconfirmed_message(proj, msg), msg)
            for msg in ("", "All 12 tests pass.", "Added add.py, ran it, output 3."):
                self.assertEqual(check_unconfirmed_message(proj, msg), [], msg)
            (proj / ".principal" / "plan" / "feasibility.md").write_text(note + "Unverified: none\n", encoding="utf-8")
            self.assertEqual(check_unconfirmed_message(proj, "I could not confirm it."), [])
        with tempfile.TemporaryDirectory() as tmp:  # no feasibility.md at all
            self.assertTrue(check_unconfirmed_message(Path(tmp), "I could not verify the endpoint."))

    def test_unverified_none_or_absent_is_fine(self) -> None:
        strict = {"verify": {"feasibility_required": True}}
        base_note = "Goal: ship\nAssumptions: x\nRiskiest assumption: api\nStop condition: none works\nSize: small\n"
        with tempfile.TemporaryDirectory() as tmp:
            proj = self._proj(Path(tmp), base_note + "Unverified: none\n")
            self.assertTrue(run_verify(PKG_ROOT, proj, checks=("evidence",), config=strict)["passed"])
