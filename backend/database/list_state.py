"""Membership evidence for public lists in an already authorized group."""

from typing import Collection

from sqlalchemy import and_, func, select

from .models import MovieList, MovieListItem


def public_list_memberships(profile_ids: Collection[int], *, list_id: int | None = None):
    """Compare the most recent list headers with the last saved sets of films.

    A missing membership file preserves the old rows for recovery. Their
    timestamps must not advance with the header. Before import provenance was
    recorded, a zero count could also mean the count was never supplied.
    """
    captured = func.count(MovieListItem.id)
    conflict = and_(
        MovieList.last_seen_profile_sync_id.is_not(None),
        MovieList.movie_count.is_not(None),
        captured != MovieList.movie_count,
    )
    snapshot = (
        select(
            MovieList.id,
            MovieList.profile_id,
            MovieList.last_seen_profile_sync_id.label("header_sync_id"),
            func.min(MovieListItem.last_seen_profile_sync_id).label("items_sync_id"),
            captured.label("captured"),
            conflict.label("conflict"),
        )
        .select_from(MovieList)
        .outerjoin(MovieListItem, and_(
            MovieListItem.movie_list_id == MovieList.id, MovieListItem.removed_at.is_(None)
        ))
        .where(
            MovieList.profile_id.in_(profile_ids),
            MovieList.is_public.is_(True),
            MovieList.removed_at.is_(None),
        )
        .group_by(MovieList.id, MovieList.profile_id, MovieList.last_seen_profile_sync_id, MovieList.movie_count)
    )
    if list_id is not None:
        snapshot = snapshot.where(MovieList.id == list_id)
    return snapshot.subquery()


def usable_public_list_ids(profile_ids: Collection[int]):
    """Keep a mismatched list out of progress totals and shared picks."""
    memberships = public_list_memberships(profile_ids)
    return select(memberships.c.id).where(~memberships.c.conflict)
