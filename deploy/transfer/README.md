# Moving Spyboxd to a new Hetzner host

There are **two different operations and two different SSH keys**. Neither
runs on a merge. Use a new, empty host you control. This is not a two-way
database replicator or a way to repair an existing production DB.

| Operation | Input | Destination | What can change |
| --- | --- | --- | --- |
| First installation | One read-only PostgreSQL snapshot and the reviewed catalogue | Empty private inbox, then a separate empty staging DB | Only an operator can import and promote |
| Routine reconciliation | Fresh public Letterboxd HTML from the Mac | Existing active profiles on the server | Changed profile files only; one transaction per profile |

After cutover Hetzner owns writes. Its single RSS worker updates recent
activity; the Mac can go offline between reconciliations. Full captures
are still needed to check lists, older edits and gaps. Never sync the Mac's
PostgreSQL directory, schedule a recurring restore, send .env, transfer a
home directory or upload backups to GitHub. Browser storage and externally
hosted Clerk accounts aren't database records. Keep the dev database as
an offline rollback copy, not a second production writer.

## Routine commands on the Mac

From the repository root with the residential scraper dependencies installed.
Set `SPYBOXD_TRANSFER_SSH` to an absolute, owner-only directory outside the
repository (see below). Keep `sync-profiles.json` local. Only its roster is
read, never its URL, output folder, credentials or retry policy.

```sh
# Private preview: DOES collect and transfer files for profiles that are due.
# Checks source/identity/freshness, not a simulation of SQL or approval to mutate.
PYTHONPATH=backend .venv/bin/python -m scripts.push_profiles --ssh-dir "$SPYBOXD_TRANSFER_SSH" --due

# Commit after validation. Run after cutover, on demand.
PYTHONPATH=backend .venv/bin/python -m scripts.push_profiles --ssh-dir "$SPYBOXD_TRANSFER_SSH" --due --apply
```

- Choose exactly one of `--due`, `--all` (force a fresh capture for every
  configured profile) or `--only exampleuser1 exampleuser2`. No scheduler is
  installed. Normally `--due` checks once per 24 hours, sooner for RSS gaps
  or a changed importer. It skips both capture and file transfer if not due.
  It is not a guarantee of upstream freshness or of complete private surfaces.
- After an authenticated handshake, the Mac collects one fresh full bundle.
  The first committed sync per profile warms the private server cache. Later
  uploads send only changed **files**, not a row-by-row stream; a changed CSV
  travels in full. A timestamp-only recapture skips database ingestion unless
  a baseline needs reconciliation. PostgreSQL may touch existing rows in a
  changed profile; this is not physical WAL replication. A missing cache just
  requires a larger upload. An invalid cache must be quarantined by the operator.
- No ZIP, arbitrary paths, remote URL, SQL, owner imports or rename commands.
  The server reconstructs and checks the full manifest, count/identity and
  checksums, then reconciles through the normal importer under the RSS lock.
  A partial capture fails closed. Private/unavailable optional surfaces are
  **not** empty lists. Verified changes can remove items from a watchlist,
  favorites or lists. Missing watched films or diary entries, fewer reviews,
  conflicts with newer RSS observations and identity changes are held for
  review. Resolve legitimate deletions separately via the normal audited
  import workflow after inspecting the source; never clear a table to retry.
- A held profile does not cancel other completed profiles; exit is nonzero.
  Resolve by selection position locally. A transport or upstream failure stops
  the batch. If a receipt is lost, check remote sync history before retrying.
  Do not replay an old folder. Preview does not persist the server cache,
  so apply will collect again and may still reject an unsafe write.
- No Anime, Clerk, permission, reviewed-file or private database mirroring.
  Use the authenticated production Anime import/sync and reviewed catalogue
  workflow on the server. Keep one MAL worker only. Handle newly authorized
  profiles through normal initial enrollment, not this restricted uploader.

## Trust boundary

