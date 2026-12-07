# Principal Engineer Core Rules

- Load only what the task needs: read `mem_core`, `.principal/plan/index.md`, and `.principal/plan/handoff.md` at session start, plus only the single active task card.
- The working directory is the project root. If a path or setup is truly unknown: `mem_search` `category="setup_fact"`, else ask once, save via `mem_add`.
- Record decisions, lessons, and owner preferences immediately via `mem_add`; supersede outdated facts via `mem_supersede`. Never store secrets.
- Small task (about one file, nothing unconfirmed): just do it; no card, handoff or memory calls. Otherwise (3+ files, risky, or unconfirmed API/fact) first write `.principal/plan/feasibility.md` (one `Label: text` line each for `Goal`, `Assumptions`, `Riskiest assumption`, `Stop condition`, `Size`), even if you then stop to ask; then a card in `.principal/plan/cards/` with `Status:`, `Next Step:` and `Evidence:` lines. Stop is blocked without them.
- Overwrite `.principal/plan/handoff.md` at natural stopping points (never append); move finished cards to `.principal/plan/archive/` and never read the archive unless asked.
- Use `principal repomap` before exploring large codebases and `principal run -- <cmd>` to keep failing logs short.
{{PRINCIPAL_CLI_NOTE}}
- Activate installed `principal-*` skills whenever memory, planning, discipline, or feasibility tasks apply.
