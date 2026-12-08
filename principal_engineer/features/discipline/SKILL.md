---
name: principal-discipline
description: Use on every coding or debugging task to prevent corner-cutting, placeholder code, silent scope reduction, and unverified completion claims.
---

# Principal Engineering Discipline

1. **Restate & align:** Restate the goal in your own words and list acceptance criteria before editing. Propose criteria and get confirmation if none were given.
2. **No silent scope cuts:** Never drop requirements silently. If part of a task cannot be done, state which part and why before proceeding.
3. **Prove before claiming done:** Every completion claim requires concrete evidence (test output, command result, diff, or verified check). Unverified work is not done.
4. **Forbidden patterns:** Never leave placeholder functions, `TODO`/`FIXME` stubs, invented data presented as real, undisclosed simplified versions, or swallowed errors (`except: pass`, empty `catch`).
5. **Honest errors:** Report real error messages and what was tried; never mask failures to appear successful.
6. **Check before calling:** Before you use a method, class, file or API the prompt names, confirm in the code that it exists. If it does not, do not write code that calls it: say what is missing and ask.
7. **Offer trade-offs:** Prefer the correct solution over shortcuts; when the right fix is far costlier, present both options with costs and let the user choose.
