"""Idempotent, reversible, cross-platform installer and drift detector."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from principal_engineer.adapters import ALL_ADAPTERS
from principal_engineer.adapters.base import CommandOperation, FileOperation, is_package_installed
from principal_engineer.memory.store import MemoryStore
from principal_engineer.tools.file_ops import (
    atomic_write_text,
    check_python_executable,
    extract_marked_block,
    is_venv_python,
    normalize_lf,
    remove_json_keys,
    remove_marked_block,
    render_json_with_keys,
    sha256_text,
    upsert_marked_block,
)

MANAGED_TAG = "principal-engineer"

_AGENT_BINARIES = {"claude-code": "claude", "codex": "codex", "antigravity": "antigravity"}


def probe_cli_version(binary: str) -> str | None:
    """Return `<binary> --version` output, or None when absent/unreadable."""
    exe = shutil.which(binary)
    if not exe:
        return None
    try:
        out = subprocess.run(
            [exe, "--version"], capture_output=True, text=True, timeout=10, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return (out.stdout or out.stderr).strip() or None


def _version_parts(text: str) -> list[int]:
    match = re.search(r"\d+(?:\.(?:\d+|x))*", text)
    parts: list[int] = []
    if match:
        for piece in match.group(0).split("."):
            if not piece.isdigit():
                break
            parts.append(int(piece))
    return parts


def version_warning(tested: str, actual: str | None) -> str | None:
    """Warn when the installed CLI is outside the tested major.minor range."""
    if not actual:
        return None
    want, have = _version_parts(tested), _version_parts(actual)
    if not want or not have:
        return None
    n = min(len(want), 2)
    if have[:n] != want[:n]:
        tested_txt = ".".join(map(str, want[:n]))
        return f"installed {'.'.join(map(str, have))} differs from tested {tested_txt}.x; re-verify"
    return None


def _is_effectively_empty(text: str) -> bool:
    """True for blank text or a JSON object with no keys (what an emptied settings file becomes)."""
    stripped = text.strip().lstrip("﻿").strip()
    if not stripped:
        return True
    try:
        parsed = json.loads(stripped)
    except ValueError:
        return False
    return isinstance(parsed, dict) and not parsed


class SelfInstallError(ValueError):
    """Raised when a project-scope install targets Principal Engineer's own source checkout."""


def _is_own_checkout(path: Path) -> bool:
    return (path / "principal_engineer" / "adapters" / "base.py").exists() and (
        path / "pyproject.toml"
    ).exists()


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


CODEX_TRUST_NOTE = (
    "Codex: principal hooks are new or changed. Open /hooks in Codex and trust them; until then Codex "
    "skips them silently and Stop blocking is off (live-observed, Codex 0.174.0)."
)


def _read_lf(path: Path) -> str:
    return normalize_lf(path.read_text(encoding="utf-8")) if path.exists() else ""


def _hook_commands_from_text(text: str) -> list[tuple[str, str]]:
    """Sorted (event, command) pairs of a Codex hooks.json text; [] when absent or unreadable."""
    try:
        data = json.loads(text.lstrip("﻿")) if text.strip() else {}
    except ValueError:
        return []
    out: list[tuple[str, str]] = []
    hooks = data.get("hooks") if isinstance(data, dict) else None
    for event, groups in (hooks or {}).items() if isinstance(hooks, dict) else ():
        for group in groups if isinstance(groups, list) else ():
            for hook in (group.get("hooks") or []) if isinstance(group, dict) else ():
                if isinstance(hook, dict) and "command" in hook:
                    out.append((str(event), str(hook["command"])))
    return sorted(out)


def _hook_commands(path: Path) -> list[tuple[str, str]]:
    return _hook_commands_from_text(_read_lf(path))


