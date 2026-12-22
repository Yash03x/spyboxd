"""Data-only format for a first Spyboxd installation, never a live restore."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import stat

from scripts.profile_delivery import DIGEST, DeliveryError, line

# Explicit dependency order. profiles.last_profile_sync_id is fixed up after
# profile_syncs. Fail closed if a migration adds a table not yet considered.
TABLES = (
    "alembic_version", "app_users", "profiles", "profile_syncs", "sync_datasets",
    "movies", "movie_enrichments", "movie_watch_providers", "ratings", "profile_films",
    "watch_events", "reviews", "watchlist_items", "movie_lists", "movie_list_items",
    "profile_favorite_movies", "profile_source_activities", "profile_follow_edges",
    "profile_data_changes", "profile_feed_states", "profile_access_requests",
    "user_tracked_profiles", "lost_entries", "member_comments", "member_content_likes",
    "anime", "profile_anime", "personal_anime_imports", "personal_anime_syncs",
    "anime_metadata_cache", "anime_metadata_publications", "scraping_jobs", "system_metrics",
)
TABLE_FILES = {name + ".copy" for name in TABLES}
REVIEW = re.compile(
    r"(?:reviewed-(?:themes|pairs-[0-9]{4})\.(?:json|sha256)|automatic-pairs\.json"
    r"|wrapped-[0-9]{4}(?:\.active|-[A-Za-z0-9][A-Za-z0-9-]{0,47}\.json))"
)
REQUIRED = {"reviewed-themes.json", "reviewed-themes.sha256"}
BUDGET = 2 * 1024**3
MAX_CATALOGUE_FILE = 128 * 1024**2
FORMAT = "spyboxd-stage-v1"


def private_directory(path: Path) -> None:
    if (path.resolve() != path or not path.is_dir() or path.stat().st_uid != os.geteuid()
            or path.stat().st_mode & 0o077):
        raise DeliveryError("Private unlinked staging directory required.")


def asset(root: Path, name: str) -> Path:
    if name in TABLE_FILES:
        return root / name
    if REVIEW.fullmatch(name):
        return root / "catalogue" / name
    raise DeliveryError("Unexpected migration file.")


def check(header: dict) -> str:
    if (header.keys() != {"format", "schema", "files", "sequences"}
            or header["format"] != FORMAT or not isinstance(header["schema"], str)
            or not DIGEST.fullmatch(header["schema"]) or not isinstance(header["sequences"], dict)
            or not header["sequences"].keys() <= set(TABLES)):
        raise DeliveryError("Invalid migration format.")
    for state in header["sequences"].values():
        if (not isinstance(state, list) or len(state) != 2 or type(state[0]) is not int
                or not 1 <= state[0] < 2**63 or type(state[1]) is not bool):
            raise DeliveryError("Invalid ID sequence.")
    files = header["files"]
    if not isinstance(files, dict) or not (TABLE_FILES | REQUIRED) <= files.keys():
        raise DeliveryError("Missing staging data.")
    total = 0
    for name, info in files.items():
        table = name in TABLE_FILES
        if not table and not REVIEW.fullmatch(name):
            raise DeliveryError("Unexpected migration file.")
        if (not isinstance(info, list) or len(info) != 3 or type(info[0]) is not int
                or type(info[2]) is not int or not isinstance(info[1], str)
                or not DIGEST.fullmatch(info[1]) or not 0 <= info[0] <= BUDGET
                or not 0 <= info[2] <= info[0]
                or (not table and (info[2] or not 0 < info[0] <= MAX_CATALOGUE_FILE))):
            raise DeliveryError("Invalid staging file description.")
        total += info[0]
    if total > BUDGET or any(not files[n + ".copy"][2] for n in
                             ("alembic_version", "profiles", "movies", "watch_events", "profile_syncs")):
        raise DeliveryError("Staging database is incomplete or too large.")
    return hashlib.sha256(line(header)).hexdigest()


def inspect_file(path: Path, *, table=False) -> list:
    status = path.lstat()
    limit = BUDGET if table else MAX_CATALOGUE_FILE
    if not stat.S_ISREG(status.st_mode) or status.st_nlink != 1 or status.st_size > limit:
        raise DeliveryError("Expected bounded, regular, unlinked file.")
    with path.open("rb") as source:
        digest, rows = hashlib.sha256(), 0
        while chunk := source.read(1024**2):
            digest.update(chunk)
            if table:
                rows += chunk.count(b"\n")
        return [status.st_size, digest.hexdigest(), rows]


def verify_catalogue(directory: Path) -> None:
    """Check not only transport hashes but the app's active edition and pins."""
    from services.automatic_pair_store import read
    from services.catalogue_checkpoint import _load, active_reference, rules_for
    from services.content_traits import read_catalogue
    from services.wrapped_pairs import read_register

    names = {path.name for path in directory.iterdir()}
    if not REQUIRED <= names or any(not REVIEW.fullmatch(name) for name in names):
        raise DeliveryError("Incomplete catalogue.")
    if read_catalogue(directory / "reviewed-themes.json")[1] != "pinned":
        raise DeliveryError("Missing or invalid theme register.")
    read(directory)
    years = {int(match[1]) for name in names
             if (match := re.match(r"(?:reviewed-pairs-|wrapped-)([0-9]{4})", name))}
    if not years:
        raise DeliveryError("Missing reviewed Wrapped edition.")
    for year in years:
        register = read_register(directory, year)
        ref = active_reference(directory, year)
        if ref is None or register is None:
            raise DeliveryError("Missing active review reference.")
        _, digest, file = ref
        _, rules = _load(file, year, digest, file.stat().st_mtime_ns)
        if rules != rules_for(register):
            raise DeliveryError("Review rules differ from active edition.")
