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
- The manifest's `api_base_url` takes precedence over the environment. The example manifest is **not** a localhost target. The uploader resolves output relative to the manifest. Keep the private manifest at the ignored root `sync-profiles.json`, with `output_root` set to `data/local-sync-cache` or omitted. If it does not exist, copy `scripts/sync-profiles.example.json` there, then replace its invented names and production API URL before use.
- Run the [read-only preflight](scripts/preflight.py) with the actual manifest and either `--all` or a non-empty `--only` list. It validates destination, output directory and exact names without reading credentials or contacting the network. A count alone does not establish membership: compare the names to the active profiles privately. Do not proceed on a mismatch.
- Use the existing uploader with a verified manifest. Append `--only` followed by the requested configured usernames for a subset. Never pass an empty selection: that would run every configured profile.

```sh
.venv/bin/python .agents/skills/spyboxd-profile-refresh/scripts/preflight.py --config sync-profiles.json --all
```

Only for an authorized **all-profile** upload after a successful check (the uploader has no `--all` flag):

```sh
PYTHONPATH=backend .venv/bin/python scripts/batch_full_sync.py --config sync-profiles.json
```

Retry only affected profiles after resolving a transient failure. Stop on repeated access denial. Never treat a private or unavailable dataset as an empty authoritative list. The optional skip flags preserve earlier values but produce partial coverage; disclose any skipped surfaces.

## Verify the result

Rerun the read-only checks. Compare each requested profile's completed full load to the run start. Investigate authoritative count discrepancies and newer unsuccessful attempts. Check film IDs, ratings, diary entry IDs, dates and rewatch flags against retained source rows when available. Compare likes with the dedicated likes source too. Do not infer diary dates from import or release dates.

The [coverage query](scripts/check_full_coverage.sql) compares source and imported row counts **at import time**. Check current film and diary state separately: later RSS events can legitimately move totals. A crawler failure before upload may leave no new database attempt; reconcile the batch exit status and per-profile results too. For connector changes test `backend/tests/test_import_contracts.py`, `test_full_sync_incremental.py` and `test_rss_incremental.py`.

Check the dashboard against the same scope: active film rows exclude removed records and current diary entries exclude superseded events. `/api/public/dashboard` is an anonymous aggregate, not a single account's view. Report full imports, RSS health, unavailable sources and provider metadata separately. Keep third-party metadata gaps distinct from missing profile data.
