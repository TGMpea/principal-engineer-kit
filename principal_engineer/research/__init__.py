"""Optional, cached, ToS-safe web research package (zero third-party deps)."""

from principal_engineer.research.cache import PROVIDER_ALLOW_RAW_CACHE, ResearchCache
from principal_engineer.research.providers import load_api_key, parse_duckduckgo_html, search_provider
from principal_engineer.research.reader import fetch_clean_page, html_to_clean_markdown, validate_public_url

__all__ = [
    "PROVIDER_ALLOW_RAW_CACHE",
    "ResearchCache",
    "fetch_clean_page",
    "html_to_clean_markdown",
    "load_api_key",
    "parse_duckduckgo_html",
    "search_provider",
    "validate_public_url",
]
