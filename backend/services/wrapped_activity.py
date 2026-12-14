"""Non-diary activity. Source dates only, never ingestion or removal timestamps."""
from datetime import date

from sqlalchemy import literal, select, union_all

from database.models import MemberComment, Movie, MovieList, ProfileFilm, Review, WatchEvent, WatchlistItem


def unseen_query(ids, year):
    """Current queue, not a reconstruction of past watchlist state."""
    queued = select(WatchlistItem.movie_id).where(
        WatchlistItem.profile_id.in_(ids), WatchlistItem.removed_at.is_(None),
    )
    watched = select(ProfileFilm.movie_id).where(
        ProfileFilm.profile_id.in_(ids), ProfileFilm.removed_at.is_(None),
    )
    logged = select(WatchEvent.movie_id).where(
        WatchEvent.profile_id.in_(ids), WatchEvent.superseded_at.is_(None),
    )
    return select(
        Movie.title, Movie.release_year.label("year"), Movie.letterboxd_average_rating.label("rating"),
        Movie.letterboxd_rating_count.label("ratings"),
    ).where(
        Movie.id.in_(queued), Movie.id.not_in(watched), Movie.id.not_in(logged),
        Movie.release_year == year, Movie.letterboxd_average_rating >= 3.5,
    ).order_by(Movie.letterboxd_average_rating.desc(), Movie.letterboxd_rating_count.desc().nullslast(),
               Movie.title, Movie.id).limit(5)


def activity_query(ids, end):
    start = date(end.year - 1, 1, 1)

    def source(model, kind, day, value=None, title=None, *conditions):
        return select(
            literal(kind).label("kind"), model.profile_id, day.label("day"),
            (literal(None) if value is None else value).label("value"),
            (literal(None) if title is None else title).label("title"),
        ).where(model.profile_id.in_(ids), day.between(start, end), *conditions)

    # Removed watchlist entries are useful evidence of earlier additions. No
    # inference that a removal was the result of a watch, or happened that day.
    return union_all(
        source(WatchlistItem, "added", WatchlistItem.added_date, WatchlistItem.movie_id),
        source(Review, "review", Review.published_date, Review.likes_count, Review.movie_title,
               Review.removed_at.is_(None)),
        source(MovieList, "list", MovieList.published_date, None, None,
               MovieList.removed_at.is_(None), MovieList.is_public.is_(True)),
        source(MemberComment, "comment", MemberComment.commented_date, None, None,
               MemberComment.removed_at.is_(None)),
    )


def summarize_activity(rows, events, end):
    period = [r for r in rows if r.day.year == end.year and r.day <= end]
    watched = {(r.profile_id, r.movie_id): r.watched_date for r in events}
    added = [r for r in period if r.kind == "added"]
    reviews = [r for r in period if r.kind == "review"]
    top = max((r for r in reviews if r.value and r.value > 0),
              key=lambda r: (r.value, r.day, r.title), default=None)
    return {
        "added": len(added) or None,
        "watched": sum(watched.get((r.profile_id, r.value), date.min) >= r.day for r in added)
        if added else None,
        "lists": sum(r.kind == "list" for r in period) or None,
        "comments": sum(r.kind == "comment" for r in period) or None,
        "published": len(reviews) or None,
        "review": {"film": top.title, "likes": top.value} if top else None,
    }