1. Confirm project, monthly ceiling, region and authority for private data
   before provisioning. Firewall SSH to the operator's current IP. No public
   PostgreSQL, app ports, upload endpoint for this protocol or general shell
   on either transfer identity. Keep HTTPS closed until reviewed.
2. Use a separate admin key. Verify the new host's Ed25519 fingerprint in
   the trusted provider console out of band. Do not trust an unverified scan
   or an older DNS record. Create three **distinct** identities. Under
   `$SPYBOXD_TRANSFER_SSH` use `stage_ed25519`, `profiles_ed25519` and
   `known_hosts` (one verified `IPv4 ssh-ed25519 BASE64` line, no comment).
   Directory 0700, files 0600, no links. The client pins the host, ignores
   user SSH settings and agent keys, and uses batch mode. Protect the Mac's
   local volume and keys accordingly. Upload public keys only.
3. On the new host install a clean, verified Git archive of the **same**
   reviewed revision in root-owned `/opt/spyboxd-transfer`. Keep it outside
   the live app, without .env, app data or secrets. Use Python 3.12 and a
   dedicated read-only-to-receivers `.venv` built with
   `pip install --require-hashes -r requirements.lock`. Set the root-owned
   `deploy/transfer/force-command.sh` executable (0755). Refresh this
   isolated install when the schema/import contract changes.
4. Create two isolated OS users `spyboxd-stage` and `spyboxd-upload`, with
   locked passwords, /bin/sh, no admin/app groups, no writable SSH startup
   files, and separate private (0700) state directories
   `/var/lib/spyboxd-stage` and `/var/lib/spyboxd-upload`, respectively.
   Install [ssh.conf](ssh.conf) as a root-owned sshd drop-in; put each distinct
   verified public key in `/etc/ssh/spyboxd-keys/USERNAME`, root-owned and
   readable, prefixed with `restrict`. Never grant a key to another role.
   Install the stage key first; withhold the upload key until after promotion.
   Check `sshd -t` and `sshd -T -C user=USER,host=localhost,addr=ADDRESS`
   for both identities (ForceCommand, publickey, no forwarding/TTY/RC).
   Verify PAM, group membership and firewalls, keep the admin session open
   when reloading sshd, confirm a second admin connection, and reject shell
   and unrelated commands on both transfer identities. Use per-user storage
   quotas and process/memory limits, and encrypted, access-controlled backups.

## First installation only

1. Confirm production secrets separately. Match production Clerk issuer and
   owner subject IDs explicitly. A development Clerk subject isn't proof of
   production identity: **never** bind an account by username/email alone.
   If a binding needs to change, verify the owner and authorize a separate
   audited mapping, preserving the existing internal user ID and foreign keys.
   Never expose development keys or test auth in production.
2. Run the preflight below from the Mac root with the usual native .env.
   It uses only the loopback `spyboxd` DB and allowlisted catalogue files,
   checks the active reviews, uses a private temporary directory and sends
   nothing. The 2 GiB limit applies to uncompressed content. Confirm free
   space and take a recoverable private backup. A final snapshot requires an
   approved write freeze: pause local workers and edits, confirm no leases
   are in flight, then keep the Mac read-only until cutover or rollback.
   Sequences and filesystem changes are not covered by a PostgreSQL snapshot.

```sh
PYTHONPATH=backend .venv/bin/python -m scripts.stage_hetzner
# Only with explicit private transfer approval and verified SSH configuration:
PYTHONPATH=backend .venv/bin/python -m scripts.stage_hetzner --send --ssh-dir "$SPYBOXD_TRANSFER_SSH"
```

3. Keep the receipt on the Mac. **Disable the stage key**, close all its
   sessions and verify that no process can still write as that user. A sealed
   inbox refuses a second load. Inspect failed or interrupted transfers before
   any manual cleanup. Never use an existing production DB as a target.
   As an operator, move the sealed directory offline into
   `/var/lib/spyboxd-seed/sealed`, owned solely by a separate non-SSH OS
   account `spyboxd_seed`. Reject links, hard links and special files;
   directories 0700, files 0600. No user-controlled directory in its parents.
