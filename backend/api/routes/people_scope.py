"""Resolve the monitored or global roster for People comparisons."""

from typing import Literal

from fastapi import HTTPException
from sqlalchemy.orm import Session

from auth import ClerkUser
from database.models import Profile
from services.profile_access import require_profile_access, scoped_profiles

PeopleScope = Literal["tracked", "global"]


def comparison_roster(db: Session, user: ClerkUser, scope: PeopleScope | None) -> list[Profile]:
    return [
        profile for profile in scoped_profiles(db, user, scope)
        if profile.is_active and profile.scraping_status == "completed"
    ]


def comparison_subject(
    db: Session, user: ClerkUser, username: str, scope: PeopleScope | None,
) -> tuple[Profile, list[int]]:
    profile = require_profile_access(db, user, username)
    roster_ids = [member.id for member in comparison_roster(db, user, scope)]
    # An admin can access a profile globally without monitoring it personally.
    if profile.id not in roster_ids:
        raise HTTPException(status_code=404, detail="Profile not found")
    return profile, roster_ids
