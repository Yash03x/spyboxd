from __future__ import annotations

from datetime import date
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from auth import ClerkUser, get_current_user
from database.connection import get_db
from services.discovery import build_discovery
from services.insights import InsightRequestError, InsightsService
from services.profile_access import ensure_app_user, scoped_profiles
from services.research import build_research, evaluate_recommendations
from services.wrapped import build_wrapped


router = APIRouter(prefix="/api", tags=["insights"])


@router.get("/wrapped")
def get_wrapped(
    response: Response,
    subject: Optional[str] = Query(default=None, min_length=1, max_length=100),
    group: bool = Query(default=False),
    year: int = Query(default=2026, ge=1901),
    profiles: Optional[List[str]] = Query(default=None),
    db: Session = Depends(get_db),
    user: ClerkUser = Depends(get_current_user),
):
    response.headers["Cache-Control"] = "private, no-store"
    try:
        return build_wrapped(_service(db, user), subject, year, profiles=profiles, group=group)
    except InsightRequestError as exc:
        raise _translate_request_error(exc) from exc


@router.get("/discovery")
def get_discovery(
    response: Response,
    profiles: List[str] = Query(...),
    days: int = Query(default=30, ge=1, le=90),
    db: Session = Depends(get_db),
    user: ClerkUser = Depends(get_current_user),
):
    response.headers["Cache-Control"] = "private, no-store"
    try:
        return build_discovery(_service(db, user), profiles, days=days)
    except InsightRequestError as exc:
        raise _translate_request_error(exc) from exc


@router.get("/research")
def get_research(
    profiles: List[str] = Query(...),
    compare_profiles: Optional[List[str]] = Query(default=None),
    from_date: Optional[date] = Query(default=None, alias="from"),
    to_date: Optional[date] = Query(default=None, alias="to"),
    basis: str = Query(default="watched", pattern="^(watched|logged)$"),
    dimension: str = Query(default="genre", pattern="^(genre|director|language|country|decade)$"),
    trait: str = Query(default="", max_length=200),
    q: str = Query(default="", max_length=200),
    movie_id: Optional[int] = Query(default=None, gt=0),
    sort: str = Query(default="newest", pattern="^(newest|oldest|title|rating)$"),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=10000),
    db: Session = Depends(get_db),
    user: ClerkUser = Depends(get_current_user),
):
    try:
        return build_research(_service(db, user), profiles, comparison=compare_profiles or [],
                              start=from_date, end=to_date, basis=basis, dimension=dimension,
                              trait=trait, search=q, movie_id=movie_id, sort=sort, offset=offset, limit=limit)
    except InsightRequestError as exc:
        raise _translate_request_error(exc) from exc


@router.get("/recommendation-evaluation")
def get_recommendation_evaluation(
    profiles: List[str] = Query(...),
    db: Session = Depends(get_db),
    user: ClerkUser = Depends(get_current_user),
):
    try:
        return evaluate_recommendations(_service(db, user), profiles)
    except InsightRequestError as exc:
        raise _translate_request_error(exc) from exc


def _service(db: Session, user: ClerkUser, scope: Optional[str] = None) -> InsightsService:
    if user.is_admin and scope != "tracked":
        ensure_app_user(db, user)
        return InsightsService(db)
    return InsightsService(
        db,
        allowed_profile_ids=[profile.id for profile in scoped_profiles(db, user, scope)],
    )


def _translate_request_error(exc: InsightRequestError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail)


@router.get("/data-coverage")
def get_data_coverage(
    profiles: Optional[List[str]] = Query(default=None),
    db: Session = Depends(get_db),
    user: ClerkUser = Depends(get_current_user),
):
    """Report source-backed coverage before an insight is presented as complete."""
    try:
        return _service(db, user).data_coverage(profiles or [])
    except InsightRequestError as exc:
        raise _translate_request_error(exc) from exc


@router.get("/pair-dossier")
def get_pair_dossier(
    profiles: List[str] = Query(...),
    gap_days: int = Query(default=7, ge=0, le=30),
    db: Session = Depends(get_db),
    user: ClerkUser = Depends(get_current_user),
):
    """Deep comparison for exactly two profiles, including timing evidence."""
    try:
        return _service(db, user).pair_dossier(profiles, gap_days=gap_days)
    except InsightRequestError as exc:
        raise _translate_request_error(exc) from exc


@router.get("/signal-calendar")
def get_signal_calendar(
    profiles: List[str] = Query(...),
    gap_days: int = Query(default=1, ge=0, le=30),
    from_date: Optional[date] = Query(default=None, alias="from"),
    to_date: Optional[date] = Query(default=None, alias="to"),
    db: Session = Depends(get_db),
    user: ClerkUser = Depends(get_current_user),
):
    """Calendar-ready co-watch events for a selected group."""
    try:
        return _service(db, user).signal_calendar(
            profiles,
            gap_days=gap_days,
            from_date=from_date,
            to_date=to_date,
        )
    except InsightRequestError as exc:
        raise _translate_request_error(exc) from exc


