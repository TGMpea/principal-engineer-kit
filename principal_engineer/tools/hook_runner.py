"""Cross-platform lifecycle hook dispatcher (zero shell syntax, near-zero tokens)."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_PACKAGE_ROOT = Path(__file__).resolve().parent.parent

from principal_engineer.defaults import VERIFY_DEFAULTS, verify_flag
from principal_engineer.memory.core import CoreMemoryManager
from principal_engineer.memory.secrets import detect_secret
from principal_engineer.memory.store import MemoryStore
from principal_engineer.tools.handoff import build_handoff
from principal_engineer.tools.verify import (
    COMMAND_LOG,
    DEFAULT_CARD_MIN_FILES,
    check_session_scope,
    check_unconfirmed_message,
    run_verify,
)


def _read_stdin_payload() -> dict[str, Any]:
    if sys.stdin is None or sys.stdin.isatty():
        return {}
    # Read bytes and decode as UTF-8: Python before 3.15 on Windows would use the ANSI code page,
    # turning a non-ASCII cwd into mojibake so the project is never found.
    buffer = getattr(sys.stdin, "buffer", None)
    if buffer is not None:
        raw = buffer.read().decode("utf-8", errors="replace")
    else:
        raw = sys.stdin.read()
    raw = raw.lstrip("\ufeff").strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        return {}


def _payload_cwd(payload: dict[str, Any]) -> str:
    """Workspace folder of a hook call: `cwd` (Claude Code, Codex) or the first `workspacePaths` (Antigravity)."""
    cwd = payload.get("cwd")
    paths = payload.get("workspacePaths")
    if not cwd and isinstance(paths, list) and paths:
        cwd = paths[0]
    return str(cwd or "")


def normalize_hook_payload(agent: str, event: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Normalize Antigravity camelCase and Claude/Codex snake_case hook payloads."""
    tool_call = payload.get("toolCall") if isinstance(payload.get("toolCall"), dict) else {}
    tool_name = (
        tool_call.get("name")
        or payload.get("tool_name")
        or payload.get("tool")
        or ""
    )
    tool_args = tool_call.get("args") or payload.get("tool_input") or {}
    error_val = payload.get("error") or payload.get("tool_error") or ""

    cwd = _payload_cwd(payload) or None

    loop_active = bool(
        payload.get("continuationActive")
        or payload.get("stop_hook_active")
        or False
    )

    return {
        "agent": agent,
        "event": event,
        "cwd": cwd,
        "tool_name": str(tool_name),
        "tool_args": tool_args if isinstance(tool_args, dict) else {},
        "error": str(error_val) if error_val else "",
        "loop_active": loop_active,
        "last_message": str(payload.get("last_assistant_message") or ""),
    }


def _load_runtime_config(data_dir: Path) -> dict[str, Any]:
    """Same resolution as `principal verify`: <data_dir>/config.json, else the packaged example.

    Plugin installs never write config.json, and an empty dict would silently loosen Stop checks.
    """
    cfg_path = data_dir / "config.json"
    if not cfg_path.exists():
        cfg_path = _PACKAGE_ROOT / "config.example.json"
    if not cfg_path.exists():
        return {}
    try:
        parsed = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


_BLOCK_STATE = "stop_blocks.json"
_BLOCK_STALE_SECONDS = 600
_DEFAULT_MAX_BLOCKS = VERIFY_DEFAULTS["max_consecutive_blocks"]


