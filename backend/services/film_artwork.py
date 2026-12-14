"""Shared poster selection for film summaries and the activity feed."""
from typing import Optional

from database.models import Movie, MovieEnrichment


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
