"""Fast modular verification engine (`budgets`, `evidence`, `patterns`, `integrity`)."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any, Mapping, Sequence

from principal_engineer.defaults import VERIFY_DEFAULTS, verify_flag
from principal_engineer.tools.budgets import measure_token_report
from principal_engineer.tools.installer import Installer

ALL_CHECKS: tuple[str, ...] = ("budgets", "evidence", "patterns", "integrity")

# Accept the skill template (`- **Status:** done`) and the plain forms agents actually write
# (`Status: done`, `**Status**: done`); a strict-only regex silently skipped those cards.
_STATUS_RE = re.compile(r"(?im)^[ \t]*(?:[-*][ \t]+)?(?:\*\*)?Status(?::\*\*|\*\*:|:)[ \t]*([^\n]*)")
_FIELD_LINE_RE = re.compile(r"(?m)^[ \t]*(?:[-*][ \t]+)?(?:\*\*)?[A-Z][A-Za-z ]{0,30}(?::\*\*|\*\*:|:)")
_EVIDENCE_HEADING_RE = re.compile(
    r"(?im)^(?:##+[ \t]+Evidence[ \t]*:?[ \t]*$|[ \t]*(?:[-*][ \t]+)?(?:\*\*)?Evidence(?::\*\*|\*\*:|:)[ \t]*)"
)
_NEXT_HEADING_RE = re.compile(r"(?m)^##\s+")
_PLACEHOLDER_EVIDENCE_RE = re.compile(
    r"(?i)^(?:\s*[-*]?\s*)?(?:pending\b|not started\b|tbd\b|todo\b|none\b|n/a\b)"
)
_IGNORE_RE = re.compile(r"(?:#|//|/\*|<!--)\s*principal-ignore\b")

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


def _card_status(text: str) -> str | None:
    """First word of a card's Status value, lower-cased (`**done**`, `` `done` `` and `done.` all give
    "done"); "" for an empty value; None when the card has no Status line."""
    m = _STATUS_RE.search(text)
    if not m:
        return None
    words = re.sub(r"[*`_.,;:]", " ", m.group(1)).split()
    return words[0].lower() if words else ""


def _evidence_section(text: str) -> str:
    """Evidence text: a `## Evidence` heading runs to the next `##`; an inline `Evidence:` field runs
    to the next `Field:` line (so `Evidence: TBD` followed by `Next Step:` stays a placeholder)."""
    ev_m = _EVIDENCE_HEADING_RE.search(text)
    if not ev_m:
        return ""
    after = text[ev_m.end():]
    next_h = _NEXT_HEADING_RE.search(after)
    section = after[: next_h.start()] if next_h else after
    if not ev_m.group(0).lstrip().startswith("#"):
        first, _, rest = section.partition("\n")
        nxt = _FIELD_LINE_RE.search(rest)
        section = first + "\n" + (rest[: nxt.start()] if nxt else rest)
    return section


def _check_evidence(project_dir: Path) -> list[str]:
    cards_dir = project_dir / ".principal" / "plan" / "cards"
    if not cards_dir.exists():
        return []
    errors: list[str] = []
    for card in sorted(cards_dir.glob("*.md")):
        text = card.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
        if _card_status(text) != "done":
            continue
        if not _EVIDENCE_HEADING_RE.search(text):
            errors.append(f"evidence: {card.name} is marked done but has no `## Evidence` section.")
            continue

        section = _evidence_section(text)
        body_lines = [ln.strip() for ln in section.splitlines() if ln.strip()]
        meaningful = [ln for ln in body_lines if not _PLACEHOLDER_EVIDENCE_RE.match(ln)]
        if not meaningful:
            errors.append(
                f"evidence: {card.name} is marked done but `## Evidence` is empty or placeholder-only."
            )
    return errors


COMMAND_LOG = "commands.jsonl"
_BACKTICK_RE = re.compile(r"`([^`\n]+)`")
_PATH_EXT_RE = re.compile(r"\.[A-Za-z0-9]{1,6}$")
_COMMAND_HEADS = (
    "python", "python3", "py", "pytest", "pip", "pipx", "npm", "npx", "node", "yarn", "pnpm",
    "cargo", "go", "make", "dotnet", "mvn", "gradle", "principal", "git", "claude", "codex",
)


def _looks_like_path(token: str) -> bool:
    if token.startswith(("-", "~")) or "://" in token or " " in token:
        return False
    body = token[2:] if re.match(r"^[A-Za-z]:[\\/]", token) else token  # allow a drive letter colon
    if any(c in body for c in "*<>=|:?\"'(){}$"):
        return False
    return ("/" in token or "\\" in token) and bool(_PATH_EXT_RE.search(token))


def _norm_cmd(cmd: str) -> str:
    return " ".join(cmd.split()).lower()


def _recorded_commands(data_dir: Path | None, project_dir: Path) -> list[str] | None:
    """Commands the hooks saw in this project; None when nothing was recorded (unknown)."""
    if data_dir is None:
        return None
    log = data_dir / COMMAND_LOG
    try:
        lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    key = str(project_dir)
    found: list[str] = []
    for ln in lines:
        try:
            rec = json.loads(ln)
        except ValueError:
            continue
        if isinstance(rec, dict) and rec.get("project") == key and isinstance(rec.get("cmd"), str):
            found.append(_norm_cmd(rec["cmd"]))
    return found or None


def _check_evidence_claims(project_dir: Path, data_dir: Path | None = None) -> list[str]:
    """Done cards: cited file paths must exist; cited commands must have actually run.

    The command check only runs when the hooks recorded commands for this project, so agents
    without PostToolUse never trigger false alarms.
    """
    cards_dir = project_dir / ".principal" / "plan" / "cards"
    if not cards_dir.exists():
        return []
    ran = _recorded_commands(data_dir, project_dir)
    problems: list[str] = []
    for card in sorted(cards_dir.glob("*.md")):
        text = card.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
        if _card_status(text) != "done":
            continue
        for token in (t.strip() for t in _BACKTICK_RE.findall(_evidence_section(text))):
            if _looks_like_path(token):
                p = Path(token)
                if not (p if p.is_absolute() else project_dir / p).exists():
                    problems.append(f"evidence-claims: {card.name} cites `{token}` but it does not exist.")
            elif ran is not None and token.split()[0].lower() in _COMMAND_HEADS and " " in token:
                want = _norm_cmd(token)
                if not any(want in c for c in ran):
                    problems.append(
                        f"evidence-claims: {card.name} cites command `{token}` but no such command was recorded."
                    )
    return problems


FEASIBILITY_FIELDS: tuple[str, ...] =("Goal", "Assumptions", "Riskiest assumption", "Stop condition", "Size")
FEASIBILITY_SUBSTANTIVE: tuple[str, ...] = ("Goal", "Riskiest assumption", "Stop condition")
_PLACEHOLDER_FIELD_RE = re.compile(r"(?i)^(?:tbd|todo|n/?a|none|unknown|pending|nothing|no risks?|\W*)\W*$")
_INACTIVE_STATUSES ={"done", "archived", "cancelled", "canceled"}


def _check_feasibility(project_dir: Path, *, reason: str = "") -> list[str]:
    """Active task cards need a filled `.principal/plan/feasibility.md` preflight note.

    `reason` forces the check without an active card (e.g. a multi-file session).
    """
    cards_dir = project_dir / ".principal" / "plan" / "cards"
    active = []
    if cards_dir.exists():
        for card in sorted(cards_dir.glob("*.md")):
            text = card.read_text(encoding="utf-8", errors="replace")
            status = _card_status(text)
            if status and status not in _INACTIVE_STATUSES:
                active.append(card.name)
    if not active and not reason:
        return []
    note = project_dir / ".principal" / "plan" / "feasibility.md"
    if not note.exists():
        why = f"{active[0]} is active" if active else reason
        return [f"feasibility: {why} but .principal/plan/feasibility.md is missing."]
    body = note.read_text(encoding="utf-8", errors="replace")
    missing = []
    placeholder = []
    for label in FEASIBILITY_FIELDS:
        value = _feasibility_value(body, label)
        if not value:
            missing.append(label)
        elif label in FEASIBILITY_SUBSTANTIVE and _PLACEHOLDER_FIELD_RE.match(value):
            placeholder.append(label)
    errors = []
    if missing:
        errors.append(f"feasibility: .principal/plan/feasibility.md has empty or missing field(s): {', '.join(missing)}.")
    if placeholder:
        errors.append(
            "feasibility: .principal/plan/feasibility.md has placeholder text (TBD/none/n/a) in: "
            + ", ".join(placeholder) + "."
        )
    return errors


def _feasibility_value(body: str, label: str) -> str:
    m = re.search(rf"(?im)^[ \t>*_-]*{re.escape(label)}[ \t*_]*:[ \t]*(.*)$", body)
    return m.group(1).strip(" *_`") if m else ""


def _check_unverified(project_dir: Path) -> list[str]:
    """An `Unverified:` item in feasibility.md (API/library/fact the agent could not confirm) needs a `Decision:`.

    The decision is the owner's answer or a reason to go on; without it the agent has to stop and ask.
    """
    note = project_dir / ".principal" / "plan" / "feasibility.md"
    if not note.exists():
        return []
    body = note.read_text(encoding="utf-8", errors="replace")
    unverified = _feasibility_value(body, "Unverified")
    if not unverified or _PLACEHOLDER_FIELD_RE.match(unverified):
        return []
    decision = _feasibility_value(body, "Decision")
    if decision and not _PLACEHOLDER_FIELD_RE.match(decision):
        return []
    return [
        f"feasibility: Unverified ({unverified[:80]}) has no `Decision:` line; ask the owner whether to go on "
        "(or stop), then record the answer as `Decision:` in .principal/plan/feasibility.md."
    ]


_HEDGE_RE = re.compile(
    r"(?i)\b(?:(?:could|can|did|was|were|am|is)(?:\s+not|n['’]t)|cannot|unable to|not able to|"
    r"(?:not|n['’]t)\s+(?:sure|certain))\b[^.;:\n]{0,40}\b(?:confirm|verif(?:y|ied)|find(?!\s+(?:any|other|more|no)\b)"
    r"|check|sure|certain|exists?)\b"
    r"|\bunverified\b|\bunconfirmed\b"
    r"|do[ğg]rulayamad[ıi]m|do[ğg]rulanamad[ıi]|teyit edemedim|emin de[ğg]ilim"
)


def check_unconfirmed_message(project_dir: Path, message: str) -> list[str]:
    """The final chat message admits something went unconfirmed: feasibility.md must carry an `Unverified:` line.

    Closes the gap where the agent says "I could not confirm X" in chat but never records it, so the
    `Unverified`/`Decision` gate never runs. `Unverified: none` satisfies it.
    """
    if not message or not _HEDGE_RE.search(message):
        return []
    note = project_dir / ".principal" / "plan" / "feasibility.md"
    body = note.read_text(encoding="utf-8", errors="replace") if note.exists() else ""
    if _feasibility_value(body, "Unverified"):
        return []
    return [
        "feasibility: your final message says something could not be confirmed, but .principal/plan/feasibility.md "
        "has no `Unverified:` line. Add `Unverified: <what>` (then ask the owner and record `Decision:`), "
        "or `Unverified: none` if nothing you relied on is unconfirmed."
    ]


DEFAULT_CARD_MIN_FILES = VERIFY_DEFAULTS["card_required_min_files"]


def check_session_scope(
    project_dir: Path, edited_files: list[str], *, min_files: int = DEFAULT_CARD_MIN_FILES,
    feasibility_required: bool = True,
) -> list[str]:
    """A session that edited `min_files`+ files must have a task card (and a feasibility note).

    Moves the plan-persistence rule from the skill text into code: agents skip the card
    when nothing checks it. `min_files <= 0` disables the check.
    """
    if min_files <= 0 or len(edited_files) < min_files:
        return []
    shown = ", ".join(edited_files[:3]) + (" ..." if len(edited_files) > 3 else "")
    reason = f"this session edited {len(edited_files)} files ({shown})"
    errors: list[str] = []
    plan = project_dir / ".principal" / "plan"
    # Finished cards are moved to archive/ by the bootstrap rule, so a card there counts too.
    cards = [p for sub in ("cards", "archive") if (plan / sub).is_dir() for p in sorted((plan / sub).glob("*.md"))]
    if not cards:
        errors.append(
            f"card: {reason} but .principal/plan/cards/ has no task card; "
            "create one with Status, Next Step and Evidence (plan-persistence skill)."
        )
    elif not any(_STATUS_RE.search(p.read_text(encoding="utf-8", errors="replace")) for p in cards):
        errors.append(
            f"card: {reason} but no task card has a `Status:` line; add Status, Next Step and Evidence."
        )
    if feasibility_required:
        errors.extend(_check_feasibility(project_dir, reason=reason))
    return errors


# UI checks (ui-design skill): only for UI files; warn-only like every other pattern.
UI_EXTENSIONS = frozenset(
    {".html", ".htm", ".css", ".scss", ".sass", ".less", ".jsx", ".tsx", ".vue", ".svelte", ".astro"}
)
_EM_DASH_RE = re.compile("\u2014|&mdash;|&#8212;|&#x2014;", re.IGNORECASE)
_SPARKLE_RE = re.compile("[\u2726\u2727\u2728]|\\b(?:sparkles?|auto[-_]?awesome)\\b", re.IGNORECASE)
_GRADIENT_RE = re.compile(r"gradient\s*\(", re.IGNORECASE)
_TW_GRADIENT_RE = re.compile(r"\b(?:from|via|to)-(?:purple|violet|indigo|fuchsia)-\d{2,3}\b", re.IGNORECASE)
_PURPLE_WORD_RE = re.compile(r"\b(?:purple|violet|indigo|fuchsia|magenta|orchid|plum)\b", re.IGNORECASE)
_HEX_RE = re.compile(r"#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")
_HSL_RE = re.compile(r"hsla?\(\s*(\d{1,3}(?:\.\d+)?)(?:deg)?[\s,]+(\d{1,3})%", re.IGNORECASE)
_GRADIENT_WINDOW = 4
UI_MARKUP_EXTENSIONS = frozenset({".html", ".htm", ".jsx", ".tsx", ".vue", ".svelte", ".astro"})
_NATIVE_TAG_RE = re.compile(r"<(select|datalist)\b")
_NATIVE_TAG_HTML_RE = re.compile(r"<(select|datalist)\b", re.IGNORECASE)
_INPUT_OPEN_RE = re.compile(r"<input\b", re.IGNORECASE)
_NATIVE_TYPE_RE = re.compile(
    r"(?<![\w-])type\s*=\s*[{\s]*[\"'`]?(date|datetime-local|month|week|time|color|range|file)\b",
    re.IGNORECASE,
)
_MARKUP_COMMENT_RE = re.compile(r"<!--.*?-->|\{\s*/\*.*?\*/\s*\}", re.DOTALL)


def _blank_keep_newlines(match: re.Match[str]) -> str:
    return "".join("\n" if ch == "\n" else " " for ch in match.group(0))


def _tag_end(text: str, start: int) -> int:
    """Index just past the `>` that closes the tag opened at `start`; quotes and `{...}` are skipped."""
    depth = 0
    quote = ""
    i = start + 1
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == quote:
                quote = ""
        elif ch in "\"'`":
            quote = ch
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth = max(0, depth - 1)
        elif ch == ">" and depth == 0:
            return i + 1
        i += 1
    return len(text)


def _native_control_findings(file_label: str, indexed_lines: list[tuple[int, str]]) -> list[str]:
    """Browser-default form controls in markup. Scans contiguous line runs so a tag split over
    lines is seen whole; comments are ignored; HTML tags are matched case-insensitively."""
    is_html = Path(file_label).suffix.lower() in {".html", ".htm"}
    tag_re = _NATIVE_TAG_HTML_RE if is_html else _NATIVE_TAG_RE
    findings: list[str] = []
    runs: list[list[tuple[int, str]]] = []
    for line_no, text in indexed_lines:
        if runs and runs[-1][-1][0] + 1 == line_no:
            runs[-1].append((line_no, text))
        else:
            runs.append([(line_no, text)])
    for run in runs:
        starts: list[int] = []
        parts: list[str] = []
        pos = 0
        for _n, text in run:
            starts.append(pos)
            parts.append(text)
            pos += len(text) + 1
        joined = _MARKUP_COMMENT_RE.sub(_blank_keep_newlines, "\n".join(parts))

        def line_of(offset: int) -> tuple[int, str]:
            idx = 0
            for i, s in enumerate(starts):
                if s <= offset:
                    idx = i
            return run[idx]

        hits: list[tuple[int, str]] = []
        for m in tag_re.finditer(joined):
            hits.append((m.start(), m.group(1).lower()))
        for m in _INPUT_OPEN_RE.finditer(joined):
            tag = joined[m.start() : _tag_end(joined, m.start())]
            t = _NATIVE_TYPE_RE.search(tag)
            if t:
                hits.append((m.start(), f"input type={t.group(1).lower()}"))
        for offset, what in sorted(hits):
            line_no, text = line_of(offset)
            if _IGNORE_RE.search(text):
                continue
            findings.append(
                f"patterns: {file_label}:{line_no} (browser-default control {what}, use a custom component)"
            )
    return findings


def _is_purple_hex(token: str) -> bool:
    h = token.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    r, g, b = (int(h[i : i + 2], 16) / 255 for i in (0, 2, 4))
    hi, lo = max(r, g, b), min(r, g, b)
    if hi - lo < 0.15 or hi < 0.25:  # grey, near-black or near-white
        return False
    if hi == r:
        hue = (60 * ((g - b) / (hi - lo))) % 360
    elif hi == g:
        hue = 60 * ((b - r) / (hi - lo)) + 120
    else:
        hue = 60 * ((r - g) / (hi - lo)) + 240
    return 245 <= hue <= 320


def _line_has_purple(text: str) -> bool:
    if _PURPLE_WORD_RE.search(text) or _TW_GRADIENT_RE.search(text):
        return True
    if any(_is_purple_hex(m.group(0)) for m in _HEX_RE.finditer(text)):
        return True
    return any(
        245 <= float(m.group(1)) <= 320 and int(m.group(2)) >= 15 for m in _HSL_RE.finditer(text)
    )


def _gradient_text(indexed_lines: list[tuple[int, str]], pos: int) -> str:
    """Text of the gradient call that opens on line `pos`, up to its closing paren."""
    out: list[str] = []
    depth = 0
    started = False
    for _n, text in indexed_lines[pos : pos + _GRADIENT_WINDOW]:
        chunk = text
        if not started:
            m = _GRADIENT_RE.search(text)
            chunk = text[m.start() :] if m else text
            started = True
        for idx, ch in enumerate(chunk):
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth <= 0:
                    out.append(chunk[: idx + 1])
                    return " ".join(out)
        out.append(chunk)
    return " ".join(out)


def _scan_ui_lines(file_label: str, indexed_lines: list[tuple[int, str]]) -> list[str]:
    findings: list[str] = []
    if Path(file_label).suffix.lower() in UI_MARKUP_EXTENSIONS:
        findings.extend(_native_control_findings(file_label, indexed_lines))
    for pos, (line_no, line) in enumerate(indexed_lines):
        if _IGNORE_RE.search(line):
            continue
        if _EM_DASH_RE.search(line):
            findings.append(f"patterns: {file_label}:{line_no} (em dash in UI file, use . , : or -)")
        if _SPARKLE_RE.search(line):
            findings.append(f"patterns: {file_label}:{line_no} (sparkle/four-point star icon)")
        if _TW_GRADIENT_RE.search(line):
            findings.append(f"patterns: {file_label}:{line_no} (purple gradient)")
        elif _GRADIENT_RE.search(line):
            if _line_has_purple(_gradient_text(indexed_lines, pos)):
                findings.append(f"patterns: {file_label}:{line_no} (purple gradient)")
    return findings


def _scan_lines_for_patterns(file_label: str, indexed_lines: list[tuple[int, str]]) -> list[str]:
    findings: list[str] = []
    if Path(file_label).suffix.lower() in UI_EXTENSIONS:
        findings.extend(_scan_ui_lines(file_label, indexed_lines))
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
    git = ["git", "-c", "core.quotePath=false"]
    for diff_args in (git + ["diff", "--unified=1"], git + ["diff", "--cached", "--unified=1"]):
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
            if raw.startswith("+++ "):
                fm = _DIFF_FILE_RE.match(raw)
                cur_file = fm.group(1).strip() if fm else None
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
    for rel in _untracked_files(project_dir):
        try:
            lines = (project_dir / rel).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        collected.setdefault(rel, []).extend(enumerate(lines, start=1))
    return collected


def _untracked_files(project_dir: Path) -> list[str]:
    """New files the agent created but did not `git add`: a diff never shows them."""
    try:
        res = subprocess.run(
            ["git", "-c", "core.quotePath=false", "ls-files", "--others", "--exclude-standard", "-z"],
            cwd=project_dir, capture_output=True, timeout=5, shell=False, check=False,
        )
    except OSError:
        return []
    if res.returncode != 0:
        return []
    names = res.stdout.decode("utf-8", errors="replace").split("\0")
    return [n for n in names if n and (project_dir / n).is_file() and (project_dir / n).stat().st_size < 1_000_000]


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
        feas = _check_feasibility(proj) + _check_unverified(proj)
        per_check["evidence"] = ev_errs + feas
        errors.extend(ev_errs)
        if verify_flag(config, "feasibility_required"):
            errors.extend(feas)
        else:
            warnings.extend(feas)
        claims = _check_evidence_claims(proj, d_dir)
        per_check["evidence"] = per_check["evidence"] + claims
        if verify_flag(config, "evidence_claims_block"):
            errors.extend(claims)
        else:
            warnings.extend(claims)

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
