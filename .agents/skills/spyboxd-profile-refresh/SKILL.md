---
name: spyboxd-profile-refresh
description: Check Spyboxd Letterboxd profile freshness, run authorized local full imports and reconcile profile histories, ratings and watchlists. Not for private MAL sync.
---

# Spyboxd Letterboxd refresh

Work from the repository root. Start read-only. A status question does not authorize an upload, a worker restart, a migration or a metadata refresh.

## Establish scope and freshness

Confirm which profiles and database the user means. Compare active profiles with the configured manifest; a successful subset does not prove complete coverage. Never print tokens, environment contents or database URLs.

```sh
curl -fsS http://localhost:8000/ready
curl -fsS http://localhost:8000/health/rss
PYTHONPATH=backend .venv/bin/python scripts/audit_data_quality.py
```

For the default local database, after confirming the target, run:

```sh
psql -X -v ON_ERROR_STOP=1 -h localhost -d spyboxd -f .agents/skills/spyboxd-profile-refresh/scripts/check_full_coverage.sql
```

RSS covers recent changes only. Check full-load timestamps separately. Compare the latest **attempt** with the last completed load; a failed refresh can leave valid but old data. A successful quality audit checks structural invariants, not completeness.

## Only when a refresh is requested

- For incremental activity, check the existing RSS service and respect leases and backoff. Do not start a duplicate worker. For a history reconciliation, deletions, lists, follows or watchlists use the full connector.
- Before bulk uploads verify the database and API are the intended local targets, check readiness and the manifest's destination and output directory, and confirm a recoverable backup. Use an ignored local manifest or private temporary copy if the supplied settings do not match. Keep credentials, logs, exports and backups out of Git.
- Use the existing uploader with a verified manifest. Append `--only` followed by the requested configured usernames for a subset. Never pass an empty selection: that would run every configured profile.

```sh
PYTHONPATH=backend .venv/bin/python scripts/batch_full_sync.py --config scripts/sync-profiles.json
```

Retry only affected profiles after resolving a transient failure. Stop on repeated access denial. Never treat a private or unavailable dataset as an empty authoritative list. The optional skip flags preserve earlier values but produce partial coverage; disclose any skipped surfaces.

## Verify the result

Rerun the read-only checks. Compare each requested profile's completed full load to the run start. Investigate authoritative count discrepancies and newer unsuccessful attempts. Check film IDs, ratings, diary entry IDs, dates and rewatch flags against retained source rows when available. Compare likes with the dedicated likes source too. Do not infer diary dates from import or release dates.

Check the dashboard against the same scope: active film rows exclude removed records and current diary entries exclude superseded events. `/api/public/dashboard` is an anonymous aggregate, not a single account's view. Report full imports, RSS health, unavailable sources and provider metadata separately. Keep third-party metadata gaps distinct from missing profile data.
