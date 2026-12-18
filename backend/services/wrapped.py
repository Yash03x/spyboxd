"""Two calendar years of diary evidence, independent of today's film-state ratings."""
from __future__ import annotations

from calendar import monthrange
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from statistics import mean, median

from sqlalchemy import func

from database.models import Movie, MovieEnrichment, WatchEvent
from services.content_traits import catalogue_labels, film_themes, microgenres
from services.film_artwork import backdrop_url, film_poster_url
from services.insights import InsightRequestError, InsightsService
from services.wrapped_activity import activity_query, summarize_activity, unseen_query
from services.wrapped_details import cinema, credit_traits, evolution, habits, releases
from services.wrapped_social import MIN_SHARED, film_title as _title, label, social


def _films(db, ids):
    """One metadata row per subject film; peer-only titles never leave the query."""
    if not ids:
        return {}
    meta = MovieEnrichment
    rows = (
        db.query(
            Movie.id, Movie.title, Movie.release_year, meta.runtime_minutes, meta.genres,
            Movie.poster_url, meta.poster_path, meta.backdrop_path,
            meta.production_countries, meta.original_language, meta.keywords, meta.release_date,
            meta.production_companies, meta.collection_name,
            Movie.letterboxd_average_rating, Movie.letterboxd_rating_count,
            func.coalesce(meta.credits_summary, meta.credits).label("credits"),
        )
        .outerjoin(meta, meta.movie_id == Movie.id)
        .filter(Movie.id.in_(ids))
    )
    films = {}
    for row in rows:
        credits = row.credits if isinstance(row.credits, dict) else {}
        themes = film_themes(row.keywords)
        films[row.id] = {
            "title": row.title, "year": row.release_year, "minutes": row.runtime_minutes or None,
            "poster_url": film_poster_url(row, row), "backdrop_url": backdrop_url(row.backdrop_path),
            "release": row.release_date, "audience": row.letterboxd_rating_count,
            "crowd": row.letterboxd_average_rating or None,
            "country_codes": {
                " ".join(c["name"].split()): c["iso_3166_1"].upper()
                for c in (row.production_countries or []) if isinstance(c, dict)
                and isinstance(c.get("name"), str) and isinstance(c.get("iso_3166_1"), str)
                and len(c["iso_3166_1"]) == 2
            } if isinstance(row.production_countries, list) else {},
            "traits": {
                **credit_traits(credits, row.production_companies, row.collection_name),
                "genres": catalogue_labels(row.genres),
                "countries": catalogue_labels(row.production_countries),
                "languages": [row.original_language.upper()] if row.original_language else [],
                "decades": [f"{row.release_year // 10 * 10}s"] if row.release_year else [],
                "themes": themes,
                "microgenres": microgenres(row.genres, themes),
            },
        }
    return films


def _streak(counts):
    start = end = last = None
    best = run = 0
    for day in sorted(counts):
        run = run + 1 if last and day == last + timedelta(days=1) else 1
        if run > best:
            best, start, end = run, day - timedelta(days=run - 1), day
        last = day
    return {"days": best, "start": start, "end": end}


def _taste(unique_ids, films, latest):
    result = {}
    for dimension in ("genres", "directors", "countries", "languages", "decades", "themes", "microgenres",
                      "actors", "actor_director", "cinematographers", "composers", "writers", "studios",
                      "franchises", "producers", "editors", "designers", "costumes", "sound", "animation"):
        titles = defaultdict(list)
        known = 0
        for key in unique_ids:
            values = films[key]["traits"][dimension]
            if values:
                for value in values:
                    titles[value].append(key)
                known += 1
        ranked = sorted(titles, key=lambda k: (-len(titles[k]), k.casefold(), k))
        rated = []
        for name, keys in titles.items():
            if len(keys) >= 3:
                values = [latest[k] for k in keys if k in latest]
                if len(values) >= 3:
                    rated.append((name, mean(values), len(values)))
        rated.sort(key=lambda t: (-t[1], -t[2], t[0].casefold(), t[0]))
        limit = 20 if dimension in ("themes", "microgenres") else 5
        result[dimension] = {
            "known_films": known, "distinct": len(titles),
            "top": [{"label": k, "films": len(titles[k])} for k in ranked[:limit]],
            "highest": [{"label": k, "average": round(score, 2), "films": n} for k, score, n in rated[:limit]],
        }
        if dimension in ("themes", "microgenres"):
            labels = dict.fromkeys(ranked[:limit] + [k for k, _, _ in rated[:limit]])
            result[dimension]["examples"] = {
                k: [label(films[i]) for i in titles[k][:5]] for k in labels
            }
        if dimension == "countries":
            codes = {k: v for i in unique_ids for k, v in films[i]["country_codes"].items()}
            result[dimension]["locations"] = [
                {"label": k, "code": codes.get(k), "films": len(titles[k])} for k in ranked
            ]
    return result


