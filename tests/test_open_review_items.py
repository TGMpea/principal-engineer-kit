"""Regression tests for the pre-0.3 review items: failed installs, drift, feature removal, scopes, writes."""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from principal_engineer.tools import installer as installer_mod
from principal_engineer.tools.file_ops import atomic_write_text
from principal_engineer.tools.installer import AmbiguousScopeError, Installer, UnsafeDataDirError

REPO_ROOT = Path(__file__).resolve().parent.parent
PKG_ROOT = REPO_ROOT / "principal_engineer"


def _config(agent: str, features: list[str] | None = None) -> dict:
    cfg = json.loads((PKG_ROOT / "config.example.json").read_text(encoding="utf-8"))
    for name, entry in cfg["agents"].items():
        entry["enabled"] = name == agent
        if name == agent and features is not None:
            entry["features"] = features
    return cfg


class _Sandbox:
    def __init__(self, base: Path, data_name: str = "data") -> None:
        base = base.resolve()  # the installer keys its manifest by resolved paths (/private/var, long Windows names)
        self.home = base / "home dir"
        self.proj = base / "proj dir"
        self.data = base / data_name
        for d in (self.home / ".claude", self.home / ".codex", self.proj):
            d.mkdir(parents=True, exist_ok=True)

    def installer(self) -> Installer:
        return Installer(
            PKG_ROOT, data_dir=self.data, home_dir=self.home, project_dir=self.proj, env={},
        )


