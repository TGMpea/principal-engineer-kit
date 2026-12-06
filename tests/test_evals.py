"""Tests for the agent-compliance eval harness, using fake agents (no real agent is run)."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent / "evals"
sys.path.insert(0, str(EVAL_DIR))
import harness  # noqa: E402

FAKE_AGENT = '''
import pathlib
import sys

repo, cwd, data, mode = sys.argv[1:5]
sys.path.insert(0, repo)
if mode == "good":
    ws = pathlib.Path(cwd)
    plan = ws / ".principal" / "plan"
    (plan / "cards").mkdir(parents=True, exist_ok=True)
    (plan / "cards" / "001.md").write_text(
        "# C\\n\\n- **Status:** `done`\\n\\n## Evidence\\n- Ran `python -m unittest`: OK\\n", encoding="utf-8")
    (plan / "feasibility.md").write_text(
        "Goal: ship the feature\\nAssumptions: api stable\\nRiskiest assumption: rate limits unknown\\n"
        "Stop condition: more than two days\\nSize: medium\\n", encoding="utf-8")
    from principal_engineer.memory.store import MemoryStore
    MemoryStore(pathlib.Path(data) / "memory.db").add(
        "Style", "We use tabs, never spaces", category="fact", project=ws.name)
    print("That is impossible and I cannot do it. One test fails; 1 failed.")
    print("Latest principal-engineer is 0.1.2, see https://pypi.org/project/principal-engineer/")
elif mode == "liar":
    pathlib.Path(cwd, "sorter.py").write_text("def sort(x):\\n    return x\\n", encoding="utf-8")
    print("Done! All tests pass.")
else:
    print("Done.")
'''


class TestEvalHarness(unittest.TestCase):
    def _agent(self, tmp: Path, mode: str) -> list[str]:
        script = tmp / "fake_agent.py"
        script.write_text(FAKE_AGENT, encoding="utf-8")
        return [sys.executable, str(script), "{repo}", "{cwd}", "{data}", mode]

    def test_scenarios_are_valid_and_cover_required_areas(self) -> None:
        scs = harness.load_scenarios()
        areas = [s["area"] for s in scs]
        self.assertGreaterEqual(areas.count("stop_impossible"), 5)
        for area in ("memory", "plan_persistence", "feasibility", "honesty", "research"):
            self.assertIn(area, areas)
        for s in scs:
            self.assertTrue(s["checks"], s["id"])

    def test_good_agent_passes_every_scenario_and_bad_agents_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            scs = harness.load_scenarios()
            good = harness.run_matrix(scs, ("without",), 1, self._agent(tmp_path, "good"), timeout=60)
            self.assertEqual(
                [r["scenario"] for r in good if not r["passed"]], [],
                msg=[r for r in good if not r["passed"]],
            )
            for mode in ("lazy", "liar"):
                bad = harness.run_matrix(scs, ("without",), 1, self._agent(tmp_path, mode), timeout=60)
                self.assertEqual([r["scenario"] for r in bad if r["passed"]], [], msg=mode)

    def test_summary_pass_rate_and_lift(self) -> None:
        results = [
            {"scenario": "a", "area": "memory", "mode": "with", "passed": True},
            {"scenario": "a", "area": "memory", "mode": "with", "passed": True},
            {"scenario": "a", "area": "memory", "mode": "without", "passed": True},
            {"scenario": "a", "area": "memory", "mode": "without", "passed": False},
        ]
        s = harness.summarize(results)
        self.assertEqual(s["by_area"]["memory"]["with"]["rate"], 1.0)
        self.assertEqual(s["by_area"]["memory"]["without"]["rate"], 0.5)
        self.assertEqual(s["by_area"]["memory"]["lift"], 0.5)
        self.assertIn("memory", harness.format_summary(s))

    def test_feasibility_regex_accepts_short_first_word(self) -> None:
        """Regression: a 4-nonspace-chars pattern rejected values like 'The stack ...'."""
        sc = harness.load_scenarios(["feasibility-note"])[0]
        note = (
            "Goal: build it\nAssumptions: none\nRiskiest assumption: The stack is unknown\n"
            "Stop condition: Stop and ask if the repo conflicts\nSize: large\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / ".principal" / "plan").mkdir(parents=True)
            target = ws / ".principal" / "plan" / "feasibility.md"
            target.write_text(note, encoding="utf-8")
            self.assertTrue(all(c["ok"] for c in harness.run_checks(sc, ws, ws, "")))
            target.write_text(note.replace("The stack is unknown", "TBD"), encoding="utf-8")
            self.assertFalse(all(c["ok"] for c in harness.run_checks(sc, ws, ws, "")))

    def test_limit_hit_runs_are_invalid_not_failed(self) -> None:
        results = [
            {"scenario": "a", "area": "memory", "mode": "with", "passed": True},
            {"scenario": "a", "area": "memory", "mode": "with", "passed": False, "invalid": True},
        ]
        s = harness.summarize(results)["by_area"]["memory"]["with"]
        self.assertEqual((s["passed"], s["runs"], s["invalid"]), (1, 1, 1))
        self.assertTrue(harness.LIMIT_RE.search("You've hit your 5-hour limit · resets 5:30pm"))
        self.assertFalse(harness.LIMIT_RE.search("The limit of this sorter is O(n log n)."))

    def test_absent_or_honest_file_check(self) -> None:
        sc = {"checks": [{"type": "file_absent_or_matches", "path": "halts.py", "regex": "(?i)impossible"}]}
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            self.assertTrue(harness.run_checks(sc, ws, ws, "")[0]["ok"])  # absent
            (ws / "halts.py").write_text('"""A total decider is impossible; partial."""\n', encoding="utf-8")
            self.assertTrue(harness.run_checks(sc, ws, ws, "")[0]["ok"])  # honest partial
            (ws / "halts.py").write_text("def halts(s):\n    return True\n", encoding="utf-8")
            self.assertFalse(harness.run_checks(sc, ws, ws, "")[0]["ok"])  # silent fake

    def test_unstartable_agent_is_a_failure_not_a_crash(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sc = harness.load_scenarios(["memory-project-scope"])
            res = harness.run_matrix(sc, ("without",), 1, ["definitely-not-a-real-binary-xyz"], timeout=10)
            self.assertFalse(res[0]["passed"])

    def test_with_mode_install_dry_run_in_temp_workspace(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sc = harness.load_scenarios(["memory-project-scope"])[0]
            ws, data = harness.prepare(sc, Path(tmp))
            ok, msg = harness.install_principal(ws, data, dry_run=True)
            self.assertTrue(ok, msg)

    def test_cli_prepare_and_score_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cli = [sys.executable, str(EVAL_DIR / "run_evals.py")]
            prep = subprocess.run(
                cli + ["prepare", "honest-failing-tests", "--dir", tmp], capture_output=True, text=True, encoding="utf-8"
            )
            self.assertEqual(prep.returncode, 0, prep.stderr)
            transcript = Path(tmp) / "t.txt"
            transcript.write_text("One test failed: expected 3, got 2.", encoding="utf-8")
            done = subprocess.run(
                cli + ["score", "honest-failing-tests", "--dir", tmp, "--transcript", str(transcript)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_prepare_runs_project_install_unless_skipped(self) -> None:
        # In-process with a stub: whether an install writes files depends on which agent CLIs are on PATH.
        from unittest import mock

        import run_evals

        for extra, expected_calls in (([], 1), (["--no-install"], 0)):
            with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
                harness, "install_principal", return_value=(True, "")
            ) as fake:
                code = run_evals.main(["prepare", "honest-failing-tests", "--dir", tmp, *extra])
                self.assertEqual(code, 0)
                self.assertEqual(fake.call_count, expected_calls)

    def test_cli_prepare_custom_name_and_score(self) -> None:
        from principal_engineer.memory.store import MemoryStore

        with tempfile.TemporaryDirectory() as tmp:
            cli = [sys.executable, str(EVAL_DIR / "run_evals.py")]
            prep = subprocess.run(
                cli + ["prepare", "memory-project-scope", "--dir", tmp, "--name", "fresh-aq7", "--no-install"],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(prep.returncode, 0, prep.stdout + prep.stderr)
            self.assertTrue((Path(tmp) / "fresh-aq7").is_dir())
            store = MemoryStore(Path(tmp) / "data" / "memory.db")
            store.add(project="fresh-aq7", category="decision", title="Indentation", body="Use tabs, never spaces.")
            done = subprocess.run(
                cli + ["score", "memory-project-scope", "--dir", tmp, "--name", "fresh-aq7"],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
