"""Where the data came from, and what is missing.

This is the section every other panel's caveat eventually points at. Its job is
to make "why is this empty" answerable without reading the code, so each
function reports what was read, when, by what, and what it could not reach.

Nothing here guesses. A surface that was never read is null, not zero; a
profile Letterboxd reports as larger than our copy is a stated gap rather than
a silently truncated total.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from statistics import median
from typing import Any, Dict, List, Optional, Sequence

from sqlalchemy import case, func
from sqlalchemy.orm import Session, load_only

from services.import_contracts import IMPORTER_VERSION

# The incremental RSS top-up. It is not a read of a profile: it layers the last
# few activity items onto an authoritative full snapshot, writes non-
# authoritative dataset rows carrying only those items, and stamps its own
# importer version. Because it runs on a feed schedule it is almost always the
# newest sync a profile has, so any panel that means "the last authoritative
# read" must exclude it or it reports the top-up's shape as the library's.
INCREMENTAL_SOURCE_KIND = "rss_incremental"

from database.models import (
    LostEntry,
    MemberComment,
    Movie,
    MemberContentLike,
    MovieList,
    MovieListItem,
    Profile,
    ProfileAccessRequest,
    ProfileFeedState,
    ProfileFilm,
    ProfileFollowEdge,
    ProfileSync,
    Review,
    SyncDataset,
    WatchEvent,
    WatchlistItem,
)


# The dataset names an importer writes, in the order a reader cares about them.
SURFACE_ORDER = [
    ("films", "Films"),
    ("diary", "Diary"),
    ("ratings", "Ratings"),
    ("watched", "Watched export"),
    ("watchlist", "Watchlist"),
    ("lists", "Lists"),
    ("list_items", "List entries"),
    ("favorites", "Favorites"),
    ("following", "Following"),
    ("followers", "Followers"),
    ("reviews", "Reviews"),
    ("likes", "Liked films"),
    ("liked_reviews", "Liked reviews"),
    ("liked_lists", "Liked lists"),
    ("comments", "Comments"),
    ("profile", "Profile"),
]


def _aware(value: Optional[datetime]) -> Optional[datetime]:
    """Treat a naive timestamp as UTC — see the note in services/tonight.py."""

    if value is None or value.tzinfo is not None:
        return value
    return value.replace(tzinfo=timezone.utc)


def _latest_imports(
    db: Session, profile_ids: Sequence[int], *, completed_only: bool = True
) -> Dict[int, ProfileSync]:
    """Read one import per profile, without fetching RSS history or large manifests."""
    if not profile_ids:
        return {}
    when = (
        func.coalesce(ProfileSync.completed_at, ProfileSync.started_at)
        if completed_only else ProfileSync.started_at
    )
    candidates = db.query(
        ProfileSync.id,
        func.row_number().over(
            partition_by=ProfileSync.profile_id,
            order_by=(when.desc(), ProfileSync.id.desc()),
        ).label("position"),
    ).filter(
        ProfileSync.profile_id.in_(profile_ids),
        ProfileSync.source_kind != INCREMENTAL_SOURCE_KIND,
    )
    if completed_only:
        candidates = candidates.filter(ProfileSync.status == "completed")
    ranked = candidates.subquery()
    rows = (
        db.query(ProfileSync)
        .options(load_only(
            ProfileSync.profile_id, ProfileSync.started_at, ProfileSync.completed_at,
            ProfileSync.status, ProfileSync.importer_version,
        ))
        .join(ranked, ranked.c.id == ProfileSync.id)
        .filter(ranked.c.position == 1)
        .all()
    )
    return {row.profile_id: row for row in rows}


def _active_counts(db: Session, model, profile_ids: Sequence[int]) -> Dict[int, int]:
    if not profile_ids:
        return {}
    return dict(
        db.query(model.profile_id, func.count(model.id))
        .filter(model.profile_id.in_(profile_ids), model.removed_at.is_(None))
        .group_by(model.profile_id)
        .all()
    )


def build_ledger(db: Session, profiles: Sequence[Profile]) -> Dict[str, Any]:
    """Latest authoritative read per profile and dataset, falling back to RSS."""
    profile_ids = [profile.id for profile in profiles]
    rows: List[Dict[str, Any]] = []
    if profile_ids:
        # The importer writes placeholder rows even for missing/private
        # surfaces. Ignore explicit absence before ranking. Older imports
        # with no source_present flag remain eligible.
        when = func.coalesce(ProfileSync.completed_at, ProfileSync.started_at)
        ranked = (
            db.query(
                SyncDataset.dataset_name,
                SyncDataset.imported_row_count,
                SyncDataset.source_row_count,
                SyncDataset.is_authoritative,
                when.label("read_at"),
                func.row_number().over(
                    partition_by=(ProfileSync.profile_id, SyncDataset.dataset_name),
                    order_by=(SyncDataset.is_authoritative.desc(), when.desc(), ProfileSync.id.desc()),
                ).label("position"),
            )
            .join(ProfileSync, ProfileSync.id == SyncDataset.profile_sync_id)
            .filter(
                ProfileSync.profile_id.in_(profile_ids),
                ProfileSync.status == "completed",
                SyncDataset.metadata_payload["source_present"].as_boolean().is_not(False),
            )
            .subquery()
        )
        # Return one small aggregate per surface, even after years of polling.
        columns = ranked.c
        totals = (
            db.query(
                columns.dataset_name,
                func.count().label("covered"),
                func.sum(columns.imported_row_count).label("imported"),
                func.sum(case((columns.is_authoritative, 1), else_=0)).label("authoritative"),
                func.max(columns.read_at).label("last_run"),
                func.sum(case((
                    columns.is_authoritative & (columns.source_row_count != columns.imported_row_count),
                    1,
                ), else_=0)).label("mismatches"),
            )
            .filter(columns.position == 1)
            .group_by(columns.dataset_name)
            .all()
        )
        by_surface = {row.dataset_name: row for row in totals}
        for name, label in SURFACE_ORDER:
            total = by_surface.get(name)
            covered = total.covered if total else 0
            authoritative = total.authoritative if total else 0
            last_run = _aware(total.last_run) if total else None
            if not covered:
                result = "Never read for any selected profile"
            elif not authoritative:
                result = f"Read for {covered} of {len(profiles)}, none authoritative"
            elif total.mismatches:
                result = f"Source and import counts differ for {total.mismatches} of {covered}"
            else:
                result = f"Complete for {authoritative} of {len(profiles)}"
            rows.append({
                "surface": label,
                "dataset": name,
                "profiles_covered": covered,
                "profiles_selected": len(profiles),
                "rows": total.imported if total else 0,
                "authoritative_profiles": authoritative,
                "count_mismatches": total.mismatches if total else 0,
                "last_run": last_run.isoformat() if last_run else None,
                "result": result,
            })
    return {
        "surfaces": rows,
        "caveat": (
            "Rows sum the latest authoritative read for each profile. RSS contributes only "
            "where a full read is missing. A skipped source retains its previous read. "
            "Last run is the newest contributing read across the selection."
        ),
    }


def build_feeds(db: Session, profiles: Sequence[Profile]) -> Dict[str, Any]:
    """Feed health and backoff.

    When a feed refuses us we slow down rather than retry harder. The wait is
    published because it explains a stale panel better than a spinner does.
    """

    profile_ids = [profile.id for profile in profiles]
    names = {profile.id: profile.username for profile in profiles}
    states = (
        db.query(ProfileFeedState).filter(ProfileFeedState.profile_id.in_(profile_ids)).all()
        if profile_ids
        else []
    )

    entries = []
    overdue_before = datetime.now(timezone.utc) - timedelta(minutes=5)
    for state in states:
        next_poll = _aware(state.next_poll_at)
        last_success = _aware(state.last_success_at)
        if state.requires_full_sync:
            why = {
                "authoritative_baseline_required": "Import films and diary before the first RSS check.",
                "rss_window_no_overlap": "The feed no longer overlaps saved activity. Run a full import.",
            }.get(state.reconciliation_reason, "Run a full import to resume RSS checks.")
            tone = "warn"
        elif state.consecutive_failures:
            why = (
                f"{state.consecutive_failures} consecutive failure"
                f"{'s' if state.consecutive_failures != 1 else ''} — backing off"
            )
            if state.last_http_status and state.last_http_status >= 400:
                why += f" after HTTP {state.last_http_status}"
            tone = "bad"
        elif next_poll is None:
            why = "No next poll scheduled — check the RSS worker"
            tone = "warn"
        elif next_poll < overdue_before:
            why = "Poll overdue by more than five minutes — check whether the RSS worker is running"
            tone = "warn"
        else:
            why = "No recorded feed error — poll scheduled"
            tone = "ok"

        entries.append(
            {
                "username": names.get(state.profile_id, "?"),
                "next_poll_at": next_poll.isoformat() if next_poll else None,
                "last_success_at": last_success.isoformat() if last_success else None,
                "consecutive_failures": state.consecutive_failures,
                "last_http_status": state.last_http_status,
                "requires_full_sync": bool(state.requires_full_sync),
                "why": why,
                "tone": tone,
            }
        )

    entries.sort(key=lambda item: (item["tone"] == "ok", -item["consecutive_failures"], item["username"]))
    watched_ids = {state.profile_id for state in states}
    unwatched = [profile.username for profile in profiles if profile.id not in watched_ids]

    return {
        "feeds": entries,
        "without_feed": unwatched,
        "caveat": (
            f"{len(entries)} of {len(profiles)} selected profiles have an incremental feed. "
            "A successful check covers recent activity only. A full import reconciles history."
        ),
    }


def build_importers(db: Session, profiles: Sequence[Profile]) -> Dict[str, Any]:
    """Profiles last read by an importer older than the current one.

    A full refresh fixes it. Until then the fields that importer never
    collected are marked rather than faked.
    """

    # Full reads only. The RSS top-up carries its own importer version, and
    # since it is always the newest sync a feed-watched profile has, reading
    # the newest row of any kind flagged every healthy profile in the product
    # as "read by an older importer" while its real full sync was current.
    profile_ids = [profile.id for profile in profiles]
    latest = _latest_imports(db, profile_ids)
    attempts = _latest_imports(db, profile_ids, completed_only=False)
    # The importer that ships with this deployment, not the newest version seen
    # in the selection: derived from the selection's own syncs, a set of
    # profiles ALL last read by an old importer reported itself "Up to date".
    current = IMPORTER_VERSION

    entries = []
    for profile in profiles:
        sync = latest.get(profile.id)
        attempt = attempts.get(profile.id)
        failed = attempt is not None and attempt.status == "failed"
        if sync is None:
            entries.append(
                {
                    "username": profile.username,
                    "importer_version": None,
                    "is_current": False,
                    "missing": (
                        "First import failed. No completed import yet."
                        if failed else "No completed import yet"
                    ),
                }
            )
            continue
        is_current = sync.importer_version == current
        if failed:
            status = "Latest import failed. Showing the previous successful import."
        elif attempt is not None and attempt.status == "running":
            status = "Import in progress. Showing the previous successful import."
        elif is_current:
            status = "Up to date"
        else:
            status = "Older importer. A full refresh can add missing fields."
        entries.append(
            {
                "username": profile.username,
                "importer_version": sync.importer_version,
                "is_current": is_current,
                "missing": status,
            }
        )

    entries.sort(key=lambda item: (item["is_current"], item["username"]))

    return {
        "profiles": entries,
        "current_version": current,
        "caveat": (
            f"The current importer is version {current}. Versions describe the latest "
            "successful import. RSS checks have their own version and schedule."
        ),
    }


def build_counts(db: Session, profiles: Sequence[Profile]) -> Dict[str, Any]:
    """Letterboxd's own stated total against ours.

    Where ours is lower we say so. That difference is the single most honest
    number in the product.
    """

    entries = []
    counts = _active_counts(db, ProfileFilm, [profile.id for profile in profiles])
    for profile in profiles:
        ours = counts.get(profile.id, 0)
        theirs = profile.reported_total_films
        entries.append(
            {
                "username": profile.username,
                "theirs": theirs,
                "ours": ours,
                "gap": (theirs - ours) if theirs is not None else None,
            }
        )

    entries.sort(key=lambda item: (item["gap"] is None, -(item["gap"] or 0)))
    measured = [entry for entry in entries if entry["gap"] is not None]
    total_gap = sum(max(entry["gap"] or 0, 0) for entry in measured)

    return {
        "profiles": entries,
        "total_gap": total_gap,
        "caveat": (
            f"{total_gap:,} film{'' if total_gap == 1 else 's'} across the selection that Letterboxd reports and we do not hold. "
            "The totals may have been read at different times. A profile without a stated "
            "total has no measured gap."
            if measured
            else "No profile in this selection has a stated total to compare against yet."
        ),
    }


def build_private(db: Session, profiles: Sequence[Profile]) -> Dict[str, Any]:
    """Surfaces we can tell exist without being able to read them.

    Saying so is better than an empty panel that looks like nothing happened.
    """

    entries = []
    profile_ids = [profile.id for profile in profiles]
    watchlists = _active_counts(db, WatchlistItem, profile_ids)
    lists = _active_counts(db, MovieList, profile_ids)
    reviews = _active_counts(db, Review, profile_ids)
    for profile in profiles:
        hidden: List[str] = []
        for label, reported, counts in (
            ("watchlist entries", profile.reported_watchlist_count, watchlists),
            ("lists", profile.reported_total_lists, lists),
            ("reviews", profile.reported_total_reviews, reviews),
        ):
            actual = counts.get(profile.id, 0)
            if reported is not None and actual < reported:
                hidden.append(f"{reported - actual:,} of {reported:,} {label} missing")
        if hidden:
            entries.append({"username": profile.username, "hidden": hidden})

    return {
        "profiles": entries,
        "caveat": (
            "Counts compare Letterboxd’s last reported totals with active imported records. "
            "Differences can reflect privacy settings, incomplete imports or later changes."
        ),
    }


def build_removed(db: Session, profiles: Sequence[Profile], *, limit: int = 20) -> Dict[str, Any]:
    """Group retained removal markers by profile and record type."""

    profile_ids = [profile.id for profile in profiles]
    names = {profile.id: profile.username for profile in profiles}
    entries: List[Dict[str, Any]] = []

    if profile_ids:
        for model, kind in (
            (ProfileFilm, "film"),
            (WatchlistItem, "watchlist"),
            (Review, "review"),
            (MovieList, "list"),
            (MovieListItem, "list item"),
            (ProfileFollowEdge, "follow"),
            (MemberContentLike, "like"),
            (MemberComment, "comment"),
        ):
            profile_column = MovieList.profile_id if model is MovieListItem else model.profile_id
            query = db.query(profile_column, func.count(model.id), func.max(model.removed_at))
            if model is MovieListItem:
                query = query.select_from(MovieListItem).join(
                    MovieList, MovieList.id == MovieListItem.movie_list_id
                )
            rows = (
                query.filter(profile_column.in_(profile_ids), model.removed_at.isnot(None))
                .group_by(profile_column)
                .all()
            )
            for profile_id, count, last_seen in rows:
                entries.append(
                    {
                        "username": names.get(profile_id, "?"),
                        "kind": kind,
                        "rows": count,
                        "noticed_at": _aware(last_seen).isoformat() if last_seen else None,
                    }
                )

    entries.sort(key=lambda item: (item["noticed_at"] or "", item["rows"]), reverse=True)

    return {
        "removed": entries[:limit],
        "count": len(entries),
        "caveat": (
            "Each row groups records marked as removed for one profile. The date shows "
            "the latest removal in that group. RSS never marks a record as removed."
        ),
    }


def build_request_latency(db: Session, profiles: Sequence[Profile]) -> Dict[str, Any]:
    """How long asking for a profile actually takes, end to end.

    Measured from the moment somebody asked to the moment the profile became
    available, across every request this instance has fulfilled.

    It deliberately does not measure ``profile_syncs``. Those rows time the
    *ingestion* of a bundle the residential runner already produced — seconds,
    for work that took a person hours to get around to — so a panel asking
    "how long does a request take" answered "0s" beside a queue whose real
    answer is days. The wait is dominated by the two things a sync row cannot
    see: waiting for an admin to run the batch, and the scrape itself. Request
    to availability is the only span that contains both.
    """

    del profiles  # Fulfilment latency is a property of the instance, not of a selection.

    rows = (
        db.query(ProfileAccessRequest.requested_at, ProfileAccessRequest.resolved_at)
        .filter(
            ProfileAccessRequest.status == "fulfilled",
            ProfileAccessRequest.resolved_at.isnot(None),
            ProfileAccessRequest.requested_at.isnot(None),
        )
        .order_by(ProfileAccessRequest.resolved_at.desc())
        .limit(30)
        .all()
    )

    durations = sorted(
        (resolved - requested).total_seconds()
        for requested, resolved in rows
        if resolved and requested and resolved >= requested
    )

    if not durations:
        return {
            "runs": 0,
            "median_seconds": None,
            "worst_seconds": None,
            "caveat": (
                "No request has been fulfilled yet, so there is nothing to measure. An estimate "
                "would be a promise rather than a figure."
            ),
        }

    return {
        "runs": len(durations),
        "median_seconds": round(median(durations)),
        "worst_seconds": round(durations[-1]),
        "caveat": (
            f"Measured across the last {len(durations)} fulfilled "
            f"{'request' if len(durations) == 1 else 'requests'}, from asking to available. "
            "A full read runs on a residential machine somebody has to start, so the wait is "
            "mostly queue rather than compute — which is why this is measured rather than "
            "promised."
        ),
    }


def build_lost_and_found(db: Session, profiles: Sequence[Profile]) -> Dict[str, Any]:
    """Deleted history we still hold, from official exports only."""

    profile_ids = [profile.id for profile in profiles]
    names = {profile.id: profile.username for profile in profiles}

    rows = (
        db.query(
            LostEntry.profile_id,
            LostEntry.entry_type,
            LostEntry.lost_kind,
            func.count(LostEntry.id),
            func.min(LostEntry.entry_date),
        )
        .filter(LostEntry.profile_id.in_(profile_ids))
        .group_by(LostEntry.profile_id, LostEntry.entry_type, LostEntry.lost_kind)
        .all()
        if profile_ids
        else []
    )

    grouped: Dict[str, Dict[str, Any]] = {}
    for profile_id, entry_type, lost_kind, count, oldest in rows:
        entry = grouped.setdefault(
            f"{entry_type}:{lost_kind}",
            {"entry_type": entry_type, "lost_kind": lost_kind, "rows": 0, "oldest": None, "profiles": []},
        )
        entry["rows"] += count
        entry["profiles"].append(names.get(profile_id, "?"))
        if oldest and (entry["oldest"] is None or oldest.isoformat() < entry["oldest"]):
            entry["oldest"] = oldest.isoformat()

    entries = sorted(grouped.values(), key=lambda item: -item["rows"])
    with_exports = sorted({names.get(profile_id, "?") for profile_id, *_ in rows})

    return {
        "entries": entries,
        "profiles_with_exports": with_exports,
        "profiles_selected": len(profiles),
        "caveat": (
            f"Held for {len(with_exports)} of {len(profiles)} selected profiles. This is the only "
            "part of the product that can show somebody their own deleted past, and it exists "
            "solely because they handed over an export."
        ),
    }


def build_lost_list_films(db: Session, profiles: Sequence[Profile], *, limit: int = 12) -> Dict[str, Any]:
    """Films from lists that no longer exist.

    A list was deleted, but we still hold what was in it — often the most
    considered version of somebody's taste, thrown away in a tidy-up.
    """

    profile_ids = [profile.id for profile in profiles]
    if not profile_ids:
        return {"films": [], "count": 0, "caveat": "No profiles selected."}

    rows = (
        # The film is joined, not lazy-loaded. Reading `item.movie` per row
        # issued one query per film in every deleted list — a 300-item list
        # cost 300 round trips to render twelve posters.
        db.query(
            MovieListItem, MovieList, Profile.username, Movie, func.count().over().label("total")
        )
        .join(MovieList, MovieList.id == MovieListItem.movie_list_id)
        .join(Profile, Profile.id == MovieList.profile_id)
        .outerjoin(Movie, Movie.id == MovieListItem.movie_id)
        .filter(
            MovieList.profile_id.in_(profile_ids),
            MovieList.removed_at.isnot(None),
            MovieListItem.removed_at.is_(None),
        )
        .order_by(MovieList.removed_at.desc(), MovieList.id, MovieListItem.position)
        .limit(limit)
        .all()
    )

    films = []
    total = rows[0].total if rows else 0
    for item, movie_list, username, movie, _ in rows:
        films.append(
            {
                "title": movie.title if movie else "Unknown film",
                "year": movie.release_year if movie else None,
                "poster_url": movie.poster_url if movie else None,
                "list_name": movie_list.name,
                "username": username,
                "position": item.position,
                "removed_at": _aware(movie_list.removed_at).isoformat() if movie_list.removed_at else None,
            }
        )

    return {
        "films": films,
        "count": total,
        "caveat": (
            f"Showing {len(films)} of {total} entries from the last known versions of removed lists."
            if films
            else "No retained entries from removed lists in this selection."
        ),
    }


def build_removed_summary(db: Session, profiles: Sequence[Profile]) -> Dict[str, Any]:
    """Small helper used by the Overview strip: how much has gone missing."""

    detail = build_removed(db, profiles, limit=5)
    return {"count": detail["count"], "recent": detail["removed"], "caveat": detail["caveat"]}


def build_watch_event_freshness(db: Session, profiles: Sequence[Profile]) -> Dict[str, Any]:
    """When each profile was last read, and how much came back."""

    now = datetime.now(timezone.utc)
    profile_ids = [profile.id for profile in profiles]
    latest = _latest_imports(db, profile_ids)
    event_counts = dict(
        db.query(WatchEvent.profile_id, func.count(WatchEvent.id))
        .filter(WatchEvent.profile_id.in_(profile_ids), WatchEvent.superseded_at.is_(None))
        .group_by(WatchEvent.profile_id)
        .all()
    ) if profile_ids else {}

    entries = []
    for profile in profiles:
        sync = latest.get(profile.id)
        when: Optional[datetime] = _aware(
            (sync.completed_at or sync.started_at) if sync else profile.last_scraped_at
        )
        events = event_counts.get(profile.id, 0)
        entries.append(
            {
                "username": profile.username,
                "last_read_at": when.isoformat() if when else None,
                "hours_ago": round((now - when).total_seconds() / 3600, 1) if when else None,
                "watch_events": events,
                # Letterboxd's own header figure, and null when the header has
                # never been read. The panel used to source this from the
                # tracked-profile list instead, which does not cover every
                # profile on screen, so a profile missing from that list
                # rendered a confident "0" beside its 299 watches.
                "films_held": profile.reported_total_films,
            }
        )

    entries.sort(key=lambda item: (item["hours_ago"] is None, item["hours_ago"] or 0))
    unread = sum(1 for entry in entries if entry["films_held"] is None)
    return {
        "profiles": entries,
        "caveat": (
            "Last import shows the latest successful profile import or the prior scrape date. "
            "Watches include later RSS updates. Feed checks are shown in Refreshes."
            + (
                f" Letterboxd totals are unavailable for {unread} of these profiles. "
                "An unread profile header holds no number rather than a zero."
                if unread
                else ""
            )
        ),
    }
