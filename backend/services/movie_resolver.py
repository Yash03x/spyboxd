from __future__ import annotations

from typing import Dict, Iterable, Optional

from sqlalchemy.orm import Session

from database.models import Movie
from services.import_contracts import (
    MovieIdentity,
    normalize_letterboxd_film_url,
    normalize_letterboxd_url,
)


def _usable_poster_url(value: Optional[str]) -> Optional[str]:
    """Reject Letterboxd's lazy-load placeholder.

    Poster images are resolved client-side, so a scraped ``img src`` is the
    static empty-poster asset until their JS runs. Persisting it would mask
    the real poster (TMDB enrichment supplies those).
    """
    absolute = normalize_letterboxd_url(value)
    if not absolute or "empty-poster" in absolute:
        return None
    return absolute


class MovieResolver:
    """Resolve a source movie to one canonical row without committing the session."""

    def __init__(self, db: Session, profile_sync_id: int):
        self.db = db
        self.profile_sync_id = profile_sync_id
        self._by_id: Dict[str, Movie] = {}

    def preload(self, identities: Iterable[MovieIdentity]) -> None:
        """Prime only the unique numeric-ID lookup, leaving aliases to resolve normally."""
        ids = sorted({identity.letterboxd_id for identity in identities if identity.letterboxd_id})
        for start in range(0, len(ids), 1000):
            for movie in self.db.query(Movie).filter(Movie.letterboxd_id.in_(ids[start:start + 1000])):
                self._by_id[movie.letterboxd_id] = movie

    def resolve(self, identity: MovieIdentity) -> Movie:
        # A slug or a title can acquire a second owner within this very load.
        cached = self._by_id.get(identity.letterboxd_id) if identity.letterboxd_id else None
        if cached is not None and cached.letterboxd_id == identity.letterboxd_id:
            self._merge_metadata(cached, identity)
            return cached

        movie = self._find_stable_identity(identity)
        if movie is None:
            movie = self._find_compatible_title_year(identity)
        if movie is None:
            movie = Movie(
                intake_status="queued",
                canonical_key=identity.canonical_key,
                letterboxd_id=identity.letterboxd_id,
                letterboxd_slug=identity.letterboxd_slug,
                title=identity.title,
                normalized_title=identity.normalized_title,
                release_year=identity.release_year,
                letterboxd_url=normalize_letterboxd_film_url(
                    identity.letterboxd_url, film_id=identity.letterboxd_id,
                ),
                poster_url=_usable_poster_url(identity.poster_url),
                first_seen_profile_sync_id=self.profile_sync_id,
                last_seen_profile_sync_id=self.profile_sync_id,
            )
            self.db.add(movie)
            self.db.flush()
        else:
            self._merge_metadata(movie, identity)

        if movie.letterboxd_id:
            self._by_id[movie.letterboxd_id] = movie
        return movie

    def _find_stable_identity(self, identity: MovieIdentity) -> Optional[Movie]:
        if identity.letterboxd_id:
            movie = (
                self.db.query(Movie)
                .filter(Movie.letterboxd_id == identity.letterboxd_id)
                .first()
            )
            if movie is not None:
                return movie
            # A split canonical key can only be repaired with corroborating
            # source facts (see _merge_metadata), never by a slug alone.
            owner = self.db.query(Movie).filter(Movie.canonical_key == identity.canonical_key).first()
            if owner is not None:
                if owner.letterboxd_id and not (
                    identity.letterboxd_slug and owner.letterboxd_slug == identity.letterboxd_slug
                    and owner.normalized_title == identity.normalized_title and owner.release_year == identity.release_year
                ):
                    raise ValueError("Conflicting canonical film identity; review required")
                return owner
        if identity.letterboxd_slug:
            matches = (
                self.db.query(Movie)
                .filter(Movie.letterboxd_slug == identity.letterboxd_slug)
                .limit(2)
                .all()
            )
            if len(matches) > 1:
                if not identity.letterboxd_id:
                    raise ValueError("Ambiguous film slug; a numeric Letterboxd ID is required")
                return None
            if matches:
                movie = matches[0]
                if not identity.letterboxd_id or not movie.letterboxd_id:
                    if (identity.normalized_title != movie.normalized_title
                            and identity.release_year and movie.release_year
                            and abs(identity.release_year - movie.release_year) > 1):
                        raise ValueError("Film slug conflicts with title and year; review required")
                    return movie
                # The numeric ID was not found. This slug belongs to a different work.
                return None
        if identity.letterboxd_id:
            return None
        return self.db.query(Movie).filter(Movie.canonical_key == identity.canonical_key).first()

    def _find_compatible_title_year(self, identity: MovieIdentity) -> Optional[Movie]:
        candidates = (
            self.db.query(Movie)
            .filter(
                Movie.normalized_title == identity.normalized_title,
                Movie.release_year == identity.release_year,
            )
            .limit(2)
            .all()
        )
        if len(candidates) != 1:
            return None
        candidate = candidates[0]

        if (
            identity.letterboxd_id
            and candidate.letterboxd_id
            and candidate.letterboxd_id != identity.letterboxd_id
        ):
            return None
        if (
            identity.letterboxd_slug
            and candidate.letterboxd_slug
            and candidate.letterboxd_slug != identity.letterboxd_slug
        ):
            return None
        return candidate

    def _merge_metadata(self, movie: Movie, identity: MovieIdentity) -> None:
        identifiers = (movie.letterboxd_id, movie.letterboxd_slug, movie.release_year)
        keys = (movie.canonical_key, movie.normalized_title)
        if identity.letterboxd_id and not movie.letterboxd_id:
            movie.letterboxd_id = identity.letterboxd_id
        elif (
            identity.letterboxd_id
            and movie.letterboxd_id != identity.letterboxd_id
            and movie.canonical_key == identity.canonical_key
            and identity.letterboxd_slug
            and movie.letterboxd_slug == identity.letterboxd_slug
            and movie.normalized_title == identity.normalized_title
            and movie.release_year == identity.release_year
        ):
            # Repair a split key left by a previous import. A reused slug
            # alone is never sufficient to replace a stable numeric ID.
            movie.letterboxd_id = identity.letterboxd_id
        if identity.letterboxd_slug and not movie.letterboxd_slug:
            movie.letterboxd_slug = identity.letterboxd_slug
        # Every source funnels through the resolver, so normalising here keeps
        # relative hrefs (data-item-link is site-relative) from reaching the
        # database and rendering as in-app links.
        identity_url = normalize_letterboxd_film_url(identity.letterboxd_url, film_id=movie.letterboxd_id)
        stored_url = normalize_letterboxd_film_url(movie.letterboxd_url, film_id=movie.letterboxd_id)
        if movie.letterboxd_url != stored_url:
            movie.letterboxd_url = stored_url
        if identity_url and not movie.letterboxd_url:
            movie.letterboxd_url = identity_url
        identity_poster = _usable_poster_url(identity.poster_url)
        if identity_poster and (
            not movie.poster_url
            or movie.poster_url.startswith("/")
            or "empty-poster" in movie.poster_url
        ):
            movie.poster_url = identity_poster
        if not movie.title and identity.title:
            movie.title = identity.title
            movie.normalized_title = identity.normalized_title
        if movie.release_year is None and identity.release_year is not None:
            movie.release_year = identity.release_year

        if (movie.intake_status == "review" and "source_missing" in (movie.intake_issues or [])
                and identifiers != (movie.letterboxd_id, movie.letterboxd_slug, movie.release_year)):
            # Full imports often supply a stable identifier after an RSS sighting.
            movie.intake_status = "queued"
            movie.intake_issues = []

        # Promote a title-only fallback key after a stable Letterboxd identifier arrives,
        # but only when the desired key is not already owned by another movie.
        if not movie.letterboxd_id or movie.letterboxd_id == identity.letterboxd_id:
            self._promote_key(movie, identity)

        movie.last_seen_profile_sync_id = self.profile_sync_id
        # Later resolutions in a session without autoflush need to see new
        # identity keys. Ordinary last-seen and artwork updates can be batched
        # at the caller's next flush instead of issuing an UPDATE per movie.
        if (
            identifiers != (movie.letterboxd_id, movie.letterboxd_slug, movie.release_year)
            or keys != (movie.canonical_key, movie.normalized_title)
        ):
            self.db.flush()

    def _promote_key(self, movie: Movie, identity: MovieIdentity) -> None:
        if movie.canonical_key != identity.canonical_key and (
            identity.letterboxd_id or identity.letterboxd_slug
        ):
            conflict = (
                self.db.query(Movie.id)
                .filter(
                    Movie.canonical_key == identity.canonical_key,
                    Movie.id != movie.id,
                )
                .first()
            )
            if conflict is None:
                movie.canonical_key = identity.canonical_key
