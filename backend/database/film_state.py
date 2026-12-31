"""Current film state for an already authorized set of profile IDs."""

from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from typing import Sequence

from sqlalchemy import JSON, String, and_, case, cast, func, literal, or_, select
from sqlalchemy.orm import Query, Session

from .models import Movie, ProfileFilm, Rating, Review, WatchEvent


STAR_VALUES = tuple(half / 2 for half in range(1, 11))


def watched_pairs(profile_ids: Sequence[int], *, include_removed_films: bool = False):
    """Return one (movie, profile) pair per known watch, regardless of rewatches.

    Most panels describe current libraries. A stale watchlist entry also stays
    excluded if its owner watched a film and later removed it from the library.
    A superseded diary event never supplies evidence for either use.
    """
    library = select(ProfileFilm.movie_id, ProfileFilm.profile_id).where(
        ProfileFilm.profile_id.in_(profile_ids)
    )
    if not include_removed_films:
        library = library.where(ProfileFilm.removed_at.is_(None))
    diary = select(WatchEvent.movie_id, WatchEvent.profile_id).where(
        WatchEvent.profile_id.in_(profile_ids), WatchEvent.superseded_at.is_(None)
    )
    return library.union(diary).subquery()


def unmapped_ratings(db: Session, profile_ids: Sequence[int]) -> Query:
    """A removed film still owns its legacy row. Keep the two lookups
    separate so PostgreSQL can use the two different unique keys.
    """
    by_rating = db.query(ProfileFilm.id).filter(
        ProfileFilm.profile_id == Rating.profile_id, ProfileFilm.legacy_rating_id == Rating.id,
    ).exists()
    by_movie = db.query(ProfileFilm.id).filter(
        ProfileFilm.profile_id == Rating.profile_id, ProfileFilm.movie_id == Rating.movie_id,
    ).exists()
    return db.query(Rating.profile_id).filter(
        Rating.profile_id.in_(profile_ids), Rating.removed_at.is_(None), ~by_rating, ~by_movie,
    )


