---
name: principal-ui-design
description: Use on any task that writes or edits UI (HTML, CSS, JSX, Vue, Svelte, templates) to avoid generic AI-looking interfaces and browser-default widgets.
---

# Principal UI Design

Applies to every screen, page, component and style you write. These are rules, not suggestions.

## Banned (never write these)
1. **Em dashes** (`—`) in any UI text, label, heading or placeholder. Use a period, comma, colon or `-`.
2. **Purple/violet/indigo gradients**, including Tailwind `from-purple-*`, `via-violet-*`, `to-indigo-*`. Pick a palette from the product's own brand or content; if none exists, ask or use one neutral plus one accent.
3. **Four-point star / sparkle icons** (`✦ ✧ ✨`, `sparkles` icon names) as an "AI" marker. Use no marker, or an icon that names the real action.

## Layout
4. **Page margins:** the page and every full-width section keep side padding (at least `16px` on mobile, `24px+` on desktop) and a max content width. Nothing touches the viewport edge.
5. **Buttons stay with their content:** never pin buttons to a corner with `position: absolute/fixed` or a stray `margin-left: auto`. Place primary actions in the flow, next to the form or card they act on, with consistent spacing.
6. **Spacing scale:** use one scale (4/8/12/16/24/32) for gaps and padding, not ad-hoc pixel values.

## Controls
7. **No browser-default widgets.** Do not ship bare `<select>`, `<input type=date|color|range|file>`, `<datalist>`, or unstyled `<ul>/<ol>` as a UI list. Build custom components: a styled button + popover listbox for selects (with `role="listbox"`, arrow keys, Escape, focus return), styled cards or rows for lists, custom checkbox/radio/toggle.
8. Custom controls must stay accessible: real `<button>`s, visible focus ring, keyboard operation, labels, adequate contrast.
9. **Popovers start closed and close reliably.** Each panel, listbox or menu is hidden on load, only one is open at a time, and it closes on selection, outside click and Escape. Watch the cascade: a later rule such as `.list{display:grid}` silently overrides `.popover{display:none}`; hide with a selector that wins (`.popover:not(.open){display:none}` or the `hidden` attribute).

## Before saying done
10. Open the page (or state that you could not) and check: no em dash, no banned gradient or icon, margins on a narrow and a wide viewport, no default-looking control. Open and close every custom control: nothing is open on load, nothing stays open after a choice, no panel covers another field. Report what you saw, not what you intended.