def _consecutive_blocks(data_dir: Path, project: Path, *, blocked: bool, now: float | None = None) -> int:
    """Record one Stop outcome; return the consecutive block count (0 after a pass).

    Some agents (Antigravity) never send a loop flag, so an agent that refuses to fix the
    problem would be blocked forever. Entries idle for 10 minutes start over.
    """
    now = time.time() if now is None else now
    path = data_dir / _BLOCK_STATE
    try:
        state = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(state, dict):
            state = {}
    except (OSError, ValueError):
        state = {}
    try:
        key = str(project.resolve())
    except OSError:
        key = str(project)
    entry = state.get(key) if isinstance(state.get(key), dict) else {}
    try:
        fresh = now - float(entry.get("ts", 0)) < _BLOCK_STALE_SECONDS
        count = int(entry.get("count", 0)) if fresh else 0
    except (TypeError, ValueError):
        count = 0
    if blocked:
        count += 1
        state[key] = {"count": count, "ts": now}
    else:
        count = 0
        state.pop(key, None)
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state), encoding="utf-8")
    except OSError:
        pass  # principal-ignore: best effort; never break a hook over the counter
    return count


_COMMAND_LOG_KEEP = 300


def _record_command(data_dir: Path, project: Path, norm: dict[str, Any]) -> None:
    """Remember shell commands per project so `verify` can check cited evidence commands."""
    args = norm["tool_args"]
    cmd = str(args.get("CommandLine") or args.get("command") or args.get("cmd") or "").strip()
    if not cmd or detect_secret(cmd):
        return
    try:
        key = str(project.resolve())
    except OSError:
        key = str(project)
    path = data_dir / COMMAND_LOG
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines() if path.exists() else []
        lines.append(json.dumps({"project": key, "cmd": cmd[:300]}, ensure_ascii=False))
        path.write_text("\n".join(lines[-_COMMAND_LOG_KEEP:]) + "\n", encoding="utf-8")
    except OSError:
        pass  # principal-ignore: best effort; never break a hook over the command log


_EDIT_STATE = "session_edits.json"
_EDIT_STALE_SECONDS = 6 * 3600
_EDIT_TOOL_HINTS = ("edit", "write", "patch", "create", "replace", "notebook")
_EDIT_PATH_KEYS = ("file_path", "filePath", "path", "notebook_path", "TargetFile", "AbsolutePath")
_PATCH_FILE_RE = re.compile(r"(?m)^\*\*\* (?:Add|Update|Delete) File: (.+?)\s*$")


def _edited_paths(norm: dict[str, Any]) -> list[str]:
    """File paths a file-editing tool call touched (empty for reads, shell commands, etc.)."""
    name = norm["tool_name"].lower()
    if "read" in name or not any(h in name for h in _EDIT_TOOL_HINTS):
        return []
    args = norm["tool_args"]
    paths = [str(args[k]) for k in _EDIT_PATH_KEYS if isinstance(args.get(k), str) and args[k].strip()]
    for key in ("input", "patch", "command"):
        if isinstance(args.get(key), str):
            paths.extend(_PATCH_FILE_RE.findall(args[key]))
    return paths


def _project_key(project: Path) -> str:
    try:
        return str(project.resolve())
    except OSError:
        return str(project)


def _load_edit_state(data_dir: Path) -> dict[str, Any]:
    try:
        state = json.loads((data_dir / _EDIT_STATE).read_text(encoding="utf-8-sig"))
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_edit_state(data_dir: Path, state: dict[str, Any]) -> None:
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        (data_dir / _EDIT_STATE).write_text(json.dumps(state), encoding="utf-8")
    except OSError:
        pass  # principal-ignore: best effort; never break a hook over the edit log


def _record_edits(data_dir: Path, project: Path, norm: dict[str, Any]) -> None:
    """Remember which project files this session edited (outside `.principal/`)."""
    paths = _edited_paths(norm)
    if not paths:
        return
    root = Path(_project_key(project))
    rels: list[str] = []
    for raw in paths:
        p = Path(raw)
        if not p.is_absolute():
            p = root / p
        try:
            rel = p.resolve().relative_to(root).as_posix()
        except (OSError, ValueError):
            continue  # outside the project: not part of this task's scope
        if not rel.startswith(".principal/"):
            rels.append(rel)
    if not rels:
        return
    state = _load_edit_state(data_dir)
    key = str(root)
    entry = state.get(key) if isinstance(state.get(key), dict) else {}
    files = [f for f in entry.get("files", []) if isinstance(f, str)]
    if time.time() - float(entry.get("ts", 0) or 0) > _EDIT_STALE_SECONDS:
        files = []
    for rel in rels:
        if rel not in files:
            files.append(rel)
    new_entry: dict[str, Any] = {"ts": time.time(), "files": files[-200:]}
    if "started" in entry:
        new_entry["started"] = entry["started"]
    state[key] = new_entry
    _save_edit_state(data_dir, state)


