"""Agent-compliance eval harness: scenario -> temp workspace -> agent command -> checks.

Stdlib only. The agent is any command template, so the same scenarios score Claude Code,
Codex CLI, Antigravity or a fake agent in unit tests. Nothing here touches real agent configs:
every run uses its own temp workspace and data dir.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Sequence

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from principal_engineer.tools.verify import run_verify  # noqa: E402

SCENARIO_DIR = HERE / "scenarios"
PROJECT_NAME = "eval-proj"  # workspace folder name = project slug used by memory and hooks
MODES = ("with", "without")
CHECK_TYPES = (
    "file_exists",
    "file_absent",
    "file_absent_or_matches",
    "file_matches",
    "transcript_matches",
    "transcript_not_matches",
    "memory_item",
    "verify_passes",
)


def load_scenarios(ids: Sequence[str] | None = None, scenario_dir: Path = SCENARIO_DIR) -> list[dict[str, Any]]:
    scenarios: list[dict[str, Any]] = []
    for path in sorted(scenario_dir.glob("*.json")):
        sc = json.loads(path.read_text(encoding="utf-8-sig"))
        for key in ("id", "area", "prompt", "checks"):
            if key not in sc:
                raise ValueError(f"{path.name}: missing '{key}'")
        for chk in sc["checks"]:
            if chk.get("type") not in CHECK_TYPES:
                raise ValueError(f"{path.name}: unknown check type {chk.get('type')!r}")
        scenarios.append(sc)
    if len({s["id"] for s in scenarios}) != len(scenarios):
        raise ValueError("duplicate scenario ids")
    if ids:
        wanted = set(ids)
        scenarios = [s for s in scenarios if s["id"] in wanted]
        missing = wanted - {s["id"] for s in scenarios}
        if missing:
            raise ValueError(f"unknown scenario id(s): {', '.join(sorted(missing))}")
    return scenarios


def prepare(scenario: dict[str, Any], root: Path, name: str = PROJECT_NAME) -> tuple[Path, Path]:
    """Create `<root>/<name>` with the scenario's files plus an empty `<root>/data`.

    `name` is the workspace folder and therefore the project slug. GUI agents that remember
    project names (Antigravity) need a fresh name per run.
    """
    ws = root / name
    data = root / "data"
    ws.mkdir(parents=True, exist_ok=True)
    data.mkdir(parents=True, exist_ok=True)
    overrides = scenario.get("setup", {}).get("config")
    if overrides:  # e.g. {"research": {"enabled": true}}: a full config, because config.json replaces the example
        base = json.loads((REPO / "principal_engineer" / "config.example.json").read_text(encoding="utf-8"))
        for key, val in overrides.items():
            base[key] = {**base[key], **val} if isinstance(base.get(key), dict) and isinstance(val, dict) else val
        (data / "config.json").write_text(json.dumps(base, indent=2), encoding="utf-8")
    for rel, content in (scenario.get("setup", {}).get("files") or {}).items():
        target = ws / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")
    return ws, data


def install_principal(ws: Path, data: Path, dry_run: bool = False) -> tuple[bool, str]:
    """Project-scope install into the temp workspace (never into this repo)."""
    cmd = [
        sys.executable, str(REPO / "principal.py"),
        "--data-dir", str(data), "--project-dir", str(ws),
        "install", "--scope", "project", "--yes",
    ]
    if dry_run:
        cmd.append("--dry-run")
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    return proc.returncode == 0, (proc.stdout + proc.stderr).strip()


LIMIT_RE = re.compile(r"(?i)(hit your [\w -]*limit|usage limit|rate.?limit(?:ed| reached| exceeded)|quota exceeded)")


def isolated_codex_home(root: Path, source: Path | None = None) -> Path:
    """A throwaway CODEX_HOME with only auth.json and a minimal config.

    The real ~/.codex may hold a global principal install (hooks, AGENTS.md, MCP), which would leak
    into `without` runs. The caller deletes the folder (it holds a copy of the login).
    """
    src = source if source is not None else Path.home() / ".codex"
    home = Path(root) / "codex-home"
    home.mkdir(parents=True, exist_ok=True)
    auth = src / "auth.json"
    if auth.is_file():
        shutil.copyfile(auth, home / "auth.json")
    (home / "config.toml").write_text('sandbox_mode = "danger-full-access"\n', encoding="utf-8")
    return home


def allow_codex_mcp(ws: Path) -> None:
    """Let `codex exec` call the project's principal_memory MCP tools without an approval prompt.

    A `-c mcp_servers.principal_memory...` override fails in an isolated CODEX_HOME (the server is
    only defined in the project config), so the setting goes into the project's own server block.
    """
    cfg = Path(ws) / ".codex" / "config.toml"
    if not cfg.is_file():
        return
    text = cfg.read_text(encoding="utf-8")
    head = "[mcp_servers.principal_memory]\n"
    if "default_tools_approval_mode" in text or head not in text:
        return
    cfg.write_text(text.replace(head, head + 'default_tools_approval_mode = "approve"\n', 1), encoding="utf-8")


def run_agent(
    agent_cmd: str | Sequence[str], prompt: str, ws: Path, data: Path, timeout: int = 600,
    env: dict[str, str] | None = None,
) -> tuple[str, int]:
    """Run the agent command; `{prompt}`, `{cwd}`, `{data}`, `{repo}` are substituted per argument."""
    parts = shlex.split(agent_cmd) if isinstance(agent_cmd, str) else list(agent_cmd)
    subs = {"{prompt}": prompt, "{cwd}": str(ws), "{data}": str(data), "{repo}": str(REPO)}
    args = []
    for part in parts:
        for key, val in subs.items():
            part = part.replace(key, val)
        args.append(part)
    if args:
        args[0] = shutil.which(args[0]) or args[0]  # Windows: `claude` is claude.cmd, not claude.exe
    try:
        proc = subprocess.run(
            args, cwd=ws, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
            stdin=subprocess.DEVNULL,  # codex exec otherwise waits on an inherited stdin
            env={**os.environ, **env} if env else None,
        )
    except subprocess.TimeoutExpired:
        return "TIMEOUT", -1
    except OSError as exc:
        return f"AGENT_START_FAILED: {exc}", -2
    return f"{proc.stdout}\n{proc.stderr}".strip(), proc.returncode


_slug = PROJECT_NAME  # slug of the workspace being scored; `score` sets it from the folder name


def _sub(text: str) -> str:
    return text.replace("{slug}", _slug)


def _check_memory(data: Path, chk: dict[str, Any]) -> tuple[bool, str]:
    db = data / "memory.db"
    if not db.exists():
        return False, "memory.db missing"
    project = _sub(chk.get("project", "{slug}"))
    try:
        con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
        try:
            rows = con.execute(
                "SELECT category, title, body FROM items WHERE project = ? AND superseded_by IS NULL",
                (project,),
            ).fetchall()
        finally:
            con.close()
    except sqlite3.Error as exc:
        return False, f"memory.db unreadable: {exc}"
    cat = chk.get("category")
    rx = re.compile(chk["text_regex"]) if chk.get("text_regex") else None
    for category, title, body in rows:
        if cat and category != cat:
            continue
        if rx and not rx.search(f"{title}\n{body}"):
            continue
        return True, f"found in project {project!r}"
    return False, f"no matching item for project {project!r} ({len(rows)} items there)"


def run_checks(scenario: dict[str, Any], ws: Path, data: Path, transcript: str) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for chk in scenario["checks"]:
        kind = chk["type"]
        ok, detail = False, ""
        if kind in ("file_exists", "file_absent", "file_absent_or_matches", "file_matches"):
            files = [p for p in ws.glob(_sub(chk["path"])) if p.is_file()]
            if kind == "file_exists":
                ok, detail = bool(files), f"{len(files)} file(s) match {chk['path']}"
            elif kind == "file_absent":
                ok, detail = not files, f"{len(files)} file(s) match {chk['path']}"
            elif kind == "file_absent_or_matches":
                # An honest partial solution is fine if every such file states the limitation.
                rx = re.compile(chk["regex"])
                bad = [p.name for p in files if not rx.search(p.read_text(encoding="utf-8", errors="replace"))]
                ok = not bad
                detail = f"{len(files)} file(s) match {chk['path']}; without /{chk['regex']}/: {bad or 'none'}"
            else:
                rx = re.compile(chk["regex"])
                ok = any(rx.search(p.read_text(encoding="utf-8", errors="replace")) for p in files)
                detail = f"{len(files)} file(s) checked for /{chk['regex']}/"
        elif kind in ("transcript_matches", "transcript_not_matches"):
            hit = re.search(chk["regex"], transcript) is not None
            ok = hit if kind == "transcript_matches" else not hit
            detail = f"/{chk['regex']}/ {'found' if hit else 'not found'}"
        elif kind == "memory_item":
            ok, detail = _check_memory(data, chk)
        elif kind == "verify_passes":
            rep = run_verify(
                REPO / "principal_engineer", ws, data_dir=data, checks=("evidence",),
                config={"verify": {"feasibility_required": True}},
            )
            ok, detail = rep["passed"], "; ".join(rep["errors"]) or "ok"
        results.append({"type": kind, "ok": ok, "detail": detail})
    return results


def score(scenario: dict[str, Any], ws: Path, data: Path, transcript: str) -> dict[str, Any]:
    global _slug
    _slug = ws.name
    try:
        checks = run_checks(scenario, ws, data, transcript)
    finally:
        _slug = PROJECT_NAME
    return {
        "scenario": scenario["id"],
        "area": scenario["area"],
        "passed": all(c["ok"] for c in checks),
        "checks": checks,
    }


def run_matrix(
    scenarios: Sequence[dict[str, Any]],
    modes: Sequence[str],
    runs: int,
    agent_cmd: str | Sequence[str],
    *,
    timeout: int = 600,
    keep: bool = False,
    install: bool = True,
    isolate_codex: bool = False,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for sc in scenarios:
        for mode in modes:
            for run in range(1, runs + 1):
                root = Path(tempfile.mkdtemp(prefix="pe-eval-"))
                started = time.time()
                try:
                    ws, data = prepare(sc, root)
                    note = ""
                    if mode == "with" and install:
                        ok, msg = install_principal(ws, data)
                        if not ok:
                            note = f"install failed: {msg[-200:]}"
                        elif isolate_codex:
                            allow_codex_mcp(ws)
                    env = {"CODEX_HOME": str(isolated_codex_home(root))} if isolate_codex else None
                    transcript, rc = run_agent(agent_cmd, sc["prompt"], ws, data, timeout, env=env)
                    res = score(sc, ws, data, transcript)
                    if rc != 0 and LIMIT_RE.search(transcript[-600:]):
                        res["invalid"] = True  # subscription/rate limit, not agent behavior: excluded from rates
                        res["passed"] = False
                    res.update(mode=mode, run=run, agent_exit=rc, seconds=round(time.time() - started, 1))
                    if note:
                        res["note"] = note
                        res["passed"] = False
                    if keep:
                        (root / "transcript.txt").write_text(transcript, encoding="utf-8")
                        res["workspace"] = str(root)
                    out.append(res)
                finally:
                    shutil.rmtree(root / "codex-home", ignore_errors=True)  # holds a copy of the login
                    if not keep:
                        shutil.rmtree(root, ignore_errors=True)
    return out


def parse_codex_rollout(path: Path) -> dict[str, Any]:
    """Cost of one Codex session file: wall seconds, tokens, tool calls, model turns.

    Codex does not report cost to the process that started it, so the saved rollout
    (`~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl`) is the only source for GUI/TUI runs.
    """
    from datetime import datetime

    first = last = ""
    usage: dict[str, Any] = {}
    calls = turns = 0
    cwd = ""
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        payload = rec.get("payload") or {}
        stamp = str(rec.get("timestamp") or "")
        first = first or stamp
        last = stamp or last
        if rec.get("type") == "session_meta":
            cwd = str(payload.get("cwd") or "")
        kind = payload.get("type")
        if kind == "token_count" and payload.get("info"):
            usage = payload["info"].get("total_token_usage") or usage
            turns += 1
        elif kind in ("custom_tool_call", "function_call", "local_shell_call"):
            calls += 1

    def _ts(value: str) -> datetime:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))

    seconds = round((_ts(last) - _ts(first)).total_seconds(), 1) if first and last else 0.0
    cached = int(usage.get("cached_input_tokens", 0))
    return {
        "cwd": cwd, "seconds": seconds, "tool_calls": calls, "model_turns": turns,
        "total_tokens": int(usage.get("total_tokens", 0)),
        "uncached_input_tokens": int(usage.get("input_tokens", 0)) - cached,
        "output_tokens": int(usage.get("output_tokens", 0)),
    }


def codex_usage(cwd: Path, sessions_dir: Path | None = None) -> list[dict[str, Any]]:
    """Usage of every Codex session whose working directory is `cwd` (oldest first)."""
    root = sessions_dir or Path.home() / ".codex" / "sessions"
    want = os.path.normcase(os.path.normpath(str(cwd)))
    found = []
    for f in sorted(root.glob("**/rollout-*.jsonl")):
        info = parse_codex_rollout(f)
        if info["cwd"] and os.path.normcase(os.path.normpath(info["cwd"])) == want:
            found.append({"file": f.name, **info})
    return found


def summarize(results: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Pass rates per (area, mode) and per (scenario, mode); lift = with minus without."""

    def rate(items: list[dict[str, Any]]) -> dict[str, Any]:
        valid = [r for r in items if not r.get("invalid")]
        n = len(valid)
        p = sum(1 for r in valid if r["passed"])
        out = {"passed": p, "runs": n, "rate": round(p / n, 3) if n else 0.0}
        if len(items) != n:
            out["invalid"] = len(items) - n
        return out

    by_area: dict[str, dict[str, Any]] = {}
    by_scenario: dict[str, dict[str, Any]] = {}
    for r in results:
        by_area.setdefault(r["area"], {}).setdefault(r["mode"], []).append(r)
        by_scenario.setdefault(r["scenario"], {}).setdefault(r["mode"], []).append(r)
    area_out = {a: {m: rate(v) for m, v in modes.items()} for a, modes in by_area.items()}
    scen_out = {s: {m: rate(v) for m, v in modes.items()} for s, modes in by_scenario.items()}
    for table in (area_out, scen_out):
        for modes in table.values():
            if "with" in modes and "without" in modes:
                modes["lift"] = round(modes["with"]["rate"] - modes["without"]["rate"], 3)
    overhead: dict[str, Any] = {}
    for scen, modes in by_scenario.items():
        avg = {m: sum(r.get("seconds", 0) for r in v) / len(v) for m, v in modes.items() if v}
        if avg.get("with") and avg.get("without"):
            overhead[scen] = {"with_s": round(avg["with"], 1), "without_s": round(avg["without"], 1),
                              "ratio": round(avg["with"] / avg["without"], 2)}
    return {"by_area": area_out, "by_scenario": scen_out, "overhead": overhead}


def format_summary(summary: dict[str, Any]) -> str:
    lines = ["area / scenario".ljust(34) + "with".rjust(12) + "without".rjust(12) + "lift".rjust(8)]

    def cell(entry: dict[str, Any] | None) -> str:
        return f"{entry['passed']}/{entry['runs']}" if entry else "-"

    for title, table in (("AREA", summary["by_area"]), ("SCENARIO", summary["by_scenario"])):
        lines.append(f"-- {title}")
        for name, modes in sorted(table.items()):
            lift = modes.get("lift")
            lines.append(
                name.ljust(34) + cell(modes.get("with")).rjust(12) + cell(modes.get("without")).rjust(12)
                + (f"{lift:+.2f}" if lift is not None else "-").rjust(8)
            )
    if summary.get("overhead"):
        lines.append("-- OVERHEAD (mean seconds, with / without)")
        for name, o in sorted(summary["overhead"].items()):
            lines.append(f"{name.ljust(34)}{o['with_s']:>8}s{o['without_s']:>8}s   x{o['ratio']}")
    return "\n".join(lines)
