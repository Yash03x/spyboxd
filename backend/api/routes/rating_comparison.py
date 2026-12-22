"""Rating comparison: one profile's ratings against its circle and Letterboxd."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from auth import ClerkUser, get_current_user
from database.connection import get_db
from services.profile_access import accessible_profiles, require_profile_access
from services.rating_comparison import DEFAULT_LIMIT, MAX_LIMIT, build_rating_comparison


router = APIRouter(prefix="/api", tags=["rating comparison"])


@router.get("/profiles/{username}/rating-comparison")
def get_rating_comparison(
    username: str,
    limit: int = Query(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    db: Session = Depends(get_db),
    user: ClerkUser = Depends(get_current_user),
):
    """Whether this profile runs generous or harsh relative to its own circle.

    Every authorized tracked profile's rating for the same film is already held
    locally, so each film carries a group average taken over the *other*
    authorized profiles who rated it -- never over this one, which would
    correlate a member with themselves. Letterboxd can only ever show its own
    site-wide average, which is why this comparison does not exist there.

    ``summary`` also reports the same profile against Letterboxd's own crowd
    average, the single external reference point here. Those figures stay null
    for any film the crowd-average backfill has not reached; everything else is
    unaffected.
    """

    profile = require_profile_access(db, user, username)
    authorized_profile_ids = [
        visible_profile.id for visible_profile in accessible_profiles(db, user)
    ]
    return build_rating_comparison(
        db,
        profile,
        authorized_profile_ids=authorized_profile_ids,
        limit=limit,
    )
