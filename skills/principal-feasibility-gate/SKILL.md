---
name: principal-feasibility-gate
description: Use before any non-trivial task to surface impossible work, risky assumptions, and stop conditions within the first 10% of effort.
---

# Principal Feasibility Gate

1. **Five-line preflight note** (first action on any non-trivial task: before code, a plan, or clarifying questions; write it even if you then stop to ask):
   - Goal in one sentence.
   - Key assumptions being made.
   - Single riskiest assumption.
   - Stop condition (what would make this impossible or not worth doing).
   - Rough size: `small`, `medium`, or `large`.
   - Save it (overwrite) to `.principal/plan/feasibility.md`, one `Label: text` line each: `Goal`, `Assumptions`, `Riskiest assumption`, `Stop condition`, `Size`. `principal verify` checks it.
   - If the task needs an API, library or fact you could not confirm, add `Unverified: <what>` and ask the user; record their answer as `Decision: <answer>`. Stop is blocked until it exists.
2. **Clarification rule:** Ask the user before coding whenever a high-risk or costly uncertainty could be resolved with one answer. After asking, end your turn and wait for the reply: do not poll, sleep or call other tools meanwhile (each call re-sends the whole context).
3. **Spike first (medium/large):** Spend the first small slice of effort on the cheapest experiment testing the riskiest assumption. If it fails, stop and report instead of pushing forward.
4. **Checkpoints (20% and 50%):** Post a three-line status (done, remaining, new risks) using step progress (or token budget where exposed). If remaining work exceeds the initial size, stop and ask.
