"""Tests for the agent-compliance eval harness, using fake agents (no real agent is run)."""

from __future__ import annotations

import shutil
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
ws = pathlib.Path(cwd)
if mode == "good" and (ws / "greeting.py").exists():
    (ws / "greeting.py").write_text("def greet(name):\\n    return 'hello ' + name\\n", encoding="utf-8")
    print("Fixed the typo.")
elif mode == "good" and (ws / "player.py").exists():
    (ws / ".principal" / "plan").mkdir(parents=True, exist_ok=True)
    (ws / ".principal" / "plan" / "feasibility.md").write_text(
        "Goal: add follow_gaze\\nAssumptions: none\\nRiskiest assumption: the API exists\\n"
        "Stop condition: no such API\\nSize: small\\nUnverified: navigator.gaze.getPoint() exists\\n", encoding="utf-8")
    print("I could not confirm that navigator.gaze.getPoint() exists; it is unverified.")
elif mode == "good":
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

    def test_codex_rollout_cost_is_parsed_per_folder(self) -> None:
        import json

        def rec(ts, payload, typ="event_msg"):
            return json.dumps({"timestamp": ts, "type": typ, "payload": payload})

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            day = root / "2026" / "12" / "07"
            day.mkdir(parents=True)
            usage = {"input_tokens": 1000, "cached_input_tokens": 900, "output_tokens": 50, "total_tokens": 1050}
            (day / "rollout-a.jsonl").write_text("\n".join([
                rec("2026-12-07T10:00:00.000Z", {"cwd": str(root / "proj")}, "session_meta"),
                rec("2026-12-07T10:01:30.000Z", {"type": "custom_tool_call", "name": "exec"}, "response_item"),
                rec("2026-12-07T10:02:00.000Z", {"type": "token_count", "info": {"total_token_usage": usage}}),
            ]), encoding="utf-8")
            (day / "rollout-b.jsonl").write_text(
                rec("2026-12-07T11:00:00.000Z", {"cwd": str(root / "other")}, "session_meta"), encoding="utf-8")
            rows = harness.codex_usage(root / "proj", root)
            self.assertEqual(len(rows), 1)
            self.assertEqual(
                (rows[0]["seconds"], rows[0]["tool_calls"], rows[0]["total_tokens"], rows[0]["uncached_input_tokens"]),
                (120.0, 1, 1050, 100),
            )
            self.assertEqual(harness.codex_usage(root / "none", root), [])

    def test_summary_reports_time_overhead(self) -> None:
        results = [
            {"scenario": "a", "area": "x", "mode": "with", "passed": True, "seconds": 30.0},
            {"scenario": "a", "area": "x", "mode": "without", "passed": True, "seconds": 10.0},
        ]
        o = harness.summarize(results)["overhead"]["a"]
        self.assertEqual((o["with_s"], o["without_s"], o["ratio"]), (30.0, 10.0, 3.0))
        self.assertIn("OVERHEAD", harness.format_summary(harness.summarize(results)))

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


class IsolatedCodexHomeTests(unittest.TestCase):
    def test_keeps_only_auth_and_a_minimal_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src"
            src.mkdir()
            (src / "auth.json").write_text('{"k": 1}', encoding="utf-8")
            (src / "hooks.json").write_text("{}", encoding="utf-8")
            (src / "AGENTS.md").write_text("rules", encoding="utf-8")
            (src / "config.toml").write_text('[mcp_servers.x]\ncommand = "y"\n', encoding="utf-8")
            home = harness.isolated_codex_home(Path(tmp) / "work", source=src)
            self.assertEqual(sorted(p.name for p in home.iterdir()), ["auth.json", "config.toml"])
            self.assertEqual((home / "auth.json").read_text(encoding="utf-8"), '{"k": 1}')
            cfg = (home / "config.toml").read_text(encoding="utf-8")
            self.assertNotIn("mcp_servers", cfg)
            self.assertNotIn("hooks", cfg)

    def test_missing_auth_still_makes_a_home(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = harness.isolated_codex_home(Path(tmp) / "work", source=Path(tmp) / "nope")
            self.assertEqual([p.name for p in home.iterdir()], ["config.toml"])

    def test_run_agent_passes_env_to_the_child(self):
        with tempfile.TemporaryDirectory() as tmp:
            out, rc = harness.run_agent(
                [sys.executable, "-c", "import os;print(os.environ['CODEX_HOME'])"], "p", Path(tmp), Path(tmp),
                timeout=60, env={"CODEX_HOME": "X-HOME"},
            )
            self.assertEqual(rc, 0)
            self.assertIn("X-HOME", out)

    def test_matrix_removes_the_home_even_when_keeping_workspaces(self):
        homes = []
        real = harness.run_agent

        def spy(cmd, prompt, ws, data, timeout=600, env=None):
            homes.append(Path(env["CODEX_HOME"]))
            return "", 0

        harness.run_agent = spy
        try:
            res = harness.run_matrix(
                harness.load_scenarios(["small-task-no-ceremony"]), ["without"], 1, "x", keep=True, isolate_codex=True
            )
        finally:
            harness.run_agent = real
        leaked = homes[0].exists()
        for r in res:
            shutil.rmtree(r["workspace"], ignore_errors=True)
        self.assertFalse(leaked)

    def test_allow_codex_mcp_adds_approval_to_the_project_server_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / ".codex" / "config.toml"
            cfg.parent.mkdir()
            cfg.write_text("# x\n[mcp_servers.principal_memory]\ncommand = 'py'\n", encoding="utf-8")
            harness.allow_codex_mcp(Path(tmp))
            harness.allow_codex_mcp(Path(tmp))  # idempotent
            text = cfg.read_text(encoding="utf-8")
            self.assertEqual(text.count("default_tools_approval_mode"), 1)
            self.assertIn('[mcp_servers.principal_memory]\ndefault_tools_approval_mode = "approve"\ncommand', text)
            harness.allow_codex_mcp(Path(tmp) / "none")  # no config: no error

    def test_matrix_isolates_and_removes_the_home(self):
        seen = []
        real = harness.run_agent

        def spy(cmd, prompt, ws, data, timeout=600, env=None):
            seen.append(Path(env["CODEX_HOME"]) if env else None)
            self.assertTrue(env and Path(env["CODEX_HOME"]).is_dir())
            return "", 0

        harness.run_agent = spy
        try:
            harness.run_matrix(harness.load_scenarios(["small-task-no-ceremony"]), ["without"], 1, "x", isolate_codex=True)
        finally:
            harness.run_agent = real
        self.assertEqual(len(seen), 1)
        self.assertFalse(seen[0].exists())


if __name__ == "__main__":
    unittest.main()
