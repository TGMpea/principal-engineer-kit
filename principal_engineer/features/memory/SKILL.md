---
name: principal-memory
description: Use when saving, searching, or updating cross-session decisions, setup facts, preferences, or past lessons using the local shared memory store.
---

# Principal Memory Protocol

1. **Search before asking or assuming:** Call `mem_search` with `category="setup_fact"` before writing code that relies on file paths, asset names, or tool settings. If missing, ask once and save immediately.
2. **Write immediately:** Call `mem_add` right when a decision is made, a preference is stated, or a root-cause lesson is learned. Do not wait until session end.
3. **Supersede, don't duplicate:** When a fact or decision changes, call `mem_supersede` with `old_id` so contradictions do not accumulate.
4. **Keep lookups cheap:** Read `mem_core` once at session start; rely on short `mem_search` snippets rather than loading history wholesale.
5. **Secret safety:** Never pass API keys, passwords, tokens, or private keys to memory tools.
6. **Verify first:** Prefer `setup_fact`, `decision`, and `lesson` entries over older `auto_capture` logs when resolving ambiguity.
