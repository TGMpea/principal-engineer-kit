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
            self.assertIn("--agent codex --event stop", ours[0]["hooks"][0]["command"])
            self.assertIn("SessionStart", data["hooks"])
            inst.install(config=_codex_only("global"))  # idempotent
            again = json.loads(hooks_file.read_text(encoding="utf-8"))
            self.assertEqual(len(again["hooks"]["Stop"]), 2)
            inst.uninstall(scope="global", agents=["codex"])
            after = json.loads(hooks_file.read_text(encoding="utf-8"))
            self.assertEqual(after, user)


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
