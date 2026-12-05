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
