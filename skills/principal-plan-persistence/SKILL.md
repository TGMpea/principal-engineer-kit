---
name: principal-plan-persistence
description: Use when creating, updating, or resuming multi-step plans across sessions using task cards, a short index, and an overwritten handoff note.
---

# Principal Plan Persistence Protocol

1. **Fresh-chat startup:** Read only `.principal/plan/index.md`, `.principal/plan/handoff.md`, and the single task card you are working on. Never bulk-read old plans or `archive/`.
2. **When to create a card:** Before editing code for any task that needs more than one step or one session, write `.principal/plan/cards/<NNN>-<slug>.md` (e.g. `003-fix-login.md`). One card per task. Add one line per card to `.principal/plan/index.md` (<= 40 lines).
3. **Card format (exact):** Title line, then a bullet `- **Status:** in_progress` (one of `pending`, `in_progress`, `blocked`, `done`), then `## Goal`, `## Acceptance Criteria`, `## How to Verify`, `## Notes & Pitfalls`, `## Evidence`. Tools only parse the `- **Status:**` bullet and the `## Evidence` heading.
4. **Update the card as you go:** Set Status when work starts, blocks, or finishes. Record pitfalls in Notes & Pitfalls the moment you hit them.
5. **Done means evidence:** Set `done` only after pasting real command output or a file:line proof under `## Evidence`. `Pending`/`TBD` evidence blocks the Stop hook.
6. **Overwrite handoff at every stopping point:** Run `principal handoff --update --next "<one concrete next action>" --traps "<what will bite the next session>"`, or overwrite `.principal/plan/handoff.md` (<= 30 lines). Never append. Stop and pre-compact hooks refresh the card lists automatically and keep the last Next Step and Known Traps, but only you can write them.
7. **Archive finished cards:** Move `done` cards with evidence to `.principal/plan/archive/` and drop them from `index.md`.
8. **Budgets:** `index.md` <= 40 lines, `handoff.md` <= 30 lines, one card file per task.
