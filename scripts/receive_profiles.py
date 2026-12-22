"""Receive a single newly collected public profile over a forced SSH command.

This entry point never accepts a database URL, a filesystem path, SQL or a
command from the client. A previous transfer is only a disposable byte cache.
"""
from __future__ import annotations

import contextlib
import fcntl
import os
from pathlib import Path
import signal
import sys
import tempfile
from datetime import datetime, timedelta, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from scripts.profile_delivery import (
    PROFILE, Conflict, DeliveryError, changed_files, copy_checked, inventory, line, read_line, receipt_digest,
)

CACHE = Path("/var/lib/spyboxd-upload")
MAX_RUNTIME = 3600
FULL_INTERVAL = timedelta(days=1)


def _profile(db, name, *, lock=False):
    from database.models import Profile
    from services.profile_ingestion_lock import lock_profile_ingestion

    query = db.query(Profile).filter(func.lower(Profile.username) == name.casefold())
    row = query.one_or_none()
    if row is not None and lock:
        lock_profile_ingestion(db, row.id)
        row = query.populate_existing().with_for_update().one_or_none()
    if not (row and row.is_active and row.scraping_status == "completed"
            and row.letterboxd_person_id and row.last_profile_sync_id):
        raise Conflict("An existing active profile with a verified baseline is required.")
    return row


def _version(row):
    return [row.id, row.last_profile_sync_id, row.letterboxd_person_id, row.username]


def _due(db, profile_id, current):
    from database.models import ProfileFeedState, ProfileSync
    from services.import_contracts import IMPORTER_VERSION

    baseline = (db.query(ProfileSync).filter_by(profile_id=profile_id, status="completed")
                .filter(ProfileSync.source_kind != "rss_incremental")
                .order_by(ProfileSync.completed_at.desc().nullslast(), ProfileSync.id.desc()).first())
    if not baseline or baseline.source_kind != "full_html_upload" or not baseline.completed_at:
        raise Conflict("An existing residential baseline is required.")
    feed = db.get(ProfileFeedState, profile_id)
    if (feed and feed.requires_full_sync) or baseline.importer_version != IMPORTER_VERSION:
        return True
    checked = baseline.completed_at
    if current.is_dir() and not current.is_symlink():
        # A semantically unchanged capture has no new database row. The
        # private cache directory was created here, not dated by the client.
        checked = max(checked, datetime.fromtimestamp(current.stat().st_mtime, timezone.utc))
    now = datetime.now(timezone.utc)
    return not now - FULL_INTERVAL < checked <= now


def _load(root, name, started):
    from services.profile_loader import V3_SCRAPE_REQUIRED_DATASETS, load_profile_data, validate_import_bundle
    from services.profile_username import canonical_profile_username

    loaded = load_profile_data(str(root), name)
    validate_import_bundle(loaded, require_full_manifest=True)
    manifest = loaded.manifest
    if manifest.get("schema_version") != 3 or loaded.source_kind != "full_html_upload":
        raise DeliveryError("Only current residential captures are supported.")
    if canonical_profile_username(loaded.profile_info.get("Username")).casefold() != name.casefold():
        raise DeliveryError("Unexpected source identity.")
    completed = set(manifest["completed_datasets"])
    unavailable = set(manifest.get("unavailable_datasets", {}))
    expected = V3_SCRAPE_REQUIRED_DATASETS | {"liked_reviews", "liked_lists"}
    requested = set(manifest["requested_datasets"])
    if (loaded.source_files["profile.csv"]["row_count"] != 1
            or not expected <= requested or requested != completed | unavailable
            or requested - expected - {"tags"} or "ratings.csv" not in loaded.source_files
            or not {"Name", "Year", "Rating"} <= set(loaded.ratings.columns)
            or not {"Name", "Watched Date", "Rating", "Is_Rewatch", "Diary_Entry_ID"} <= set(loaded.diary.columns)
            or not {"Title", "Rating", "Film_ID", "Is_Liked"} <= set(loaded.all_films.columns)):
        raise DeliveryError("Incomplete residential capture.")
    for frame in (loaded.diary, loaded.all_films, loaded.reviews):
        if ("Tags" in frame.columns) == ("tags" in unavailable):
            raise DeliveryError("Tag coverage does not match the capture.")
    for dataset, frame in (("liked_reviews", loaded.liked_reviews), ("liked_lists", loaded.liked_lists)):
        present = "likes/" + dataset.removeprefix("liked_") + ".csv" in loaded.source_files
        if ((dataset in completed) != present
                or (present and manifest["counts"].get(dataset) != len(frame))
                or (not present and dataset not in unavailable)):
            raise DeliveryError("Incomplete liked content.")
    timestamp = datetime.fromisoformat(manifest["completed_at"])
    skew = timedelta(minutes=2)
    if (timestamp.tzinfo is None or timestamp < started - skew
            or timestamp > datetime.now(timezone.utc) + skew):
        raise DeliveryError("Stale capture or clock mismatch.")
    return loaded, timestamp


