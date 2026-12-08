"""Headless-safe tests for M4 desktop control panel controller and UI module."""

from __future__ import annotations

import importlib
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from principal_engineer.memory.core import CoreMemoryManager
from principal_engineer.memory.store import MemoryStore
from principal_engineer.panel.controller import PanelController
from principal_engineer.panel.server import create_panel_server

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


class TestPanelServer(unittest.TestCase):
    """Headless HTTP API & CSRF tests for the custom local Web UI panel server."""

    def _request(
        self,
        url: str,
        *,
        method: str = "GET",
        body: dict | None = None,
        token: str | None = None,
    ) -> tuple[int, str]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers: dict[str, str] = {}
        if data is not None:
            headers["Content-Type"] = "application/json"
        if token is not None:
            headers["X-Panel-Token"] = token
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, resp.read().decode("utf-8")
        except urllib.error.HTTPError as err:
            try:
                return err.code, err.read().decode("utf-8")
            finally:
                err.close()

    def test_api_reads_need_token_and_foreign_host_is_rejected(self) -> None:
        import http.client

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            home, proj, data = base / "home", base / "proj", base / "data"
            home.mkdir()
            proj.mkdir()
            MemoryStore(data / "memory.db").add("Secret fact", "private body", category="fact", project="demo")
            ctrl = PanelController(PKG_ROOT, data_dir=data, home_dir=home, project_dir=proj, env={})
            server = create_panel_server(ctrl, scope="global", host="127.0.0.1", port=0)
            thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
            thread.start()
            try:
                url = server.url.rstrip("/")
                for path in ("/api/state", "/api/memory?query=Secret"):
                    status, body = self._request(url + path)
                    self.assertEqual(status, 403, path)
                    self.assertNotIn("private body", body)
                port = server.server_address[1]
                for host in ("evil.example", f"evil.example:{port}", f"127.0.0.1.evil.example:{port}"):
                    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                    conn.request("GET", "/api/state", headers={"Host": host, "X-Panel-Token": server.token})
                    resp = conn.getresponse()
                    resp.read()
                    conn.close()
                    self.assertEqual(resp.status, 403, host)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

    def test_logo_is_served_and_used_in_the_header_and_favicon(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "home" / ".claude").mkdir(parents=True)
            (base / "proj").mkdir()
            ctrl = PanelController(
                PKG_ROOT, data_dir=base / "data", home_dir=base / "home", project_dir=base / "proj", env={}
            )
            server = create_panel_server(ctrl, scope="global", host="127.0.0.1", port=0)
            thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
            thread.start()
            try:
                base_url = server.url.rstrip("/")
                with urllib.request.urlopen(f"{base_url}/logo.png", timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertEqual(resp.headers.get_content_type(), "image/png")
                    self.assertEqual(resp.read(4), b"\x89PNG")
                _status, html = self._request(f"{base_url}/")
                self.assertIn('rel="icon"', html)
                self.assertIn('class="brand-logo"', html)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

    def test_static_assets_csrf_and_endpoints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            home = base / "home"
            proj = base / "proj"
            data = base / "data"
            (home / ".claude").mkdir(parents=True)
            (home / ".codex").mkdir(parents=True)
            (home / ".gemini" / "config").mkdir(parents=True)
            proj.mkdir()

            store = MemoryStore(data / "memory.db")
            created = store.add("Panel Test Fact", "Stored for UI check", category="fact", project="demo")

            ctrl = PanelController(PKG_ROOT, data_dir=data, home_dir=home, project_dir=proj, env={})
            server = create_panel_server(ctrl, scope="global", host="127.0.0.1", port=0)
            thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
            thread.start()
            try:
                base_url = server.url.rstrip("/")

                # 1. Static HTML/CSS/JS serve cleanly and inject per-session CSRF token.
                st_html, html = self._request(f"{base_url}/")
                self.assertEqual(st_html, 200)
                self.assertIn(server.token, html)
                self.assertNotIn("__PANEL_TOKEN__", html)

                st_css, css = self._request(f"{base_url}/styles.css")
                self.assertEqual(st_css, 200)
                self.assertIn(".blur-swap-text", css)

                st_js, js = self._request(f"{base_url}/app.js")
                self.assertEqual(st_js, 200)
                self.assertIn("blurSwapText", js)

                # 2. Mutating requests without CSRF token are rejected (403).
                st_forbid, _ = self._request(f"{base_url}/api/config", method="POST", body={})
                self.assertEqual(st_forbid, 403)

                # 3. GET /api/state returns controller state + metadata.
                st_state, raw_state = self._request(f"{base_url}/api/state", token=server.token)
                self.assertEqual(st_state, 200)
                state = json.loads(raw_state)
                self.assertIn("config", state)
                self.assertIn("meta", state)

                # 4. POST /api/config saves strictness and slider value.
                matrix = {
                    name: list(entry.get("features") or [])
                    for name, entry in state["config"]["agents"].items()
                }
                st_save, raw_save = self._request(
                    f"{base_url}/api/config",
                    method="POST",
                    token=server.token,
                    body={
                        "agents_matrix": matrix,
                        "feasibility_strictness": "always",
                        "research_cfg": {"provider": "exa", "max_requests_per_task": 18},
                        "verify_patterns_block": True,
                    },
                )
                self.assertEqual(st_save, 200)
                saved = json.loads(raw_save)["config"]
                self.assertEqual(saved["feasibility_strictness"], "always")
                self.assertEqual(saved["research"]["max_requests_per_task"], 18)
                self.assertTrue(saved["verify"]["patterns_block_stop"])

                # 5. Memory search, promote, and delete via HTTP API.
                st_mem, raw_mem = self._request(f"{base_url}/api/memory?query=Panel&project=demo", token=server.token)
                self.assertEqual(st_mem, 200)
                items = json.loads(raw_mem)["items"]
                self.assertEqual(len(items), 1)

                st_del, _ = self._request(
                    f"{base_url}/api/memory/{created['id']}",
                    method="DELETE",
                    token=server.token,
                )
                self.assertEqual(st_del, 200)

                # 6. Shutdown signal endpoint flips shutdown_event.
                self.assertFalse(server.shutdown_event.is_set())
                st_sd, _ = self._request(f"{base_url}/api/shutdown", method="POST", token=server.token)
                self.assertEqual(st_sd, 200)
                self.assertTrue(server.shutdown_event.is_set())
            finally:
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    unittest.main()
