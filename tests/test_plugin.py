import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from principal_engineer.tools.plugin_sync import sync

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestClaudePlugin(unittest.TestCase):
    def test_manifests_are_valid_and_consistent(self) -> None:
        plugin = json.loads((REPO_ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        market = json.loads((REPO_ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
        self.assertEqual(plugin["name"], market["plugins"][0]["name"])
        self.assertEqual(market["plugins"][0]["source"], "./")
        hooks = json.loads((REPO_ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
        self.assertEqual(set(hooks), {"SessionStart", "PreCompact", "PostToolUse", "Stop"})
        self.assertIn("principal-memory", plugin["mcpServers"])
        # A root .mcp.json would be loaded by Claude Code as a project MCP config and fail on
        # the unresolved ${CLAUDE_PLUGIN_ROOT}; the plugin MCP lives in plugin.json instead.
        self.assertFalse((REPO_ROOT / ".mcp.json").exists())

    def test_plugin_skills_match_features(self) -> None:
        self.assertEqual(sync(REPO_ROOT, check=True), [], "run: python -m principal_engineer.tools.plugin_sync")

    def test_launchers_run_from_plugin_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = {**os.environ, "HOME": tmp, "USERPROFILE": tmp}
            hook = subprocess.run(
                [sys.executable, str(REPO_ROOT / "bin" / "principal-hook.py"), "session_start"],
                input=json.dumps({"cwd": tmp}),
                capture_output=True,
                text=True,
                env=env,
                cwd=tmp,
            )
            self.assertEqual(hook.returncode, 0, msg=hook.stderr)
            self.assertIn("Principal Engineer Core Rules", hook.stdout)
            mcp = subprocess.run(
                [sys.executable, str(REPO_ROOT / "bin" / "principal-mcp.py"), "memory", "--data-dir", tmp],
                input='{"jsonrpc":"2.0","id":1,"method":"tools/list"}\n',
                capture_output=True,
                text=True,
                env=env,
                cwd=tmp,
            )
            self.assertEqual(mcp.returncode, 0, msg=mcp.stderr)
            self.assertIn("mem_search", mcp.stdout)


if __name__ == "__main__":
    unittest.main()