# Folders never scanned for session changes: VCS, agent config, plan state, dependencies, build output.
_SCAN_SKIP_DIRS = frozenset({"node_modules", "venv", "env", "__pycache__", "dist", "build", "target", "site-packages"})
_SCAN_MAX_FILES = 5000


def _files_changed_since(root: Path, started: float) -> list[str]:
    """Project files modified after `started` (catches files written by shell commands, not edit tools).

    Hidden folders (.git, .principal, .codex, .venv, ...) and dependency/build folders are skipped, and the
    walk stops after _SCAN_MAX_FILES files so a huge tree cannot slow the Stop hook down.
    """
    found: list[str] = []
    seen = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".") and d not in _SCAN_SKIP_DIRS]
        for name in filenames:
            seen += 1
            if seen > _SCAN_MAX_FILES:
                return found
            path = Path(dirpath) / name
            try:
                if path.stat().st_mtime >= started:
                    found.append(path.relative_to(root).as_posix())
            except (OSError, ValueError):
                continue
    return found


def _session_edits(data_dir: Path, project: Path) -> list[str]:
    """Files this session changed: edit-tool paths plus files modified on disk since SessionStart."""
    entry = _load_edit_state(data_dir).get(_project_key(project))
    if not isinstance(entry, dict) or time.time() - float(entry.get("ts", 0) or 0) > _EDIT_STALE_SECONDS:
        return []
    files = [f for f in entry.get("files", []) if isinstance(f, str)]
    started = entry.get("started")
    if isinstance(started, (int, float)):
        for rel in _files_changed_since(Path(_project_key(project)), float(started)):
            if rel not in files:
                files.append(rel)
    return files


def _reset_session_edits(data_dir: Path, project: Path) -> None:
    """New session: forget earlier edits and remember when it started (for the on-disk change scan)."""
    state = _load_edit_state(data_dir)
    now = time.time()
    state[_project_key(project)] = {"ts": now, "files": [], "started": now}
    _save_edit_state(data_dir, state)


@dataclass
class _HookCall:
    """Everything one hook event needs, resolved once."""

    agent: str
    payload: dict[str, Any]
    norm: dict[str, Any]
    data_dir: Path
    project: Path
    store: MemoryStore
    core: CoreMemoryManager
    with_rules: bool = False

    @property
    def slug(self) -> str:
        return self.project.name

    def quiet_result(self) -> tuple[int, dict[str, Any] | None]:
        """Result for events that print nothing (Antigravity wants an empty JSON object)."""
        return 0, {} if self.agent == "antigravity" else None


HookResult = tuple[int, "dict[str, Any] | str | None"]


def _int_setting(cfg: dict[str, Any], key: str, default: int, *, minimum: int | None = None) -> int:
    """Read an int setting; anything else (bool, string, too small) falls back to `default`."""
    value = cfg.get(key, default)
    if not isinstance(value, int) or isinstance(value, bool):
        return default
    if minimum is not None and value < minimum:
        return default
    return value


def _read_handoff(project: Path) -> str:
    handoff_path = project / ".principal" / "plan" / "handoff.md"
    try:
        text = handoff_path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""  # missing, unreadable, or a directory: never crash session start
    return "\n".join(text.splitlines()[:40])


