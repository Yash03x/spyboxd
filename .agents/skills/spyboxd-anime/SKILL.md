---
name: spyboxd-anime
description: Work on Spyboxd's private MAL XML imports, automatic public-list sync, snapshot comparisons, anime insights and catalogue enrichment. Separate from Letterboxd profile loads.
---

# Private anime workspace

Trace `frontend/src/views/anime/AnimeWorkspace.tsx` through
`frontend/src/services/animeApi.ts` to `backend/api/routes/anime.py`.
Use the current Clerk user's app-user ID, never a URL owner, film profile,
or admin override. Scope both sides of a comparison and every cache key to
the owner. Test another user's snapshot IDs, including as admin. Preserve
private response caching rules and the non-disclosing 404.

## Identify what changed

| Source | Check | Keep separate |
| --- | --- | --- |
| XML or gzip | `backend/services/anime_export.py`: validate before saving; plain and compressed copies should deduplicate | One row is a title, not a viewing event. Zero score is unscored. Partial dates are not dates to guess. |
| Public MAL API | `backend/services/personal_anime_sync.py`, `mal_client.py` and `backend/personal_anime_worker.py` | Opt-in only. A successful unchanged check advances freshness, not snapshot count. API snapshots do not refresh XML-only fields. |
| Catalogue | `backend/services/anime_metadata.py` | Public title IDs only. Catalogue fetch time does not establish personal-list freshness. |

For a status request, do not enable sync or submit an import. Check the
owner-visible sync state, most recent success and selected snapshot separately.
Never request or commit a client secret, password or user export. The API and
worker read `MAL_CLIENT_ID` locally. Respect cooldowns, leases and paused sync;
a failed page, duplicate ID or interrupted run must preserve the previous
snapshot. A concurrent manual import must win over an older in-flight response.

Exercise an unchanged list, a change, and a return to the original list.
Check comparisons use `anime_before` and `anime_after` without carrying film
selection across workspaces. Use synthetic fixtures only.

Run `backend/tests/test_anime_export.py`, `test_personal_anime_sync.py` and
`test_anime_metadata.py` with the [test database](../../../AGENTS.md). For UI
changes run `npm run test:unit` in `frontend/` and
[isolated](../spyboxd-browser-checks/SKILL.md) `e2e/anime.spec.ts`.