def _parse_iso(value: Any) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _merge_hook_arrays(existing_text: str, new_hooks: dict[str, Any]) -> str:
    """Merge Principal Engineer hook entries cleanly into Claude Code settings.json."""
    existing_text = existing_text.lstrip("﻿")
    data = json.loads(existing_text) if existing_text.strip() else {}
    if not isinstance(data, dict):
        raise ValueError("settings.json root must be a JSON object.")
    hooks_section = dict(data.get("hooks") or {})

    for event_name, incoming_list in new_hooks.items():
        current_list = list(hooks_section.get(event_name) or [])
        preserved = [
            entry
            for entry in current_list
            if not (isinstance(entry, dict) and entry.get("_managed_by") == MANAGED_TAG)
        ]
        hooks_section[event_name] = preserved + list(incoming_list)

    data["hooks"] = hooks_section
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def _remove_managed_hooks(existing_text: str) -> str:
    """Remove only `_managed_by == principal-engineer` entries from settings.json."""
    existing_text = existing_text.lstrip("﻿")
    if not existing_text.strip():
        return "{}\n"
    data = json.loads(existing_text)
    if not isinstance(data, dict):
        return existing_text
    hooks_section = data.get("hooks")
    if isinstance(hooks_section, dict):
        cleaned_hooks: dict[str, Any] = {}
        for event_name, entries in hooks_section.items():
            if not isinstance(entries, list):
                cleaned_hooks[event_name] = entries
                continue
            kept = [
                e
                for e in entries
                if not (isinstance(e, dict) and e.get("_managed_by") == MANAGED_TAG)
            ]
            if kept:
                cleaned_hooks[event_name] = kept
        if cleaned_hooks:
            data["hooks"] = cleaned_hooks
        else:
            data.pop("hooks", None)
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


