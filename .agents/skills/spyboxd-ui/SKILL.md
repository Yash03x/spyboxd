---
name: spyboxd-ui
description: Design or change Spyboxd dashboard panels, charts, navigation, profile selection, or saved views in the Next.js frontend.
---

# Spyboxd interface

Start from the user’s question and a route that answers it. Identify the audience before editing: the anonymous homepage, a monitored group, an admin scope, or the account owner's Anime list.

## Choose the surface

- `frontend/src/views/PublicDashboard.tsx` may display only anonymous aggregates from `/api/public/dashboard`, even when the visitor is signed in. Do not fetch a private feed and hide it with CSS.
- For signed-in pages, start with `frontend/src/app/(terminal)/` and the matching view under `frontend/src/views/`. Shared navigation, section definitions, selection and panel components live in `frontend/src/components/terminal/`. Use the tokens in `frontend/src/terminal.css` for both themes.
- Read the API types in `frontend/src/services/api.ts` and check the backend calculation before changing a label or deriving a new number. Use fixture data for examples, never a real person's activity.

## Preserve the journey

- Keep repeated `profiles` query parameters, the active tab and relevant filters when drilling down. `subject` selects a person; it does not replace the group. Drop unavailable profiles on a scope change. Do not carry private Anime parameters into film URLs or vice versa.
- `PanelCollection` derives anchors from each direct `Panel` child's title and index. Preserve both when rearranging a page, or provide a migration for saved links. Check the searchable outline, hidden panels and pin restoration after reload.
- Prefer a compact answer with a path to the evidence. Keep the source and coverage caveat next to the figure. Distinguish watch events from unique films and unknown values from zero. Mark partial months; exclude them from completed-month averages.
- Keep tables locally scrollable with labels still legible. Test keyboard focus, touch targets, long usernames, missing artwork and loading, empty and error states. Use visible controls or accessible names in tests, not decorative glyphs.

## Keep interactions fast and scoped

- Reuse `useTerminalSelection`, `useUrlProfileSelection` and `useScopedProfiles` in `frontend/src/hooks/`. Preserve draft vs applied groups, minimum sizes and order. Render real links for navigable chips so copy, new tab and pre-hydration clicks work.
- Start independent panel reads together once scope is known. Include the relevant account/scope, group and filters in query keys. Do not display another scope's cached data while loading. Defer expensive optional evidence (such as held-out recommendations) until requested. Check the request count after a filter change.
- For a [new metric](../spyboxd-insights/SKILL.md), show one answer, a denominator and a route to the exact evidence. Use text as well as color for direction or uncertainty. Check focus returns after a disclosure closes.

From `frontend/` with Node 24, run `npm run lint`, `npm run typecheck` and `npm run test:unit`. For navigation or layout changes, follow [isolated browser checks](../spyboxd-browser-checks/SKILL.md). Report the routes and viewports tested; distinguish implementation from deployment.
