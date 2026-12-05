"""Fast modular verification engine (`budgets`, `evidence`, `patterns`, `integrity`)."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any, Mapping, Sequence

from principal_engineer.tools.budgets import measure_token_report
from principal_engineer.tools.installer import Installer

ALL_CHECKS: tuple[str, ...] = ("budgets", "evidence", "patterns", "integrity")

_STATUS_RE = re.compile(r"(?im)^\s*-\s*\*\*Status:\*\*\s*`?([^`\n]+)`?")
_EVIDENCE_HEADING_RE = re.compile(r"(?im)^##\s+Evidence\s*$")
_NEXT_HEADING_RE = re.compile(r"(?m)^##\s+")
_PLACEHOLDER_EVIDENCE_RE = re.compile(
    r"(?i)^(?:\s*[-*]?\s*)?(?:pending\b|not started\b|tbd\b|todo\b|none\b|n/a\b)"
)
_IGNORE_RE = re.compile(r"(?:#|//)\s*principal-ignore\b")

FORBIDDEN_LINE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("leftover TODO/FIXME", re.compile(r"(?:#|//|/\*|--)\s*(?:TODO|FIXME)\b")),  # principal-ignore
    ("unimplemented stub", re.compile(r"\b(?:NotImplementedError|todo!\s*\(|unimplemented!\s*\()")),  # principal-ignore
    (
        "empty single-line stub",
        re.compile(
            r"^\s*(?:async\s+)?def\s+[A-Za-z_][A-Za-z0-9_]*\s*\([^)]*\)\s*(?:->[^:]+)?:\s*(?:pass|\.\.\.)\s*$"
        ),
    ),
    ("empty catch block", re.compile(r"\bcatch\s*(?:\([^)]*\))?\s*\{\s*\}")),
    (
        "undisclosed simplified/placeholder",
        re.compile(r"(?i)\b(?:simplified version|placeholder implementation)\b"),  # principal-ignore
    ),
]

_PY_EXCEPT_RE = re.compile(r"^\s*except(?:\s+[^:]+)?:\s*(?:#.*)?$")
_PY_PASS_RE = re.compile(r"^\s*(?:pass|\.\.\.)\s*(?:#.*)?$")
_PY_DEF_RE = re.compile(r"^\s*(?:async\s+)?def\s+[A-Za-z_][A-Za-z0-9_]*\s*\(")
_DIFF_FILE_RE = re.compile(r"^\+\+\+\s+b/(.+)$")
_DIFF_HUNK_RE = re.compile(r"^@@\s+-\d+(?:,\d+)?\s+\+(\d+)(?:,\d+)?\s+@@")


def _check_evidence(project_dir: Path) -> list[str]:
    cards_dir = project_dir / ".principal" / "plan" / "cards"
    if not cards_dir.exists():
        return []
    errors: list[str] = []
    for card in sorted(cards_dir.glob("*.md")):
        text = card.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
        status_m = _STATUS_RE.search(text)
        if not status_m:
            continue
        first_word = status_m.group(1).strip().lower().split()[0]
        if first_word != "done":
            continue

        ev_m = _EVIDENCE_HEADING_RE.search(text)
        if not ev_m:
            errors.append(f"evidence: {card.name} is marked done but has no `## Evidence` section.")
            continue

        after = text[ev_m.end():]
        next_h = _NEXT_HEADING_RE.search(after)
        section = after[: next_h.start()] if next_h else after
        body_lines = [ln.strip() for ln in section.splitlines() if ln.strip()]
        meaningful = [ln for ln in body_lines if not _PLACEHOLDER_EVIDENCE_RE.match(ln)]
        if not meaningful:
            errors.append(
                f"evidence: {card.name} is marked done but `## Evidence` is empty or placeholder-only."
            )
    return errors


FEASIBILITY_FIELDS: tuple[str, ...] = ("Goal", "Assumptions", "Riskiest assumption", "Stop condition", "Size")
_INACTIVE_STATUSES = {"done", "archived", "cancelled", "canceled"}


def _check_feasibility(project_dir: Path) -> list[str]:
    """Active task cards need a filled `.principal/plan/feasibility.md` preflight note."""
    cards_dir = project_dir / ".principal" / "plan" / "cards"
    if not cards_dir.exists():
        return []
    active = []
    for card in sorted(cards_dir.glob("*.md")):
        text = card.read_text(encoding="utf-8", errors="replace")
        m = _STATUS_RE.search(text)
        if m and m.group(1).strip().lower().split()[0] not in _INACTIVE_STATUSES:
            active.append(card.name)
    if not active:
        return []
    note = project_dir / ".principal" / "plan" / "feasibility.md"
    if not note.exists():
        return [f"feasibility: {active[0]} is active but .principal/plan/feasibility.md is missing."]
    body = note.read_text(encoding="utf-8", errors="replace")
    missing = []
    for label in FEASIBILITY_FIELDS:
        m = re.search(rf"(?im)^[\s>*_-]*{re.escape(label)}\s*:\s*(.*)$", body)
        if not m or not m.group(1).strip(" *_`"):
            missing.append(label)
    if missing:
        return [f"feasibility: .principal/plan/feasibility.md has empty or missing field(s): {', '.join(missing)}."]
    return []


def _scan_lines_for_patterns(file_label: str, indexed_lines: list[tuple[int, str]]) -> list[str]:
    findings: list[str] = []
    prev_line = ""
    for line_no, line in indexed_lines:
        if _IGNORE_RE.search(line):
            prev_line = line
            continue

        for label, pat in FORBIDDEN_LINE_PATTERNS:
            if pat.search(line):
                findings.append(f"patterns: {file_label}:{line_no} ({label})")

        if _PY_EXCEPT_RE.match(prev_line) and _PY_PASS_RE.match(line):
            findings.append(f"patterns: {file_label}:{line_no} (swallowed exception via pass)")
        if _PY_DEF_RE.match(prev_line) and _PY_PASS_RE.match(line):
            findings.append(f"patterns: {file_label}:{line_no} (empty stub function)")

        prev_line = line
    return findings


def _git_added_lines(project_dir: Path) -> dict[str, list[tuple[int, str]]]:
    if not (project_dir / ".git").exists():
        return {}
    collected: dict[str, list[tuple[int, str]]] = {}
    for diff_args in (["git", "diff", "--unified=1"], ["git", "diff", "--cached", "--unified=1"]):
        try:
            res = subprocess.run(
                diff_args,
                cwd=project_dir,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
                shell=False,
                check=False,
            )
        except OSError:
            continue
        if res.returncode != 0 or not res.stdout:
            continue

        cur_file: str | None = None
        cur_line = 0
        for raw in res.stdout.splitlines():
            fm = _DIFF_FILE_RE.match(raw)
            if fm:
                cur_file = fm.group(1).strip()
                continue
            hm = _DIFF_HUNK_RE.match(raw)
            if hm:
                cur_line = int(hm.group(1))
                continue
            if cur_file is None:
                continue
            if raw.startswith("+") and not raw.startswith("+++"):
                collected.setdefault(cur_file, []).append((cur_line, raw[1:]))
                cur_line += 1
            elif not raw.startswith("-"):
                cur_line += 1
    return collected


def _check_patterns(project_dir: Path, files: Sequence[str | Path] | None = None) -> list[str]:
    findings: list[str] = []
    if files:
        for item in files:
            path = Path(item)
            if not path.is_absolute():
                path = project_dir / path
            if not path.exists() or not path.is_file():
                continue
            rel = (
                path.relative_to(project_dir).as_posix()
                if path.is_relative_to(project_dir)
                else str(path)
            )
            lines = [
                (idx + 1, ln)
                for idx, ln in enumerate(
                    path.read_text(encoding="utf-8", errors="replace").splitlines()
                )
            ]
            findings.extend(_scan_lines_for_patterns(rel, lines))
        return findings

    diff_map = _git_added_lines(project_dir)
    for rel_path, indexed in diff_map.items():
        parts = Path(rel_path).parts
        if parts and parts[0] in {"tests", "docs", ".principal"}:
            continue
        if rel_path.endswith(".md"):
            continue
        findings.extend(_scan_lines_for_patterns(rel_path, indexed))
    return findings


def _check_integrity(
    repo_root: Path,
    project_dir: Path,
    data_dir: Path | None,
    home_dir: Path | None = None,
) -> list[str]:
    if data_dir is None or not (data_dir / "manifest.json").exists():
        return []
    inst = Installer(repo_root, data_dir=data_dir, home_dir=home_dir, project_dir=project_dir)
    st = inst.status()
    errors: list[str] = []
    if not st["python_ok"]:
        errors.append(f"integrity: {st['python_detail']} (run `principal update`)")
    for drifted in st["drift_files"]:
        errors.append(f"integrity: drift detected in {drifted}")
    for missing in st["missing_files"]:
        errors.append(f"integrity: missing installed file {missing}")
    return errors


def run_verify(
    repo_root: str | Path,
    project_dir: str | Path,
    *,
    data_dir: str | Path | None = None,
    home_dir: str | Path | None = None,
    checks: Sequence[str] = ALL_CHECKS,
    files: Sequence[str | Path] | None = None,
    config: Mapping[str, Any] | None = None,
    patterns_warn_only: bool = False,
) -> dict[str, Any]:
    """Run selected verification checks and return structured pass/fail report."""
    root = Path(repo_root).resolve()
    proj = Path(project_dir).resolve()
    d_dir = Path(data_dir).resolve() if data_dir else None
    h_dir = Path(home_dir).resolve() if home_dir else None

    selected = list(ALL_CHECKS) if "all" in checks else [c for c in checks if c in ALL_CHECKS]
    errors: list[str] = []
    warnings: list[str] = []
    per_check: dict[str, list[str]] = {}

    if "budgets" in selected:
        cfg_budgets = dict((config or {}).get("budgets") or {})
        rep = measure_token_report(
            root, budgets=cfg_budgets or None, data_dir=d_dir, project_dir=proj
        )
        b_errs = [f"budgets: {f}" for f in rep["failures"]]
        per_check["budgets"] = b_errs
        errors.extend(b_errs)

    if "evidence" in selected:
        ev_errs = _check_evidence(proj)
        feas = _check_feasibility(proj)
        per_check["evidence"] = ev_errs + feas
        errors.extend(ev_errs)
        if bool(((config or {}).get("verify") or {}).get("feasibility_required", False)):
            errors.extend(feas)
        else:
            warnings.extend(feas)

    if "patterns" in selected:
        pat_findings = _check_patterns(proj, files=files)
        per_check["patterns"] = pat_findings
        if patterns_warn_only:
            warnings.extend(pat_findings)
        else:
            errors.extend(pat_findings)

    if "integrity" in selected:
        int_errs = _check_integrity(root, proj, d_dir, home_dir=h_dir)
        per_check["integrity"] = int_errs
        errors.extend(int_errs)

    return {
        "passed": len(errors) == 0,
        "checks": selected,
        "errors": errors,
        "warnings": warnings,
        "by_check": per_check,
    }
