"""Codex hooks call a stable launcher, so a new interpreter path does not change the trusted command (D018)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from principal_engineer.adapters.base import (
    build_codex_launcher_command,
    codex_launcher_path,
    render_codex_launcher,
)
from principal_engineer.adapters.codex import CodexAdapter
from principal_engineer.tools.installer import CODEX_TRUST_NOTE, Installer

REPO = Path(__file__).resolve().parent.parent / "principal_engineer"


def _codex_only(scope: str) -> dict:
    cfg = json.loads((REPO / "config.example.json").read_text(encoding="utf-8"))
    cfg["scope"] = scope
    for name, entry in cfg["agents"].items():
        entry["enabled"] = name == "codex"
    return cfg


def _plan(base: Path, python_exe: str):
    home, proj, data = base / "home", base / "proj", base / "data"
    return CodexAdapter().plan_install(
        repo_root=REPO,
        home_dir=home,
        project_dir=proj,
        data_dir=data,
        scope="project",
        enabled_features=["memory", "discipline"],
        python_exe=python_exe,
        env={},
        config=_codex_only("project"),
    ), data


class TestCodexLauncher(unittest.TestCase):
    def test_hook_command_independent_of_python(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plan_a, data = _plan(Path(tmp), "C:/a/python.exe")
            plan_b, _ = _plan(Path(tmp), "C:/b/python.exe")

            def hooks(plan):
                return [op.json_items for op in plan.file_ops if op.path.name == "hooks.json"]

            def launcher(plan):
                ops = [op for op in plan.file_ops if op.path == codex_launcher_path(data)]
                self.assertEqual(len(ops), 1)
                self.assertEqual(ops[0].kind, "copy_file")
                return ops[0].content

            self.assertEqual(hooks(plan_a), hooks(plan_b))
            self.assertNotEqual(launcher(plan_a), launcher(plan_b))
            self.assertIn("C:/a/python.exe", launcher(plan_a))
            self.assertIn("C:/b/python.exe", launcher(plan_b))
            command = hooks(plan_a)[0]["Stop"][0]["hooks"][0]["command"]
            self.assertNotIn("python", command.lower())

    def test_launcher_runs_with_space_and_non_ascii_data_dir(self) -> None:
        if os.name == "nt":
            shell = shutil.which("powershell") or shutil.which("pwsh")
        else:
            shell = shutil.which("sh")
        if not shell:
            self.skipTest("no shell to run the hook command")
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "veri ğü dir"
            proj = Path(tmp) / "proj"
            proj.mkdir()
            launcher = codex_launcher_path(data)
            launcher.parent.mkdir(parents=True)
            launcher.write_text(render_codex_launcher(sys.executable, data), encoding="utf-8")
            command = build_codex_launcher_command(data, "session_start")
            args = [shell, "-NoProfile", "-Command", command] if os.name == "nt" else [shell, "-c", command]
            payload = json.dumps({"cwd": str(proj), "hook_event_name": "SessionStart"})
            res = subprocess.run(args, input=payload, capture_output=True, text=True,
                                 encoding="utf-8", timeout=60, check=False)
            self.assertEqual(res.returncode, 0, res.stderr)
            log = (data / "hooks.log").read_text(encoding="utf-8")
            self.assertIn("agent=codex", log)
            self.assertIn("event=session_start", log)

    @unittest.skipUnless(os.name == "nt", "cmd.exe launcher")
    def test_windows_launcher_survives_quotes_bang_autorun_and_keeps_exit_code(self) -> None:
        # Curly apostrophes are quote marks to PowerShell; `!` breaks under DelayedExpansion;
        # cmd AutoRun output would corrupt hook stdout; the exit code (2 = block) must pass through.
        shell = shutil.which("powershell") or shutil.which("pwsh")
        if not shell:
            self.skipTest("no PowerShell")
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "it’s ok! d‘x"
            launcher = codex_launcher_path(data)
            launcher.parent.mkdir(parents=True)
            fake = Path(tmp) / "fake py!.cmd"
            fake.write_text("@echo off\necho ran %*\nexit /b 2\n", encoding="utf-8")
            launcher.write_text(render_codex_launcher(str(fake), data), encoding="utf-8")
            command = build_codex_launcher_command(data, "stop")
            env = dict(os.environ)
            res = subprocess.run(
                [shell, "-NoProfile", "-Command", command + "; exit $LASTEXITCODE"],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=60, check=False, env=env,
            )
            self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
            self.assertIn("--event stop", res.stdout)
            self.assertIn("/d /c", command)
            self.assertIn("setlocal DisableDelayedExpansion", launcher.read_text(encoding="utf-8"))

    def test_second_update_with_new_python_keeps_hook_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            home, proj, data = base / "home", base / "proj", base / "data"
            (home / ".codex").mkdir(parents=True)
            proj.mkdir()
            first = Installer(REPO, data_dir=data, home_dir=home, project_dir=proj, env={})
            first.install(config=_codex_only("project"), scope="project")
            stamp = first.load_manifest()["agents"]["codex"]["hooks_changed_at"]
            moved = Installer(REPO, data_dir=data, home_dir=home, project_dir=proj, env={},
                              python_exe="/other/python")
            result = moved.install(config=_codex_only("project"), scope="project")
            self.assertNotIn(CODEX_TRUST_NOTE, result["notes"])
            self.assertEqual(moved.load_manifest()["agents"]["codex"]["hooks_changed_at"], stamp)
            self.assertIn("/other/python", codex_launcher_path(data).read_text(encoding="utf-8"))

    def test_rewrite_of_hooks_json_with_same_commands_gives_no_trust_note(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            home, proj, data = base / "home", base / "proj", base / "data"
            (home / ".codex").mkdir(parents=True)
            proj.mkdir()
            inst = Installer(REPO, data_dir=data, home_dir=home, project_dir=proj, env={})
            inst.install(config=_codex_only("project"), scope="project")
            stamp = inst.load_manifest()["agents"]["codex"]["hooks_changed_at"]
            hooks_path = proj / ".codex" / "hooks.json"
            # Same hooks, different formatting: the installer rewrites the file, Codex trust is unaffected.
            hooks_path.write_text(json.dumps(json.loads(hooks_path.read_text(encoding="utf-8"))),
                                  encoding="utf-8")
            result = inst.install(config=_codex_only("project"), scope="project")
            self.assertNotIn(CODEX_TRUST_NOTE, result["notes"])
            self.assertEqual(inst.load_manifest()["agents"]["codex"]["hooks_changed_at"], stamp)

    def test_uninstall_in_one_project_keeps_launcher_for_others(self) -> None:
        # Projects share one data dir, so the launcher is shared; uninstalling A must not break B's hooks.
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            home, data = base / "home", base / "data"
            (home / ".codex").mkdir(parents=True)
            insts = []
            for name in ("a", "b"):
                proj = base / name
                proj.mkdir()
                inst = Installer(REPO, data_dir=data, home_dir=home, project_dir=proj, env={})
                inst.install(config=_codex_only("project"), scope="project")
                insts.append(inst)
            insts[0].uninstall(scope="project", agents=["codex"])
            self.assertTrue(codex_launcher_path(data).exists())
            hooks_b = json.loads((base / "b" / ".codex" / "hooks.json").read_text(encoding="utf-8"))
            self.assertIn("codex-hook", hooks_b["hooks"]["Stop"][0]["hooks"][0]["command"])


if __name__ == "__main__":
    unittest.main()
