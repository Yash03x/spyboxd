"""Scoped administrator views. Never serialize a provider payload, error or profile."""
from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timezone

from sqlalchemy import case, func

from database.models import Movie, MovieEnrichment
from services.film_identity import film_url
from services.film_intake import PENDING, configuration, in_scope
from services.wrapped import _films


def _selection(db, profiles):
    ids = [p.id for p in profiles if p.is_active and p.scraping_status == "completed"]
    return db.query(Movie).filter(Movie.intake_status.isnot(None), in_scope(ids))


def _source(movie):
    number = movie.letterboxd_id
    slug = "film:" + number if re.fullmatch(r"[1-9][0-9]{0,16}", number or "") else movie.letterboxd_slug
    try:
        return film_url(slug or "")
    except ValueError:
        return None


def _eligible(movie):
    return (movie.intake_status == "review" and "protected" not in (movie.intake_issues or [])
            and (not movie.intake_next_at or movie.intake_next_at <= datetime.now(timezone.utc)))


def _row(movie, film, enriched):
    t = film["traits"]
    return {
        "id": movie.id, "title": movie.title, "year": movie.release_year,
        "status": movie.intake_status, "issues": movie.intake_issues or [],
        "checked_at": movie.intake_checked_at,
        "retry_at": movie.intake_next_at if movie.intake_status == "retry" else None,
        "source": _source(movie),
        "can_retry": not enriched and _eligible(movie),
        "metadata": {
            "tmdb_url": film["tmdb_url"], "runtime": film["minutes"],
            "origins": t["origins"] or t["shared_origins"], "coproductions": t["coproductions"],
            "directors": t["directors"], "genres": t["genres"],
            "languages": ["No spoken language"] if film["no_spoken_language"] else t["languages"],
            "themes": t["themes"], "microgenres": t["microgenres"],
        } if enriched else None,
    }


def build_film_intake(db, profiles, *, state="all", offset=0, limit=10):
    query = _selection(db, profiles)
    counts = Counter(dict(query.with_entities(Movie.intake_status, func.count()).group_by(Movie.intake_status).all()))
    summary = {"review": counts["review"], "pending": sum(counts[k] for k in PENDING),
               "verified": counts["verified"]}
    if state == "pending":
        query = query.filter(Movie.intake_status.in_(PENDING))
    elif state != "all":
        query = query.filter(Movie.intake_status == state)
    order = case((Movie.intake_status == "review", 0), (Movie.intake_status == "verified", 2), else_=1)
    rows = (query.add_columns(MovieEnrichment.movie_id).outerjoin(MovieEnrichment, MovieEnrichment.movie_id == Movie.id)
            .order_by(order, Movie.id.desc()).offset(offset).limit(limit).all())
    films = _films(db, [movie.id for movie, _ in rows])
    return {"configuration": configuration(), "counts": summary,
            "films": [_row(movie, films[movie.id], bool(enriched)) for movie, enriched in rows]}


def requeue(db, profiles, movie_id):
    movie = _selection(db, profiles).filter(Movie.id == movie_id).with_for_update().first()
    if not movie or not _eligible(movie):
        return False
    if db.get(MovieEnrichment, movie.id) is not None:
        return False
    movie.intake_status, movie.intake_issues = "queued", []
    movie.intake_attempts, movie.intake_next_at = 0, None
    db.commit()
    return True
