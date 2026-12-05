"""Headless-safe tests for M4 desktop control panel controller and UI module."""

from __future__ import annotations

import importlib
import json
import tempfile
import unittest
from pathlib import Path

from principal_engineer.memory.core import CoreMemoryManager
from principal_engineer.memory.store import MemoryStore
from principal_engineer.panel.controller import PanelController

PKG_ROOT = Path(__file__).resolve().parent.parent / "principal_engineer"


class TestPanelController(unittest.TestCase):
    """Verify config toggling, strictness saving, single-agent apply, secrets, and memory UI APIs."""

    def test_toggle_single_agent_strictness_preview_and_apply(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            home = base / "home"
            proj = base / "proj"
            data = base / "data"
            (home / ".claude").mkdir(parents=True)
            (home / ".codex").mkdir(parents=True)
            (home / ".gemini" / "config").mkdir(parents=True)
            proj.mkdir()

            ctrl = PanelController(PKG_ROOT, data_dir=data, home_dir=home, project_dir=proj, env={})

            # 1. Install initial baseline with all 3 agents.
            ctrl.apply_changes(scope="global")
            codex_skill = home / ".agents" / "skills" / "principal-feasibility-gate" / "SKILL.md"
            self.assertIn("high-risk or costly uncertainty", codex_skill.read_text(encoding="utf-8"))

            # 2. Switch strictness to 'always' and enable 'research' ONLY on codex.
            cfg = ctrl.get_state()["config"]
            matrix = {
                name: list(entry.get("features") or [])
                for name, entry in cfg["agents"].items()
            }
            matrix["codex"].append("research")
            ctrl.save_config(
                agents_matrix=matrix,
                feasibility_strictness="always",
                research_cfg={"provider": "duckduckgo", "max_requests_per_task": 7},
                scope="global",
            )

            preview = ctrl.preview_apply(scope="global")
            targets = [c["target"] for c in preview["changes"]]
            # Only codex gains principal-research; all 3 update feasibility-gate strictness.
            self.assertTrue(any("principal-research" in t and ".agents" in t for t in targets))
            self.assertFalse(any("principal-research" in t and ".claude" in t for t in targets))

            ctrl.apply_changes(scope="global")
            self.assertIn("any uncertainty", codex_skill.read_text(encoding="utf-8"))
            self.assertIn(
                "[mcp_servers.principal_research]",
                (home / ".codex" / "config.toml").read_text(encoding="utf-8"),
            )
            self.assertFalse((home / ".claude" / "skills" / "principal-research" / "SKILL.md").exists())

    def test_search_key_saved_in_secrets_only_and_masked_in_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            ctrl = PanelController(
                PKG_ROOT, data_dir=base / "data", home_dir=base / "home", project_dir=base / "proj", env={}
            )
            ctrl.save_search_key("exa", "exa_dummy_test_key_value_123456")

            state = ctrl.get_state()
            self.assertTrue(state["key_presence"]["exa"])
            self.assertFalse(state["key_presence"]["brave"])
            self.assertNotIn("exa_dummy_test_key_value_123456", json.dumps(state))

            # Clear key cleanly.
            ctrl.save_search_key("exa", "")
            self.assertFalse(ctrl.get_state()["key_presence"]["exa"])

    def test_memory_search_promote_and_delete(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            data = base / "data"
            store = MemoryStore(data / "memory.db")
            created = store.add(
                "Assets path", "Images live in assets/ui/", category="setup_fact", project="demo"
            )

            ctrl = PanelController(
                PKG_ROOT, data_dir=data, home_dir=base / "home", project_dir=base / "proj", env={}
            )
            found = ctrl.search_memory(query="assets", project="demo")
            self.assertEqual(len(found), 1)

            ctrl.promote_to_core(found[0]["title"], found[0]["snippet"], project="demo")
            core_text = CoreMemoryManager(data).show_core("demo")
            self.assertIn("Assets path", core_text)

            self.assertTrue(ctrl.delete_memory(created["id"]))
            self.assertEqual(ctrl.search_memory(query="assets", project="demo"), [])

    def test_panel_app_module_imports_cleanly(self) -> None:
        mod = importlib.import_module("principal_engineer.panel.app")
        self.assertTrue(callable(mod.launch_panel))


if __name__ == "__main__":
    unittest.main()