class Installer:
    """Applies, inspects, and reverts Principal Engineer across detected agents."""

    def __init__(
        self,
        repo_root: str | Path,
        data_dir: str | Path | None = None,
        home_dir: str | Path | None = None,
        project_dir: str | Path | None = None,
        env: Mapping[str, str] | None = None,
        python_exe: str | None = None,
    ) -> None:
        self.repo_root = Path(repo_root).resolve()
        self.home_dir = Path(home_dir).resolve() if home_dir else Path.home().resolve()
        self.project_dir = Path(project_dir).resolve() if project_dir else Path.cwd().resolve()
        self.data_dir = (
            Path(data_dir).resolve() if data_dir else (self.home_dir / ".principal").resolve()
        )
        self.env = env
        self.python_exe = python_exe or sys.executable
        self.manifest_path = self.data_dir / "manifest.json"
        self.backups_dir = self.data_dir / "backups"

    def load_config(self, config_path: str | Path | None = None) -> dict[str, Any]:
        """Load user config or fall back to repository `config.example.json`."""
        candidates: list[Path] = []
        if config_path:
            candidates.append(Path(config_path))
        candidates.append(self.data_dir / "config.json")
        candidates.append(self.repo_root / "config.example.json")

        for path in candidates:
            if path.exists():
                return json.loads(path.read_text(encoding="utf-8-sig"))
        raise FileNotFoundError("No configuration file or config.example.json found.")

    def codex_trust_notice(self) -> str | None:
        """Codex hooks can only be confirmed by a `agent=codex` line in hooks.log newer than the last change."""
        entry = self.load_manifest().get("agents", {}).get("codex")
        if not entry:
            return None
        last: datetime | None = None
        try:
            lines = (self.data_dir / "hooks.log").read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            lines = []
        for line in lines:
            if " agent=codex " in line:
                ts = _parse_iso(line.split(" ", 1)[0])
                if ts and (last is None or ts > last):
                    last = ts
        changed = _parse_iso(entry.get("hooks_changed_at"))
        if last is None:
            return (
                "Codex hooks are installed but hooks.log has no agent=codex line yet. Open /hooks in Codex "
                "and trust the principal hooks; untrusted hooks are skipped silently."
            )
        if changed and last < changed:
            return (
                f"Codex hooks changed at {changed.isoformat(timespec='seconds')}, after the last Codex hook call "
                f"({last.isoformat(timespec='seconds')}). Open /hooks in Codex and re-trust them."
            )
        return None

    def load_manifest(self) -> dict[str, Any]:
        """Load manifest tracking owned paths, hashes, and reference counts."""
        if not self.manifest_path.exists():
            return {"version": 1, "files": {}, "agents": {}}
        return json.loads(self.manifest_path.read_text(encoding="utf-8-sig"))

    def _save_manifest(self, manifest: dict[str, Any]) -> None:
        atomic_write_text(
            self.manifest_path,
            json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        )

    def _backup_once(self, target: Path, manifest: dict[str, Any]) -> str | None:
        key = str(target)
        existing_entry = manifest["files"].get(key)
        if existing_entry and existing_entry.get("backup_path"):
            return existing_entry["backup_path"]
        if not target.exists():
            return None
        digest = sha256_text(key)[:12]
        backup_file = self.backups_dir / f"{digest}-{target.name}.bak"
        backup_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(target, backup_file)
        return str(backup_file)

    @staticmethod
    def _compute_install_text(op: FileOperation, current_text: str) -> str:
        if op.kind == "copy_file":
            return normalize_lf(op.content)
        if op.kind == "marked_block":
            return upsert_marked_block(
                current_text, op.block_id, op.content, style=op.marker_style
            )
        if op.kind == "json_merge":
            if op.json_section == "hooks":
                return _merge_hook_arrays(current_text, op.json_items)
            return render_json_with_keys(current_text, op.json_section, op.json_items)
        raise ValueError(f"Unsupported install FileOperation kind: {op.kind}")

    @staticmethod
    def _compute_uninstall_text(op: FileOperation, current_text: str) -> str:
        if op.kind == "remove_block":
            return remove_marked_block(current_text, op.block_id, style=op.marker_style)
        if op.kind == "remove_json":
            if op.json_remove_prefix.startswith("_managed_by:"):
                return _remove_managed_hooks(current_text)
            return remove_json_keys(current_text, op.json_section, op.json_remove_prefix)
        raise ValueError(f"Unsupported uninstall FileOperation kind: {op.kind}")

    @staticmethod
    def _managed_fragment_hash(op: FileOperation, full_text: str) -> str:
        if op.kind == "marked_block":
            block = extract_marked_block(full_text, op.block_id, style=op.marker_style) or ""
            return sha256_text(block)
        if op.kind == "json_merge":
            return sha256_text(json.dumps(op.json_items, sort_keys=True))
        return sha256_text(full_text)

    def _run_command_op(self, cmd_op: CommandOperation, dry_run: bool) -> tuple[bool, str]:
        if dry_run:
            return True, f"[dry-run] command: {' '.join(cmd_op.args)}"
        try:
            res = subprocess.run(
                list(cmd_op.args),
                capture_output=True,
                text=True,
                timeout=15,
                shell=False,
                check=False,
            )
            if res.returncode == 0:
                return True, f"Executed: {cmd_op.description}"
        except OSError:
            pass
        if cmd_op.fallback_file_op is None:
            return False, f"Skipped (command did not succeed): {cmd_op.description}"
        return False, f"CLI fallback triggered for: {cmd_op.description}"

    def _environment_notes(self) -> list[str]:
        if not is_package_installed():
            return [
                "Running from an uninstalled checkout; hooks and MCP point at this folder "
                "and stop working if it moves. For a durable install run `pipx install .`, "
                "then `principal update`."
            ]
        if is_venv_python(self.python_exe):
            return [
                f"Using the isolated environment {self.python_exe}; "
                "hooks stop working if that environment is deleted."
            ]
        return []

    def _apply_remove_file(
        self, op: FileOperation, agent_name: str, manifest: dict[str, Any],
        changes: list[dict[str, str]], dry_run: bool,
    ) -> None:
        """Cleanup of a file an older version wrote; nothing to do when absent."""
        if not op.path.exists():
            return
        changes.append(
            {"agent": agent_name, "action": "delete", "target": str(op.path), "description": op.description}
        )
        if not dry_run:
            op.path.unlink()
            manifest["files"].pop(str(op.path), None)

    def _apply_file_op(
        self, op: FileOperation, agent_name: str, manifest: dict[str, Any],
        changes: list[dict[str, str]], dry_run: bool,
    ) -> bool:
        """Write one managed file and record it in the manifest. Returns True if content changed."""
        # Re-read target immediately before computing diff/writing (race safety).
        existed = op.path.exists()
        current_text = normalize_lf(op.path.read_text(encoding="utf-8")) if existed else ""
        new_text = self._compute_install_text(op, current_text)
        key = str(op.path)
        needs_write = (not existed) or (current_text != new_text)

        if not needs_write:
            if not dry_run and key in manifest["files"]:
                owners = sorted(set(manifest["files"][key].get("owners", []) + [agent_name]))
                manifest["files"][key]["owners"] = owners
            return False

        changes.append(
            {
                "agent": agent_name,
                "action": "create" if not existed else "update",
                "target": key,
                "description": op.description,
            }
        )
        if dry_run:
            return True
        backup_path = self._backup_once(op.path, manifest) if existed else None
        atomic_write_text(op.path, new_text)
        entry = manifest["files"].get(
            key, {"existed_before": existed, "backup_path": backup_path, "owners": []}
        )
        manifest["files"][key] = {
            "existed_before": entry["existed_before"],
            "backup_path": entry.get("backup_path"),
            "kind": op.kind,
            "block_id": op.block_id,
            "marker_style": op.marker_style,
            "json_section": op.json_section,
            "owners": sorted(set(entry.get("owners", []) + [agent_name])),
            "full_sha256": sha256_text(new_text),
            "fragment_sha256": self._managed_fragment_hash(op, new_text),
        }
        return True

    def _record_agent_install(
        self, manifest: dict[str, Any], agent_name: str, adapter: Any, scope: str,
        features: list[str], codex_hooks_changed: str | None,
    ) -> None:
        previous = manifest["agents"].get(agent_name, {})
        entry = {
            "scope": scope,
            "enforcement_mode": adapter.enforcement_mode,
            "features": features,
            "updated_at": _utc_iso(),
        }
        if agent_name == "codex":
            stamp = codex_hooks_changed or previous.get("hooks_changed_at")
            if stamp:
                entry["hooks_changed_at"] = stamp
        manifest["agents"][agent_name] = entry

    def install(
        self,
        config: dict[str, Any] | None = None,
        scope: str | None = None,
        dry_run: bool = False,
        config_path: str | Path | None = None,
        allow_self_install: bool = False,
    ) -> dict[str, Any]:
        """Install or update enabled features for all detected and enabled agents."""
        cfg = config if config is not None else self.load_config(config_path)
        effective_scope = scope or cfg.get("scope", "global")
        if effective_scope == "project" and not allow_self_install and _is_own_checkout(self.project_dir):
            raise SelfInstallError(
                f"Refusing project-scope install into Principal Engineer's own checkout ({self.project_dir}): "
                "it would overwrite tracked files such as .mcp.json and CLAUDE.md. "
                "Run from another project folder, or pass --allow-self-install."
            )
        manifest = self.load_manifest()
        changes: list[dict[str, str]] = []
        skipped_agents: list[str] = []
        installed_agents: list[str] = []
        notes: list[str] = self._environment_notes()

        agents_cfg = cfg.get("agents", {})
        for agent_name, adapter in ALL_ADAPTERS.items():
            agent_entry = agents_cfg.get(agent_name, {})
            if not agent_entry.get("enabled", False):
                skipped_agents.append(f"{agent_name} (disabled in config)")
                continue
            if not adapter.detect(self.home_dir, self.project_dir, self.env).present:
                skipped_agents.append(f"{agent_name} (not detected)")
                continue

            enabled_features = list(agent_entry.get("features") or [])
            plan = adapter.plan_install(
                repo_root=self.repo_root,
                data_dir=self.data_dir,
                home_dir=self.home_dir,
                project_dir=self.project_dir,
                scope=effective_scope,
                enabled_features=enabled_features,
                python_exe=self.python_exe,
                env=self.env,
                config=cfg,
            )
            notes.extend(plan.notes)

            file_ops = list(plan.file_ops)
            for cmd_op in plan.command_ops:
                ok, msg = self._run_command_op(cmd_op, dry_run=dry_run)
                changes.append({"agent": agent_name, "action": "command", "target": msg})
                if not ok and cmd_op.fallback_file_op is not None:
                    file_ops.append(cmd_op.fallback_file_op)

            codex_hooks_changed: str | None = None
            for op in file_ops:
                if op.kind == "remove_file":
                    self._apply_remove_file(op, agent_name, manifest, changes, dry_run)
                    continue
                is_codex_hooks = agent_name == "codex" and op.path.name == "hooks.json"
                before = _hook_commands(op.path) if is_codex_hooks else None
                changed = self._apply_file_op(op, agent_name, manifest, changes, dry_run)
                if dry_run and changed and is_codex_hooks:
                    after = _hook_commands_from_text(
                        self._compute_install_text(op, _read_lf(op.path))
                    )
                else:
                    after = _hook_commands(op.path) if is_codex_hooks else None
                # Codex trust is tied to the hook command text, so only a command change needs re-trust.
                if changed and is_codex_hooks and before != after:
                    codex_hooks_changed = _utc_iso()
                    if CODEX_TRUST_NOTE not in notes:
                        notes.append(CODEX_TRUST_NOTE)

            installed_agents.append(agent_name)
            if not dry_run:
                self._record_agent_install(
                    manifest, agent_name, adapter, effective_scope, enabled_features, codex_hooks_changed
                )

        if not dry_run:
            manifest["scope"] = effective_scope
            manifest["python_executable"] = self.python_exe
            manifest["updated_at"] = _utc_iso()
            self._save_manifest(manifest)

            if not (self.data_dir / "config.json").exists():
                atomic_write_text(
                    self.data_dir / "config.json",
                    json.dumps(cfg, indent=2, ensure_ascii=False) + "\n",
                )
            MemoryStore(self.data_dir / "memory.db")

        return {
            "dry_run": dry_run,
            "scope": effective_scope,
            "installed_agents": installed_agents,
            "skipped_agents": skipped_agents,
            "changes": changes,
            "notes": notes,
        }

    def uninstall(
        self,
        scope: str | None = None,
        dry_run: bool = False,
        agents: list[str] | None = None,
    ) -> dict[str, Any]:
        """Revert Principal Engineer changes cleanly using reference-counted manifest."""
        manifest = self.load_manifest()
        effective_scope = scope or manifest.get("scope", "global")
        target_agents = agents or list(ALL_ADAPTERS.keys())
        changes: list[dict[str, str]] = []

        for agent_name in target_agents:
            adapter = ALL_ADAPTERS.get(agent_name)
            if adapter is None:
                continue
            plan = adapter.plan_uninstall(
                home_dir=self.home_dir,
                project_dir=self.project_dir,
                scope=effective_scope,
                env=self.env,
            )

            for cmd_op in plan.command_ops:
                ok, msg = self._run_command_op(cmd_op, dry_run=dry_run)
                changes.append({"agent": agent_name, "action": "command", "target": msg})
                if not ok and cmd_op.fallback_file_op is not None:
                    plan.file_ops.append(cmd_op.fallback_file_op)

            for op in plan.file_ops:
                key = str(op.path)
                entry = manifest["files"].get(key)
                if entry is not None:
                    owners = [o for o in entry.get("owners", []) if o != agent_name]
                    if owners:
                        # Another installed agent still references this shared path.
                        if not dry_run:
                            entry["owners"] = owners
                        changes.append(
                            {
                                "agent": agent_name,
                                "action": "keep_shared",
                                "target": key,
                                "description": f"Still required by {owners}",
                            }
                        )
                        continue

                if not op.path.exists():
                    if not dry_run:
                        manifest["files"].pop(key, None)
                    continue

                if op.kind == "remove_file":
                    changes.append(
                        {"agent": agent_name, "action": "delete", "target": key}
                    )
                    if not dry_run:
                        op.path.unlink(missing_ok=True)
                        manifest["files"].pop(key, None)
                        self._prune_empty_parents(op.path.parent)
                else:
                    current_text = normalize_lf(op.path.read_text(encoding="utf-8"))
                    cleaned_text = self._compute_uninstall_text(op, current_text)
                    existed_before = entry.get("existed_before", True) if entry else True

                    if _is_effectively_empty(cleaned_text) and not existed_before:
                        changes.append(
                            {"agent": agent_name, "action": "delete", "target": key}
                        )
                        if not dry_run:
                            op.path.unlink(missing_ok=True)
                            manifest["files"].pop(key, None)
                            self._prune_empty_parents(op.path.parent)
                    elif cleaned_text != current_text:
                        changes.append(
                            {"agent": agent_name, "action": "clean", "target": key}
                        )
                        if not dry_run:
                            atomic_write_text(op.path, cleaned_text)
                            manifest["files"].pop(key, None)

            if not dry_run:
                manifest["agents"].pop(agent_name, None)

        if not dry_run:
            manifest["updated_at"] = _utc_iso()
            self._save_manifest(manifest)

        return {"dry_run": dry_run, "scope": effective_scope, "changes": changes}

    def _prune_empty_parents(self, directory: Path) -> None:
        stop_at = {self.home_dir, self.project_dir, self.data_dir}
        cur = directory
        while cur not in stop_at and cur.parent != cur:
            try:
                cur.rmdir()
                cur = cur.parent
            except OSError:
                break

    def prune_manifest(self) -> list[str]:
        """Drop manifest entries whose file vanished (e.g. deleted project dirs)."""
        manifest = self.load_manifest()
        gone = [p for p in manifest.get("files", {}) if not Path(p).exists()]
        for p in gone:
            manifest["files"].pop(p, None)
        if gone:
            self._save_manifest(manifest)
        return gone

    def status(self, check_versions: bool = False) -> dict[str, Any]:
        """Inspect detected agents, drift, Python runtime validity, and FTS5 support."""
        manifest = self.load_manifest()
        agent_reports: dict[str, Any] = {}
        for name, adapter in ALL_ADAPTERS.items():
            det = adapter.detect(self.home_dir, self.project_dir, self.env)
            installed_meta = manifest.get("agents", {}).get(name)
            agent_reports[name] = {
                "detected": det.present,
                "reason": det.reason,
                "installed": installed_meta is not None,
                "enforcement_mode": det.enforcement_mode,
                "tested_version": det.tested_version,
                "doc_verified_date": det.doc_verified_date,
                "features": installed_meta.get("features", []) if installed_meta else [],
                "version_warning": None,
            }
            if check_versions and det.present:
                agent_reports[name]["version_warning"] = version_warning(
                    det.tested_version, probe_cli_version(_AGENT_BINARIES.get(name, name))
                )

        drift_files: list[str] = []
        missing_files: list[str] = []
        for path_str, entry in manifest.get("files", {}).items():
            target = Path(path_str)
            if not target.exists():
                missing_files.append(path_str)
                continue
            current_hash = sha256_text(target.read_text(encoding="utf-8"))
            if current_hash != entry.get("full_sha256"):
                drift_files.append(path_str)

        recorded_py = manifest.get("python_executable") or self.python_exe
        py_ok, py_msg = check_python_executable(recorded_py)

        db_path = self.data_dir / "memory.db"
        fts5_ok = None
        if db_path.exists():
            fts5_ok = MemoryStore(db_path).fts5_enabled

        return {
            "scope": manifest.get("scope", "not installed"),
            "data_dir": str(self.data_dir),
            "python_executable": recorded_py,
            "python_ok": py_ok,
            "python_detail": py_msg,
            "python_is_venv": is_venv_python(recorded_py),
            "fts5_enabled": fts5_ok,
            "agents": agent_reports,
            "drift_files": drift_files,
            "missing_files": missing_files,
        }
