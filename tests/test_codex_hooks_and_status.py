"""Codex hooks.json wiring, manifest pruning and CLI version warnings."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from principal_engineer.tools.installer import Installer, version_warning

REPO = Path(__file__).resolve().parent.parent / "principal_engineer"


def _codex_only(scope: str) -> dict:
    cfg = json.loads((REPO / "config.example.json").read_text(encoding="utf-8"))
    cfg["scope"] = scope
    for name, entry in cfg["agents"].items():
        entry["enabled"] = name == "codex"
    return cfg


class TestCodexHooks(unittest.TestCase):
    def _install(self, base: Path) -> tuple[Installer, Path, Path]:
        home, proj, data = base / "home", base / "proj", base / "data"
        (home / ".codex").mkdir(parents=True)
        proj.mkdir()
        inst = Installer(REPO, data_dir=data, home_dir=home, project_dir=proj, env={})
        return inst, home, proj

    def test_hooks_json_roundtrip_preserves_user_hooks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            inst, home, _ = self._install(Path(tmp))
            hooks_file = home / ".codex" / "hooks.json"
            user = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo user"}]}]}}
            hooks_file.write_text(json.dumps(user), encoding="utf-8")
            inst.install(config=_codex_only("global"))
            data = json.loads(hooks_file.read_text(encoding="utf-8"))
            stops = data["hooks"]["Stop"]
            self.assertEqual(len(stops), 2)
            ours = [g for g in stops if g.get("_managed_by") == "principal-engineer"]
            self.assertEqual(len(ours), 1)
            command = ours[0]["hooks"][0]["command"]
            self.assertIn("codex-hook", command)  # stable launcher (D018)
            self.assertTrue(command.endswith(" stop"))
            self.assertIn("SessionStart", data["hooks"])
            self.assertIn("PostToolUse", data["hooks"])  # edits are counted from tool calls
            inst.install(config=_codex_only("global"))  # idempotent
            again = json.loads(hooks_file.read_text(encoding="utf-8"))
            self.assertEqual(len(again["hooks"]["Stop"]), 2)
            inst.uninstall(scope="global", agents=["codex"])
            after = json.loads(hooks_file.read_text(encoding="utf-8"))
            self.assertEqual(after, user)


class TestCodexTrustWarning(unittest.TestCase):
    def _setup(self, base: Path) -> tuple[Installer, Path, Path]:
        home, proj, data = base / "home", base / "proj", base / "data"
        (home / ".codex").mkdir(parents=True)
        proj.mkdir()
        return Installer(REPO, data_dir=data, home_dir=home, project_dir=proj, env={}), data, proj

    def test_install_notes_trust_only_when_hooks_change(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            inst, _, _ = self._setup(Path(tmp))
            first = inst.install(config=_codex_only("project"), scope="project")
            self.assertTrue(any("/hooks" in n for n in first["notes"]))
            same = inst.install(config=_codex_only("project"), scope="project")
            self.assertFalse(any("/hooks" in n for n in same["notes"]))
            inst2 = Installer(REPO, data_dir=inst.data_dir, home_dir=inst.home_dir,
                              project_dir=inst.project_dir, env={}, python_exe="/other/python")
            moved = inst2.install(config=_codex_only("project"), scope="project")
            # D018: a new interpreter only rewrites the launcher; the trusted hook command stays the same.
            self.assertFalse(any("/hooks" in n for n in moved["notes"]))

    def test_trust_notice_follows_hooks_log(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            inst, data, _ = self._setup(Path(tmp))
            self.assertIsNone(inst.codex_trust_notice())  # codex not installed
            inst.install(config=_codex_only("project"), scope="project")
            self.assertIn("no agent=codex line", inst.codex_trust_notice())
            manifest = inst.load_manifest()
            manifest["agents"]["codex"]["hooks_changed_at"] = "2026-01-02T00:00:00+00:00"
            inst.manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            log = data / "hooks.log"
            log.write_text("2026-01-01T00:00:00+00:00 agent=codex event=stop exit=0 cwd=x\n", encoding="utf-8")
            self.assertIn("re-trust", inst.codex_trust_notice())
            log.write_text("2026-01-03T00:00:00+00:00 agent=codex event=stop exit=0 cwd=x\n", encoding="utf-8")
            self.assertIsNone(inst.codex_trust_notice())


class TestStatusHelpers(unittest.TestCase):
    def test_version_warning(self) -> None:
        self.assertIsNone(version_warning("Claude Code 2.1.x", "2.1.9 (Claude Code)"))
        self.assertIsNotNone(version_warning("Claude Code 2.1.x", "2.3.0"))
        self.assertIsNone(version_warning("Antigravity 2.x", "2.9.1"))
        self.assertIsNotNone(version_warning("codex-cli 0.166.0 (x)", "codex-cli 0.174.0"))
        self.assertIsNone(version_warning("codex-cli 0.166.0", None))

    def test_prune_manifest_drops_vanished_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            home, proj, data = base / "home", base / "proj", base / "data"
            (home / ".codex").mkdir(parents=True)
            proj.mkdir()
            inst = Installer(REPO, data_dir=data, home_dir=home, project_dir=proj, env={})
            inst.install(config=_codex_only("project"), scope="project")
            (proj / "AGENTS.md").unlink()
            pruned = inst.prune_manifest()
            self.assertTrue(any(p.endswith("AGENTS.md") for p in pruned))
            self.assertEqual(inst.prune_manifest(), [])


if __name__ == "__main__":
    unittest.main()
