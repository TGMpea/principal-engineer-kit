#!/usr/bin/env python3
"""One-file bootstrap: install Principal Engineer, then run `principal install`.

    python install.py                          # install the package, then `principal install`
    python install.py --source . --no-run      # install only (e.g. from a clone)
    python install.py -- --scope project      # everything after `--` goes to `principal install`

Uses pipx when available, otherwise a private virtual environment. Standard library only.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import venv
from pathlib import Path

DEFAULT_SOURCE = "principal-engineer"
MIN_PYTHON = (3, 10)


def _run(cmd: list[str]) -> None:
    print("+ " + " ".join(cmd))
    subprocess.run(cmd, check=True)


def _venv_bin(venv_dir: Path, name: str) -> Path:
    sub = "Scripts" if sys.platform == "win32" else "bin"
    suffix = ".exe" if sys.platform == "win32" else ""
    return venv_dir / sub / f"{name}{suffix}"


def install_package(source: str, venv_dir: Path, use_pipx: bool) -> list[str]:
    """Install the package and return the command that runs `principal`."""
    pipx = shutil.which("pipx") if use_pipx else None
    if pipx:
        _run([pipx, "install", "--force", source])
        principal = shutil.which("principal")
        if principal:
            return [principal]
        print("pipx installed the package but `principal` is not on PATH yet; run `pipx ensurepath`.")
    print(f"Creating virtual environment at {venv_dir}")
    venv.EnvBuilder(with_pip=True, clear=False).create(venv_dir)
    python = str(_venv_bin(venv_dir, "python"))
    _run([python, "-m", "pip", "install", "--quiet", "--upgrade", source])
    return [str(_venv_bin(venv_dir, "principal"))]


def main(argv: list[str] | None = None) -> int:
    args_in = list(sys.argv[1:] if argv is None else argv)
    passthrough: list[str] = []
    if "--" in args_in:
        idx = args_in.index("--")
        args_in, passthrough = args_in[:idx], args_in[idx + 1 :]

    parser = argparse.ArgumentParser(description="Install Principal Engineer.")
    parser.add_argument("--source", default=DEFAULT_SOURCE, help="PyPI name, git URL, or local path.")
    parser.add_argument("--venv-dir", default=str(Path.home() / ".principal" / "venv"))
    parser.add_argument("--no-pipx", action="store_true", help="Always use a private virtual environment.")
    parser.add_argument("--no-run", action="store_true", help="Install the package only.")
    args = parser.parse_args(args_in)

    if sys.version_info < MIN_PYTHON:
        print(f"Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]}+ is required (found {sys.version.split()[0]}).", file=sys.stderr)
        return 1

    try:
        principal = install_package(args.source, Path(args.venv_dir), use_pipx=not args.no_pipx)
    except subprocess.CalledProcessError as exc:
        print(f"Package installation failed (exit {exc.returncode}).", file=sys.stderr)
        return exc.returncode or 1

    if args.no_run:
        print(f"Installed. Run: {' '.join(principal)} install --dry-run")
        return 0
    return subprocess.run([*principal, "install", *passthrough]).returncode


if __name__ == "__main__":
    raise SystemExit(main())