def _legacy_films(db: Session, profile_ids: Sequence[int], as_of: date):
    """Resolve stable identifiers before selecting one legacy row per person.

    A slug can have two owners. Only attach a canonical ID for an unambiguous
    match. Two films cannot be assumed identical from title and year alone.
    """
    # Older imports can have empty strings in either identifier. An empty
    # identifier must not merge every unrelated film that also lacks one.
    number = func.nullif(func.trim(Rating.letterboxd_id), "")
    slug = func.lower(func.nullif(func.trim(Rating.film_slug), ""))
    legacy = unmapped_ratings(db, profile_ids).outerjoin(Movie, Movie.letterboxd_id == number).with_entities(
        Rating.id, Rating.profile_id, func.coalesce(Rating.movie_id, Movie.id).label("movie_id"),
        Rating.movie_title, Rating.movie_year, number.label("letterboxd_id"), slug.label("film_slug"),
        Rating.watched_date, Rating.rating, Rating.tags, Rating.is_rewatch, Rating.is_liked,
    ).cte()
    row = legacy.c
    # Only look up slugs that still need resolution. A stable number beats
    # any slug. An unnumbered catalogue row can absorb a legacy number only
    # with corroborating details and no competing number for that slug.
    slugs = select(
        row.film_slug, func.count(row.letterboxd_id.distinct()).label("numbers"),
    ).where(row.movie_id.is_(None), row.film_slug.isnot(None)).group_by(row.film_slug).subquery()
    matches = select(
        slugs.c.film_slug, slugs.c.numbers, func.count(Movie.id).label("owners"),
        func.min(Movie.id).label("movie_id"),
    ).join_from(slugs, Movie, Movie.letterboxd_slug == slugs.c.film_slug).group_by(
        slugs.c.film_slug, slugs.c.numbers,
    ).subquery()
    compatible = and_(
        func.nullif(func.trim(Movie.letterboxd_id), "").is_(None), matches.c.numbers == 1,
        func.lower(func.trim(Movie.title)) == func.lower(func.trim(row.movie_title)),
        or_(Movie.release_year.is_(None), row.movie_year.is_(None), Movie.release_year == row.movie_year),
    )
    candidates = select(
        row.id, row.profile_id, func.coalesce(row.movie_id, Movie.id).label("movie_id"),
        row.movie_title, row.movie_year, row.letterboxd_id,
        # A reused slug is not a unique link. Fall through to title and year.
        case((matches.c.owners > 1, None), else_=row.film_slug).label("film_slug"),
        row.watched_date, row.rating, row.tags, row.is_rewatch, row.is_liked,
    ).select_from(legacy).outerjoin(matches, matches.c.film_slug == row.film_slug).outerjoin(
        Movie, and_(Movie.id == matches.c.movie_id, matches.c.owners == 1,
                    or_(row.letterboxd_id.is_(None), compatible)),
    ).subquery()
    row = candidates.c
    identity = case(
        (row.movie_id.isnot(None), literal("movie:") + cast(row.movie_id, String)),
        (row.letterboxd_id.isnot(None), literal("id:") + row.letterboxd_id),
        (row.film_slug.isnot(None), literal("slug:") + row.film_slug),
        else_=literal("title:") + func.lower(func.trim(row.movie_title))
        + "|" + func.coalesce(cast(row.movie_year, String), ""),
    )
    # Nullable years can admit duplicate titles, and older aliases can now
    # resolve to the same ID. A future date must not displace a valid read,
    # but a bad date alone cannot erase the only rating for a film.
    ranked = select(
        candidates, identity.label("film_key"),
        func.row_number().over(
            partition_by=(row.profile_id, identity),
            order_by=(case((row.watched_date > as_of, 1), else_=0),
                      row.watched_date.desc().nullslast(), row.id.desc()),
        ).label("priority"),
    ).subquery()
    row = ranked.c
    already_owned = select(ProfileFilm.id).where(
        ProfileFilm.profile_id == row.profile_id, ProfileFilm.movie_id == row.movie_id,
    ).exists()
    return select(
        row.id, row.profile_id, row.movie_id, row.film_key,
        func.coalesce(Movie.title, row.movie_title).label("movie_title"),
        func.coalesce(Movie.release_year, row.movie_year).label("movie_year"),
        row.watched_date, row.rating, row.tags, row.is_rewatch, row.is_liked,
    ).select_from(ranked).outerjoin(Movie, Movie.id == row.movie_id).where(
        row.priority == 1, ~already_owned,
    )


def active_films(db: Session, profile_ids: Sequence[int], *, include_legacy: bool, as_of: date | None = None):
    """One row per profile and film, even in a partially migrated library."""
    tags = ProfileFilm.tags
    if include_legacy and db.get_bind().dialect.name == "postgresql":
        # ProfileFilm.tags is JSONB on PostgreSQL. Rating.tags is JSON.
        tags = cast(tags, JSON)
    current = select(
        ProfileFilm.id, ProfileFilm.profile_id, ProfileFilm.movie_id,
        (literal("movie:") + cast(ProfileFilm.movie_id, String)).label("film_key"),
        Movie.title.label("movie_title"), Movie.release_year.label("movie_year"),
        ProfileFilm.latest_watched_date.label("watched_date"), ProfileFilm.rating,
        tags.label("tags"), (ProfileFilm.rewatch_count > 0).label("is_rewatch"), ProfileFilm.is_liked,
    ).select_from(ProfileFilm).join(Movie, Movie.id == ProfileFilm.movie_id).where(
        ProfileFilm.profile_id.in_(profile_ids), ProfileFilm.removed_at.is_(None),
    )
    if include_legacy:
        current = current.union_all(_legacy_films(db, profile_ids, as_of or datetime.now(timezone.utc).date()))
    return current.subquery("active_films")


