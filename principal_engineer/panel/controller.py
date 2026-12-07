"""UI-independent controller for the Principal Engineer desktop control panel."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Mapping

from principal_engineer.memory.core import CoreMemoryManager
from principal_engineer.memory.store import MemoryStore
from principal_engineer.research.cache import ResearchCache
from principal_engineer.tools.file_ops import atomic_write_text
from principal_engineer.tools.installer import Installer

FEATURE_LIST: tuple[str, ...] = (
    "memory",
    "plan-persistence",
    "discipline",
    "feasibility-gate",
    "research",
    "ui-design",
)

STRICTNESS_OPTIONS: tuple[str, ...] = ("occasionally", "usually", "always")
KNOWN_PROVIDERS: tuple[str, ...] = ("duckduckgo", "exa", "brave", "tavily")


class PanelController:
    """Manages config toggles, one-click apply, secrets, and local memory inspection."""

    def __init__(
        self,
        repo_root: str | Path,
        data_dir: str | Path | None = None,
        home_dir: str | Path | None = None,
        project_dir: str | Path | None = None,
        env: Mapping[str, str] | None = None,
    ) -> None:
        self.repo_root = Path(repo_root).resolve()
        self.home_dir = Path(home_dir).resolve() if home_dir else Path.home().resolve()
        self.project_dir = Path(project_dir).resolve() if project_dir else Path.cwd().resolve()
        self.data_dir = (
            Path(data_dir).resolve() if data_dir else (self.home_dir / ".principal").resolve()
        )
        self.env = env
        self.installer = Installer(
            self.repo_root,
            data_dir=self.data_dir,
            home_dir=self.home_dir,
            project_dir=self.project_dir,
            env=self.env,
        )

    def _secrets_path(self) -> Path:
        return self.data_dir / "secrets.json"

    def _key_presence(self) -> dict[str, bool]:
        path = self._secrets_path()
        data: dict[str, Any] = {}
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8-sig"))
            except Exception:
                data = {}
        search_keys = dict(data.get("search_keys") or {})
        out: dict[str, bool] = {}
        for prov in ("exa", "brave", "tavily"):
            env_key = f"{prov.upper()}_API_KEY"
            has_env = bool((self.env or os.environ).get(env_key, "").strip())
            has_file = bool(str(search_keys.get(prov) or "").strip())
            out[prov] = has_env or has_file
        return out

    def get_state(self) -> dict[str, Any]:
        """Return sanitized panel state (config, status, research stats, key presence)."""
        cfg = self.installer.load_config()
        status = self.installer.status()
        rcache_path = self.data_dir / "research_cache.db"
        res_stats = (
            ResearchCache(rcache_path).stats()
            if rcache_path.exists()
            else {"cached_entries": 0, "total_requests": 0, "requests_by_provider": {}}
        )
        return {
            "config": cfg,
            "status": status,
            "research_stats": res_stats,
            "key_presence": self._key_presence(),
        }

    def save_config(
        self,
        *,
        agents_matrix: dict[str, list[str]],
        feasibility_strictness: str = "usually",
        research_cfg: dict[str, Any] | None = None,
        verify_patterns_block: bool | None = None,
        scope: str | None = None,
    ) -> dict[str, Any]:
        """Validate and atomically persist config.json."""
        level = (feasibility_strictness or "usually").strip().lower()
        if level not in STRICTNESS_OPTIONS:
            raise ValueError(f"Invalid feasibility_strictness '{level}'.")

        cfg = self.installer.load_config()
        if scope in ("global", "project"):
            cfg["scope"] = scope
        cfg["feasibility_strictness"] = level

        agents_section = dict(cfg.get("agents") or {})
        any_research_enabled = False
        for agent_name, features in agents_matrix.items():
            clean_feats = [f for f in features if f in FEATURE_LIST]
            if "research" in clean_feats:
                any_research_enabled = True
            prev_entry = dict(agents_section.get(agent_name) or {})
            prev_entry["enabled"] = bool(clean_feats)
            prev_entry["features"] = clean_feats
            agents_section[agent_name] = prev_entry
        cfg["agents"] = agents_section

        cur_res = dict(cfg.get("research") or {})
        if research_cfg:
            prov = str(research_cfg.get("provider") or cur_res.get("provider") or "duckduckgo").lower()
            if prov not in KNOWN_PROVIDERS:
                raise ValueError(f"Unsupported provider '{prov}'.")
            cur_res["provider"] = prov
            if "max_requests_per_task" in research_cfg:
                cur_res["max_requests_per_task"] = max(1, int(research_cfg["max_requests_per_task"]))
            if "preferred_sources" in research_cfg:
                cur_res["preferred_sources"] = [
                    s.strip() for s in research_cfg["preferred_sources"] if s.strip()
                ]
        cur_res["enabled"] = any_research_enabled
        cfg["research"] = cur_res

        if verify_patterns_block is not None:
            cur_ver = dict(cfg.get("verify") or {})
            cur_ver["patterns_block_stop"] = bool(verify_patterns_block)
            cfg["verify"] = cur_ver

        atomic_write_text(
            self.data_dir / "config.json",
            json.dumps(cfg, indent=2, ensure_ascii=False) + "\n",
        )
        return cfg

    def preview_apply(self, scope: str | None = None) -> dict[str, Any]:
        """Run installer in `--dry-run` mode to preview exact file changes."""
        cfg = self.installer.load_config()
        return self.installer.install(config=cfg, scope=scope, dry_run=True)

    def apply_changes(self, scope: str | None = None) -> dict[str, Any]:
        """Apply saved config immediately using the installer."""
        cfg = self.installer.load_config()
        return self.installer.install(config=cfg, scope=scope, dry_run=False)

    def save_search_key(self, provider: str, api_key: str) -> None:
        """Store or clear an optional search API key strictly inside secrets.json."""
        prov = (provider or "").strip().lower()
        if prov not in ("exa", "brave", "tavily"):
            raise ValueError(f"Provider '{provider}' does not use an API key.")

        path = self._secrets_path()
        data: dict[str, Any] = {}
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8-sig"))
            except Exception:
                data = {}
        keys = dict(data.get("search_keys") or {})
        cleaned = (api_key or "").strip()
        if cleaned:
            keys[prov] = cleaned
        else:
            keys.pop(prov, None)
        data["search_keys"] = keys

        atomic_write_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        if os.name != "nt":
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass

    def search_memory(
        self,
        query: str = "",
        project: str | None = None,
        category: str | None = None,
        limit: int = 25,
    ) -> list[dict[str, Any]]:
        """Search local SQLite memory items for inspection."""
        store = MemoryStore(self.data_dir / "memory.db")
        # Return up to 5 when searching via MCP, or browse up to 25 in UI via recent/search.
        if not query and not category and not project:
            return store.recent(limit=limit)
        return store.search(query=query, project=project, category=category, limit=min(limit, 5))

    def delete_memory(self, item_id: str) -> bool:
        """Delete a memory entry by id."""
        store = MemoryStore(self.data_dir / "memory.db")
        return store.delete(item_id)

    def promote_to_core(
        self, title: str, snippet: str, project: str = "_global"
    ) -> list[str]:
        """Promote a memory entry into `core.md` (enforcing line caps)."""
        core = CoreMemoryManager(self.data_dir)
        line = f"{title}: {snippet}".strip(": ")
        return core.add_line(line, project=project or "_global")