def _film_scores(events):
    # For groups, each person's last rated entry contributes exactly once.
    last = {}
    for row in events:
        if row.rating is not None:
            last[row.profile_id, row.movie_id] = row.rating
    scores = defaultdict(list)
    for (_, movie_id), rating in last.items():
        scores[movie_id].append(rating)
    return {i: mean(values) for i, values in scores.items()}


def _encore(current, previous, films):
    """Compare like calendar windows. A return is not necessarily a marked rewatch."""
    now_days, now = {r.movie_id for r in current}, _film_scores(current)
    then_days, then = {r.movie_id for r in previous}, _film_scores(previous)
    rated = now.keys() & then.keys()
    swing = min(rated, key=lambda i: (-abs(now[i] - then[i]), films[i]["title"].casefold(), i),
                default=None)
    return {
        "returning_films": len(now_days & then_days),
        "rated_both_years": len(rated),
        "change_of_heart": {**_title(films[swing]), "before": round(then[swing], 2), "after": round(now[swing], 2)}
        if swing is not None and abs(now[swing] - then[swing]) >= 1 else None,
    }


def _year(end, events, members, subject, films, activity):
    """One event per watch; coverage and denominators travel with the summary."""
    watches = Counter(event.movie_id for event in events)
    days = Counter(event.watched_date for event in events)
    months = Counter(event.watched_date.month for event in events)
    weekdays = Counter(event.watched_date.weekday() for event in events)
    ratings = Counter(event.rating for event in events if event.rating is not None)
    minutes = [films[event.movie_id]["minutes"] for event in events if films[event.movie_id]["minutes"]]
    dated = [key for key in watches if films[key]["year"]]
    timed = [key for key in watches if films[key]["minutes"]]
    busiest = max(days, key=days.get, default=None)
    per_person = Counter((row.profile_id, row.movie_id) for row in events)
    repeat = max(watches, key=watches.get, default=None)
    latest = _film_scores(events)
    first_dates = {}
    for row in events:
        first_dates.setdefault(row.movie_id, row.watched_date)
    network = social(members, subject, films)
    top_rated = sorted(latest, key=lambda i: (-latest[i], films[i]["title"].casefold(), i))[:5]

    def bookend(event):
        return {**_title(films[event.movie_id]), "date": event.watched_date}

    def extreme(ids, field, fn):
        if not ids:
            return None
        film = films[fn(ids, key=lambda key: films[key][field])]
        return {**_title(film), "minutes": film["minutes"]}

    return {
        "year": end.year, "through": end,
        "watches": len(events), "films": len(watches),
        "rewatches": sum(event.is_rewatch for event in events),
        "repeat_plays": len(events) - len(per_person),
        "liked": sum(event.is_liked for event in events),
        "reviewed": sum(event.has_review for event in events),
        "rated": ratings.total(),
        "average_rating": round(mean(ratings.elements()), 3) if ratings else None,
        "median_rating": median(ratings.elements()) if ratings else None,
        "stars": [ratings[i / 2] for i in range(1, 11)],
        "runtime_minutes": sum(minutes) if minutes else None, "timed_watches": len(minutes),
        "median_minutes": median(minutes) if minutes else None,
        "release_year_known": len(dated),
        "new_releases": sum(films[key]["year"] == end.year for key in dated),
        "active_days": len(days),
        "multi_watch_days": sum(count >= 2 for count in days.values()),
        "streak": _streak(days), "busiest_day": busiest,
        "busiest_count": days[busiest] if busiest else 0,
        "weekdays": [weekdays[i] for i in range(7)],
        "months": [months[i] if i <= end.month else None for i in range(1, 13)],
        "first": bookend(events[0]) if events else None,
        "last": bookend(events[-1]) if events else None,
        "repeat": {**_title(films[repeat]), "count": watches[repeat]}
        if repeat is not None and watches[repeat] > 1 else None,
        "most_logged": [{**_title(films[i]), "count": n} for i, n in watches.most_common(10) if n > 1],
        "oldest": extreme(dated, "year", min),
        "newest": extreme(dated, "year", max),
        "longest": extreme(timed, "minutes", max),
        "shortest": extreme(timed, "minutes", min),
        "top_rated": [{
            **_title(films[key]), "rating": round(latest[key], 2), "movie_id": key,
            "poster_url": films[key]["poster_url"], "backdrop_url": films[key]["backdrop_url"],
        } for key in top_rated],
        "taste": _taste(watches, films, latest),
        "activity": summarize_activity(activity, events, end),
        "releases": releases(watches, latest, films, end.year),
        "habits": habits(events, films, end),
        "cinema": cinema(first_dates, latest, films, end.year, network["social"]),
        **network,
    }


