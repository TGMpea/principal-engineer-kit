"""Search provider adapters (keyless DuckDuckGo default + optional Exa/Brave/Tavily)."""

from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable

_WS_RE = re.compile(r"\s+")
_SNIPPET_CAP = 200

HttpCaller = Callable[[str, dict[str, str], bytes | None, int], str]


def load_api_key(data_dir: Path, provider: str) -> str | None:
    """Load optional provider API key from env or local `<data_dir>/secrets.json`."""
    prov = (provider or "").strip().lower()
    env_map = {
        "exa": "EXA_API_KEY",
        "brave": "BRAVE_API_KEY",
        "tavily": "TAVILY_API_KEY",
    }
    env_name = env_map.get(prov)
    if env_name and os.environ.get(env_name, "").strip():
        return os.environ[env_name].strip()

    secrets_path = data_dir / "secrets.json"
    if not secrets_path.exists():
        return None
    try:
        data = json.loads(secrets_path.read_text(encoding="utf-8-sig"))
        val = (data.get("search_keys") or {}).get(prov) or data.get(f"{prov}_api_key")
        return str(val).strip() if val else None
    except Exception:
        return None


def _default_http(
    url: str, headers: dict[str, str], body: bytes | None, timeout: int
) -> str:
    req = urllib.request.Request(
        url,
        data=body,
        headers={"User-Agent": "PrincipalEngineerBot/0.1", **headers},
        method="POST" if body is not None else "GET",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        charset = resp.headers.get_content_charset() or "utf-8"
        return resp.read(1_000_000).decode(charset, errors="replace")


def _clean_ddg_href(href: str) -> str:
    if "uddg=" in href:
        parsed = urllib.parse.urlparse(href)
        qs = urllib.parse.parse_qs(parsed.query)
        if qs.get("uddg"):
            return urllib.parse.unquote(qs["uddg"][0])
    return href


class _DDGHtmlParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.results: list[dict[str, str]] = []
        self._cur: dict[str, str] | None = None
        self._mode: str | None = None
        self._buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        cls = attr_map.get("class") or ""
        if tag == "a" and "result__a" in cls:
            self._cur = {"title": "", "url": _clean_ddg_href(attr_map.get("href") or ""), "snippet": ""}
            self._mode = "title"
            self._buf = []
        elif tag in {"a", "div", "span"} and "result__snippet" in cls and self._cur is not None:
            self._mode = "snippet"
            self._buf = []

    def handle_endtag(self, tag: str) -> None:
        if self._mode == "title" and tag == "a" and self._cur is not None:
            self._cur["title"] = _WS_RE.sub(" ", "".join(self._buf)).strip()
            self._mode = None
            if self._cur["url"] and not self._cur["snippet"]:
                self.results.append(self._cur)
        elif self._mode == "snippet" and self._cur is not None:
            self._cur["snippet"] = _WS_RE.sub(" ", "".join(self._buf)).strip()[:_SNIPPET_CAP]
            self._mode = None

    def handle_data(self, data: str) -> None:
        if self._mode in {"title", "snippet"}:
            self._buf.append(data)


def parse_duckduckgo_html(html_text: str, max_results: int = 5) -> list[dict[str, str]]:
    """Extract `{title, url, snippet}` tuples from DuckDuckGo HTML search page."""
    parser = _DDGHtmlParser()
    parser.feed(html_text or "")
    parser.close()
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    out: list[dict[str, str]] = []
    for item in parser.results:
        if not item["url"].startswith(("http://", "https://")):
            continue
        item["date"] = today
        out.append(item)
        if len(out) >= max_results:
            break
    return out


def _rank_preferred(
    results: list[dict[str, str]], preferred_sources: list[str] | None
) -> list[dict[str, str]]:
    if not preferred_sources:
        return results
    prefs = [p.strip().lower() for p in preferred_sources if p.strip()]

    def score(item: dict[str, str]) -> int:
        host = urllib.parse.urlparse(item.get("url", "")).netloc.lower()
        for idx, dom in enumerate(prefs):
            if dom in host:
                return idx
        return len(prefs) + 1

    return sorted(results, key=score)


def search_provider(
    query: str,
    *,
    provider: str = "duckduckgo",
    api_key: str | None = None,
    max_results: int = 5,
    preferred_sources: list[str] | None = None,
    timeout: int = 12,
    http_call: HttpCaller | None = None,
) -> list[dict[str, str]]:
    """Query the selected search provider and return compact results."""
    caller = http_call or _default_http
    prov = (provider or "duckduckgo").strip().lower()
    capped = max(1, min(int(max_results), 5))
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    if prov == "duckduckgo":
        q_url = "https://html.duckduckgo.com/html/?q=" + urllib.parse.quote_plus(query)
        html_text = caller(q_url, {}, None, timeout)
        items = parse_duckduckgo_html(html_text, max_results=capped)
        return _rank_preferred(items, preferred_sources)

    if prov == "exa":
        if not api_key:
            raise ValueError("Exa search requires EXA_API_KEY or secrets.json key.")
        payload = json.dumps({"query": query, "numResults": capped}).encode("utf-8")
        raw = caller(
            "https://api.exa.ai/search",
            {"x-api-key": api_key, "Content-Type": "application/json"},
            payload,
            timeout,
        )
        data = json.loads(raw)
        items = [
            {
                "title": str(r.get("title", "")),
                "url": str(r.get("url", "")),
                "snippet": str(r.get("text", "") or r.get("summary", ""))[:_SNIPPET_CAP],
                "date": today,
            }
            for r in (data.get("results") or [])[:capped]
        ]
        return _rank_preferred(items, preferred_sources)

    if prov == "brave":
        if not api_key:
            raise ValueError("Brave Search requires BRAVE_API_KEY or secrets.json key.")
        q_url = (
            "https://api.search.brave.com/res/v1/web/search?q="
            + urllib.parse.quote_plus(query)
            + f"&count={capped}"
        )
        raw = caller(q_url, {"X-Subscription-Token": api_key, "Accept": "application/json"}, None, timeout)
        data = json.loads(raw)
        items = [
            {
                "title": str(r.get("title", "")),
                "url": str(r.get("url", "")),
                "snippet": str(r.get("description", ""))[:_SNIPPET_CAP],
                "date": today,
            }
            for r in ((data.get("web") or {}).get("results") or [])[:capped]
        ]
        return _rank_preferred(items, preferred_sources)

    if prov == "tavily":
        if not api_key:
            raise ValueError("Tavily Search requires TAVILY_API_KEY or secrets.json key.")
        payload = json.dumps(
            {"api_key": api_key, "query": query, "max_results": capped}
        ).encode("utf-8")
        raw = caller(
            "https://api.tavily.com/search",
            {"Content-Type": "application/json"},
            payload,
            timeout,
        )
        data = json.loads(raw)
        items = [
            {
                "title": str(r.get("title", "")),
                "url": str(r.get("url", "")),
                "snippet": str(r.get("content", ""))[:_SNIPPET_CAP],
                "date": today,
            }
            for r in (data.get("results") or [])[:capped]
        ]
        return _rank_preferred(items, preferred_sources)

    raise ValueError(f"Unsupported search provider: {provider}")
