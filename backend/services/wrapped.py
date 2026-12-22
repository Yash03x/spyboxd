"""Two calendar years of diary evidence, independent of today's film-state ratings."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from fractions import Fraction
from statistics import mean, median

from sqlalchemy import func

from database.models import Movie, MovieEnrichment, WatchEvent
from services.automatic_pairs import decisions, edition
from services.catalogue_checkpoint import pairing_register, scoped_checkpoint
from services.content_traits import REVIEW_STATUS, THEME_RULES, catalogue_labels, film_review, microgenres, theme_evidence
from services.countries import COUNTRY_TRAITS, country_traits
from services.film_artwork import backdrop_url, film_poster_url
from services.insights import InsightRequestError, InsightsService
from services.wrapped_activity import activity_query, summarize_activity, unseen_query
from services.wrapped_details import cinema, credit_traits, evolution, habits, releases
from services.wrapped_social import MIN_SHARED, film_title as _title, label, social
from services.wrapped_pairs import review_basis, select_pairs


def _tmdb_url(row):
    if row.tmdb_id:
        return f"https://www.themoviedb.org/movie/{row.tmdb_id}"
    if row.tmdb_tv_id:
        return f"https://www.themoviedb.org/tv/{row.tmdb_tv_id}"
    return None


def _runtime_evidence(row, minutes, source):
    """Distinguish a catalogue credit from a sum of regular episodes."""
    if not minutes:
        return None, None
    if source:
        return source, "Reviewed runtime"
    proof = row.film_link if isinstance(row.film_link, dict) else {}
    target = row.tmdb_tv_id or row.tmdb_episode_id
    if target and str(row.letterboxd_id).isascii() and str(row.letterboxd_id).isdigit() and (
        proof.get("letterboxd_id"), proof.get("media_type"), proof.get("tmdb_id"), proof.get("runtime_minutes")
    ) == (row.letterboxd_id, "tv" if row.tmdb_tv_id else "episode", target, minutes):
        return f"https://letterboxd.com/film/film:{row.letterboxd_id}/", "Letterboxd runtime"
    season = row.season_runtime if isinstance(row.season_runtime, dict) else {}
    episodes = season.get("episode_minutes")
    if (row.tmdb_tv_id and season.get("season_id") and isinstance(episodes, list) and episodes
            and all(type(n) is int and n > 0 for n in episodes) and sum(episodes) == season.get("total") == minutes):
        return f"{_tmdb_url(row)}/season/1", "Season 1 total"
    return None, "TMDB runtime" if row.tmdb_id or row.tmdb_episode_id else "Stored runtime"


def _films(db, ids):
    """One metadata row per subject film; peer-only titles never leave the query."""
    if not ids:
        return {}
    meta = MovieEnrichment
    rows = (
        db.query(
            Movie.id, Movie.title, Movie.release_year, Movie.letterboxd_id, Movie.tmdb_id, Movie.tmdb_tv_id, Movie.tmdb_episode_id,
            Movie.intake_status, Movie.intake_issues, Movie.imdb_id,
            meta.raw_payload["details"]["id"].as_string().label("details_id"),
            meta.raw_payload["details"]["genres"].label("source_genres"),
            meta.runtime_minutes, meta.genres, meta.overview,
            meta.raw_payload["details"]["overview"].as_string().label("source_overview"),
            meta.raw_payload["_spyboxd"]["film_link"].label("film_link"),
            meta.raw_payload["_spyboxd"]["season_runtime"].label("season_runtime"),
            func.coalesce(meta.origin_countries, meta.raw_payload["details"]["origin_country"]).label("origins"),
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
        review = film_review(row.letterboxd_id, row.tmdb_id, row.tmdb_tv_id, row.tmdb_episode_id)
        themes, sources = theme_evidence(row.keywords, review)
        genres = review.genres_for(row.genres)
        origins, origin_source = review.origin_for(row.origins)
        language, language_source = review.language_for(row.original_language)
        minutes, runtime_source = review.runtime_for(row.runtime_minutes)
        notes = {}
        if origin_source and review.origin and review.origin.alternate_url:
            notes["origin"] = {"codes": sorted(review.origin.previous), "url": review.origin.alternate_url}
        if runtime_source and review.alternate_runtime:
            other, link = review.alternate_runtime
            notes["runtime"] = {"minutes": other, "url": link}
        if runtime_source and review.episode_seconds:
            notes["episode_seconds"] = list(review.episode_seconds)
        basis = review.runtime_basis if runtime_source else None
        runtime_source, runtime_basis = _runtime_evidence(row, minutes, runtime_source)
        country_labels, codes = country_traits(origins, row.production_countries)
        films[row.id] = {
            "_intake": row.intake_status,
            "_identity": [row.letterboxd_id, row.tmdb_id, row.tmdb_tv_id, row.tmdb_episode_id,
                          row.imdb_id, str(row.details_id) if row.details_id is not None else None],
            "title": row.title, "year": row.release_year, "minutes": minutes, "runtime_source": runtime_source,
            "runtime_basis": basis or runtime_basis, "credit_notes": notes,
            "poster_url": film_poster_url(row, row), "backdrop_url": backdrop_url(row.backdrop_path),
            "release": row.release_date, "audience": row.letterboxd_rating_count,
            "crowd": row.letterboxd_average_rating or None,
            "country_codes": codes, "theme_sources": sources,
            "_keywords": catalogue_labels(row.keywords),
            "letterboxd_id": row.letterboxd_id, "tmdb_url": _tmdb_url(row) or review.episode_url,
            "language_source": language_source, "no_spoken_language": language == "xx",
            "origin_source": origin_source, "genre_source": review.genres_url if not catalogue_labels(row.genres) else None,
            "traits": {
                **country_labels,
                **credit_traits(credits, row.production_companies, row.collection_name),
                "genres": genres,
                "languages": [language.upper()] if language and language != "xx" else [],
                "decades": [f"{row.release_year // 10 * 10}s"] if row.release_year else [],
                "themes": themes,
                "microgenres": microgenres(genres, themes),
            },
        }
        film = films[row.id]
        film["_pair_basis"] = review_basis(film, row.overview, row.source_overview)
        # Private, normalized public evidence; never in a response or export.
        film["_synopsis"] = " ".join(row.source_overview.split()) if film["_pair_basis"] else ""
        film["_source_genres"] = catalogue_labels(row.source_genres)
        link = row.film_link if isinstance(row.film_link, dict) else {}
        film["_link_matches"] = (
            link.get("letterboxd_id") == row.letterboxd_id and type(link.get("tmdb_id")) is int
            and (link.get("media_type"), link["tmdb_id"]) in (
                ("movie", row.tmdb_id), ("tv", row.tmdb_tv_id), ("episode", row.tmdb_episode_id)))
        film["_tag_gap_only"] = (row.intake_status == "review" and bool(row.intake_issues)
                                 and isinstance(row.intake_issues, list)
                                 and all(x in ("themes", "microgenres", "check_ghost") for x in row.intake_issues))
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
    for dimension in ("genres", "directors", *COUNTRY_TRAITS, "languages", "decades", "themes", "microgenres",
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
            "highest": [{"label": k, "average": float(round(score, 2)), "films": n} for k, score, n in rated[:limit]],
        }
        if dimension in ("themes", "microgenres"):
            # Count the entire eligible population, not just the first page.
            result[dimension].update(
                singletons=sum(len(ids) == 1 for ids in titles.values()),
                recurring=sum(len(ids) >= 2 for ids in titles.values()),
                top_ties=sum(len(titles[k]) == len(titles[ranked[0]]) for k in ranked),
                eligible=len(rated),
                highest_ties=sum(score == rated[0][1] for _, score, _ in rated),
            )
            labels = dict.fromkeys(ranked[:limit] + [k for k, _, _ in rated[:limit]])
            result[dimension]["examples"] = {
                k: [label(films[i]) for i in titles[k][:5]] for k in labels
            }
        if dimension in COUNTRY_TRAITS:
            codes = {k: v for i in unique_ids for k, v in films[i]["country_codes"].items()}
            result[dimension]["locations"] = [
                {"label": k, "code": codes.get(k), "films": len(titles[k])} for k in ranked
            ]
    return result


def _catalogue_evidence(watches, films, latest, first_dates, last_dates, contributions):
    """The same distinct films that feed rankings, even outside the preview limits.

    Explicit membership avoids a second, subtly different client-side tagger.
    Never attach peer rows, profile IDs, reviews or personal tags here.
    """
    return [{
        "movie_id": key, **_title(films[key]), "watches": n,
        "first": first_dates[key], "last": last_dates[key],
        "contributions": dict(contributions[key]),
        "rating": round(latest[key], 4) if key in latest else None,
        **{field: films[key][field] for field in ("catalogue_tags", "pair_status", "pair_method") if field in films[key]},
        **{field: films[key][field] for field in (
            "minutes", "poster_url", "letterboxd_id", "tmdb_url", "genre_source", "origin_source",
            "runtime_source", "runtime_basis", "credit_notes", "language_source", "no_spoken_language", "traits", "theme_sources",
        )},
    } for key, n in watches.items()]


def _film_scores(events, *, exact=False):
    # For groups, each person's last rated entry contributes exactly once.
    last = {}
    for row in events:
        if row.rating is not None:
            last[row.profile_id, row.movie_id] = row.rating
    scores = defaultdict(list)
    for (_, movie_id), rating in last.items():
        scores[movie_id].append(rating)
    if exact:
        # Keep ties exact when different numbers of viewers rated each film.
        return {i: mean(Fraction(r) for r in values) for i, values in scores.items()}
    return {i: mean(values) for i, values in scores.items()}


def _encore(current, previous, films):
    """Compare against the entire previous year. A return is not necessarily a marked rewatch."""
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
    first_dates, last_dates = {}, {}
    for row in events:
        first_dates.setdefault(row.movie_id, row.watched_date)
        last_dates[row.movie_id] = row.watched_date
    # Membership is derived from the same scoped events as each statistic.
    # Watch counts may exceed one per title. All other keys are film flags.
    contributions = {key: Counter() for key in watches}
    for key in watches:
        if films[key]["no_spoken_language"]:
            contributions[key]["no_spoken_language"] = 1
        elif not films[key]["traits"]["languages"]:
            contributions[key]["unknown_language"] = 1
    for key in dated:
        contributions[key]["release_year_known"] = 1
        if films[key]["year"] == end.year:
            contributions[key]["new_releases"] = 1
    network = social(members, subject, films, contributions)
    streak = _streak(days)
    calendar = habits(events, films, end, contributions, busiest, streak)
    screening = cinema(first_dates, latest, films, end.year, network["social"], contributions)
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
        "no_spoken_language": sum(contributions[k]["no_spoken_language"] for k in watches),
        "unknown_language": sum(contributions[k]["unknown_language"] for k in watches),
        "new_releases": sum(films[key]["year"] == end.year for key in dated),
        "active_days": len(days),
        "multi_watch_days": sum(count >= 2 for count in days.values()),
        "streak": streak, "busiest_day": busiest,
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
        "taste": _taste(watches, films, _film_scores(events, exact=True)),
        "evidence": _catalogue_evidence(watches, films, latest, first_dates, last_dates, contributions),
        "activity": summarize_activity(activity, events, end),
        "releases": releases(watches, latest, films, end.year),
        "habits": calendar,
        "cinema": screening,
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

    if REVIEW_STATUS == "invalid":
        raise InsightRequestError("Catalogue corrections could not be verified.", status_code=503)
    end = min(today, date(year, 12, 31))
    previous_end = date(year - 1, 12, 31)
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
    try:
        register, baseline, entries = edition(year, pairing_register(year))
        extra = decisions(films, register, baseline, entries)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        raise InsightRequestError("Reviewed pairings could not be verified.", status_code=503) from None
    pair_review = select_pairs(films, register, automatic=extra) if register else None
    checkpoint = scoped_checkpoint(year, films)
    ids = list(names) if group else [person.id]
    activity = service.db.execute(activity_query(ids, end)).all()
    unseen = [dict(row) for row in service.db.execute(unseen_query(ids, year)).mappings()]
    name = None if group else person.username

    # The query already bounds the selected year at today. All comparisons,
    # including peer matches and repeat films, use the whole prior calendar year.
    def summarize(cutoff, rows):
        diaries = {username: [] for username in names.values()}
        for row in records:
            if row.watched_date.year == cutoff.year:
                diaries[names[row.profile_id]].append(row)
        return _year(cutoff, rows, diaries, name, films, activity)

    now = [r for r in selected if r.watched_date.year == year]
    before = [r for r in selected if r.watched_date.year == year - 1]
    current, previous = summarize(end, now), summarize(previous_end, before)
    return {
        "catalogue": {
            "rules": THEME_RULES, "reviews": REVIEW_STATUS, "checkpoint": checkpoint,
            **({"pair_review": pair_review} if pair_review else {}),
            # Only selected diary titles; no worker errors, timestamps, or peer-only IDs.
            "intake": {str(i): ("review" if f["_intake"] == "review" else "pending")
                       for i, f in films.items() if f["_intake"] not in (None, "verified")},
        },
        "subject": name or "Group", "minimum_shared": MIN_SHARED,
        "unseen": unseen,
        "group": list(names.values()) if group else [],
        "encore": _encore(now, before, films),
        "evolution": evolution(current, previous, films, {r.movie_id for r in now},
                               {r.movie_id for r in before}),
        "current": current, "previous": previous,
        "previous_full": None,  # Legacy clients expect a nullable extra period.
    }
