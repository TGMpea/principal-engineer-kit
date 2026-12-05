---
name: principal-plan-persistence
description: Use when creating, updating, or resuming multi-step plans across sessions using task cards, a short index, and an overwritten handoff note.
---

# Principal Plan Persistence Protocol

1. **Fresh-chat startup:** Read only `.principal/plan/index.md`, `.principal/plan/handoff.md`, and the single task card you are working on. Never bulk-read old plans.
2. **Small task cards:** Store one file per task under `.principal/plan/cards/` with sections: Goal, Acceptance Criteria, How to Verify, Status, Notes & Pitfalls, and Evidence.
3. **Overwrite handoff continuously:** Run `principal handoff --update` (or overwrite `.principal/plan/handoff.md` <= 30 lines) at every natural stopping point, keeping finished, next step, and traps concise.
4. **Archive completed cards:** Move done cards with recorded evidence to `.principal/plan/archive/` and never read archived cards unless explicitly asked.
5. **Respect budgets:** Keep `index.md` <= 40 lines and `handoff.md` <= 30 lines so new sessions start cleanly.
