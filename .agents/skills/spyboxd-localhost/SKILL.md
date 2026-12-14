---
name: spyboxd-localhost
description: Diagnose or update Spyboxd on localhost, check macOS LaunchAgents, verify Python and Next.js installs and restart requested services. Not for remote deployment or profile imports.
---

# Local service checks

Start at the repository root. Read the [local setup](../../../README.md#run-on-localhost).
Check service ownership before starting anything; a listening port is not a
reason to kill the process.

```sh
.venv/bin/python scripts/local_services.py status
curl -fsS --max-time 8 http://localhost:8000/ready
curl -fsS --max-time 8 http://localhost:8000/health/rss
curl -sS --max-time 8 -o /dev/null -w '%{http_code}\n' http://localhost:3000/
```

- Expect the homepage to return 200. An anonymous `/overview` should redirect
  to sign-in. Test with normal auth; never enable fixture auth here.
- Expect `status=ready`, `checks.database=ok`, `checks.schema=current`.
  Check the API independently of the web server. A null revision is not
  proof of the deployed commit. Do not migrate or replace a database as a
  health check. For a schema mismatch, confirm the target, authorization and
  recoverable backup first.
- Check RSS active/configured/fresh, failures, leases and reconciliation
  separately. A healthy worker is not evidence of full-history coverage.
  A running anime process need not have an enabled owner.

## Apply an authorized local update

1. Record PIDs, revision and changed paths. Verify that the LaunchAgents point
   at this checkout. Don't dump environment variables or raw logs. Check for
   in-flight imports and worker leases before interrupting work.
2. For Python changes dry-run the hash-locked install, review the package delta,
   then install into the existing project environment and run `pip check`.
   Use `requirements-dev.lock` for a development/full-loader installation or
   `requirements.lock` for runtime-only hosts. Don't prune unrelated packages.
3. For frontend changes, use Node 24, the locked dependencies and a production
   build with the intended local settings, not `.next-e2e`. Never replace live
   build files in place while serving. Keep a recoverable prior build. The web
   hostname must be `localhost` for Clerk; the API binds to `127.0.0.1:8000`.
4. Run `.venv/bin/python scripts/local_services.py restart --only api` for the
   API; use `web`, `rss` or `anime` for those services. Omitting `--only`
   targets all four. Prefer the installed manager over duplicate servers.
5. Recheck PIDs and endpoints after startup, with bounded retries. Confirm the
   affected feature on [the live site](http://localhost:3000/). On failure
   isolate the failed component and report it; don't repeatedly restart the
   stack. Distinguish process health, data freshness and authenticated access.