def build_wrapped(service: InsightsService, subject: str | None, year: int, *, profiles=None, today=None, group=False):
    today = today or datetime.now(timezone.utc).date()
    if not 1901 <= year <= today.year:
        raise InsightRequestError("Choose a year from 1901 through the current year.")
    if group and (not profiles or not all(p.strip() for p in profiles)):
        raise InsightRequestError("Select at least two profiles for Group Wrapped.")
    if not group and (not subject or not subject.strip() or (profiles and not any(p.strip() for p in profiles))):
        raise InsightRequestError("Choose a completed profile.")
    members = service._resolve_profiles(profiles or [], minimum=2 if group else 1,
                                        maximum=50 if group else None)
    person = None
    if not group:
        person = next((p for p in members if p.username.casefold() == subject.strip().casefold()), None)
        if person is None:
            raise InsightRequestError("Choose a completed profile in this scope.", status_code=403)

    end = min(today, date(year, 12, 31))
    previous_end = date(year - 1, 12, 31)
    matched_end = date(year - 1, end.month, min(end.day, monthrange(year - 1, end.month)[1]))
    event = WatchEvent
    records = (
        service.db.query(
            event.profile_id, event.movie_id, event.watched_date, event.rating,
            event.is_rewatch, event.is_liked, event.has_review,
        )
        .filter(
            event.profile_id.in_([p.id for p in members]),
            event.watched_date.between(date(year - 1, 1, 1), end),
            event.superseded_at.is_(None),
        )
        .order_by(event.watched_date, event.id)
    )
    names = {p.id: p.username for p in members}
    records = list(records)
    selected = [r for r in records if group or r.profile_id == person.id]
    films = _films(service.db, {row.movie_id for row in selected})
    ids = list(names) if group else [person.id]
    activity = service.db.execute(activity_query(ids, end)).all()
    unseen = [dict(row) for row in service.db.execute(unseen_query(ids, year)).mappings()]
    name = None if group else person.username

    def rows(cutoff):
        return [r for r in selected if r.watched_date.year == cutoff.year and r.watched_date <= cutoff]

    def summarize(cutoff):
        diaries = {username: [] for username in names.values()}
        for row in records:
            if row.watched_date.year == cutoff.year and row.watched_date <= cutoff:
                diaries[names[row.profile_id]].append(row)
        return _year(cutoff, rows(cutoff), diaries, name, films, activity)

    current, previous = summarize(end), summarize(matched_end)
    now, before = rows(end), rows(matched_end)
    return {
        "subject": name or "Group", "minimum_shared": MIN_SHARED,
        "unseen": unseen,
        "group": list(names.values()) if group else [],
        "encore": _encore(now, before, films),
        "evolution": evolution(current, previous, films, {r.movie_id for r in now},
                               {r.movie_id for r in before}),
        "current": current, "previous": previous,
        "previous_full": summarize(previous_end) if matched_end < previous_end else None,
    }
