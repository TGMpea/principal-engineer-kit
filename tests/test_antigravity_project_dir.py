"""Antigravity starts MCP servers outside the workspace, so the install must pin the project."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from principal_engineer.tools.installer import Installer

PKG_ROOT = Path(__file__).resolve().parents[1] / "principal_engineer"


def _memory_args(plugin_dir: Path) -> list[str]:
    cfg = json.loads((plugin_dir / "mcp_config.json").read_text(encoding="utf-8"))
    return cfg["mcpServers"]["principal-memory"]["args"]


class TestAntigravityProjectDir(unittest.TestCase):
    def test_project_scope_pins_workspace(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home, data, proj = root / "home", root / "data", root / "my proj"
            (home / ".gemini" / "config").mkdir(parents=True)
            proj.mkdir()
            Installer(PKG_ROOT, data_dir=data, home_dir=home, project_dir=proj, env={}).install(
                scope="project", dry_run=False
            )
            args = _memory_args(proj / ".agents" / "plugins" / "principal-engineer")
            self.assertIn("--project-dir", args)
            self.assertEqual(args[args.index("--project-dir") + 1], str(proj.resolve()))

    def test_global_scope_has_no_pinned_project(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home, data, proj = root / "home", root / "data", root / "proj"
            (home / ".gemini" / "config").mkdir(parents=True)
            proj.mkdir()
            Installer(PKG_ROOT, data_dir=data, home_dir=home, project_dir=proj, env={}).install(
                scope="global", dry_run=False
            )
            args = _memory_args(home / ".gemini" / "config" / "plugins" / "principal-engineer")
            self.assertNotIn("--project-dir", args)

    def test_server_uses_project_dir_name_not_cwd(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data, elsewhere = root / "data", root / "elsewhere"
            elsewhere.mkdir()
            reqs = [
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "mem_add",
                        "arguments": {"title": "pinned project", "body": "uses tabs"},
                    },
                },
            ]
            proc = subprocess.run(
                [
                    sys.executable, "-m", "principal_engineer.memory.mcp_server",
                    "--data-dir", str(data), "--project-dir", str(root / "eval-proj"),
                ],
                cwd=elsewhere,
                input="\n".join(json.dumps(r) for r in reqs) + "\n",
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
                env={**__import__("os").environ, "PYTHONPATH": str(PKG_ROOT.parent)},
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            import sqlite3

            con = sqlite3.connect(f"file:{data / 'memory.db'}?mode=ro", uri=True)
            try:
                projects = {r[0] for r in con.execute("select project from items")}
            finally:
                con.close()
            self.assertEqual(projects, {"eval-proj"})


if __name__ == "__main__":
    unittest.main()
