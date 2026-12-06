"""Stdlib HTML-to-Markdown clean reader with SSRF protection and size cap."""

from __future__ import annotations

import ipaddress
import re
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from typing import Callable

_SKIP_TAGS = {"script", "style", "noscript", "nav", "footer", "header", "aside", "svg"}
_BLOCK_TAGS = {"p", "div", "section", "article", "li", "tr", "blockquote", "pre", "h1", "h2", "h3", "h4"}
_MULTI_NL_RE = re.compile(r"\n{3,}")
_WS_RE = re.compile(r"[ \t]+")

FetcherFn = Callable[[str, int], str]


def validate_public_url(url: str) -> str:
    """Validate URL is public http(s) and not localhost or private/link-local IP."""
    parsed = urllib.parse.urlparse((url or "").strip())
    if parsed.scheme not in {"http", "https"}:
        raise ValueError(f"Unsupported URL scheme '{parsed.scheme}'; only http/https allowed.")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise ValueError("URL must include a hostname.")
    if host in {"localhost", "localhost.localdomain"} or host.endswith(".local"):
        raise ValueError(f"Blocked local hostname: {host}")
    try:
        ip = ipaddress.ip_address(host)
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
        ):
            raise ValueError(f"Blocked non-public IP address: {host}")
    except ValueError as exc:
        if str(exc).startswith("Blocked"):
            raise
    return parsed.geturl()


class _MarkdownHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.skip_depth = 0
        self.in_title = False
        self.title_parts: list[str] = []
        self.chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in _SKIP_TAGS:
            self.skip_depth += 1
            return
        if self.skip_depth > 0:
            return
        if t == "title":
            self.in_title = True
        elif t in {"h1", "h2", "h3", "h4"}:
            level = int(t[1])
            self.chunks.append("\n" + ("#" * level) + " ")
        elif t == "li":
            self.chunks.append("\n- ")
        elif t == "pre":
            self.chunks.append("\n```\n")
        elif t in {"p", "br", "tr"}:
            self.chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in _SKIP_TAGS:
            if self.skip_depth > 0:
                self.skip_depth -= 1
            return
        if t == "title":
            self.in_title = False
        if self.skip_depth > 0:
            return
        if t == "pre":
            self.chunks.append("\n```\n")
        elif t in _BLOCK_TAGS:
            self.chunks.append("\n")

    def handle_data(self, data: str) -> None:
        if self.skip_depth > 0:
            return
        if self.in_title:
            self.title_parts.append(data)
            return
        cleaned = _WS_RE.sub(" ", data)
        if cleaned.strip():
            self.chunks.append(cleaned)


def html_to_clean_markdown(
    html_text: str, focus_query: str = "", max_chars: int = 6000
) -> tuple[str, str]:
    """Convert raw HTML to `(title, clean_markdown)` capped at `max_chars`."""
    parser = _MarkdownHTMLParser()
    parser.feed(html_text or "")
    parser.close()

    title = _WS_RE.sub(" ", "".join(parser.title_parts)).strip()
    raw_md = "".join(parser.chunks)
    lines = [ln.strip() for ln in raw_md.splitlines()]
    compact = _MULTI_NL_RE.sub("\n\n", "\n".join(lines)).strip()

    if len(compact) <= max_chars:
        return title, compact

    # Prioritize paragraphs matching focus_query keywords if page exceeds cap.
    terms = [t.lower() for t in re.findall(r"[A-Za-z0-9_]{3,}", focus_query or "")]
    if terms:
        paragraphs = [p.strip() for p in compact.split("\n\n") if p.strip()]
        scored: list[tuple[int, int, str]] = []
        for idx, para in enumerate(paragraphs):
            low = para.lower()
            hits = sum(1 for t in terms if t in low)
            scored.append((hits, -idx, para))
        scored.sort(reverse=True)
        if scored and scored[0][0] == 0:
            # Nothing matched: a lone first paragraph (often just "Navigation") would look like
            # "the page says nothing". Return the page start and say that nothing matched.
            note = f"... (no passage matched '{focus_query.strip()}'; showing the start of the page)"
            return title, compact[: max(0, max_chars - len(note) - 2)].rstrip() + "\n" + note
        selected: list[str] = []
        total = 0
        for hits, _neg_i, para in scored:
            if hits == 0 and selected:
                break
            if total + len(para) + 2 > max_chars:
                continue
            selected.append(para)
            total += len(para) + 2
        if selected:
            joined = "\n\n".join(selected)
            return title, joined[:max_chars].rstrip()

    return title, compact[: max(0, max_chars - 24)].rstrip() + "\n... (trimmed)"


def _default_fetcher(url: str, timeout: int) -> str:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "PrincipalEngineerBot/0.1 (local-first; stdlib)"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        charset = resp.headers.get_content_charset() or "utf-8"
        return resp.read(2_000_000).decode(charset, errors="replace")


def fetch_clean_page(
    url: str,
    *,
    focus_query: str = "",
    max_chars: int = 6000,
    timeout: int = 12,
    fetcher: FetcherFn | None = None,
) -> dict[str, object]:
    """Fetch a public URL safely and return clean trimmed Markdown + savings stats."""
    safe_url = validate_public_url(url)
    raw_html = (fetcher or _default_fetcher)(safe_url, timeout)
    title, md = html_to_clean_markdown(raw_html, focus_query=focus_query, max_chars=max_chars)
    raw_len = max(1, len(raw_html))
    clean_len = len(md)
    reduction = round((1.0 - (clean_len / raw_len)) * 100.0, 1)
    return {
        "url": safe_url,
        "title": title,
        "markdown": md,
        "raw_chars": len(raw_html),
        "clean_chars": clean_len,
        "reduction_pct": reduction,
    }