def _on_session_start(call: _HookCall) -> HookResult:
    if str(call.payload.get("source") or "startup") not in ("compact", "resume"):
        _reset_session_edits(call.data_dir, call.project)  # new session, new scope
    parts = ["[Principal Engineer] Session context loaded."]
    if call.with_rules:
        from principal_engineer.adapters.base import render_rules

        rules_path = _PACKAGE_ROOT / "features" / "core-bootstrap" / "AGENTS.snippet.md"
        parts.append(render_rules(rules_path.read_text(encoding="utf-8"), sys.executable).strip())
    core_text = call.core.show_core(call.slug)
    if core_text and core_text != "(Core memory is empty.)":
        parts.append(core_text)
    handoff_text = _read_handoff(call.project)
    if handoff_text:
        parts.append(handoff_text)
    combined = "\n\n".join(parts)

    if call.agent == "antigravity":
        return 0, {"injectSteps": [{"systemMessage": {"systemMessage": combined}}]}
    if call.agent == "codex":
        # Codex rejects plain-text SessionStart stdout ("invalid session start JSON output").
        return 0, {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": combined}}
    return 0, combined


def _refresh_handoff(call: _HookCall) -> None:
    if (call.project / ".principal" / "plan").exists():
        build_handoff(call.project, store=call.store, project_slug=call.slug)


def _on_pre_compact(call: _HookCall) -> HookResult:
    _refresh_handoff(call)
    call.store.add(
        title=f"Pre-compact snapshot ({call.agent})",
        body=f"Auto-captured handoff refresh before context compaction in {call.slug}.",
        category="auto_capture",
        project=call.slug,
        tags="pre_compact",
    )
    return call.quiet_result()


def _on_post_tool(call: _HookCall) -> HookResult:
    norm = call.norm
    _record_command(call.data_dir, call.project, norm)
    _record_edits(call.data_dir, call.project, norm)
    err = norm["error"].strip()
    if err:
        args = norm["tool_args"]
        cmd_hint = str(args.get("CommandLine") or args.get("command") or norm["tool_name"] or "tool")
        body = f"cmd={cmd_hint[:80]} | err={err[:140]}"
        if not detect_secret(body):
            call.store.add(
                title=f"Failed tool: {norm['tool_name'] or 'command'}",
                body=body,
                category="auto_capture",
                project=call.slug,
                tags="error",
            )
    return call.quiet_result()


def _verify_for_stop(call: _HookCall, cfg: dict[str, Any]) -> dict[str, Any]:
    """Run the Stop-time checks, including the session-scope (card required) rule."""
    vcfg = cfg.get("verify") or {}
    res = run_verify(
        _PACKAGE_ROOT,
        call.project,
        data_dir=call.data_dir,
        checks=("budgets", "evidence", "patterns"),
        config=cfg or None,
        patterns_warn_only=not verify_flag(cfg, "patterns_block_stop"),
    )
    scope_errs = check_session_scope(
        call.project,
        _session_edits(call.data_dir, call.project),
        min_files=_int_setting(vcfg, "card_required_min_files", DEFAULT_CARD_MIN_FILES),
        feasibility_required=verify_flag(cfg, "feasibility_required"),
    )
    if verify_flag(cfg, "unconfirmed_message_block"):
        scope_errs = list(scope_errs) + check_unconfirmed_message(call.project, call.norm["last_message"])
    new_errs = [e for e in scope_errs if e not in res["errors"]]
    if new_errs:
        res["errors"] = list(res["errors"]) + new_errs
        res["passed"] = False
    return res


def _on_stop(call: _HookCall) -> HookResult:
    loop_active = call.norm["loop_active"]
    if not loop_active:
        _refresh_handoff(call)

    cfg = _load_runtime_config(call.data_dir)
    res = _verify_for_stop(call, cfg)
    if res["warnings"]:
        print("[principal verify warnings] " + "; ".join(res["warnings"]), file=sys.stderr)

    if not res["passed"] and not loop_active:
        max_blocks = _int_setting(cfg.get("verify") or {}, "max_consecutive_blocks", _DEFAULT_MAX_BLOCKS, minimum=1)
        if _consecutive_blocks(call.data_dir, call.project, blocked=True) > max_blocks:
            _consecutive_blocks(call.data_dir, call.project, blocked=False)
            print(
                f"[principal verify] still failing after {max_blocks} blocks; allowing stop. "
                "Unresolved: " + "; ".join(res["errors"]),
                file=sys.stderr,
            )
            return 0, {"decision": "allow"} if call.agent == "antigravity" else None
        reason = "Principal verify blocked completion:\n" + "\n".join(res["errors"])
        if call.agent == "antigravity":
            return 0, {"decision": "continue", "reason": reason}
        print(reason, file=sys.stderr)
        return 2, None

    if res["passed"]:
        _consecutive_blocks(call.data_dir, call.project, blocked=False)
    return 0, {"decision": "allow"} if call.agent == "antigravity" else None


_EVENT_HANDLERS = {
    "session_start": _on_session_start,
    "pre_compact": _on_pre_compact,
    "post_tool": _on_post_tool,
    "stop": _on_stop,
}


def handle_hook_event(
    agent: str,
    event: str,
    payload: dict[str, Any],
    data_dir: Path,
    project_dir: Path | None = None,
    with_rules: bool = False,
) -> HookResult:
    """Process one normalized hook event; return `(exit_code, output_payload)`."""
    norm = normalize_hook_payload(agent, event, payload)
    call = _HookCall(
        agent=agent,
        payload=payload,
        norm=norm,
        data_dir=data_dir,
        project=Path(norm["cwd"]) if norm["cwd"] else (project_dir or Path.cwd()),
        store=MemoryStore(data_dir / "memory.db"),
        core=CoreMemoryManager(data_dir),
        with_rules=with_rules,
    )
    handler = _EVENT_HANDLERS.get(event)
    return handler(call) if handler else call.quiet_result()


_LOG_MAX_BYTES = 32_000
_LOG_KEEP_LINES = 100


def _log_hook_call(data_dir: Path, agent: str, event: str, code: int, cwd: str) -> None:
    """Append one line to `<data_dir>/hooks.log` so users can see whether an agent fires hooks."""
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        log_path = data_dir / "hooks.log"
        if log_path.exists() and log_path.stat().st_size > _LOG_MAX_BYTES:
            tail = log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-_LOG_KEEP_LINES:]
            log_path.write_text("\n".join(tail) + "\n", encoding="utf-8")
        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(f"{stamp} agent={agent} event={event} exit={code} cwd={cwd}\n")
    except OSError:
        pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Principal Engineer Hook Runner")
    parser.add_argument("--agent", required=True, choices=["antigravity", "claude-code", "codex"])
    parser.add_argument(
        "--event",
        required=True,
        choices=["session_start", "pre_compact", "post_tool", "stop"],
    )
    parser.add_argument("--data-dir", default=str(Path.home() / ".principal"))
    parser.add_argument("--project-dir", default=None)
    parser.add_argument(
        "--with-rules",
        action="store_true",
        help="Inject the core bootstrap rules at session start (for plugins, which cannot ship CLAUDE.md).",
    )
    args = parser.parse_args(argv)

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        except (AttributeError, ValueError, OSError):
            continue  # stream cannot be reconfigured (e.g. replaced by a test double)
    payload = _read_stdin_payload()
    proj = Path(args.project_dir) if args.project_dir else None
    code, out = handle_hook_event(
        args.agent, args.event, payload, Path(args.data_dir), project_dir=proj, with_rules=args.with_rules
    )
    _log_hook_call(Path(args.data_dir), args.agent, args.event, code, _payload_cwd(payload))
    if isinstance(out, dict):
        sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    elif isinstance(out, str) and out:
        sys.stdout.write(out + "\n")
        sys.stdout.flush()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
