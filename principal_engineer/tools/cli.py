"""Command-line dispatcher for `principal`."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from principal_engineer.memory.core import CoreMemoryManager
from principal_engineer.memory.secrets import SecretRefusedError
from principal_engineer.memory.store import VALID_CATEGORIES, MemoryStore
from principal_engineer.research.mcp_server import ResearchMCPServer
from principal_engineer.tools.budgets import measure_token_report
from principal_engineer.tools.handoff import build_handoff
from principal_engineer.adapters.base import is_package_installed
from principal_engineer.tools.installer import (
    AmbiguousScopeError,
    Installer,
    SelfInstallError,
    UnsafeDataDirError,
)
from principal_engineer.tools.repomap import generate_repomap
from principal_engineer.tools.trim_run import run_trimmed
from principal_engineer.tools.verify import ALL_CHECKS, run_verify


def _doctor_fixes(st: dict) -> list[str]:
    fixes: list[str] = []
    if not is_package_installed():
        fixes.append(
            "Running from an uninstalled checkout: hooks/MCP point at this folder. "
            "Run `pipx install .` (or `pip install -e .`), then `principal update` for a durable install."
        )
    if not st["python_ok"]:
        fixes.append(f"Python path broken ({st['python_detail']}): reinstall, then run `principal update`.")
    if st["fts5_enabled"] is False:
        fixes.append("SQLite FTS5 missing: search falls back to LIKE; use a Python build with FTS5.")
    if st["drift_files"]:
        fixes.append("Files changed outside the installer: run `principal update` to restore them.")
    if not any(a["detected"] for a in st["agents"].values()):
        fixes.append("No supported agent detected: install Claude Code, Codex CLI or Antigravity first.")
    return fixes


def _default_repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="principal",
        description="Principal Engineer: cross-agent discipline, memory, and context kit.",
    )
    parser.add_argument("--data-dir", default=None, help="Override ~/.principal data directory.")
    parser.add_argument("--project-dir", default=None, help="Override project root directory.")
    sub = parser.add_subparsers(dest="command", required=True)

    for cmd_name in ("install", "update"):
        p = sub.add_parser(cmd_name, help=f"{cmd_name.capitalize()} features into detected agents.")
        p.add_argument("--dry-run", action="store_true", help="Preview changes without writing.")
        p.add_argument("--scope", choices=["global", "project"], default=None)
        p.add_argument("--config", default=None, help="Path to custom config JSON.")
        p.add_argument("-y", "--yes", action="store_true", help="Apply without the confirmation prompt.")
        p.add_argument(
            "--allow-self-install",
            action="store_true",
            help="Allow a project-scope install into this tool's own source checkout.",
        )

    p_un = sub.add_parser("uninstall", help="Revert installed Principal Engineer files.")
    p_un.add_argument("--dry-run", action="store_true")
    p_un.add_argument(
        "--scope",
        choices=["global", "project", "all"],
        default=None,
        help="Required when both a global and a project install exist.",
    )

    sub.add_parser("doctor", help="Run status checks and print an actionable fix for each problem.")

    p_st = sub.add_parser("status", help="Show per-agent install status, drift, and runtime health.")
    p_st.add_argument("--json", action="store_true", help="Emit JSON output.")
    p_st.add_argument("--prune", action="store_true", help="Drop manifest entries whose files vanished.")

    p_mem = sub.add_parser("mem", help="Query or modify the shared local memory store.")
    mem_sub = p_mem.add_subparsers(dest="mem_cmd", required=True)

    p_ms = mem_sub.add_parser("search", help="Search memory.")
    p_ms.add_argument("query")
    p_ms.add_argument("--project", default=None)
    p_ms.add_argument("--category", choices=list(VALID_CATEGORIES), default=None)
    p_ms.add_argument("--limit", type=int, default=5)

    p_ma = mem_sub.add_parser("add", help="Add or update a memory entry.")
    p_ma.add_argument("title")
    p_ma.add_argument("body")
    p_ma.add_argument("--category", choices=list(VALID_CATEGORIES), default="fact")
    p_ma.add_argument("--project", default="_global")
    p_ma.add_argument("--tags", default="")

    p_msup = mem_sub.add_parser("supersede", help="Supersede an outdated entry.")
    p_msup.add_argument("old_id")
    p_msup.add_argument("title")
    p_msup.add_argument("body")
    p_msup.add_argument("--reason", default="")

    p_mc = mem_sub.add_parser("core", help="Show or add core memory lines.")
    p_mc.add_argument("--project", default="_global")
    p_mc.add_argument("--add", default=None, help="Append a line to core memory.")

    mem_sub.add_parser("stats", help="Show SQLite memory statistics.")

    p_ho = sub.add_parser("handoff", help="Overwrite .principal/plan/handoff.md.")
    p_ho.add_argument(
        "--update",
        action="store_true",
        help="Accepted for compatibility (the skills use it); handoff always overwrites the file.",
    )
    p_ho.add_argument("--next", dest="next_step", default="")
    p_ho.add_argument("--traps", default="")

    p_rm = sub.add_parser("repomap", help="Generate offline repository symbol map.")
    p_rm.add_argument("--output", default=None)
    p_rm.add_argument("--max-lines", type=int, default=150)

    p_run = sub.add_parser("run", help="Run a command and print trimmed failure/tail output.")
    p_run.add_argument("cmd", nargs=argparse.REMAINDER, help="Command after `--`.")

    p_bd = sub.add_parser("budgets", help="Report and verify token & line-count budgets.")
    p_bd.add_argument("--json", action="store_true")

    p_vf = sub.add_parser(
        "verify", help="Run engineering verification checks (budgets, evidence, patterns, integrity)."
    )
    p_vf.add_argument(
        "--checks",
        default="all",
        help="Comma-separated checks or 'all' (budgets,evidence,patterns,integrity).",
    )
    p_vf.add_argument("--files", nargs="*", default=None, help="Explicit files for pattern scan.")
    p_vf.add_argument("--json", action="store_true")
    p_vf.add_argument(
        "--install-git-hook",
        action="store_true",
        help="Install a git pre-commit hook that runs verify (works with any agent).",
    )
    p_vf.add_argument("--remove-git-hook", action="store_true", help="Remove that pre-commit hook.")

    p_res = sub.add_parser("research", help="Cached web search, clean reader, and request stats.")
    res_sub = p_res.add_subparsers(dest="res_cmd", required=True)
    p_rs = res_sub.add_parser("search", help="Run cached web search.")
    p_rs.add_argument("query")
    p_rs.add_argument("--max-results", type=int, default=5)
    p_rs.add_argument("--task-id", default="cli")
    p_rr = res_sub.add_parser("read", help="Fetch and clean a public URL to Markdown.")
    p_rr.add_argument("url")
    p_rr.add_argument("--focus", default="")
    p_rr.add_argument("--task-id", default="cli")
    res_sub.add_parser("stats", help="Show research cache and request statistics.")

    p_pan = sub.add_parser("panel", help="Open the local web control panel (127.0.0.1, token-protected).")
    p_pan.add_argument("--scope", choices=["global", "project"], default=None)

    return parser


@dataclass(frozen=True)
class _Ctx:
    """Resolved locations shared by every command handler."""

    repo_root: Path
    data_dir: Path
    project_dir: Path

    def installer(self) -> Installer:
        return Installer(self.repo_root, data_dir=self.data_dir, project_dir=self.project_dir)


def _print_changes(res: dict) -> None:
    for ch in res["changes"]:
        print(f"  - [{ch['agent']}] {ch['action']}: {ch['target']}")


def _print_install_result(res: dict) -> None:
    prefix = "[DRY-RUN] " if res["dry_run"] else ""
    print(f"{prefix}Scope: {res['scope']}")
    print(f"{prefix}Installed agents: {', '.join(res['installed_agents']) or 'none'}")
    if res["skipped_agents"]:
        print(f"{prefix}Skipped: {', '.join(res['skipped_agents'])}")
    _print_changes(res)
    for note in res["notes"]:
        print(f"  Note: {note}")


def _cmd_install(args: argparse.Namespace, ctx: _Ctx) -> int:
    inst = ctx.installer()

    def run(dry: bool) -> dict:
        return inst.install(
            scope=args.scope,
            dry_run=dry,
            config_path=args.config,
            allow_self_install=args.allow_self_install,
        )

    try:
        interactive = sys.stdin is not None and sys.stdin.isatty()
        if not args.dry_run and not args.yes and interactive:
            preview = run(True)
            _print_install_result(preview)
            if not preview["changes"]:
                print("Nothing to change.")
                return 0
            answer = input("Apply these changes? [y/N] ").strip().lower()
            if answer not in ("y", "yes"):
                print("Aborted. Nothing was written.")
                return 1
        res = run(args.dry_run)
    except (SelfInstallError, UnsafeDataDirError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    _print_install_result(res)
    return 0


def _cmd_uninstall(args: argparse.Namespace, ctx: _Ctx) -> int:
    try:
        res = ctx.installer().uninstall(scope=args.scope, dry_run=args.dry_run)
    except AmbiguousScopeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    prefix = "[DRY-RUN] " if res["dry_run"] else ""
    print(f"{prefix}Uninstall scope: {res['scope']}")
    _print_changes(res)
    return 0


def _print_status(st: dict, inst: Installer, pruned: list) -> None:
    print(f"Scope: {st['scope']} | Data dir: {st['data_dir']}")
    print(
        f"Python: {st['python_executable']} "
        f"({'OK: ' + st['python_detail'] if st['python_ok'] else 'BROKEN: ' + st['python_detail']})"
    )
    if st["python_is_venv"] and not is_package_installed():
        print("  Warning: Python points to a virtualenv; run `principal update` from base Python.")
    if st["fts5_enabled"] is False:
        print("  Notice: SQLite FTS5 unavailable; using LIKE fallback search.")
    for name, info in st["agents"].items():
        state = "installed" if info["installed"] else ("detected (not installed)" if info["detected"] else "absent")
        print(f"  - {name}: {state} | {info['enforcement_mode']} | {info['tested_version']}")
        if info.get("version_warning"):
            print(f"      Warning: {info['version_warning']}")
    codex_notice = inst.codex_trust_notice()
    if codex_notice:
        print(f"  Notice: {codex_notice}")
    if pruned:
        print(f"Pruned {len(pruned)} vanished manifest entr{'y' if len(pruned) == 1 else 'ies'}.")
    elif st["missing_files"]:
        print(f"{len(st['missing_files'])} manifest file(s) missing; run `principal status --prune`.")
    if st["drift_files"]:
        print("Drift detected (modified outside installer):")
        for f in st["drift_files"]:
            print(f"  * {f}")


def _cmd_status(args: argparse.Namespace, ctx: _Ctx) -> int:
    inst = ctx.installer()
    pruned = inst.prune_manifest() if getattr(args, "prune", False) else []
    st = inst.status(check_versions=True)
    if args.json:
        print(json.dumps(st, indent=2))
        return 0
    _print_status(st, inst, pruned)
    return 0 if st["python_ok"] else 1


def _cmd_doctor(args: argparse.Namespace, ctx: _Ctx) -> int:
    inst = ctx.installer()
    fixes = _doctor_fixes(inst.status())
    hook_log = ctx.data_dir / "hooks.log"
    if hook_log.exists():
        last = hook_log.read_text(encoding="utf-8", errors="replace").strip().splitlines()[-3:]
        print("Last hook calls (hooks.log):")
        for line in last:
            print(f"  {line}")
    else:
        print("No hook calls recorded yet (hooks.log missing): agents have not fired a hook.")
    codex_notice = inst.codex_trust_notice()
    if codex_notice:
        print(f"Notice: {codex_notice}")
    if not fixes:
        print("OK: no problems found.")
        return 0
    for fix in fixes:
        print(f"- {fix}")
    return 1


def _cmd_mem(args: argparse.Namespace, ctx: _Ctx) -> int:
    store = MemoryStore(ctx.data_dir / "memory.db")
    core = CoreMemoryManager(ctx.data_dir)
    try:
        if args.mem_cmd == "search":
            rows = store.search(args.query, project=args.project, category=args.category, limit=args.limit)
            print(json.dumps(rows, indent=2, ensure_ascii=False))
        elif args.mem_cmd == "add":
            res = store.add(args.title, args.body, category=args.category, project=args.project, tags=args.tags)
            print(json.dumps(res, ensure_ascii=False))
        elif args.mem_cmd == "supersede":
            res = store.supersede(args.old_id, args.title, args.body, reason=args.reason)
            print(json.dumps(res, ensure_ascii=False))
        elif args.mem_cmd == "core":
            if args.add:
                lines = core.add_line(args.add, project=args.project)
                print(f"Added. Lines ({len(lines)}):")
            print(core.show_core(args.project))
        elif args.mem_cmd == "stats":
            print(json.dumps(store.stats(), indent=2, ensure_ascii=False))
        else:
            return 1
    except (SecretRefusedError, ValueError, KeyError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


def _cmd_handoff(args: argparse.Namespace, ctx: _Ctx) -> int:
    store = MemoryStore(ctx.data_dir / "memory.db")
    out_path = build_handoff(ctx.project_dir, store=store, next_step=args.next_step, traps=args.traps)
    print(f"Updated {out_path}")
    return 0


def _cmd_repomap(args: argparse.Namespace, ctx: _Ctx) -> int:
    out = generate_repomap(ctx.project_dir, output_path=args.output, max_lines=args.max_lines)
    if args.output:
        print(f"Wrote repo map to {args.output}")
    else:
        sys.stdout.write(out)
    return 0


def _cmd_run(args: argparse.Namespace, ctx: _Ctx) -> int:
    # Drop only the separator in front of the command; a later `--` belongs to it (`git diff -- a.py`).
    cmd = list(args.cmd[1:]) if args.cmd[:1] == ["--"] else list(args.cmd)
    if not cmd:
        print("Usage: principal run -- <command...>", file=sys.stderr)
        return 2
    code, trimmed, _log = run_trimmed(cmd, log_dir=ctx.project_dir / ".principal" / "logs", cwd=ctx.project_dir)
    sys.stdout.write(trimmed)
    return code


def _cmd_panel(args: argparse.Namespace, ctx: _Ctx) -> int:
    from principal_engineer.panel.app import launch_panel

    return launch_panel(ctx.repo_root, data_dir=ctx.data_dir, project_dir=ctx.project_dir, scope=args.scope)


def _cmd_research(args: argparse.Namespace, ctx: _Ctx) -> int:
    srv = ResearchMCPServer(ctx.data_dir)
    try:
        if args.res_cmd == "search":
            out = srv.web_search(args.query, max_results=args.max_results, task_id=args.task_id)
        elif args.res_cmd == "read":
            out = srv.web_read(args.url, focus_query=args.focus, task_id=args.task_id)
        elif args.res_cmd == "stats":
            out = srv.cache.stats()
        else:
            return 1
        print(json.dumps(out, indent=2, ensure_ascii=False))
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


def _manage_git_hook(args: argparse.Namespace, ctx: _Ctx) -> int:
    from principal_engineer.tools.githook import install_git_hook, remove_git_hook

    if args.remove_git_hook:
        print("Removed pre-commit hook." if remove_git_hook(ctx.project_dir) else "No Principal hook found.")
        return 0
    try:
        hook = install_git_hook(ctx.project_dir, data_dir=ctx.data_dir if args.data_dir else None)
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"Installed pre-commit hook: {hook}")
    return 0


def _cmd_verify(args: argparse.Namespace, ctx: _Ctx) -> int:
    if args.install_git_hook or args.remove_git_hook:
        return _manage_git_hook(args, ctx)
    raw_checks = [c.strip() for c in args.checks.split(",") if c.strip()]
    invalid = [c for c in raw_checks if c != "all" and c not in ALL_CHECKS]
    if invalid:
        print(f"Unknown verify check(s): {', '.join(invalid)}", file=sys.stderr)
        return 2
    res = run_verify(
        ctx.repo_root,
        ctx.project_dir,
        data_dir=ctx.data_dir,
        checks=raw_checks,
        files=args.files,
        config=ctx.installer().load_config(),
    )
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(f"Verify passed: {res['passed']} (checks: {', '.join(res['checks'])})")
        for err in res["errors"]:
            print(f"  FAIL: {err}")
        for warn in res["warnings"]:
            print(f"  WARN: {warn}")
    return 0 if res["passed"] else 1


def _cmd_budgets(args: argparse.Namespace, ctx: _Ctx) -> int:
    report = measure_token_report(ctx.repo_root, data_dir=ctx.data_dir, project_dir=ctx.project_dir)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        m = report["metrics"]
        print(f"Budgets passed: {report['passed']}")
        print(
            f"  always_on_tokens:     {m['always_on_tokens']} / {m['always_on_limit']}\n"
            f"  session_start_tokens: {m['session_start_tokens']}\n"
            f"  mcp_schema_tokens:    {m['mcp_schema_tokens']}\n"
            f"  sample_search_tokens: {m['sample_search_tokens']} / {m['search_result_limit']}\n"
            f"  skill_lines:          {m['skill_lines']}\n"
            f"  index_lines:          {m['index_lines']}\n"
            f"  handoff_lines:        {m['handoff_lines']}"
        )
        for fail in report["failures"]:
            print(f"  FAIL: {fail}")
    return 0 if report["passed"] else 1


_COMMANDS = {
    "install": _cmd_install,
    "update": _cmd_install,
    "uninstall": _cmd_uninstall,
    "status": _cmd_status,
    "doctor": _cmd_doctor,
    "mem": _cmd_mem,
    "handoff": _cmd_handoff,
    "repomap": _cmd_repomap,
    "run": _cmd_run,
    "panel": _cmd_panel,
    "research": _cmd_research,
    "verify": _cmd_verify,
    "budgets": _cmd_budgets,
}


def main(argv: Sequence[str] | None = None) -> int:
    # Output carries memory text and paths in any language; a cp1252/cp1254 pipe would crash or garble it.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        except (AttributeError, ValueError, OSError):
            continue
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    ctx = _Ctx(
        repo_root=_default_repo_root(),
        data_dir=Path(args.data_dir).resolve() if args.data_dir else (Path.home() / ".principal").resolve(),
        project_dir=Path(args.project_dir).resolve() if args.project_dir else Path.cwd().resolve(),
    )
    handler = _COMMANDS.get(args.command)
    return handler(args, ctx) if handler else 1


if __name__ == "__main__":
    raise SystemExit(main())
