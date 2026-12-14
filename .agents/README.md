# Spyboxd agent workspace

The [root guide](../AGENTS.md) is the task map. Each directory in `skills/`
has a discoverable `SKILL.md`, an invocation prompt in `agents/openai.yaml`
and, where useful, a local helper. Use the smallest relevant set. For example:

- “Are we up to date?” → profile refresh **read-only**, then insights only if the chart disagrees.
- “Why did our group average change?” → insights, then UI/browser checks for the same selected members.
- “Is the fix live?” → GitHub CI for repository state, localhost for running processes.
- “Compare my private lists” → anime, not a group profile or a new import.

## Maintaining the setup

Keep local notes in ignored `local/`, never credentials. The app does not load
this directory at runtime. There are no global installs, hooks or background
updates. Use the development lock and run `.venv/bin/python .agents/check.py`
from the root. The [repository tests](../backend/tests/test_agent_workflows.py)
run it and exercise the [manifest preflight](skills/spyboxd-profile-refresh/scripts/preflight.py)
with synthetic input. A structural check is not a substitute for testing the
changed workflow.

## Upstream references

Reviewed 2026-12-14. These are pinned reading links, not instructions to
download or execute. The project workflows are written for this repository.
When refreshing, compare the pinned revision with upstream, check the change
against local callers and tests, then update the relevant link and review date.

| Reference | Local application |
| --- | --- |
| [Vercel React](https://github.com/vercel-labs/agent-skills/blob/18e8440f8e9eebe072fe1617bf19af957e942a97/skills/react-best-practices/SKILL.md) | Start independent requests together and load optional panel code on demand; keep access scopes in query keys. |
| [GitHub Playwright](https://github.com/github/awesome-copilot/blob/1db13942ffcb54ad2ebe87ce36d0683a898050e1/skills/playwright-generate-test/SKILL.md) | Translate a complete user journey into a repeatable test with local fixtures. |
| [Supabase PostgreSQL](https://github.com/supabase/agent-skills/blob/c9be0e931b7930f7d02126d04774d904c381e7d7/skills/supabase-postgres-best-practices/SKILL.md) | Review join grain, plans and indexes on PostgreSQL; no hosted database setup required. |
| [OpenAI CI](https://github.com/openai/skills/blob/49f948faa9258a0c61caceaf225e179651397431/skills/.curated/gh-fix-ci/SKILL.md) | Locate the first actionable Actions failure on the reviewed PR revision. |
| [GitHub PostgreSQL](https://github.com/github/awesome-copilot/blob/1db13942ffcb54ad2ebe87ce36d0683a898050e1/skills/postgresql-code-review/SKILL.md) | Review access filtering and joins before accepting an aggregate. |
| [Microsoft Playwright](https://github.com/microsoft/playwright/blob/b0ad5d877bb999e87241c86af981b90b1c5b8f03/docs/src/locators.md) | Prefer observable roles and scoped assertions over implementation selectors. |
