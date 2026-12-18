"""An inspectable opening view of one explicit, authorized diary selection."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from itertools import combinations

from database.models import Movie, MovieEnrichment, WatchEvent
from services.film_artwork import backdrop_url, film_poster_url
from services.insights import InsightRequestError, InsightsService
from services.research import summarize
from services.wrapped_social import pair_summary, record


def _match(members, films):
    """Match Wrapped's latest-rated-per-film, sample-adjusted correlation."""
    records = {name: record(members[name]) for name in sorted(members, key=str.casefold)}
    pairs = (pair_summary(a, b, records) for a, b in combinations(records, 2))
    match = max((p for p in pairs if (p["score"] or 0) > 0),
                key=lambda p: (p["score"], p["rated"]), default=None)
    if not match:
        return None
    left, right = (records[match[key]][1] for key in ("left", "username"))
    return {
        **match,
        "evidence": [
            {"movie_id": key, "title": films[key].title, "year": films[key].release_year,
             "rating": left[key], "their_rating": right[key]}
            for key in sorted(left.keys() & right.keys(), key=lambda key: (-abs(left[key] - right[key]), key))
        ],
    }


def build_discovery(service: InsightsService, requested, *, days=30, today=None):
    if not requested or any(not name.strip() for name in requested):
        raise InsightRequestError("Choose at least one profile.")
    if days not in (7, 30, 90):
        raise InsightRequestError("Choose 7, 30 or 90 days.")
    profiles = service._resolve_profiles(requested, minimum=1, maximum=50)
    names = {p.id: p.username for p in profiles}
    through = today or datetime.now(timezone.utc).date()
    start = through - timedelta(days=days - 1)
    since = start - timedelta(days=days)
    # Fetch only scalars for the two equal windows. Never join a credit, trait,
    # watchlist or another one-to-many relation onto the event grain.
    events = (
        service.db.query(
            WatchEvent.id, WatchEvent.profile_id, WatchEvent.movie_id, WatchEvent.watched_date,
            WatchEvent.rating, WatchEvent.is_rewatch.label("rewatch"),
        )
        .filter(WatchEvent.profile_id.in_(names), WatchEvent.superseded_at.is_(None),
                WatchEvent.watched_date.between(since, through))
        .order_by(WatchEvent.watched_date, WatchEvent.id)
        .all()
    )
    by_day, by_film, earlier = defaultdict(list), defaultdict(list), defaultdict(set)
    members = {p.username: [] for p in profiles}
    ratings = defaultdict(dict)
    current = []
    for event in events:
        key = event.movie_id
        if event.watched_date < start:
            earlier[key].add(event.profile_id)
            continue
        current.append(event)
        by_day[event.watched_date].append(event)
        by_film[key].append(event)
        name = names[event.profile_id]
        members[name].append(event)
        if event.rating is not None:
            ratings[key][name] = event.rating

    films = {row.id: row for row in (
        service.db.query(Movie.id, Movie.title, Movie.release_year, Movie.poster_url,
                         MovieEnrichment.poster_path, MovieEnrichment.backdrop_path)
        .outerjoin(MovieEnrichment, MovieEnrichment.movie_id == Movie.id)
        .filter(Movie.id.in_(by_film))
    )} if by_film else {}

    def artwork(key):
        row = films[key]
        return {
            "movie_id": key, "title": row.title, "year": row.release_year,
            "poster_url": film_poster_url(row, row), "backdrop_url": backdrop_url(row.backdrop_path),
        }

    def watch(event):
        return {
            **artwork(event.movie_id), "username": names[event.profile_id],
            "event_id": event.id, "date": event.watched_date, "rating": event.rating,
            "rewatch": bool(event.rewatch),
        }

    def day_summary(day):
        rows = by_day[day]
        keys = list(dict.fromkeys(row.movie_id for row in reversed(rows)))
        return {"date": day, "watches": len(rows), "films": len(keys),
                "examples": [artwork(key) for key in keys[:3]]}

    def film_summary(key):
        rows = by_film[key]
        return {
            **artwork(key), "watches": len(rows), "viewers": len({r.profile_id for r in rows}),
            "rewatches": sum(bool(r.rewatch) for r in rows),
            "previous_viewers": len(earlier[key]), "last": rows[-1].watched_date,
            "ratings": ratings[key],
        }

    # Most distinct viewers, then diary volume, most recent watch date and
    # stable event ID. A missing image must never knock a film out of first.
    ranked = sorted((film_summary(key) for key in by_film),
                    key=lambda f: (f["viewers"], f["watches"], f["last"], by_film[f["movie_id"]][-1].id),
                    reverse=True)
    split = max((f for f in ranked if len(f["ratings"]) >= 2),
                key=lambda f: max(f["ratings"].values()) - min(f["ratings"].values()), default=None)
    if split and len(set(split["ratings"].values())) == 1:
        split = None
    rising = max((f for f in ranked if f["viewers"] >= 2 and f["viewers"] > f["previous_viewers"]),
                 key=lambda f: f["viewers"] - f["previous_viewers"], default=None)

    return {
        "profiles": list(names.values()), "from": start, "to": through, "previous_from": since,
        "previous_to": start - timedelta(days=1), "period_days": days,
        "summary": summarize(current, profiles, days),
        "featured": ranked[0] if ranked else None,
        "recent": [watch(row) for row in reversed(current[-7:])],
        "days": [day_summary(start + timedelta(days=index)) for index in range(days)],
        "shared": [f for f in ranked if f["viewers"] >= 2][:7],
        "rising": rising, "split": split, "match": _match(members, films),
    }