4. Use PostgreSQL local peer auth for `spyboxd_seed`. Create a matching
   dedicated login (NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT, no other
   memberships) and a **new** database `spyboxd_stage_<16 lowercase hex>`
   owned by it. Deny PUBLIC connections; do not grant any live DB privileges.
   In that staging DB only, as its administrator, explicitly grant
   `GRANT USAGE, CREATE ON SCHEMA public TO spyboxd_seed;` before migrations.
   NOINHERIT does not automatically confer pg_database_owner schema rights.
   As that user, from the isolated install, run the matching Alembic migrations
   on that empty database only, e.g. with the process-scoped URL
   `postgresql+psycopg:///STAGE_NAME?host=/var/run/postgresql`. Then use a
   clean environment with no PG overrides, passing the receipt **from the Mac**
   (not a digest copied from the server). Never run these commands as root.

```sh
PYTHONPATH=backend .venv/bin/python -m scripts.import_staged --receipt "$MAC_RECEIPT"
PYTHONPATH=backend .venv/bin/python -m scripts.import_staged --receipt "$MAC_RECEIPT" --into-empty "$STAGE_NAME"
```

Only table data is accepted. The importer never executes uploaded SQL, disables
triggers, or truncates, drops or replaces live tables. All target tables must be empty
apart from the matching migration revision. The loader keeps foreign keys
enabled, verifies a deterministic checksum and row count per table and
restarts ID sequences transactionally. A failure rolls back. Investigate any
schema or output difference; do not bypass the checks.

## Cutover is a separate operator decision

- Reconcile active profiles, all historical and current watch events, reviews,
  dates, ratings, rewatches, owner relationships, Anime snapshots and catalogue
  pins against source. Retain the validated baseline and protect both copies.
- Only if there is **no** existing production database, as the DB operator
  transfer ownership of the staged schema, its tables/sequences and DB to
  the dedicated unprivileged app role. The seed role must own no unrelated
  objects. Revoke explicit schema privileges from the seed role after the
  ownership handoff, verify the app role can migrate, and disable seed login.
  From a separate maintenance connection rename
  the verified unused staging DB to `spyboxd`; never replace another database.
  Restrict connections to approved roles and local sockets/loopback. Provision
  the separate `"spyboxd-upload"` local peer login without memberships
  or schema CREATE, grant CONNECT, and apply [upload-grants.sql](upload-grants.sql)
  with `psql -X -v ON_ERROR_STOP=1` on this new DB. Never grant that role
  access to account or Anime records. Confirm the grants before enabling its key.
- Copy only the verified catalogue to a new, real
  `/opt/spyboxd/shared/data/catalogue` owned by the runtime user (0700).
  Do not overwrite another catalogue. Keep reviewed-year enforcement on;
  for automatic reviews grant the single RSS unit a narrow writable catalogue
  path only, with separate production secrets and budget approval. No key
  goes in a client bundle. Inspect local /ready, RSS, private routes, Wrapped,
  owner access and first preview on the new host before enabling public access.
- Point only the approved web, www and API records through Cloudflare after
  origin TLS, Full (strict), trusted proxy ranges, private cache bypass and
  firewall checks. No direct public DB, worker, admin or internal app ports.
  Keep the old origin disconnected. Do not reuse retired deployment credentials.
  Confirm the site and API externally, retain the first good backups and test
  recovery. Do not enable a second RSS or Anime worker on the Mac.
- Before accepting writes, rollback can stop staging and resume only the Mac.
  After cutover, preserve new server writes and recover from **server**
  backups or roll back the application release. Do not reseed from the Mac.
  Quarantine migration files until verified, then retire them under the
  operator's retention policy. The one-time key stays disabled.
