"""Isolated installer, adapter, idempotency, drift, and uninstall tests."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from principal_engineer.tools.installer import Installer

PKG_ROOT = Path(__file__).resolve().parent.parent / "principal_engineer"


def _full_config(scope: str = "global") -> dict:
    cfg = json.loads((PKG_ROOT / "config.example.json").read_text(encoding="utf-8"))
    cfg["scope"] = scope
    return cfg


class TestInstallerAndAdapters(unittest.TestCase):
    """Verify safe isolated installs across all 3 agents without touching real user home."""

    def _make_fake_home(self, base: Path) -> tuple[Path, Path, Path]:
        home = base / "test üğşçöı home"
        proj = base / "my sample project"
        data = base / ".principal-data"
        (home / ".claude").mkdir(parents=True, exist_ok=True)
        (home / ".codex").mkdir(parents=True, exist_ok=True)
        (home / ".gemini" / "config").mkdir(parents=True, exist_ok=True)
        proj.mkdir(parents=True, exist_ok=True)
        return home, proj, data

    def test_dry_run_idempotency_backup_preservation_and_uninstall(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home, proj, data = self._make_fake_home(Path(tmp).resolve())

            # Seed existing user content that MUST survive install and uninstall.
            claude_md = home / ".claude" / "CLAUDE.md"
            claude_md.write_text("# My Personal Claude Rules\nKeep code clean.\n", encoding="utf-8")

            codex_toml = home / ".codex" / "config.toml"
            codex_toml.write_text("# User comment\nmodel = \"gpt-5\"\n", encoding="utf-8")

            claude_settings = home / ".claude" / "settings.json"
            claude_settings.write_text(
                json.dumps(
                    {
                        "theme": "dark",
                        "hooks": {
                            "Stop": [{"matcher": "", "hooks": [{"type": "command", "command": "echo user"}]}]
                        },
                    },
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )

            inst = Installer(PKG_ROOT, data_dir=data, home_dir=home, project_dir=proj, env={})
            cfg = _full_config(scope="global")

            # 1. Dry-run performs zero writes.
            dry = inst.install(config=cfg, dry_run=True)
            self.assertEqual(set(dry["installed_agents"]), {"antigravity", "claude-code", "codex"})
            self.assertGreater(len(dry["changes"]), 0)
            self.assertFalse(data.exists())

            # 2. First real install writes expected files and backups.
            first = inst.install(config=cfg, dry_run=False)
            self.assertGreater(len(first["changes"]), 0)
            self.assertTrue((home / ".gemini" / "config" / "plugins" / "principal-engineer" / "plugin.json").exists())
            self.assertTrue((home / ".claude" / "skills" / "principal-memory" / "SKILL.md").exists())
            self.assertTrue((home / ".agents" / "skills" / "principal-memory" / "SKILL.md").exists())
            self.assertIn("# My Personal Claude Rules", claude_md.read_text(encoding="utf-8"))
            self.assertIn("# User comment", codex_toml.read_text(encoding="utf-8"))

            # 3. Second install is strictly idempotent (0 changes).
            second = inst.install(config=cfg, dry_run=False)
            self.assertEqual(second["changes"], [])

            # 4. Status reports clean state and valid Python executable.
            st = inst.status()
            self.assertTrue(st["python_ok"])
            self.assertEqual(st["drift_files"], [])

            # 5. Manual drift is detected by status.
            skill_copy = home / ".claude" / "skills" / "principal-memory" / "SKILL.md"
            skill_copy.write_text("# tampered\n", encoding="utf-8")
            self.assertIn(str(skill_copy), inst.status()["drift_files"])

            # 6. Uninstall restores user content cleanly and removes generated artifacts.
            inst.uninstall(scope="global", dry_run=False)
            self.assertEqual(
                claude_md.read_text(encoding="utf-8"),
                "# My Personal Claude Rules\nKeep code clean.\n",
            )
            self.assertEqual(
                codex_toml.read_text(encoding="utf-8"),
                "# User comment\nmodel = \"gpt-5\"\n",
            )
            restored_settings = json.loads(claude_settings.read_text(encoding="utf-8"))
            self.assertEqual(restored_settings["theme"], "dark")
            self.assertEqual(len(restored_settings["hooks"]["Stop"]), 1)
            self.assertEqual(restored_settings["hooks"]["Stop"][0]["hooks"][0]["command"], "echo user")
            self.assertFalse((home / ".gemini" / "config" / "plugins" / "principal-engineer" / "plugin.json").exists())

    def test_project_scope_shared_paths_and_absent_agent_skip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            home = base / "clean-home"
            home.mkdir()
            proj = base / "proj"
            (proj / ".codex").mkdir(parents=True)
            data = base / ".principal"

            # Only codex is present (via .codex); antigravity/claude dirs absent unless PATH has them.
            inst = Installer(PKG_ROOT, data_dir=data, home_dir=home, project_dir=proj, env={})
            cfg = _full_config(scope="project")
            res = inst.install(config=cfg, scope="project", dry_run=False)

            self.assertIn("codex", res["installed_agents"])
            self.assertTrue((proj / "AGENTS.md").exists())
            self.assertTrue((proj / ".agents" / "skills" / "principal-memory" / "SKILL.md").exists())

            # Simulate two owners sharing that path; removing one keeps it, removing last deletes it.
            manifest = inst.load_manifest()
            shared_skill = str(proj / ".agents" / "skills" / "principal-memory" / "SKILL.md")
            manifest["files"][shared_skill]["owners"] = ["other-agent", "codex"]
            inst._save_manifest(manifest)

            un_one = inst.uninstall(scope="project", agents=["codex"])
            self.assertTrue(Path(shared_skill).exists())
            self.assertTrue(any(c["action"] == "keep_shared" for c in un_one["changes"]))

            # Removing the remaining real owner removes the file cleanly.
            manifest = inst.load_manifest()
            manifest["files"][shared_skill]["owners"] = ["codex"]
            inst._save_manifest(manifest)
            inst.uninstall(scope="project", agents=["codex"])
            self.assertFalse(Path(shared_skill).exists())

    def test_status_flags_broken_python_executable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home, proj, data = self._make_fake_home(Path(tmp).resolve())
            inst = Installer(PKG_ROOT, data_dir=data, home_dir=home, project_dir=proj, env={})
            inst.install(config=_full_config(), dry_run=False)

            manifest = inst.load_manifest()
            manifest["python_executable"] = str(Path(tmp).resolve() / "missing_python.exe")
            inst._save_manifest(manifest)

            st = inst.status()
            self.assertFalse(st["python_ok"])
            self.assertIn("does not exist", st["python_detail"])


if __name__ == "__main__":
    unittest.main()


class TestBomTolerance(unittest.TestCase):
    def test_config_and_settings_with_utf8_bom(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            cfg = json.loads((PKG_ROOT / "config.example.json").read_text(encoding="utf-8"))
            cfg_path = base / "cfg.json"
            cfg_path.write_text(json.dumps(cfg), encoding="utf-8-sig")
            proj = base / "proj"
            (proj / ".claude").mkdir(parents=True)
            (proj / ".claude" / "settings.json").write_text('{"theme": "dark"}', encoding="utf-8-sig")
            inst = Installer(PKG_ROOT, data_dir=base / "d", home_dir=base / "h", project_dir=proj, env={})
            inst.install(scope="project", config_path=cfg_path)
            merged = json.loads((proj / ".claude" / "settings.json").read_text(encoding="utf-8-sig"))
            self.assertEqual(merged["theme"], "dark")
            self.assertIn("hooks", merged)
            inst.uninstall(scope="project")


class TestInstallDetection(unittest.TestCase):
    def test_stray_egg_info_is_not_treated_as_installed(self) -> None:
        from principal_engineer.adapters.base import is_package_installed, module_launch_args

        with tempfile.TemporaryDirectory() as tmp:
            egg = Path(tmp).resolve() / "principal_engineer.egg-info"
            egg.mkdir()
            (egg / "PKG-INFO").write_text("Metadata-Version: 2.1\nName: principal-engineer\nVersion: 0.1.0\n", encoding="utf-8")
            sys.path.insert(0, tmp)
            try:
                self.assertFalse(is_package_installed())
                self.assertTrue(module_launch_args("x.y")[0].endswith("_run.py"))
            finally:
                sys.path.remove(tmp)


class TestSharedRulesBlock(unittest.TestCase):
    def test_project_scope_loads_rules_once_for_antigravity_and_codex(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            proj = base / "proj"
            proj.mkdir()
            (proj / ".agents").mkdir()  # makes Antigravity detected
            inst = Installer(PKG_ROOT, data_dir=base / "d", home_dir=base / "h", project_dir=proj, env={})
            stale = proj / ".agents" / "plugins" / "principal-engineer" / "rules" / "AGENTS.md"
            stale.parent.mkdir(parents=True)
            stale.write_text("old", encoding="utf-8")
            inst.install(scope="project")
            agents_md = (proj / "AGENTS.md").read_text(encoding="utf-8")
            self.assertEqual(agents_md.count("PRINCIPAL:BEGIN id=core"), 1)
            self.assertFalse((proj / ".agents" / "plugins" / "principal-engineer" / "rules" / "AGENTS.md").exists())
            inst.install(scope="project")  # idempotent
            self.assertEqual((proj / "AGENTS.md").read_text(encoding="utf-8").count("PRINCIPAL:BEGIN"), 1)
            inst.uninstall(scope="project")
            self.assertNotIn("PRINCIPAL:BEGIN", (proj / "AGENTS.md").read_text(encoding="utf-8") if (proj / "AGENTS.md").exists() else "")

    def test_global_scope_keeps_plugin_rules_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            inst = Installer(PKG_ROOT, data_dir=base / "d", home_dir=base / "h", project_dir=base / "p", env={})
            (base / "p").mkdir()
            (base / "h" / ".gemini" / "config").mkdir(parents=True)  # makes Antigravity detected
            inst.install(scope="global")
            rules = base / "h" / ".gemini" / "config" / "plugins" / "principal-engineer" / "rules" / "AGENTS.md"
            self.assertTrue(rules.exists())


class TestInstallGuards(unittest.TestCase):
    def test_refuses_project_install_into_own_checkout(self) -> None:
        from principal_engineer.tools.installer import SelfInstallError

        repo = PKG_ROOT.parent
        inst = Installer(PKG_ROOT, data_dir=Path(tempfile.mkdtemp()), home_dir=Path(tempfile.mkdtemp()), project_dir=repo, env={})
        with self.assertRaises(SelfInstallError):
            inst.install(scope="project", dry_run=True)

    def test_uninstall_leaves_no_empty_files_in_fresh_project(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            proj = base / "proj"
            proj.mkdir()
            (proj / ".agents").mkdir()  # Antigravity detected
            inst = Installer(PKG_ROOT, data_dir=base / "d", home_dir=base / "h", project_dir=proj, env={})
            inst.install(scope="project")
            inst.uninstall(scope="project")
            leftovers = [p.relative_to(proj).as_posix() for p in proj.rglob("*") if p.is_file()]
            self.assertEqual(leftovers, [])


class TestInstallConfirmation(unittest.TestCase):
    def _run(self, answer: str | None, yes: bool = False):
        import io
        from unittest import mock

        from principal_engineer.tools import cli

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            proj = base / "proj"
            (proj / ".agents").mkdir(parents=True)
            argv = ["--data-dir", str(base / "d"), "--project-dir", str(proj), "install", "--scope", "project"]
            if yes:
                argv.append("--yes")
            fake_stdin = mock.MagicMock()
            fake_stdin.isatty.return_value = answer is not None
            with mock.patch("sys.stdin", fake_stdin), mock.patch("builtins.input", return_value=answer or ""), \
                    mock.patch("sys.stdout", new_callable=io.StringIO) as out, \
                    mock.patch.object(cli, "Installer", lambda root, **kw: Installer(PKG_ROOT, home_dir=base / "h", env={}, **kw)):
                code = cli.main(argv)
            wrote = (proj / "AGENTS.md").exists()
            return code, wrote, out.getvalue()

    def test_tty_decline_writes_nothing(self) -> None:
        code, wrote, out = self._run("n")
        self.assertEqual((code, wrote), (1, False))
        self.assertIn("Aborted", out)

    def test_tty_accept_writes(self) -> None:
        code, wrote, _ = self._run("y")
        self.assertEqual((code, wrote), (0, True))

    def test_yes_flag_skips_prompt(self) -> None:
        code, wrote, _ = self._run(None, yes=True)
        self.assertEqual((code, wrote), (0, True))
