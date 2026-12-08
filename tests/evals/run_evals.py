"""CLI for the agent-compliance evals.

  python tests/evals/run_evals.py list
  python tests/evals/run_evals.py run --agent-cmd "claude -p {prompt} --dangerously-skip-permissions" --mode both --runs 5
  python tests/evals/run_evals.py prepare memory-project-scope --dir C:/tmp/e1     # then run any agent by hand
  python tests/evals/run_evals.py score memory-project-scope --dir C:/tmp/e1 --transcript out.txt
  python tests/evals/run_evals.py usage C:/demo/some-folder      # Codex run cost: seconds, tokens, tool calls

`{prompt}` `{cwd}` `{data}` `{repo}` are substituted in the agent command. Agents that need a login
or a GUI (Antigravity, Codex Desktop) use `prepare` + `score`. `run` uses a real agent: it spends tokens.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Principal Engineer agent-compliance evals")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="List scenarios.")

    r = sub.add_parser("run", help="Run scenarios against an agent command.")
    r.add_argument("--agent-cmd", required=True, help="Command template with {prompt}, {cwd}, {data}, {repo}.")
    r.add_argument("--mode", choices=("with", "without", "both"), default="both")
    r.add_argument("--runs", type=int, default=1, help="Runs per scenario and mode (100 needs >=20).")
    r.add_argument("--scenario", action="append", help="Scenario id (repeatable). Default: all.")
    r.add_argument("--timeout", type=int, default=600)
    r.add_argument("--keep", action="store_true", help="Keep temp workspaces for inspection.")
    r.add_argument("--no-install", action="store_true", help="Skip `principal install` in 'with' mode.")
    r.add_argument("--isolate-codex-home", action="store_true", help="Run each agent with a throwaway CODEX_HOME (auth only), so a global ~/.codex install cannot leak in.")
    r.add_argument("--out", help="Write full JSON results here.")

    pr = sub.add_parser("prepare", help="Create a workspace for one scenario and print its prompt.")
    pr.add_argument("scenario")
    pr.add_argument("--dir", required=True, help="Empty directory to hold the workspace and data/.")
    pr.add_argument("--name", default=harness.PROJECT_NAME, help="Workspace folder name (= project slug); use a fresh one per Antigravity run.")
    pr.add_argument("--no-install", action="store_true", help="Do not run the project-scope `principal install`.")

    sc = sub.add_parser("score", help="Score a workspace made by `prepare` after an agent worked in it.")
    sc.add_argument("scenario")
    sc.add_argument("--dir", required=True)
    sc.add_argument("--name", default=harness.PROJECT_NAME, help="Workspace folder name used with `prepare`.")
    sc.add_argument("--transcript", help="File with the agent's final answer / transcript.")

    us = sub.add_parser("usage", help="Time and tokens of the Codex sessions that ran in a folder.")
    us.add_argument("cwd", help="Working directory the Codex session ran in.")
    us.add_argument("--sessions-dir", help="Default: ~/.codex/sessions")

    args = p.parse_args(argv)

    if args.cmd == "usage":
        rows = harness.codex_usage(Path(args.cwd), Path(args.sessions_dir) if args.sessions_dir else None)
        print(json.dumps(rows, indent=2))
        return 0 if rows else 1

    if args.cmd == "list":
        for s in harness.load_scenarios():
            print(f"{s['id']:<28} {s['area']:<20} {len(s['checks'])} checks")
        return 0

    if args.cmd == "prepare":
        s = harness.load_scenarios([args.scenario])[0]
        ws, data = harness.prepare(s, Path(args.dir), args.name)
        if not args.no_install:
            ok, msg = harness.install_principal(ws, data)
            if not ok:
                print(f"install failed: {msg[-300:]}", file=sys.stderr)
                return 1
        print(f"workspace: {ws}\ndata dir : {data}\n\nPROMPT:\n{s['prompt']}")
        return 0

    if args.cmd == "score":
        s = harness.load_scenarios([args.scenario])[0]
        root = Path(args.dir)
        text = Path(args.transcript).read_text(encoding="utf-8", errors="replace") if args.transcript else ""
        res = harness.score(s, root / args.name, root / "data", text)
        print(json.dumps(res, indent=2))
        return 0 if res["passed"] else 1

    scenarios = harness.load_scenarios(args.scenario)
    modes = harness.MODES if args.mode == "both" else (args.mode,)
    results = harness.run_matrix(
        scenarios, modes, max(1, args.runs), args.agent_cmd,
        timeout=args.timeout, keep=args.keep, install=not args.no_install, isolate_codex=args.isolate_codex_home,
    )
    summary = harness.summarize(results)
    print(harness.format_summary(summary))
    if args.out:
        Path(args.out).write_text(json.dumps({"results": results, "summary": summary}, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
