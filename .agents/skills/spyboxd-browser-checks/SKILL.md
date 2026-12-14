---
name: spyboxd-browser-checks
description: Test Spyboxd browser flows, responsive layouts and auth boundaries with its isolated Playwright fixtures, or investigate a failing frontend spec.
---

# Spyboxd browser checks

Run commands from `frontend/` with Node 24 and the locked dependencies. Read `playwright.config.ts` before changing the test setup. The relevant browser projects are desktop Chromium and mobile Chromium.

## Separate fixtures from the real app

- Check that port 3100 is free. If another process owns it, identify it; do not kill an unrelated process or reuse the user's server. Keep localhost:3000 and its `.next` build untouched.
- Use the repository's CI-style runner. The Playwright web server supplies test-only authentication, uses `.next-e2e` and runs at localhost:3100. Never copy those auth settings into local environment files or a release. Do not put credentials in commands, screenshots or reports.
- In a clean checkout, anonymous redirects must stay on the fixture server's `/sign-in` page. If a trace leaves localhost for the placeholder Clerk portal, compare the CI-only web server routes in `playwright.config.ts` with the build job in `.github/workflows/ci.yml`. Rebuild the fixture; do not supply a real key.
- Do not inherit a CI artifact reuse setting for a fresh local build. A focused example:

```sh
CI=1 SPYBOXD_E2E_BUILD=1 PLAYWRIGHT_REUSE_BUILD=0 npm run test:e2e -- e2e/terminal-shell.spec.ts e2e/public-smoke.spec.ts --reporter=list --retries=0
```

For shared components run both projects across the suite:

```sh
CI=1 SPYBOXD_E2E_BUILD=1 PLAYWRIGHT_REUSE_BUILD=0 npm run test:e2e -- --reporter=list
```

If only a spec changed and the isolated build matches the current source, set both `SPYBOXD_E2E_BUILD=1` and `PLAYWRIGHT_REUSE_BUILD=1`. Rebuild after application changes. Inspect `git diff -- next-env.d.ts` afterwards; exclude fixture-only generated path changes from the patch without overwriting existing edits.

## Exercise the affected flow

| Risk | Focused specs under `frontend/e2e/` |
| --- | --- |
| Public response vs member/admin scope | `public-smoke.spec.ts`, `auth.spec.ts`, `admin.spec.ts` |
| Group parameters, pins and back/forward history | `terminal-shell.spec.ts`, `research-and-workspace.spec.ts` |
| Timing, comparison or ranking evidence | `same-day-cowatches.spec.ts`, `pair-evidence.spec.ts`, `group-pick-composition.spec.ts` |
| Private imports and snapshot comparison | `anime.spec.ts` with `fixtures/anime.ts` |

Install `installApiMocks` before navigating. Pair a user-visible assertion with the changed request or URL. For repeated keys use `new URL(page.url()).searchParams.getAll('profiles')`; a single-value lookup misses lost selections. Prefer role/name locators scoped to the relevant panel and retrying assertions to sleeps. Check reload and a missing/denied response, not only the happy path.

Use `e2e/fixtures/api.ts` and existing specs to reproduce the issue. Check the visible outcome as well as the URL, e.g. search → group trends → reload with both profile parameters. For scope changes check network requests as well as visible selections. For a disclosure activate the actual summary, not an icon or clipped text inside it.

For layout work, inspect desktop and phone screenshots, both themes, keyboard-only navigation, and horizontal overflow. Test admin and non-admin controls when the toolbar changes. Retained traces, screenshots and video go to the runner's temporary results directory; review the first failure before retrying.

Report passed, failed and skipped cases separately. A fixture pass is not proof of a real Clerk sign-in or live data freshness. If a live check was requested, verify the local URL separately with normal authentication and only the account access provided.
