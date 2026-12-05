"""Generate the Claude Code plugin `skills/` directory from `features/` (single source of truth)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from principal_engineer.adapters.base import SKILL_FEATURE_MAP, render_skill_content

_PACKAGE_ROOT = Path(__file__).resolve().parent.parent


def expected_skills(config: dict | None = None) -> dict[Path, str]:
    """Map `skills/<name>/SKILL.md` (relative to the repo root) to its rendered content."""
    cfg = config
    if cfg is None:
        cfg = json.loads((_PACKAGE_ROOT / "config.example.json").read_text(encoding="utf-8"))
    out: dict[Path, str] = {}
    enabled = set(cfg["agents"]["claude-code"]["features"])
    for feature, (skill_name, folder) in SKILL_FEATURE_MAP.items():
        if feature not in enabled:
            continue
        src = _PACKAGE_ROOT / "features" / folder / "SKILL.md"
        if src.exists():
            out[Path("skills") / skill_name / "SKILL.md"] = render_skill_content(
                skill_name, src.read_text(encoding="utf-8"), cfg
            )
    return out


def sync(repo_root: Path, check: bool = False) -> list[Path]:
    """Write (or with `check`, only report) out-of-date plugin skill files."""
    stale: list[Path] = []
    for rel, content in expected_skills().items():
        dest = repo_root / rel
        current = dest.read_text(encoding="utf-8") if dest.exists() else None
        if current != content:
            stale.append(rel)
            if not check:
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(content, encoding="utf-8", newline="\n")
    return stale


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sync plugin skills/ from features/.")
    parser.add_argument("--check", action="store_true", help="Exit 1 if skills/ is out of date.")
    parser.add_argument("--repo-root", default=str(_PACKAGE_ROOT.parent))
    args = parser.parse_args(argv)
    stale = sync(Path(args.repo_root), check=args.check)
    for rel in stale:
        print(("stale: " if args.check else "wrote: ") + rel.as_posix())
    return 1 if (stale and args.check) else 0


if __name__ == "__main__":
    sys.exit(main())
