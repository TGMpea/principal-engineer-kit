"""End-to-end smoke test: bootstrap into a temp venv, install into a temp project, uninstall.

Never touches real agent configs: HOME/USERPROFILE point at a temp dir and `--scope project`
is used inside a temp project. Run locally or from CI: `python scripts/smoke_install.py`.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def tree(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


def run(cmd: list[str], env: dict[str, str], cwd: Path | None = None) -> str:
    res = subprocess.run(cmd, env=env, cwd=cwd, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if res.returncode != 0:
        raise SystemExit(f"FAILED: {' '.join(cmd)}\n{res.stdout}\n{res.stderr}")
    return res.stdout


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        home, proj, venv_dir = base / "home", base / "proj", base / "venv"
        home.mkdir()
        (proj / ".agents").mkdir(parents=True)  # makes Antigravity detected in the project
        env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home)}
        for var in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "ANTIGRAVITY_CONFIG_DIR"):
            env.pop(var, None)

        run([sys.executable, str(REPO / "install.py"), "--source", str(REPO), "--venv-dir", str(venv_dir),
             "--no-pipx", "--no-run"], env)
        bin_dir = venv_dir / ("Scripts" if sys.platform == "win32" else "bin")
        principal = str(bin_dir / ("principal.exe" if sys.platform == "win32" else "principal"))

        before = tree(proj)
        data = str(base / "data")
        out = run([principal, "--data-dir", data, "install", "--scope", "project", "--yes"], env, cwd=proj)
        assert "Installed agents:" in out, out
        installed = tree(proj) - before
        assert any("hooks.json" in f for f in installed), installed
        assert "AGENTS.md" in installed, installed
        assert "package not installed" not in out.lower(), out

        status = run([principal, "--data-dir", data, "status"], env, cwd=proj)
        assert "installed" in status, status

        run([principal, "--data-dir", data, "uninstall", "--scope", "project"], env, cwd=proj)
        after = tree(proj)
        assert after == before, f"uninstall left files: {sorted(after - before)}"
    print("smoke_install: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
