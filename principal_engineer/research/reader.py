"""Stdlib HTML-to-Markdown clean reader with SSRF protection and size cap."""

from __future__ import annotations

import ipaddress
import re
import socket
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from typing import Callable

_SKIP_TAGS = {"script", "style", "noscript", "nav", "footer", "header", "aside", "svg"}
_BLOCK_TAGS = {"p", "div", "section", "article", "li", "tr", "blockquote", "pre", "h1", "h2", "h3", "h4"}
_MULTI_NL_RE = re.compile(r"\n{3,}")
_WS_RE = re.compile(r"[ \t]+")

FetcherFn = Callable[[str, int], str]


_NUMERIC_HOST_RE = re.compile(r"^[0-9a-fx.]+$", re.IGNORECASE)


def _literal_ip(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """IP for a literal host, including legacy IPv4 forms (`127.1`, `2130706433`, `0177.0.0.1`)."""
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        if not _NUMERIC_HOST_RE.match(host):
            return None  # an ordinary host name
    if _NUMERIC_HOST_RE.match(host):
        try:
            return ipaddress.IPv4Address(socket.inet_aton(host))
        except OSError:
            return None
    return None


def _check_public_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address, host: str) -> None:
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        ip = mapped
    # is_global excludes private, loopback, link-local, CGNAT (100.64/10) and reserved ranges.
    if not ip.is_global or ip.is_multicast:
        raise ValueError(f"Blocked non-public IP address: {host}")


def validate_public_url(url: str) -> str:
    """Validate URL is public http(s) and not localhost or private/link-local IP (literal check)."""
    parsed = urllib.parse.urlparse((url or "").strip())
    if parsed.scheme not in {"http", "https"}:
        raise ValueError(f"Unsupported URL scheme '{parsed.scheme}'; only http/https allowed.")
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise ValueError("URL must include a hostname.")
    if host in {"localhost", "localhost.localdomain"} or host.endswith((".local", ".localhost", ".internal")):
        raise ValueError(f"Blocked local hostname: {host}")
    ip = _literal_ip(host)
    if ip is not None:
        _check_public_ip(ip, host)
    return parsed.geturl()


def resolve_public(url: str) -> None:
    """Resolve the host and refuse if any address is not public (names like localtest.me, 10.x DNS)."""
    host = (urllib.parse.urlparse(url).hostname or "").rstrip(".")
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise ValueError(f"Cannot resolve host: {host}") from exc
    for info in infos:
        addr = str(info[4][0]).split("%", 1)[0]
        _check_public_ip(ipaddress.ip_address(addr), host)


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Every redirect target gets the same checks as the first URL."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        safe = validate_public_url(newurl)
        resolve_public(safe)
        return super().redirect_request(req, fp, code, msg, headers, safe)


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
    # Resolved addresses are checked before connecting and on every redirect. A DNS answer that
    # changes between this check and the connect (rebinding) is not covered; research is opt-in.
    resolve_public(url)
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "PrincipalEngineerBot/0.1 (local-first; stdlib)"},
    )
    opener = urllib.request.build_opener(_SafeRedirectHandler)
    with opener.open(req, timeout=timeout) as resp:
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
