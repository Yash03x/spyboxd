"""What to actually watch, and where a film can be watched right now.

The one section with a deadline in it. Two things it refuses to do: invent an
expiry date the provider feed never publishes, and rank a list by progress it
cannot see because the list is not public.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Sequence

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from database.models import (
    Movie,
    MovieList,
    MovieListItem,
    MovieWatchProvider,
    Profile,
    ProfileFilm,
    WatchEvent,
    WatchlistItem,
)
from services.insights import (
    _availability_health,
    _merge_provider_availability,
    _provider_payloads,
    _providers_from_cached_tmdb,
    _raw_watch_provider_results,
)


# A five-star rating from one person that nobody else has logged is the
# strongest recommendation the data holds.
BLIND_SPOT_RATING = 4.5


def _seen_pairs(profile_ids: Sequence[int]):
    """One selected viewer per film, whether present in state, the diary or both."""
    current = select(ProfileFilm.movie_id, ProfileFilm.profile_id).where(
        ProfileFilm.profile_id.in_(profile_ids), ProfileFilm.removed_at.is_(None),
    )
    diary = select(WatchEvent.movie_id, WatchEvent.profile_id).where(
        WatchEvent.profile_id.in_(profile_ids), WatchEvent.superseded_at.is_(None),
    )
    return current.union(diary).subquery()


def build_blind_spot_favourites(
    db: Session, profiles: Sequence[Profile], *, limit: int = 12
) -> Dict[str, Any]:
    """Top-rated by one person, unlogged by everybody else in the room."""

    profile_ids = list({profile.id for profile in profiles})
    if len(profile_ids) < 2:
        return {
            "films": [],
            "count": 0,
            "caveat": "Needs at least two profiles: a blind spot is somebody else not having seen it.",
        }

    seen = _seen_pairs(profile_ids)
    solo = select(seen.c.movie_id).group_by(seen.c.movie_id).having(func.count() == 1)
    rows = (
        db.query(Movie.title, Movie.release_year, Movie.poster_url, Movie.letterboxd_url,
                 Profile.username, ProfileFilm.rating, func.count().over().label("total"))
        .select_from(ProfileFilm)
        .join(Movie, Movie.id == ProfileFilm.movie_id)
        .join(Profile, Profile.id == ProfileFilm.profile_id)
        .filter(
            ProfileFilm.profile_id.in_(profile_ids), ProfileFilm.removed_at.is_(None),
            ProfileFilm.rating >= BLIND_SPOT_RATING, ProfileFilm.movie_id.in_(solo),
        )
        .order_by(ProfileFilm.rating.desc(), Movie.title, Movie.id)
        .limit(limit)
        .all()
    )
    count = rows[0].total if rows else 0
    films = [
        {
            "title": row.title, "year": row.release_year, "poster_url": row.poster_url,
            "letterboxd_url": row.letterboxd_url, "username": row.username,
            "rating": row.rating, "unseen_by": len(profile_ids) - 1,
        }
        for row in rows
    ]

    return {
        "films": films,
        "count": count,
        "caveat": (
            f"{count} films rated {BLIND_SPOT_RATING} or higher by exactly one of the "
            f"{len(profile_ids)} selected profiles and logged by none of the others. An unrated "
            "film cannot qualify, however much somebody liked it."
        ),
    }


def build_list_progress(
    db: Session, profiles: Sequence[Profile], *, limit: int = 12
) -> Dict[str, Any]:
    """How far the group has got through each list it can see.

    Any watch by any selected profile counts. The interesting number is not the
    percentage but how many people it took to get there.
    """

    profile_ids = [profile.id for profile in profiles]
    if not profile_ids:
        return {"lists": [], "caveat": "No profiles selected."}

    seen = _seen_pairs(profile_ids)
    # A public list item can have several viewers. Keep the numerator and
    # denominator at the film grain, and count contributors separately.
    rows = (
        db.query(
            MovieList.name,
            func.count(MovieListItem.movie_id.distinct()).label("total"),
            func.count(seen.c.movie_id.distinct()).label("seen"),
            func.count(seen.c.profile_id.distinct()).label("contributors"),
        )
        .select_from(MovieList)
        .join(MovieListItem, MovieListItem.movie_list_id == MovieList.id)
        .outerjoin(seen, seen.c.movie_id == MovieListItem.movie_id)
        .filter(
            MovieList.profile_id.in_(profile_ids),
            MovieList.is_public.is_(True),
            MovieList.removed_at.is_(None),
            MovieListItem.removed_at.is_(None),
        )
        .group_by(MovieList.id, MovieList.name)
        .order_by(MovieList.id)
    )
    lists = [
        {
            "name": row.name, "total": row.total, "seen": row.seen,
            "share": round(row.seen / row.total, 4), "contributors": row.contributors,
        }
        for row in rows
    ]
    lists.sort(key=lambda item: (-item["seen"] / item["total"], -item["total"]))

    return {
        "lists": lists[:limit],
        "count": len(lists),
        "caveat": (
            f"{len(lists)} public {'list belongs' if len(lists) == 1 else 'lists belong'} to this "
            "selection. A private list is not counted at all — including one an account export "
            "brought in — so an absent list is not a list nobody has started."
        ),
    }


def build_list_only_films(
    db: Session, profiles: Sequence[Profile], *, limit: int = 12, min_lists: int = 2
) -> Dict[str, Any]:
    """Films on several lists the group follows that nobody has watched.

    Canonical blind spots rather than obscure ones.
    """

    profile_ids = [profile.id for profile in profiles]
    if not profile_ids:
        return {"films": [], "count": 0, "caveat": "No profiles selected."}

    seen = _seen_pairs(profile_ids)
    queued = {
        movie_id
        for (movie_id,) in db.query(WatchlistItem.movie_id)
        .filter(WatchlistItem.profile_id.in_(profile_ids), WatchlistItem.removed_at.is_(None))
        .all()
    }

    rows = (
        db.query(MovieListItem.movie_id, Movie, func.count(MovieListItem.id))
        .join(Movie, Movie.id == MovieListItem.movie_id)
        .join(MovieList, MovieList.id == MovieListItem.movie_list_id)
        .filter(
            # Same scope as the panels above it: the selection's own public
            # lists. A blind spot drawn from a stranger's list is not one.
            MovieList.profile_id.in_(profile_ids),
            MovieList.is_public.is_(True),
            MovieListItem.removed_at.is_(None),
            MovieList.removed_at.is_(None),
            ~MovieListItem.movie_id.in_(select(seen.c.movie_id)),
        )
        .group_by(MovieListItem.movie_id, Movie.id)
        .having(func.count(MovieListItem.id) >= min_lists)
        .order_by(func.count(MovieListItem.id).desc(), Movie.title, Movie.id)
        .all()
    )

    films = [
        {
            "title": movie.title,
            "year": movie.release_year,
            "poster_url": movie.poster_url,
            "letterboxd_url": movie.letterboxd_url,
            "lists": lists,
            "queued": movie_id in queued,
        }
        for movie_id, movie, lists in rows
    ]

    return {
        "films": films[:limit],
        "count": len(films),
        "caveat": (
            f"On {min_lists} or more of the selection's own public lists and logged by nobody in "
            "it. A film on one list is not yet a canonical blind spot, so it is left out."
        ),
    }


def build_list_cadence(db: Session, profiles: Sequence[Profile]) -> Dict[str, Any]:
    """Age of the latest observed source edit for each selected profile."""

    profile_ids = [profile.id for profile in profiles]
    today = datetime.now(timezone.utc).date()
    if not profile_ids:
        return {"profiles": [], "caveat": "No profiles selected."}

    # Split by visibility rather than counted flat. Curating is curating
    # whether or not the list is published, so a private list still belongs in
    # this panel -- but every other list panel on the tab can only see the
    # public ones, and a bare total here read as a contradiction of them.
    rows = (
        db.query(
            MovieList.profile_id,
            func.count(MovieList.id),
            func.sum(case((MovieList.is_public.is_(True), 1), else_=0)),
            # updated_at is the local write time and may advance on every
            # import. A future source date must not mask an older valid edit.
            func.max(case((MovieList.updated_date <= today, MovieList.updated_date))),
        )
        .filter(MovieList.profile_id.in_(profile_ids), MovieList.removed_at.is_(None))
        .group_by(MovieList.profile_id)
        .all()
    )

    by_profile = {
        profile_id: (count, int(public or 0), last)
        for profile_id, count, public, last in rows
    }

    entries = []
    private_total = 0
    for profile in profiles:
        count, public, last = by_profile.get(profile.id, (0, 0, None))
        private_total += count - public
        days = (today - last).days if last else None
        if count == 0:
            read = "No lists observed"
        elif days is None:
            read = "No valid edit date"
        elif days <= 30:
            read = "Edited within 30 days"
        elif days <= 180:
            read = "Edited 31–180 days ago"
        else:
            read = "Edited over 180 days ago"
        entries.append(
            {
                "username": profile.username,
                "lists": count,
                "public_lists": public,
                "last_edit_days": days,
                "read": read,
            }
        )

    entries.sort(key=lambda item: (item["last_edit_days"] is None, item["last_edit_days"] or 0))

    return {
        "profiles": entries,
        "private_lists": private_total,
        "caveat": (
            "Days since the latest edit recorded by the source, measured through today in UTC. "
            "Missing and future dates are excluded. A newer edit may still be awaiting import."
            + (
                f" Private lists ({private_total}) appear in no other panel on this tab."
                if private_total
                else ""
            )
        ),
    }


def build_availability(db: Session, profiles: Sequence[Profile], *, region: str = "IN") -> Dict[str, Any]:
    """Where a queued film can be streamed, and how fresh that reading is.

    Deliberately not a countdown. The provider feed publishes which services
    carry a film today and nothing about when that stops being true, so a
    "days left" figure would be a guess wearing a number's clothes.
    """

    profile_ids = [profile.id for profile in profiles]
    if not profile_ids:
        return {"films": [], "region": region, "region_read": False, "regions": [], "caveat": "No profiles selected."}

    queued = (
        db.query(WatchlistItem.movie_id, Movie, Profile.username)
        .join(Movie, Movie.id == WatchlistItem.movie_id)
        .join(Profile, Profile.id == WatchlistItem.profile_id)
        .filter(WatchlistItem.profile_id.in_(profile_ids), WatchlistItem.removed_at.is_(None))
        .all()
    )

    wanted_by: Dict[int, Dict[str, Any]] = {}
    for movie_id, movie, username in queued:
        entry = wanted_by.setdefault(movie_id, {"movie": movie, "usernames": []})
        entry["usernames"].append(username)

    providers = (
        db.query(MovieWatchProvider)
        .filter(
            MovieWatchProvider.movie_id.in_(list(wanted_by)),
        )
        .all()
        if wanted_by
        else []
    )

    by_movie: Dict[int, List[MovieWatchProvider]] = defaultdict(list)
    for provider in providers:
        by_movie[provider.movie_id].append(provider)

    payloads = dict(_provider_payloads(db, list(wanted_by)))
    region_health: Dict[str, Dict[int, Dict[str, Any]]] = defaultdict(dict)
    for movie_id in wanted_by:
        payload = payloads.get(movie_id, {})
        raw_regions = _raw_watch_provider_results(payload)
        by_country = defaultdict(list)
        for provider in by_movie.get(movie_id, []):
            by_country[provider.region.upper()].append(provider)
        for code in raw_regions.keys() | by_country.keys():
            # A country's health only needs its own offers. Avoid decoding
            # every country again for each row in the freshness table.
            local = {
                "_spyboxd": payload.get("_spyboxd"),
                "watch_providers": {"results": {code: raw_regions.get(code)}},
            }
            region_health[code][movie_id] = _availability_health(local, by_country[code], code)

    films = []
    for movie_id, entry in wanted_by.items():
        payload = payloads.get(movie_id, {})
        stored = [provider for provider in by_movie.get(movie_id, []) if region == 'ALL' or provider.region.upper() == region]
        cached = _providers_from_cached_tmdb(movie_id, payload, region=region)
        carriers = [provider for provider in _merge_provider_availability(movie_id, stored, cached)
                    if provider.provider_type == 'flatrate']
        if not carriers:
            continue
        health = _availability_health(payload, stored, region)
        films.append(
            {
                "title": entry["movie"].title,
                "year": entry["movie"].release_year,
                "poster_url": entry["movie"].poster_url,
                "letterboxd_url": entry["movie"].letterboxd_url,
                "usernames": sorted(set(entry["usernames"])),
                "wanted_by": len(set(entry["usernames"])),
                "providers": sorted({provider.provider_name for provider in carriers}),
                "checked_at": health['checked_at'],
                "stale": health['status'] == 'stale',
                "provider_regions": sorted({code for provider in carriers for code in provider.regions}),
            }
        )

    films.sort(key=lambda item: (-item["wanted_by"], item["title"]))

    now = datetime.now(timezone.utc)
    regions = []
    for code, observations in region_health.items():
        dates = [datetime.fromisoformat(value['checked_at']) for value in observations.values() if value['checked_at']]
        checked = min(dates) if dates else None
        regions.append(
            {
                "region": code,
                "films": len(observations),
                "checked_at": checked.isoformat() if checked else None,
                "days_ago": (now - checked).days if checked else None,
                # Availability is the fastest-rotting data in the product.
                "stale": any(value['status'] == 'stale' for value in observations.values()),
                "unknown": any(value['status'] == 'unknown' for value in observations.values()),
            }
        )
    regions.sort(key=lambda item: (item["days_ago"] is None, item["days_ago"] or 0, item["region"]))

    # A region nobody has ever fetched holds no rows, which is not the same
    # fact as a region that was read and carries none of the queue. Reporting
    # the first as the second is the one thing this section is not allowed to
    # do, and the freshness panel beside it already says so in words.
    region_read = bool(regions) if region == 'ALL' else any(entry["region"] == region for entry in regions)
    region_label = "at least one supported country" if region == "ALL" else region
    if region_read:
        scope = (
            f"{len(films)} queued film{'s have' if len(films) != 1 else ' has'} recorded subscription offers in {region_label}. "
            "Missing offers may reflect incomplete coverage, not lack of availability."
        )
    else:
        others = ", ".join(entry["region"] for entry in regions[:5])
        scope = (
            f"{region} has never been read, so this is empty for want of a fetch rather than for "
            "want of availability."
            + (f" The regions we do hold are {others}." if others else "")
        )

    return {
        "films": films,
        "region": region,
        "region_read": region_read,
        "regions": regions,
        "caveat": (
            f"{scope} There is no countdown here on purpose: the provider feed publishes what "
            "carries a film today and nothing about when that stops, so a \"days left\" figure "
            "would be invented rather than read."
        ),
    }