def _apply(db, name, version, root, index, started, apply):
    from database import AnalyticsRepository
    from database.models import ProfileFeedState, ProfileSync
    from services.import_contracts import IMPORTER_VERSION
    from services.ingestion import unified_data_loader, validate_profile_identity_binding
    from services.profile_changes import capture_profile_state

    loaded, captured = _load(root, name, started)
    if set(loaded.source_files) != set(index):
        raise DeliveryError("Source files were ignored by the current loader.")
    profile = _profile(db, name, lock=True)
    if _version(profile) != version:
        raise Conflict("Profile changed during capture. Run a fresh sync.")
    if str(loaded.profile_info.get("Person_ID")) != str(profile.letterboxd_person_id):
        raise Conflict("Member identity mismatch.")
    validate_profile_identity_binding(loaded, profile, db)
    current = db.get(ProfileSync, profile.last_profile_sync_id)
    if (not current or current.profile_id != profile.id or current.status != "completed"
            or not current.completed_at):
        raise DeliveryError("No current completed baseline.")
    previous = current.manifest or {}
    prior_files = {f["name"]: f["sha256"] for f in previous.get("files", []) if f["name"] != "manifest.json"}
    next_files = {name: info[1] for name, info in index.items() if name != "manifest.json"}

    def coverage(manifest):
        return {key: manifest.get(key) for key in ("schema_version", "completed_datasets", "requested_datasets",
                                                   "unavailable_datasets", "counts")}

    feed = db.get(ProfileFeedState, profile.id)
    if (not (feed and feed.requires_full_sync)
            and current.source_kind == "full_html_upload" and current.importer_version == IMPORTER_VERSION
            and (current.source_fingerprint == loaded.source_fingerprint
                 or (prior_files == next_files and coverage(previous) == coverage(loaded.manifest)))):
        return "unchanged"
    if captured <= current.completed_at:
        raise Conflict("Source predates the current server state.")
    if db.query(ProfileSync.id).filter_by(
        profile_id=profile.id, status="completed", source_fingerprint=loaded.source_fingerprint,
    ).first():
        raise Conflict("This capture was already superseded.")
    if not apply:
        return "would-update"
    before = capture_profile_state(db, profile.id)
    # The standard loader commits its own Session. Bind it to a savepoint so
    # a failed safety check can still roll back every side effect, including
    # sync history, feed state and dashboard cache.
    with Session(bind=db.connection(), join_transaction_mode="create_savepoint",
                 autoflush=False, expire_on_commit=False) as inner:
        unified_data_loader(loaded, profile.id, inner)
        inner.expire_all()
        after = capture_profile_state(inner, profile.id)
        for surface in ("films", "diary"):
            if before[surface].keys() - after[surface].keys():
                raise Conflict("Removal of watched films or diary entries needs review.")
        if len(after["reviews"]) < len(before["reviews"]):
            raise Conflict("Missing previously imported reviews need review.")
        if current.source_kind == "rss_incremental" and any(
            movie["rating"] is not None and after["films"][key]["rating"] is None
            for key, movie in before["films"].items()
        ):
            raise Conflict("Missing existing ratings after RSS need review.")
        for key, event in before["diary"].items():
            updated = after["diary"][key]
            if event["movie_id"] != updated["movie_id"]:
                raise Conflict("Reassigning an existing diary entry needs review.")
            if current.source_kind == "rss_incremental" and any(
                updated[field] != event[field] for field in ("watched_date", "rating", "is_rewatch")
            ):
                raise Conflict("Conflicting diary edits after RSS need review.")
        if len(after["diary"]) != len(loaded.diary):
            raise DeliveryError("Diary did not reconcile.")
        AnalyticsRepository(inner).refresh_dashboard_analytics_snapshot()
    db.commit()
    return "updated"


