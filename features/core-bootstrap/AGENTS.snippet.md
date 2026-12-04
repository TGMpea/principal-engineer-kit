# Principal Engineer Core Rules

- Load only what the task needs: read `mem_core`, `.principal/plan/index.md`, and `.principal/plan/handoff.md` at session start, plus only the single active task card.
- Before assuming any project path, asset name, or environment setup, query `mem_search` with `category="setup_fact"`; if missing, ask once and save it via `mem_add`.
- Record decisions, lessons, and owner preferences immediately via `mem_add`; supersede outdated facts via `mem_supersede`. Never store secrets.
- Overwrite `.principal/plan/handoff.md` at natural stopping points (never append); move finished cards to `.principal/plan/archive/` and never read the archive unless asked.
- Use `principal repomap` before exploring large codebases and `principal run -- <cmd>` to keep failing logs short.
- Activate installed `principal-*` skills whenever memory, planning, discipline, or feasibility tasks apply.
