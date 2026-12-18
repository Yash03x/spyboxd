"""Shared poster selection for film summaries and the activity feed."""
from typing import Optional

from database.models import Movie, MovieEnrichment


def backdrop_url(path: Optional[str]) -> Optional[str]:
    """Only TMDB catalogue file paths, never arbitrary imported links."""
    path = (path or "").strip().lstrip("/")
    if not path or any(c in path for c in "/\\:?#") or not path.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
        return None
    return f"https://image.tmdb.org/t/p/w1280/{path}"


def film_poster_url(movie: Movie, enrichment: Optional[MovieEnrichment], *, size: str = 'w500') -> Optional[str]:
    """Prefer cached artwork to Letterboxd's non-image redirect endpoints."""
    poster_url = None
    poster_path = str(enrichment.poster_path or "").strip() if enrichment else ""
    if poster_path:
        poster_url = (
            poster_path
            if poster_path.startswith(("http://", "https://"))
            else f"https://image.tmdb.org/t/p/{size}/{poster_path.lstrip('/')}"
        )
    else:
        candidate = str(movie.poster_url or "").strip()
        candidate_lower = candidate.casefold()
        is_letterboxd_image_endpoint = (
            "letterboxd.com/film/" in candidate_lower
            and "/image-" in candidate_lower
        )
        if (
            candidate.startswith(("http://", "https://"))
            and "empty-poster" not in candidate_lower
            and not is_letterboxd_image_endpoint
        ):
            poster_url = candidate
    return poster_url


def attach_event_artwork(db, signals):
    """One bounded lookup after scope, aggregation and the per-feed display cap."""
    events = [event for feed in ("same_day_events", "one_day_gap_events", "gap_events")
              for event in signals.get(feed, ())]
    keys = {event["movie_id"] for event in events if event.get("movie_id")}
    if not keys:
        return
    artwork = {
        row.id: {
            "poster_url": film_poster_url(row, row),
            "backdrop_url": backdrop_url(row.backdrop_path),
        }
        for row in (
            db.query(Movie.id, Movie.poster_url, MovieEnrichment.poster_path, MovieEnrichment.backdrop_path)
            .outerjoin(MovieEnrichment, MovieEnrichment.movie_id == Movie.id)
            .filter(Movie.id.in_(keys))
        )
    }
    for event in events:
        event.update(artwork.get(event.get("movie_id"), {}))
