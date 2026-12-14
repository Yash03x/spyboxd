---
name: spyboxd-insights
description: Implement or verify Spyboxd film metrics, group trends, cohort comparisons, recommendation evidence and their PostgreSQL queries. For source freshness use spyboxd-profile-refresh.
---

# Trace a statistic

Start with the exact page, selected people, date basis, filters and displayed
denominator. Reproduce the smallest discrepancy with a synthetic example before
changing either the query or the label.

## Follow one number end to end

- For Films → Research, follow `frontend/src/views/films/ResearchTab.tsx` →
  `frontend/src/services/researchApi.ts` → `backend/api/routes/insights.py` →
  `backend/services/research.py`. For group picks start at
  `backend/services/tonight.py`; for timing see `backend/services/group_activity.py`.
- Check profile authorization *before* joins, counts, filters, rankings or CSV.
  Use the route's scoped service. An empty set of allowed IDs must never become
  unrestricted. Compare an allowed request with a mixed inaccessible group.
- State the unit: current film state is one active `profile_films` pair
  (`removed_at IS NULL`); diary activity counts `watch_events` with
  `superseded_at IS NULL`. A rewatch is another event, not another film. Count
  distinct movie IDs for unique films, not titles. Missing metadata and unrated
  entries do not become zero. Do not impute dates for undated watches.
- Aggregate at the intended grain before joining to many-to-many traits,
  providers or crew. Inspect a read-only query plan on representative test
  data before adding an index. Check query counts as the group grows; avoid
  per-profile lookups. Keep schema changes additive and test migrations.

## Try a case that exposes the error

In a 30-day window let A watch X twice, B watch X once and C log nothing.
For [A,B,C] expect 3 events, 1 distinct film, 2 active members, 3 selected and
1 watch per **selected** member per 30 days. A second group [B,C] shares B:
B contributes to both group summaries and appears once in combined evidence.
An extra provider for X must not change any of these totals.

Research compares inclusive, equal-length periods. In logged mode retain the
watch-date fallback and disclose it. Check the first and last day, empty
period, incomplete month, missing rating and export beyond the first page.
Same-day watches do not prove people watched together. Separate a held-out
rating diagnostic from a promise about future group enjoyment.

Run `backend/tests/test_research.py`, `test_group_activity.py`,
`test_group_recommendations.py` and the relevant service tests with the
[isolated database settings](../../../AGENTS.md). For UI evidence use
`e2e/research-and-workspace.spec.ts` or `e2e/group-pick-composition.spec.ts`
via [browser checks](../spyboxd-browser-checks/SKILL.md).