def receive(reader, writer, factory, cache: Path):
    """Keep the per-profile file lock, but no DB connection, during the scrape."""
    header = read_line(reader)
    name = header.get("profile")
    if (header.keys() != {"profile", "apply", "protocol", "due"} or header.get("protocol") != "spyboxd-v1"
            or type(header["due"]) is not bool
            or type(header["apply"]) is not bool or not isinstance(name, str) or not PROFILE.fullmatch(name)):
        raise DeliveryError("Invalid request.")
    if (cache.resolve() != cache or not cache.is_dir() or cache.stat().st_uid != os.geteuid()
            or cache.stat().st_mode & 0o077):
        raise DeliveryError("Private cache directory required.")
    with factory() as db:
        version = _version(_profile(db, name))
        current = cache / str(version[0])
        if not _due(db, version[0], current) and header["due"]:
            writer.write(line({"protocol": "spyboxd-v1", "status": "not-due"}))
            writer.flush()
            return
    with os.fdopen(os.open(cache / f"{version[0]}.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600), "r+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if current.is_symlink():
            raise DeliveryError("Invalid cache.")
        cached = inventory(current) if current.exists() else {}
        started = datetime.now(timezone.utc)
        writer.write(line({"protocol": "spyboxd-v1", "ready": True, "cached": cached}))
        writer.flush()
        index = read_line(reader)
        changed = changed_files(index, cached)
        with tempfile.TemporaryDirectory(dir=cache) as work:
            root = Path(work) / "incoming"
            root.mkdir(mode=0o700)
            for name_in_bundle in sorted(index):
                dest = root / name_in_bundle
                dest.parent.mkdir(mode=0o700, exist_ok=True)
                with dest.open("xb") as out:
                    if name_in_bundle in changed:
                        copy_checked(reader, out, index[name_in_bundle])
                    else:
                        with (current / name_in_bundle).open("rb") as source:
                            copy_checked(source, out, index[name_in_bundle])
            if reader.read(1):
                raise DeliveryError("Unexpected trailing bytes.")
            if inventory(root) != index:
                raise DeliveryError("Reassembly mismatch.")
            with factory() as db:
                status = _apply(db, name, version, root, index, started, header["apply"])
            if header["apply"]:
                if current.exists():
                    current.rename(Path(work) / "old")
                root.rename(current)
            writer.write(line({"status": status, "files_sent": len(changed),
                               "digest": receipt_digest(index)}))
            writer.flush()


def main() -> int:
    os.umask(0o077)
    signal.alarm(MAX_RUNTIME)
    writer = sys.stdout.buffer
    try:
        # Never intermix loader diagnostics, token values or user content with the wire protocol.
        with open(os.devnull, "w") as quiet, contextlib.redirect_stdout(quiet), contextlib.redirect_stderr(quiet):
            if os.environ.get("SSH_ORIGINAL_COMMAND") != "spyboxd-profile-v1":
                raise DeliveryError("Wrong SSH command.")
            if os.environ.get("DATABASE_URL") != "postgresql+psycopg:///spyboxd?host=/var/run/postgresql":
                raise DeliveryError("The receiver requires its own peer-authenticated PostgreSQL account.")
            from database.connection import SessionLocal
            from sqlalchemy import text
            with SessionLocal() as db:
                # This account is not the app, deploy, admin or staging role.
                limited = db.execute(text("""
                    SELECT current_user = 'spyboxd-upload' AND current_database() = 'spyboxd'
                    AND inet_server_addr() IS NULL AND NOT (rolsuper OR rolcreatedb OR rolcreaterole OR rolbypassrls)
                    AND NOT has_schema_privilege('public', 'CREATE')
                    AND NOT EXISTS (
                      SELECT 1 FROM pg_tables WHERE schemaname = 'public'
                      AND tablename IN ('app_users','personal_anime_imports','personal_anime_syncs',
                                        'user_tracked_profiles','profile_access_requests','anime_metadata_publications')
                      AND has_table_privilege('public.' || quote_ident(tablename),
                                              'SELECT,INSERT,UPDATE,DELETE,TRUNCATE')
                    ) FROM pg_roles WHERE rolname = current_user
                """)).scalar_one()
                if not limited:
                    raise DeliveryError("Incorrect database privileges.")
            receive(sys.stdin.buffer, writer, SessionLocal, CACHE)
    except Exception as exc:
        writer.write(line({"error": "conflict" if isinstance(exc, Conflict) else "rejected"}))
        writer.flush()
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