@dataclass(frozen=True)
class FilmTotals:
    total_films: int = 0
    rated_films: int = 0
    liked_films: int = 0
    avg_rating: float | None = None
    include_legacy: bool = False

    def counts(self) -> dict:
        return {
            "total_films": self.total_films,
            "rated_films": self.rated_films,
            "liked_films": self.liked_films,
            "avg_rating": self.avg_rating,
        }


def profile_film_totals(db: Session, profile_ids: Sequence[int]) -> dict[int, FilmTotals]:
    """Two statements irrespective of roster length. Most imports have no
    unmatched ratings and need neither legacy joins nor a window sort.
    """
    if not profile_ids:
        return {}
    legacy = {row[0] for row in unmapped_ratings(db, profile_ids).distinct()}
    films = active_films(db, profile_ids, include_legacy=bool(legacy)).c
    rated = films.rating.in_(STAR_VALUES)
    rows = db.query(
        films.profile_id,
        func.count(films.id),
        func.count(films.id).filter(rated),
        func.count(films.id).filter(films.is_liked.is_(True)),
        func.avg(films.rating).filter(rated),
    ).group_by(films.profile_id)
    totals = dict.fromkeys(profile_ids, FilmTotals())
    for profile_id, count, ratings, likes, average in rows:
        totals[profile_id] = FilmTotals(count, ratings, likes, average, profile_id in legacy)
    return totals


def has_imported_films(db: Session, profile_id: int) -> bool:
    """A cleared library must not fall back to a stale header average."""
    return db.query(
        db.query(ProfileFilm.id).filter(ProfileFilm.profile_id == profile_id).exists()
        | db.query(Rating.id).filter(Rating.profile_id == profile_id).exists()
    ).scalar()


def review_visible_through(day: date):
    """A timestamp can be the only publication date available to RSS."""
    end = datetime.combine(day, time.max, tzinfo=timezone.utc)
    return (
        (Review.published_date.is_(None) | (Review.published_date <= day))
        & (Review.published_at.is_(None) | (Review.published_at <= end))
    )


def review_counts(db: Session, profile_ids: Sequence[int]) -> dict[int, int]:
    """Count observed reviews. Preserve older header-only figures for
    profiles where no review rows have ever been imported.
    """
    if not profile_ids:
        return {}
    today = datetime.now(timezone.utc).date()
    return dict(db.query(
        Review.profile_id, func.count(Review.id).filter(
            Review.removed_at.is_(None), review_visible_through(today),
        ),
    ).filter(Review.profile_id.in_(profile_ids)).group_by(Review.profile_id).all())


def current_film_rows(db: Session, profile_id: int, include_legacy: bool) -> Query:
    films = active_films(db, [profile_id], include_legacy=include_legacy)
    return db.query(films).order_by(films.c.watched_date.desc().nullslast(), films.c.id.desc())


def profile_diary(db: Session, profile_id: int, today: date) -> tuple[int | None, list]:
    """Calendar-year film count and last ten watches, including repeats."""
    active = db.query(WatchEvent).filter(
        WatchEvent.profile_id == profile_id,
        WatchEvent.superseded_at.is_(None),
        WatchEvent.watched_date <= today,
    )
    recent = (
        active.with_entities(
            WatchEvent.movie_id, Movie.title.label("movie_title"), Movie.release_year.label("movie_year"),
            WatchEvent.rating, WatchEvent.tags, WatchEvent.watched_date, WatchEvent.is_rewatch,
        )
        .join(Movie, Movie.id == WatchEvent.movie_id)
        .order_by(WatchEvent.watched_date.desc(), WatchEvent.id.desc())
        .limit(10)
        .all()
    )
    if not recent:
        return None, []
    distinct = active.filter(
        WatchEvent.watched_date >= today.replace(month=1, day=1),
    ).with_entities(func.count(WatchEvent.movie_id.distinct())).scalar()
    return distinct, recent