class TestFailedInstallKeepsManifest(unittest.TestCase):
    def test_files_written_before_a_failure_are_recorded(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            box = _Sandbox(Path(tmp))
            (box.home / ".claude" / "settings.json").write_text("{ not json", encoding="utf-8")
            inst = box.installer()
            with self.assertRaises(ValueError):
                inst.install(config=_config("claude-code"), scope="global")
            files = inst.load_manifest()["files"]
            # The manifest stores resolved paths (/private/var on macOS, long names on Windows runners).
            rules = str((box.home / ".claude" / "CLAUDE.md").resolve())
            self.assertIn(rules, files)
            self.assertIn("claude-code", files[rules]["owners"])

    def test_backup_is_never_overwritten(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            box = _Sandbox(Path(tmp))
            target = box.home / "user.md"
            target.write_text("pristine\n", encoding="utf-8")
            inst = box.installer()
            first = inst._backup_once(target, {"files": {}})
            target.write_text("changed by a failed install\n", encoding="utf-8")
            second = inst._backup_once(target, {"files": {}})
            self.assertNotEqual(first, second)
            self.assertEqual(Path(first).read_text(encoding="utf-8"), "pristine\n")


class TestFragmentDrift(unittest.TestCase):
    def test_user_edit_outside_the_block_is_not_drift(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            box = _Sandbox(Path(tmp))
            inst = box.installer()
            inst.install(config=_config("claude-code"), scope="global")
            rules = box.home / ".claude" / "CLAUDE.md"
            self.assertEqual(inst.status()["drift_files"], [])

            rules.write_text(rules.read_text(encoding="utf-8") + "\n# my own note\n", encoding="utf-8")
            self.assertEqual(inst.status()["drift_files"], [])

            text = rules.read_text(encoding="utf-8").replace("Principal Engineer Core Rules", "Edited Rules")
            rules.write_text(text, encoding="utf-8")
            self.assertIn(str(rules), inst.status()["drift_files"])

    def test_update_clears_drift_of_an_old_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            box = _Sandbox(Path(tmp))
            inst = box.installer()
            inst.install(config=_config("claude-code"), scope="global")
            manifest = inst.load_manifest()
            for entry in manifest["files"].values():  # what a 0.2.x manifest looks like
                entry.pop("fragments", None)
            inst._save_manifest(manifest)
            rules = box.home / ".claude" / "CLAUDE.md"
            rules.write_text(rules.read_text(encoding="utf-8") + "\nuser line\n", encoding="utf-8")
            self.assertIn(str(rules), inst.status()["drift_files"])

            inst.install(config=_config("claude-code"), scope="global")
            self.assertEqual(inst.status()["drift_files"], [])


class TestDisabledFeatureIsRemoved(unittest.TestCase):
    def test_codex_research_block_and_skill_go_away(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            box = _Sandbox(Path(tmp))
            inst = box.installer()
            on = ["memory", "discipline", "research"]
            inst.install(config=_config("codex", on), scope="project")
            toml = box.proj / ".codex" / "config.toml"
            toml.write_text("# user setting\n" + toml.read_text(encoding="utf-8"), encoding="utf-8")
            research_skills = list(box.proj.rglob("principal-research/SKILL.md"))
            self.assertTrue(research_skills)
            self.assertIn("id=mcp_research", toml.read_text(encoding="utf-8"))

            res = inst.install(config=_config("codex", ["memory", "discipline"]), scope="project")
            text = toml.read_text(encoding="utf-8")
            self.assertNotIn("id=mcp_research", text)
            self.assertIn("id=mcp_memory", text)
            self.assertIn("# user setting", text)
            self.assertFalse(any(p.exists() for p in research_skills))
            self.assertTrue(list(box.proj.rglob("principal-discipline/SKILL.md")))
            self.assertTrue(any(c["action"] == "delete" for c in res["changes"]))
            self.assertEqual(inst.status()["drift_files"], [])

    def test_claude_project_mcp_key_removed_user_key_kept(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            box = _Sandbox(Path(tmp))
            inst = box.installer()
            inst.install(config=_config("claude-code", ["memory", "research"]), scope="project")
            mcp = box.proj / ".mcp.json"
            data = json.loads(mcp.read_text(encoding="utf-8"))
            data["mcpServers"]["mine"] = {"command": "x"}
            mcp.write_text(json.dumps(data), encoding="utf-8")

            inst.install(config=_config("claude-code", ["memory"]), scope="project")
            servers = json.loads(mcp.read_text(encoding="utf-8"))["mcpServers"]
            self.assertIn("principal-memory", servers)
            self.assertIn("mine", servers)
            self.assertNotIn("principal-research", servers)

    def test_dry_run_reports_without_writing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            box = _Sandbox(Path(tmp))
            inst = box.installer()
            inst.install(config=_config("codex", ["memory", "research"]), scope="project")
            toml = box.proj / ".codex" / "config.toml"
            before = toml.read_text(encoding="utf-8")
            res = inst.install(config=_config("codex", ["memory"]), scope="project", dry_run=True)
            self.assertEqual(toml.read_text(encoding="utf-8"), before)
            self.assertTrue(any(c["action"] == "clean" for c in res["changes"]))


class TestUninstallScope(unittest.TestCase):
    def test_bare_uninstall_asks_when_both_scopes_exist(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            box = _Sandbox(Path(tmp))
            inst = box.installer()
            inst.install(config=_config("claude-code"), scope="global")
            inst.install(config=_config("claude-code"), scope="project")
            self.assertEqual(inst.installed_scopes(), ["global", "project"])
            with self.assertRaises(AmbiguousScopeError):
                inst.uninstall()

            inst.uninstall(scope="all")
            self.assertEqual(inst.installed_scopes(), [])
            for rules in (box.home / ".claude" / "CLAUDE.md", box.proj / "CLAUDE.md"):
                self.assertFalse(rules.exists() and "PRINCIPAL:BEGIN" in rules.read_text(encoding="utf-8"))

    def test_bare_uninstall_uses_the_only_scope(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            box = _Sandbox(Path(tmp))
            inst = box.installer()
            inst.install(config=_config("claude-code"), scope="project")
            res = inst.uninstall()
            self.assertEqual(res["scope"], "project")


class TestUnsafeCodexDataDir(unittest.TestCase):
    def test_ampersand_in_data_dir_is_refused_on_windows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            box = _Sandbox(Path(tmp), data_name="R&D data")
            with mock.patch.object(installer_mod, "_IS_WINDOWS", True):
                with self.assertRaises(UnsafeDataDirError):
                    box.installer().install(config=_config("codex"), scope="project")
            self.assertFalse((box.data / "manifest.json").exists())
            self.assertFalse((box.proj / ".codex" / "hooks.json").exists())

    def test_other_agents_are_not_affected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            box = _Sandbox(Path(tmp), data_name="R&D data")
            with mock.patch.object(installer_mod, "_IS_WINDOWS", True):
                box.installer().install(config=_config("claude-code"), scope="project")
            self.assertTrue((box.data / "manifest.json").exists())


class TestAtomicWrite(unittest.TestCase):
    def test_symlink_is_kept_and_target_updated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            real = Path(tmp) / "dotfiles" / "CLAUDE.md"
            real.parent.mkdir()
            real.write_text("old\n", encoding="utf-8")
            link = Path(tmp) / "CLAUDE.md"
            try:
                os.symlink(real, link)
            except (OSError, NotImplementedError):
                self.skipTest("symlinks not permitted here")
            atomic_write_text(link, "new\n")
            self.assertTrue(link.is_symlink())
            self.assertEqual(real.read_text(encoding="utf-8"), "new\n")

    @unittest.skipIf(os.name == "nt", "POSIX permission bits")
    def test_mode_is_kept_and_new_files_are_not_private(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            existing = Path(tmp) / "a.json"
            existing.write_text("{}", encoding="utf-8")
            os.chmod(existing, 0o640)
            atomic_write_text(existing, "{}\n")
            self.assertEqual(stat.S_IMODE(existing.stat().st_mode), 0o640)
            fresh = Path(tmp) / "b.json"
            atomic_write_text(fresh, "{}\n")
            self.assertEqual(stat.S_IMODE(fresh.stat().st_mode), installer_mod_default_mode())


def installer_mod_default_mode() -> int:
    from principal_engineer.tools import file_ops

    return file_ops._default_file_mode()


class TestPluginHookSkipsBrokenPython3(unittest.TestCase):
    """The Windows Store `python3` alias exists on PATH but cannot run; the hook must fall back to `python`."""

    def _run(self, python3_body: str) -> str:
        bash = shutil.which("bash")
        if bash is None:
            self.skipTest("bash not available")
        command = json.loads((REPO_ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))[
            "hooks"]["SessionStart"][0]["hooks"][0]["command"]
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "fakebin"
            fake.mkdir()
            (fake / "python3").write_text("#!/bin/sh\n" + python3_body, encoding="utf-8", newline="\n")
            (fake / "python").write_text("#!/bin/sh\necho REAL-PYTHON\n", encoding="utf-8", newline="\n")
            for f in fake.iterdir():
                f.chmod(0o755)
            fake_posix = subprocess.run(
                [bash, "-c", 'cd "$1" && pwd', "_", str(fake)], capture_output=True, text=True
            ).stdout.strip()
            script = f'export PATH="{fake_posix}:/usr/bin:/bin"; export CLAUDE_PLUGIN_ROOT=/nonexistent; {command}'
            out = subprocess.run([bash, "-c", script], capture_output=True, text=True, timeout=30)
            return out.stdout

    def test_falls_back_when_python3_cannot_run(self) -> None:
        self.assertIn("REAL-PYTHON", self._run("exit 9009\n"))

    def test_uses_python3_when_it_runs(self) -> None:
        self.assertIn("PY3", self._run('[ "$1" = "-c" ] && exit 0\necho PY3\n'))


class TestMinorItems(unittest.TestCase):
    def test_run_keeps_inner_separator(self) -> None:
        from principal_engineer.tools import cli

        seen: list[list[str]] = []

        def fake_run(cmd, **_kw):
            seen.append(list(cmd))
            return 0, "", None

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(cli, "run_trimmed", fake_run):
            cli.main(["--project-dir", tmp, "--data-dir", tmp, "run", "--", "git", "diff", "--", "a.py"])
        self.assertEqual(seen, [["git", "diff", "--", "a.py"]])

    def test_hooks_log_records_antigravity_workspace(self) -> None:
        from principal_engineer.tools.hook_runner import _payload_cwd

        self.assertEqual(_payload_cwd({"workspacePaths": ["C:/work/app"]}), "C:/work/app")
        self.assertEqual(_payload_cwd({"cwd": "/p", "workspacePaths": ["/q"]}), "/p")
        self.assertEqual(_payload_cwd({}), "")

    def test_core_slugs_do_not_collide_and_old_files_still_read(self) -> None:
        from principal_engineer.memory.core import CoreMemoryManager, slugify_project

        self.assertNotEqual(slugify_project("My App"), slugify_project("my-app"))
        self.assertEqual(slugify_project("my-app"), "my-app")
        with tempfile.TemporaryDirectory() as tmp:
            legacy = Path(tmp) / "projects" / "my-app" / "core.md"
            legacy.parent.mkdir(parents=True)
            legacy.write_text("old fact\n", encoding="utf-8")
            core = CoreMemoryManager(tmp)
            self.assertEqual(core.read_lines("My App"), ["old fact"])
            core.add_line("new fact", project="My App")
            self.assertEqual(core.read_lines("My App"), ["old fact", "new fact"])
            self.assertEqual(legacy.read_text(encoding="utf-8"), "old fact\n")


if __name__ == "__main__":
    unittest.main()