@router.get("/rewatch-echoes")
def get_rewatch_echoes(
    profiles: List[str] = Query(...),
    gap_days: int = Query(default=1, ge=0, le=30),
    limit: int = Query(default=100, ge=1, le=200),
    db: Session = Depends(get_db),
    user: ClerkUser = Depends(get_current_user),
):
    """Find close-watch signals where at least one observed watch is a rewatch."""
    try:
        return _service(db, user).rewatch_echoes(
            profiles,
            gap_days=gap_days,
            limit=limit,
        )
    except InsightRequestError as exc:
        raise _translate_request_error(exc) from exc


@router.get("/taste-dna")
def get_taste_dna(
    profiles: List[str] = Query(...),
    dimensions: str = Query(
        default="genre,director,actor,language,country,decade,keyword,runtime",
    ),
    limit: int = Query(default=12, ge=1, le=50),
    sort: str = Query(default="alignment", pattern="^(alignment|watched)$"),
    neighbors: bool = Query(default=True),
    db: Session = Depends(get_db),
    user: ClerkUser = Depends(get_current_user),
):
    """Explain shared and contrasting taste traits from observed ratings."""
    requested_dimensions = [
        value.strip().lower()
        for value in dimensions.split(",")
        if value.strip()
    ]
    try:
        return _service(db, user).taste_dna(
            profiles,
            dimensions=requested_dimensions,
            limit=limit,
            sort_by=sort,
            include_neighbors=neighbors,
        )
    except InsightRequestError as exc:
        raise _translate_request_error(exc) from exc


@router.get("/taste-timeline")
def get_taste_timeline(
    profiles: List[str] = Query(...),
    dimensions: str = Query(default="genre,director,decade"),
    from_year: Optional[int] = Query(default=None, ge=1800, le=2200),
    to_year: Optional[int] = Query(default=None, ge=1800, le=2200),
    trait_limit: int = Query(default=5, ge=1, le=20),
    year_limit: int = Query(default=30, ge=1, le=100),
    db: Session = Depends(get_db),
    user: ClerkUser = Depends(get_current_user),
):
    """Summarize dated, event-level taste by year and meteorological season."""
    requested_dimensions = [
        value.strip().lower()
        for value in dimensions.split(",")
        if value.strip()
    ]
    try:
        return _service(db, user).taste_timeline(
            profiles,
            dimensions=requested_dimensions,
            from_year=from_year,
            to_year=to_year,
            trait_limit=trait_limit,
            year_limit=year_limit,
        )
    except InsightRequestError as exc:
        raise _translate_request_error(exc) from exc


@router.get("/public-lists")
def get_public_lists(
    profiles: Optional[List[str]] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=2_147_483_647),
    db: Session = Depends(get_db),
    user: ClerkUser = Depends(get_current_user),
):
    """Page selected public lists, with totals across all matching lists."""
    try:
        return _service(db, user).public_lists(profiles or [], limit=limit, offset=offset)
    except InsightRequestError as exc:
        raise _translate_request_error(exc) from exc


@router.get("/watch-together")
def get_watch_together(
    profiles: List[str] = Query(...),
    scope: Optional[str] = Query(default=None, pattern="^(tracked|global)$"),
    mode: str = Query(
        default="unseen_pick",
        pattern="^(watchlist_overlap|unseen_pick|collective_blind_spots|list_mission)$",
    ),
    list_id: Optional[int] = Query(default=None, ge=1),
    region: str = Query(default="ALL", pattern="^(?:[A-Za-z]{2}|[Aa][Ll][Ll])$"),
    max_runtime: Optional[int] = Query(default=None, ge=1, le=1000),
    genre: Optional[str] = Query(default=None, max_length=100),
    availability: Optional[str] = Query(default=None, max_length=100),
    rewatch: str = Query(default="allow", pattern="^(allow|unseen)$"),
    limit: int = Query(default=30, ge=1, le=100),
    db: Session = Depends(get_db),
    user: ClerkUser = Depends(get_current_user),
):
    """Recommend transparent group candidates without inventing missing watchlists."""
    try:
        return _service(db, user, scope).watch_together(
            profiles,
            mode=mode,
            region=region.upper(),
            max_runtime=max_runtime,
            genre=genre,
            availability=availability,
            rewatch=rewatch,
            limit=limit,
            list_id=list_id,
        )
    except InsightRequestError as exc:
        raise _translate_request_error(exc) from exc


@router.get("/watch-provider-regions")
def get_watch_provider_regions(
    scope: Optional[str] = Query(default=None, pattern="^(tracked|global)$"),
    db: Session = Depends(get_db),
    user: ClerkUser = Depends(get_current_user),
):
    """List countries represented in the cached TMDB watch-provider payloads."""

    return _service(db, user, scope).watch_provider_regions()
