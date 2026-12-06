"""Cross-platform lifecycle hook dispatcher (zero shell syntax, near-zero tokens)."""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_PACKAGE_ROOT = Path(__file__).resolve().parent.parent

from principal_engineer.memory.core import CoreMemoryManager
from principal_engineer.memory.secrets import detect_secret
from principal_engineer.memory.store import MemoryStore
from principal_engineer.tools.handoff import build_handoff
from principal_engineer.tools.verify import COMMAND_LOG, run_verify


def _read_stdin_payload() -> dict[str, Any]:
    if sys.stdin is None or sys.stdin.isatty():
        return {}
    raw = sys.stdin.read().lstrip("\ufeff").strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        return {}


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

    cwd = payload.get("cwd")
    if not cwd and isinstance(payload.get("workspacePaths"), list) and payload["workspacePaths"]:
        cwd = payload["workspacePaths"][0]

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
    }


def _load_runtime_config(data_dir: Path) -> dict[str, Any]:
    cfg_path = data_dir / "config.json"
    if not cfg_path.exists():
        return {}
    try:
        parsed = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


_BLOCK_STATE = "stop_blocks.json"
_BLOCK_STALE_SECONDS = 600
_DEFAULT_MAX_BLOCKS = 3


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


def handle_hook_event(
    agent: str,
    event: str,
    payload: dict[str, Any],
    data_dir: Path,
    project_dir: Path | None = None,
    with_rules: bool = False,
) -> tuple[int, dict[str, Any] | str | None]:
    """Process one normalized hook event; return `(exit_code, output_payload)`."""
    norm = normalize_hook_payload(agent, event, payload)
    resolved_project = Path(norm["cwd"]) if norm["cwd"] else (project_dir or Path.cwd())
    slug = resolved_project.name

    store = MemoryStore(data_dir / "memory.db")
    core = CoreMemoryManager(data_dir)

    if event == "session_start":
        core_text = core.show_core(slug)
        handoff_path = resolved_project / ".principal" / "plan" / "handoff.md"
        try:
            handoff_text = handoff_path.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            handoff_text = ""  # missing, unreadable, or a directory: never crash session start
        if handoff_text:
            handoff_text = "\n".join(handoff_text.splitlines()[:40])
        msg_parts = ["[Principal Engineer] Session context loaded."]
        if with_rules:
            rules_path = _PACKAGE_ROOT / "features" / "core-bootstrap" / "AGENTS.snippet.md"
            msg_parts.append(rules_path.read_text(encoding="utf-8").strip())
        if core_text and core_text != "(Core memory is empty.)":
            msg_parts.append(core_text)
        if handoff_text:
            msg_parts.append(handoff_text)
        combined = "\n\n".join(msg_parts)

        if agent == "antigravity":
            return 0, {
                "injectSteps": [
                    {"systemMessage": {"systemMessage": combined}}
                ]
            }
        if agent == "codex":
            # Codex rejects plain-text SessionStart stdout ("invalid session start JSON output").
            return 0, {
                "hookSpecificOutput": {
                    "hookEventName": "SessionStart",
                    "additionalContext": combined,
                }
            }
        return 0, combined

    if event == "pre_compact":
        if (resolved_project / ".principal" / "plan").exists():
            build_handoff(resolved_project, store=store, project_slug=slug)
        store.add(
            title=f"Pre-compact snapshot ({agent})",
            body=f"Auto-captured handoff refresh before context compaction in {slug}.",
            category="auto_capture",
            project=slug,
            tags="pre_compact",
        )
        return 0, {} if agent == "antigravity" else None

    if event == "post_tool":
        _record_command(data_dir, resolved_project, norm)
        err = norm["error"].strip()
        if err:
            cmd_hint = str(
                norm["tool_args"].get("CommandLine")
                or norm["tool_args"].get("command")
                or norm["tool_name"]
                or "tool"
            )
            safe_title = f"Failed tool: {norm['tool_name'] or 'command'}"
            safe_body = f"cmd={cmd_hint[:80]} | err={err[:140]}"
            if not detect_secret(safe_body):
                store.add(
                    title=safe_title,
                    body=safe_body,
                    category="auto_capture",
                    project=slug,
                    tags="error",
                )
        return 0, {} if agent == "antigravity" else None

    if event == "stop":
        if not norm["loop_active"] and (resolved_project / ".principal" / "plan").exists():
            build_handoff(resolved_project, store=store, project_slug=slug)

        cfg = _load_runtime_config(data_dir)
        patterns_block = bool((cfg.get("verify") or {}).get("patterns_block_stop", False))
        res = run_verify(
            _PACKAGE_ROOT,
            resolved_project,
            data_dir=data_dir,
            checks=("budgets", "evidence", "patterns"),
            config=cfg or None,
            patterns_warn_only=not patterns_block,
        )

        if res["warnings"]:
            print(
                "[principal verify warnings] " + "; ".join(res["warnings"]),
                file=sys.stderr,
            )

        if not res["passed"] and not norm["loop_active"]:
            max_blocks = (cfg.get("verify") or {}).get("max_consecutive_blocks", _DEFAULT_MAX_BLOCKS)
            if not isinstance(max_blocks, int) or isinstance(max_blocks, bool) or max_blocks < 1:
                max_blocks = _DEFAULT_MAX_BLOCKS
            if _consecutive_blocks(data_dir, resolved_project, blocked=True) > max_blocks:
                _consecutive_blocks(data_dir, resolved_project, blocked=False)
                print(
                    f"[principal verify] still failing after {max_blocks} blocks; allowing stop. "
                    "Unresolved: " + "; ".join(res["errors"]),
                    file=sys.stderr,
                )
                return 0, {"decision": "allow"} if agent == "antigravity" else None
            reason ="Principal verify blocked completion:\n" + "\n".join(res["errors"])
            if agent == "antigravity":
                return 0, {"decision": "continue", "reason": reason}
            print(reason, file=sys.stderr)
            return 2, None

        if res["passed"]:
            _consecutive_blocks(data_dir, resolved_project, blocked=False)
        if agent == "antigravity":
            return 0, {"decision": "allow"}
        return 0, None

    return 0, {} if agent == "antigravity" else None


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
    _log_hook_call(Path(args.data_dir), args.agent, args.event, code, str(payload.get("cwd") or ""))
    if isinstance(out, dict):
        sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    elif isinstance(out, str) and out:
        sys.stdout.write(out + "\n")
        sys.stdout.flush()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
