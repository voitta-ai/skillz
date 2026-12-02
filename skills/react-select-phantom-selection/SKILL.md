---
name: react-select-phantom-selection
description: |
  Fix a React controlled `<select>` that shows an option as selected while state holds a
  different value, so clicking that option does nothing. Use when: (1) a filtered or
  searchable model/item picker highlights a match but picking it never updates state
  and Save keeps the old value; (2) a `<select size={n}>` listbox opens with its first
  option highlighted although `value` is `""` or a value not among the options.
  Cause: when `value` matches no option, React marks the first non-disabled option
  selected, and clicking an already-selected option fires no `change`. Fix: render a
  blank `<option value="" hidden />` first.
author: Claude Code
version: 1.0.0
date: 2026-12-02
source: https://github.com/voitta-ai/skillz
source_file: skills/react-select-phantom-selection/SKILL.md
---

# React `<select>` phantom selection

> **Canonical source.** This skill lives in the repo at
> https://github.com/voitta-ai/skillz (file: `skills/react-select-phantom-selection/SKILL.md`).
> Updates go through the repo's worktree + PR workflow - open an issue,
> branch, PR.

## Problem

A controlled `<select>` can look selected without being selected. The user sees an
option highlighted, clicks it, and nothing happens. State still holds the old value,
and a Save stores it again, often with a "Saved." confirmation.

The common shape is a picker with a filter box over a long list (hundreds of model
ids from a router API, for example). While a filter is typed, the select shows only
the matches, and its `value` is set to `""` because the current value is not among
them. With one or a few matches, the first one appears chosen.

## Context / Trigger Conditions

- A `<select>` whose rendered options are a filtered subset of the full list.
- `value` is `""`, `undefined`-coerced, or any value not among the rendered options.
- Most visible with `size={n}` (a listbox), where the highlight is shown inline. A
  dropdown shows the same first option as its current text.
- The signal: an `onChange` with side effects (here, clearing the filter) never ran.
  The filter text is still there after the "pick".

## Root cause

React's DOM select update (`updateOptions` in react-dom) walks the options looking
for one whose value equals the controlled value. If none match, a single-value select
falls back to marking the **first non-disabled option** `selected`. The browser then
fires `change` only when the selection actually changes, so a click on that
already-selected option produces no event, and `onChange` never runs.

## Solution

Render a blank option first, only while the real value can be missing:

```tsx
<select
  value={filtering && !shown.includes(current) ? "" : current}
  size={filtering ? Math.max(2, Math.min(8, shown.length)) : undefined}
  onChange={(e) => {
    setCurrent(e.target.value);
    setFilter("");
  }}
>
  {/* Takes React's fallback selection so no real option looks chosen. */}
  {filtering && <option value="" hidden />}
  {shown.map((m) => (
    <option key={m} value={m}>{m}</option>
  ))}
</select>
```

- `hidden` keeps the blank row out of the list. A `disabled` blank option also
  matches `value=""` directly and works (verified on React 18.3.1); `hidden` is
  preferred because it doesn't add a visible greyed row.
- Show the current value near the picker while filtering (e.g. `Current: <value>`),
  since it is no longer visible in the select itself.
- Clear any "Saved." status when the selection changes, so an earlier confirmation
  doesn't vouch for an unsaved pick.

## Verification

A short jsdom script shows the fallback without a browser (run it from a project
that has `react`, `react-dom` and `jsdom` installed):

```js
import { JSDOM } from "jsdom";
const dom = new JSDOM("<div></div>");
globalThis.window = dom.window; globalThis.document = dom.window.document;
globalThis.IS_REACT_ACT_ENVIRONMENT = true;
const React = (await import("react")).default;
const { createRoot } = await import("react-dom/client");
const h = React.createElement;
for (const blank of [null, { hidden: true }]) {
  const el = document.body.appendChild(document.createElement("div"));
  await React.act(async () => createRoot(el).render(
    h("select", { value: "", size: 2, onChange() {} },
      blank && h("option", { value: "", ...blank }),
      h("option", { value: "b" }, "b"))));
  console.log(blank ? "with blank:" : "without:", JSON.stringify(el.querySelector("select").value));
}
// without: "b"   <- phantom selection
// with blank: ""
```

In the real UI: type a filter that excludes the current value, click the single
match, and confirm the `onChange` side effects ran (filter cleared, state updated)
before saving.

## Notes

- Same result with a dropdown (no `size`): without the blank option it displays the
  first match as if it were the value.
- This is distinct from the uncontrolled `defaultValue` case. It is the controlled
  `value` not being representable by any rendered option.
- An alternative is to keep the current value rendered as an option even when it
  does not match the filter. That keeps it visible, but mixes a non-match into the
  results.

## References

- React `<select>` docs: https://react.dev/reference/react-dom/components/select
- react-dom source, `updateOptions` (first non-disabled option fallback): file
  `packages/react-dom-bindings/src/client/ReactDOMSelect.js` in https://github.com/facebook/react
