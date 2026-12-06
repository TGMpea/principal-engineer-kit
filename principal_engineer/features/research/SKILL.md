---
name: principal-research
description: Use when a question depends on current versions, APIs, prices, or external docs so web lookup stays cached, trimmed, verified, and token-cheap.
---

# Principal Web Research Protocol

1. **Local first:** Check local codebase, `mem_search`, and local cache before making any web request.
2. **Search when world-dependent:** Never guess current versions, API signatures, pricing, or availability from memory — call `web_search` first. If it fails or returns a `note`, say the search failed and mark the answer `unverified`; never present a memory answer as researched.
3. **Read selectively (max 2 URLs):** Pick at most 2 relevant search results and read them with `web_read` (using `focus_query` to trim to relevant passages). Never paste raw HTML.
4. **Verify & cite:** Important claims require at least two independent sources; otherwise mark them `unverified`. Always attach source URL and date.
5. **Isolate & persist:** Keep research notes concise (10–15 lines) and save durable findings via `mem_add` (`category="research"`). Honor project `preferred_sources` first.
