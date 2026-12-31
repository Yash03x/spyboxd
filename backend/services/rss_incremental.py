from __future__ import annotations

import hashlib
import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Dict, List, Optional, Sequence
from urllib.parse import quote, urlparse

import requests
from bs4 import BeautifulSoup
from sqlalchemy import and_, func, or_
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, aliased

from database.models import (
    Movie,
    Profile,
    ProfileFeedState,
    ProfileFilm,
    ProfileSync,
    Rating,
    Review,
    SyncDataset,
    WatchEvent,
)
from services.import_contracts import (
    MovieIdentity,
    clean_text,
    diary_event_key,
    parse_boolean,
    parse_integer,
    slug_from_url,
)
from services.movie_resolver import MovieResolver
from services.profile_ingestion_lock import lock_profile_ingestion
from services.profile_changes import capture_profile_state, record_profile_changes


MAX_RSS_BYTES = 2 * 1024 * 1024
RSS_IMPORTER_VERSION = "2"
DEFAULT_INTERVAL_SECONDS = 10 * 60
DEFAULT_MAX_BACKOFF_SECONDS = 24 * 60 * 60
DEFAULT_LEASE_SECONDS = 5 * 60
_HTTP_TIMEOUT = (5, 20)
_USER_AGENT = "Spyboxd-RSS/1.0 (+https://spyboxd.com)"


class RSSFeedError(ValueError):
    """Raised when a feed cannot be accepted without risking bad data."""


class RSSFeedTooLarge(RSSFeedError):
    """Raised before parsing when a response exceeds the bounded RSS size."""


@dataclass(frozen=True)
class RSSFeedItem:
    guid: str
    content_sha256: str
    title: str
    release_year: Optional[int]
    watched_date: date
    published_at: Optional[datetime]
    published_date: Optional[date]
    rating: Optional[float]
    is_rewatch: Optional[bool]
    is_liked: Optional[bool]
    has_review: bool
    review_text: str
    contains_spoilers: bool
    source_url: str
    letterboxd_slug: str
    movie_url: str
    poster_url: Optional[str]
    tmdb_id: Optional[int]
    position: int


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _aware_utc(value: Optional[datetime]) -> datetime:
    if value is None:
        return _utcnow()
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _comparable_utc(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    return _aware_utc(value)


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].rsplit(":", 1)[-1]


def _child_text(element: ET.Element, name: str) -> Optional[str]:
    for child in element:
        if _local_name(child.tag) == name:
            return clean_text(child.text)
    return None


def _bounded_rating(value: Optional[str]) -> Optional[float]:
    if value is None:
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if 0.5 <= parsed <= 5.0 and (parsed * 2).is_integer() else None


def _parse_pub_date(value: Optional[str]) -> tuple[Optional[datetime], Optional[date]]:
    if not value:
        return None, None
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError, OverflowError):
        return None, None
    published_date = parsed.date()
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc), published_date


def _parse_retry_after(value: Optional[str], now: datetime) -> Optional[datetime]:
    if not value:
        return None
    stripped = value.strip()
    if stripped.isdigit():
        return now + timedelta(seconds=int(stripped))
    try:
        parsed = parsedate_to_datetime(stripped)
    except (TypeError, ValueError, OverflowError):
        return None
    return _aware_utc(parsed)


def _safe_letterboxd_link(value: Optional[str]) -> tuple[str, str, str]:
    link = clean_text(value, max_length=500)
    if not link:
        raise RSSFeedError("RSS watch item is missing its Letterboxd link")
    parsed = urlparse(link)
    if parsed.scheme != "https" or (parsed.hostname or "").casefold() != "letterboxd.com":
        raise RSSFeedError("RSS watch item contains a non-Letterboxd link")
    slug = slug_from_url(link)
    if not slug:
        raise RSSFeedError("RSS watch item link has no film slug")
    return link, slug, f"https://letterboxd.com/film/{quote(slug, safe='-')}/"


def _description_fields(raw_description: Optional[str]) -> tuple[Optional[str], str, bool]:
    """Return a safe poster URL and plain review text; raw HTML never escapes."""

    if not raw_description:
        return None, "", False
    soup = BeautifulSoup(raw_description, "html.parser")
    poster_url = None
    image = soup.find("img")
    if image is not None:
        candidate = clean_text(image.get("src"), max_length=500)
        if candidate:
            parsed = urlparse(candidate)
            hostname = (parsed.hostname or "").casefold()
            if parsed.scheme == "https" and (
                hostname == "ltrbxd.com" or hostname.endswith(".ltrbxd.com")
            ):
                poster_url = candidate
    for unsafe in soup.find_all(["script", "style", "template", "iframe", "object"]):
        unsafe.decompose()
    for image_element in soup.find_all("img"):
        image_element.decompose()
    plain_text = soup.get_text("\n", strip=True)
    plain_text = re.sub(r"\n{3,}", "\n\n", plain_text).strip()[:20000]
    spoiler = bool(re.search(r"\b(?:contains?|may contain) spoilers?\b", plain_text, re.I))
    return poster_url, plain_text, spoiler


def _item_digest(payload: Dict[str, Any]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def parse_letterboxd_rss(payload: bytes, *, max_bytes: int = MAX_RSS_BYTES) -> List[RSSFeedItem]:
    """Parse the bounded public RSS format into typed, sanitized watch items.

    ``letterboxd:watchedDate`` is the only accepted watch date. ``pubDate`` is
    retained solely as publication/review provenance and is never substituted
    for a missing watch date.
    """

    effective_max_bytes = min(max(int(max_bytes), 1), MAX_RSS_BYTES)
    if len(payload) > effective_max_bytes:
        raise RSSFeedTooLarge(f"RSS response exceeds {effective_max_bytes} bytes")
    lowered_payload = payload.lower()
    if b"<!doctype" in lowered_payload or b"<!entity" in lowered_payload:
        raise RSSFeedError("RSS document type declarations are not accepted")
    try:
        root = ET.fromstring(payload)
    except ET.ParseError as exc:
        raise RSSFeedError("RSS response is not valid XML") from exc
    if _local_name(root.tag).casefold() != "rss":
        raise RSSFeedError("response is not an RSS document")

    parsed_items: List[RSSFeedItem] = []
    seen_guids: Dict[str, str] = {}
    seen_entries: set[str] = set()
    for position, element in enumerate(
        (node for node in root.iter() if _local_name(node.tag) == "item"),
        start=1,
    ):
        watched_raw = _child_text(element, "watchedDate")
        if not watched_raw:
            # Letterboxd includes custom-list entries in the same RSS channel.
            # They are not diary evidence and must not become watch events.
            continue
        try:
            watched_date = date.fromisoformat(watched_raw)
        except ValueError as exc:
            raise RSSFeedError("RSS watch item has an invalid watchedDate") from exc

        title = clean_text(_child_text(element, "filmTitle"), max_length=300)
        if not title:
            raise RSSFeedError("RSS watch item is missing filmTitle")
        source_url, slug, movie_url = _safe_letterboxd_link(_child_text(element, "link"))
        raw_guid = clean_text(_child_text(element, "guid"), max_length=200)
        description = _child_text(element, "description")
        poster_url, plain_text, contains_spoilers = _description_fields(description)
        published_at, published_date = _parse_pub_date(_child_text(element, "pubDate"))
        release_year = parse_integer(_child_text(element, "filmYear"), minimum=1800)
        rating = _bounded_rating(_child_text(element, "memberRating"))
        rewatch = _child_text(element, "rewatch")
        like = _child_text(element, "memberLike")
        is_rewatch = parse_boolean(rewatch) if rewatch is not None else None
        is_liked = parse_boolean(like) if like is not None else None
        tmdb_id = parse_integer(_child_text(element, "movieId"), minimum=1)
        has_review = bool(raw_guid and raw_guid.casefold().startswith("letterboxd-review-"))

        semantic_payload = {
            "guid": raw_guid,
            "title": title,
            "year": release_year,
            "watched_date": watched_date.isoformat(),
            "published_at": published_at.isoformat() if published_at else None,
            "rating": rating,
            "rewatch": is_rewatch,
            "liked": is_liked,
            "review": plain_text if has_review else "",
            "source_url": source_url,
            "slug": slug,
            "poster_url": poster_url,
            "tmdb_id": tmdb_id,
        }
        content_sha256 = _item_digest(semantic_payload)
        guid = raw_guid or f"letterboxd-content-{content_sha256}"
        prior_digest = seen_guids.get(guid)
        if prior_digest is not None:
            if prior_digest != content_sha256:
                raise RSSFeedError("RSS contains conflicting entries for one GUID")
            continue
        seen_guids[guid] = content_sha256
        # Review and watch GUIDs can identify the same viewing. Detect
        # conflicts across the entire window before skipping unchanged rows.
        entry = _event_entry_key(guid)
        if entry in seen_entries:
            raise RSSFeedError("Multiple RSS items claim the same diary entry")
        seen_entries.add(entry)
        parsed_items.append(
            RSSFeedItem(
                guid=guid,
                content_sha256=content_sha256,
                title=title,
                release_year=release_year,
                watched_date=watched_date,
                published_at=published_at,
                published_date=published_date,
                rating=rating,
                is_rewatch=is_rewatch,
                is_liked=is_liked,
                has_review=has_review,
                review_text=plain_text if has_review else "",
                contains_spoilers=contains_spoilers if has_review else False,
                source_url=source_url,
                letterboxd_slug=slug,
                movie_url=movie_url,
                poster_url=poster_url,
                tmdb_id=tmdb_id,
                position=position,
            )
        )
    return parsed_items


def _default_feed_url(username: str) -> str:
    return f"https://letterboxd.com/{quote(username.strip(), safe='-_')}/rss/"


def _validate_feed_url(url: str, username: str) -> None:
    parsed = urlparse(url)
    expected_path = f"/{quote(username.strip(), safe='-_')}/rss/".casefold()
    if (
        parsed.scheme != "https"
        or (parsed.hostname or "").casefold() != "letterboxd.com"
        or parsed.path.casefold() != expected_path
        or parsed.query
        or parsed.fragment
    ):
        raise RSSFeedError("profile feed URL is not the expected Letterboxd RSS endpoint")


def _ensure_feed_state(db: Session, profile: Profile) -> ProfileFeedState:
    state = db.query(ProfileFeedState).filter(ProfileFeedState.profile_id == profile.id).first()
    if state is None:
        state = ProfileFeedState(
            profile_id=profile.id,
            feed_url=_default_feed_url(profile.username),
            activity_guids=[],
            consecutive_failures=0,
            requires_full_sync=False,
        )
        db.add(state)
        db.flush()
    return state


def _authoritative_baseline(db: Session, profile_id: int) -> Optional[ProfileSync]:
    return (
        db.query(ProfileSync)
        .filter(
            ProfileSync.profile_id == profile_id,
            ProfileSync.status == "completed",
            ProfileSync.source_kind != "rss_incremental",
            ProfileSync.datasets.any(
                and_(
                    SyncDataset.dataset_name == "films",
                    SyncDataset.is_authoritative.is_(True),
                )
            ),
            ProfileSync.datasets.any(
                and_(
                    SyncDataset.dataset_name == "diary",
                    SyncDataset.is_authoritative.is_(True),
                )
            ),
        )
        .order_by(ProfileSync.completed_at.desc().nullslast(), ProfileSync.id.desc())
        .first()
    )


def due_profiles(db: Session, *, now: Optional[datetime] = None, limit: int = 50) -> List[Profile]:
    """Return active profiles that are due and are not held by a live lease."""

    instant = _aware_utc(now)
    bounded_limit = min(max(int(limit), 1), 500)
    return (
        db.query(Profile)
        .outerjoin(ProfileFeedState, ProfileFeedState.profile_id == Profile.id)
        .filter(
            Profile.is_active.is_(True),
            or_(
                ProfileFeedState.profile_id.is_(None),
                and_(
                    or_(
                        ProfileFeedState.next_poll_at.is_(None),
                        ProfileFeedState.next_poll_at <= instant,
                    ),
                    or_(
                        ProfileFeedState.lease_until.is_(None),
                        ProfileFeedState.lease_until <= instant,
                    ),
                ),
            ),
        )
        .order_by(ProfileFeedState.next_poll_at.asc().nullsfirst(), Profile.id.asc())
        .limit(bounded_limit)
        .all()
    )


def acquire_profile_feed_lease(
    db: Session,
    profile_id: int,
    *,
    now: Optional[datetime] = None,
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
) -> bool:
    """Acquire and commit a short per-profile lease for a poller process."""

    instant = _aware_utc(now)
    profile = db.query(Profile).filter(Profile.id == profile_id, Profile.is_active.is_(True)).first()
    if profile is None:
        return False
    try:
        _ensure_feed_state(db, profile)
        db.commit()
    except IntegrityError:
        # Another worker may have inserted the one-to-one state after our
        # initial due-profile query. Roll back and compete only on the atomic
        # lease UPDATE below.
        db.rollback()
    # Persist initial state before the conditional update. The UPDATE predicate
    # itself is the compare-and-set, so concurrent workers cannot both acquire
    # an expired lease on PostgreSQL.
    acquired = (
        db.query(ProfileFeedState)
        .filter(
            ProfileFeedState.profile_id == profile_id,
            or_(
                ProfileFeedState.lease_until.is_(None),
                ProfileFeedState.lease_until <= instant,
            ),
        )
        .update(
            {
                ProfileFeedState.lease_until: instant
                + timedelta(seconds=max(int(lease_seconds), 30))
            },
            # Keep cached state in sync: production does not expire on
            # commit, so clearing an apparently null lease could be a no-op.
            synchronize_session="fetch",
        )
    )
    db.commit()
    return bool(acquired)


def _response_header(response: Any, name: str, max_length: int) -> Optional[str]:
    headers = getattr(response, "headers", {}) or {}
    return clean_text(headers.get(name), max_length=max_length)


def _read_limited_content(response: Any, max_bytes: int) -> bytes:
    content_length = _response_header(response, "Content-Length", 50)
    if content_length:
        try:
            parsed_length = int(content_length)
        except ValueError:
            parsed_length = None
        if parsed_length is not None and parsed_length > max_bytes:
            raise RSSFeedTooLarge(f"RSS response exceeds {max_bytes} bytes")

    chunks: List[bytes] = []
    total = 0
    iterator = getattr(response, "iter_content", None)
    if callable(iterator):
        source = iterator(chunk_size=64 * 1024)
    else:
        source = (getattr(response, "content", b""),)
    for chunk in source:
        if not chunk:
            continue
        total += len(chunk)
        if total > max_bytes:
            raise RSSFeedTooLarge(f"RSS response exceeds {max_bytes} bytes")
        chunks.append(bytes(chunk))
    return b"".join(chunks)


def _entry_tokens(guid: str) -> set[str]:
    return {guid, _event_entry_key(guid)}


def _event_entry_key(guid: str) -> str:
    # Only these Letterboxd IDs correspond to numeric full-loader viewing
    # IDs. Never match an arbitrary trailing digit from a content digest.
    match = re.fullmatch(r"letterboxd-(?:watch|review)-(\d+)", guid)
    return match.group(1) if match else guid


def _observation_key(item: RSSFeedItem) -> str:
    # A viewing can switch between a watch and a review GUID. Keep the
    # stable entry identifier out of the persisted sync manifest.
    return hashlib.sha256(_event_entry_key(item.guid).encode("utf-8")).hexdigest()


def _member_observations(
    items: Sequence[RSSFeedItem], previous: Dict[str, Dict[str, Any]],
) -> Dict[str, Dict[str, Any]]:
    """Remember the last explicit member values in this bounded feed window."""
    observations = {}
    for item in items[:250]:
        key = _observation_key(item)
        values = previous.get(key, {}).copy()
        if item.rating is not None:
            values["rating"] = item.rating
        if item.is_liked is not None:
            values["liked"] = item.is_liked
        observations[key] = values
    return observations


def _has_feed_overlap(db: Session, profile_id: int, items: Sequence[RSSFeedItem]) -> bool:
    tokens = sorted({token for item in items for token in _entry_tokens(item.guid)})
    if not tokens:
        return False
    return (
        db.query(WatchEvent.id)
        .filter(
            WatchEvent.profile_id == profile_id,
            # Pre-diary migrations used a local rating PK, not a viewing ID.
            WatchEvent.source_kind != "legacy_rating_snapshot",
            WatchEvent.source_entry_id.in_(tokens),
        )
        .first()
        is not None
    )


def _find_entry(db: Session, profile_id: int, item: RSSFeedItem, event_key: str) -> Optional[WatchEvent]:
    # The full import may have resolved a translated title or an old RSS
    # slug to a different canonical film. Respect its viewing ID *before*
    # resolving the slug or reactivating a retired profile-film alias.
    return (
        db.query(WatchEvent)
        .filter(
            WatchEvent.profile_id == profile_id,
            WatchEvent.source_kind != "legacy_rating_snapshot",
            or_(WatchEvent.event_key == event_key, WatchEvent.source_entry_id.in_(_entry_tokens(item.guid))),
        )
        .order_by(
            WatchEvent.superseded_at.is_(None).desc(),
            (WatchEvent.event_key == event_key).desc(),
            WatchEvent.id,
        )
        .first()
    )


def _known_alias(db: Session, profile_id: int, item: RSSFeedItem) -> Optional[Movie]:
    """A new viewing can use the former slug even after a full import."""
    if item.tmdb_id is None:
        return None
    # Match the unique TMDB ID and an active mapping for this exact slug.
    # A catalogue mapping learned elsewhere must also match both the stable
    # Letterboxd ID and release year. Only reuse the Movie, never a viewing,
    # rating value, or user-specific record. A slug that has since been
    # assigned to a different known film is not an alias.
    other = aliased(Movie)
    conflict = db.query(other.id).filter(
        other.id != Movie.id,
        other.letterboxd_slug == item.letterboxd_slug,
        or_(other.letterboxd_id.isnot(None), other.tmdb_id.isnot(None),
            other.tmdb_tv_id.isnot(None), other.tmdb_episode_id.isnot(None)),
    ).exists()
    return (
        db.query(Movie)
        .join(ProfileFilm, ProfileFilm.movie_id == Movie.id)
        .join(Rating, Rating.id == ProfileFilm.legacy_rating_id)
        .filter(
            Movie.tmdb_id == item.tmdb_id,
            ~conflict,
            ProfileFilm.removed_at.is_(None),
            Rating.profile_id == ProfileFilm.profile_id,
            or_(
                ProfileFilm.profile_id == profile_id,
                and_(
                    Movie.letterboxd_id.isnot(None),
                    Movie.letterboxd_id == Rating.letterboxd_id,
                    Movie.release_year.isnot(None),
                    Movie.release_year == item.release_year,
                ),
            ),
            Rating.movie_id == Movie.id,
            Rating.film_slug == item.letterboxd_slug,
            Rating.removed_at.is_(None),
        )
        .first()
    )


def _find_unkeyed_event(
    db: Session,
    *,
    profile_id: int,
    movie_id: int,
    item: RSSFeedItem,
    claimed_event_ids: set[int],
) -> Optional[WatchEvent]:
    # Owner exports do not expose viewing IDs. Reuse a unique baseline event
    # for the same film/date instead of manufacturing a duplicate.
    candidates = (
        db.query(WatchEvent)
        .filter(
            WatchEvent.profile_id == profile_id,
            WatchEvent.movie_id == movie_id,
            WatchEvent.source_entry_id.is_(None),
            WatchEvent.watched_date == item.watched_date,
            WatchEvent.superseded_at.is_(None),
        )
        .order_by(WatchEvent.id.asc())
        .all()
    )
    candidates = [candidate for candidate in candidates if candidate.id not in claimed_event_ids]
    if len(candidates) == 1:
        return candidates[0]
    exact = [
        candidate
        for candidate in candidates
        if bool(candidate.is_rewatch) == item.is_rewatch and candidate.rating == item.rating
    ]
    return exact[0] if len(exact) == 1 else None


def _find_or_create_profile_film(
    db: Session,
    *,
    profile_id: int,
    movie: Movie,
    sync: ProfileSync,
) -> tuple[ProfileFilm, bool]:
    profile_film = (
        db.query(ProfileFilm)
        .filter(ProfileFilm.profile_id == profile_id, ProfileFilm.movie_id == movie.id)
        .first()
    )
    created = profile_film is None
    if profile_film is None:
        profile_film = ProfileFilm(
            profile_id=profile_id,
            movie_id=movie.id,
            first_seen_profile_sync_id=sync.id,
            tags=[],
            watch_count=0,
            rewatch_count=0,
            is_liked=False,
            has_review=False,
        )
        db.add(profile_film)
        db.flush()
    profile_film.last_seen_profile_sync_id = sync.id
    profile_film.removed_at = None
    return profile_film, created


def _link_rating(
    db: Session, profile_film: ProfileFilm, movie: Movie, sync: ProfileSync,
) -> tuple[Optional[Rating], bool]:
    """Mirror an observation only when the legacy title/year key is safe.

    The normalized diary can distinguish films with the same title/year.
    The optional compatibility table cannot. Like partial imports, RSS must
    never retire, rename or take over a different film's rating.
    """
    profile_id = profile_film.profile_id
    rating = profile_film.legacy_rating
    if rating is None:
        rating = db.query(Rating).filter(
            Rating.profile_id == profile_id, Rating.movie_id == movie.id,
        ).first()
    if rating is None:
        rating = db.query(Rating).filter(
            Rating.profile_id == profile_id,
            Rating.movie_title == movie.title,
            Rating.movie_year == movie.release_year,
        ).first()
    created = rating is None
    if rating is None:
        rating = Rating(
            profile_id=profile_id,
            movie_title=movie.title,
            movie_year=movie.release_year,
            first_seen_profile_sync_id=sync.id,
            tags=[],
        )
        db.add(rating)
    else:
        if rating.profile_id != profile_id or rating.movie_id not in (None, movie.id):
            return None, False
        if rating.movie_id is None and (
            (rating.letterboxd_id and movie.letterboxd_id and rating.letterboxd_id != movie.letterboxd_id)
            or (rating.film_slug and movie.letterboxd_slug and rating.film_slug != movie.letterboxd_slug)
        ):
            return None, False
        if profile_film.legacy_rating_id != rating.id and rating.profile_film is not None:
            return None, False

    rating.movie_id = movie.id
    rating.letterboxd_id = rating.letterboxd_id or movie.letterboxd_id
    rating.film_slug = rating.film_slug or movie.letterboxd_slug
    rating.poster_url = rating.poster_url or movie.poster_url
    rating.last_seen_profile_sync_id = sync.id
    rating.removed_at = None
    profile_film.legacy_rating = rating
    return rating, created


def _review_source_key(
    profile_id: int,
    movie: Movie,
    published_date: Optional[date],
    occurrence: int,
) -> str:
    # This is deliberately byte-for-byte compatible with ingestion._stable_digest
    # and its review key inputs. A later authoritative refresh therefore reuses
    # the RSS-created review instead of reporting a false remove/add pair.
    parts = (
        profile_id,
        movie.canonical_key,
        published_date.isoformat() if published_date else None,
        occurrence,
    )
    raw = "|".join("" if part is None else str(part) for part in parts)
    return f"review:{hashlib.sha256(raw.encode('utf-8')).hexdigest()}"


def _find_review(
    db: Session,
    *,
    profile_id: int,
    movie_id: int,
    item: RSSFeedItem,
) -> Optional[Review]:
    review = (
        db.query(Review)
        .filter(
            Review.profile_id == profile_id,
            Review.source_url == item.source_url,
            Review.movie_id == movie_id,
            Review.removed_at.is_(None),
        )
        .first()
    )
    if review is not None:
        return review
    candidates = db.query(Review).filter(
        Review.profile_id == profile_id,
        Review.movie_id == movie_id,
        Review.removed_at.is_(None),
    )
    candidates = candidates.filter(Review.published_date == item.watched_date)
    rows = candidates.limit(2).all()
    return rows[0] if len(rows) == 1 else None


def _next_review_occurrence(
    db: Session,
    *,
    profile_id: int,
    movie_id: int,
    review_date: date,
) -> int:
    query = db.query(func.count(Review.id)).filter(
        Review.profile_id == profile_id,
        Review.movie_id == movie_id,
    )
    query = query.filter(Review.published_date == review_date)
    return int(query.scalar() or 0) + 1


def _upsert_rss_items(
    db: Session,
    *,
    profile: Profile,
    sync: ProfileSync,
    items: Sequence[RSSFeedItem],
    previous_observations: Dict[str, Dict[str, Any]],
    initial_seed: bool = False,
) -> tuple[Dict[str, int], List[RSSFeedItem]]:
    applied: List[RSSFeedItem] = []
    resolver = MovieResolver(db, sync.id)
    claimed_event_ids: set[int] = set()
    rating_observations: set[int] = set()
    like_observations: set[int] = set()
    impacted_movies: Dict[int, tuple[Movie, ProfileFilm]] = {}
    created_events = 0
    created_films = 0
    created_ratings = 0
    created_reviews = 0

    # Apply old-to-new so the most recent item supplies the film-level rating.
    ordered = sorted(
        items,
        key=lambda item: (
            item.watched_date,
            item.published_at or datetime.min.replace(tzinfo=timezone.utc),
            item.position,
        ),
    )
    for item in ordered:
        identity = MovieIdentity(
            title=item.title,
            release_year=item.release_year,
            letterboxd_slug=item.letterboxd_slug,
            letterboxd_url=item.movie_url,
            poster_url=item.poster_url,
        )
        event_key = diary_event_key(
            username=profile.username,
            identity=identity,
            watched_date=item.watched_date,
            occurrence=1,
            source_entry_id=_event_entry_key(item.guid),
        )
        event = _find_entry(db, profile.id, item, event_key)
        if event is not None:
            # Only a subsequent authoritative load may restore an entry
            # removed by a full import. RSS can lag that snapshot.
            if event.superseded_at is not None:
                continue
            movie = event.movie
            if event.id in claimed_event_ids:
                raise RSSFeedError("Multiple RSS items claim the same diary entry")
        else:
            movie = _known_alias(db, profile.id, item) or resolver.resolve(identity)
            event = _find_unkeyed_event(
                db, profile_id=profile.id, movie_id=movie.id, item=item,
                claimed_event_ids=claimed_event_ids,
            )
        # Direct matches bypass the resolver. Still enrich missing artwork,
        # without promoting a stale slug or replacing a canonical title.
        if item.poster_url and "empty-poster" not in item.poster_url and (
            not movie.poster_url or "empty-poster" in movie.poster_url
        ):
            movie.poster_url = item.poster_url
        movie.last_seen_profile_sync_id = sync.id
        applied.append(item)
        # A feed's movieId can refer to a retired record or to the wrong
        # media type. It may corroborate a known alias, but cannot create or
        # resurrect a provider link. Only the identity-aware job does that.
        profile_film, profile_film_created = _find_or_create_profile_film(
            db,
            profile_id=profile.id,
            movie=movie,
            sync=sync,
        )
        created_films += int(profile_film_created)
        impacted_movies[movie.id] = (movie, profile_film)

        event_created = event is None
        if event_created:
            event = WatchEvent(
                profile_id=profile.id,
                movie_id=movie.id,
                event_key=event_key,
                source_kind="rss_incremental",
                first_seen_profile_sync_id=sync.id,
                tags=[],
            )
            db.add(event)
            created_events += 1
        event.movie_id = movie.id
        event.profile_film = profile_film
        # The first successful fetch establishes the rolling RSS cursor. Keep
        # the authoritative snapshot's values for entries it already knew,
        # while still importing genuinely new entries that appeared after it.
        # Compare member fields with the previous *feed*, which may itself
        # disagree with the authoritative diary. An unrelated edit must not
        # copy that stale value to the event, review or current film.
        apply_revision = event_created or not initial_seed
        previous = previous_observations.get(_observation_key(item))
        rating_changed = item.rating is not None and (
            event_created or (previous is not None and item.rating != previous.get("rating"))
        )
        like_changed = item.is_liked is not None and (
            event_created or (previous is not None and item.is_liked != previous.get("liked"))
        )
        if apply_revision:
            event.watched_date = item.watched_date
            if rating_changed:
                event.rating = item.rating
            if item.is_rewatch is not None or event_created:
                event.is_rewatch = bool(item.is_rewatch)
            if like_changed:
                event.is_liked = bool(item.is_liked)
        event.has_review = bool(event.has_review or item.has_review)
        event.source_entry_id = event.source_entry_id or item.guid
        event.source_url = event.source_url or item.source_url
        event.source_row_number = event.source_row_number or item.position
        event.last_seen_profile_sync_id = sync.id
        db.flush()
        claimed_event_ids.add(event.id)
        if rating_changed:
            rating_observations.add(event.id)
        if like_changed:
            like_observations.add(event.id)

        if item.has_review:
            review = _find_review(
                db,
                profile_id=profile.id,
                movie_id=movie.id,
                item=item,
            )
            review_created = review is None
            if review_created:
                occurrence = _next_review_occurrence(
                    db,
                    profile_id=profile.id,
                    movie_id=movie.id,
                    review_date=item.watched_date,
                )
                review = Review(
                    profile_id=profile.id,
                    movie_id=movie.id,
                    source_review_key=_review_source_key(
                        profile.id,
                        movie,
                        item.watched_date,
                        occurrence,
                    ),
                    movie_title=movie.title,
                    movie_year=movie.release_year,
                    letterboxd_id=movie.letterboxd_id,
                    first_seen_profile_sync_id=sync.id,
                    tags=[],
                    likes_count=0,
                    comments_count=0,
                )
                db.add(review)
                created_reviews += 1
            review.movie_id = movie.id
            review.movie_title = movie.title
            review.movie_year = movie.release_year
            review.letterboxd_id = review.letterboxd_id or movie.letterboxd_id
            review.source_url = review.source_url or item.source_url
            # RSS pubDate is useful publication provenance and is independent
            # from the authoritative watch date. It can safely enrich an
            # existing review during the initial cursor seed without changing
            # the review's semantic activity date.
            if item.published_at is not None:
                review.published_at = item.published_at
            if review_created or not initial_seed:
                # The full-loader's Review_Date is the diary/watch date. Keep
                # that compatibility key here; the actual RSS publication
                # timestamp is preserved separately in published_at.
                review.published_date = item.watched_date
                if item.review_text or review_created:
                    review.review_text = item.review_text
                if rating_changed or review_created:
                    review.rating = item.rating
            # RSS exposes review prose but no authoritative spoiler flag. Do
            # not infer one from words such as "spoiler" inside the text.
            if review_created:
                review.contains_spoilers = False
            review.last_seen_profile_sync_id = sync.id
            review.removed_at = None

    db.flush()
    for movie_id, (movie, profile_film) in impacted_movies.items():
        events = (
            db.query(WatchEvent)
            .filter(
                WatchEvent.profile_id == profile.id,
                WatchEvent.movie_id == movie_id,
                WatchEvent.superseded_at.is_(None),
            )
            .order_by(WatchEvent.watched_date.asc(), WatchEvent.id.asc())
            .all()
        )
        if not events:
            continue
        latest = events[-1]
        latest_rated = next(
            (event for event in reversed(events) if event.rating is not None),
            None,
        )
        profile_film.first_watched_date = min(event.watched_date for event in events)
        profile_film.latest_watched_date = max(event.watched_date for event in events)
        profile_film.watch_count = len(events)
        profile_film.rewatch_count = sum(bool(event.is_rewatch) for event in events)
        # A diary rating may differ from the current film-level rating.
        # Seeding an old viewing or receiving an unrated rewatch must not
        # copy a historical value over the authoritative current one.
        if latest_rated is not None and latest_rated.id in rating_observations:
            profile_film.rating = latest_rated.rating
        if latest.id in like_observations:
            profile_film.is_liked = latest.is_liked
        profile_film.has_review = bool(
            any(event.has_review for event in events)
            or db.query(Review.id)
            .filter(
                Review.profile_id == profile.id,
                Review.movie_id == movie_id,
                Review.removed_at.is_(None),
            )
            .first()
        )
        rating, created = _link_rating(db, profile_film, movie, sync)
        created_ratings += int(created)
        if rating is not None:
            rating.rating = profile_film.rating
            rating.watched_date = latest.watched_date
            rating.is_rewatch = latest.is_rewatch
            rating.is_liked = profile_film.is_liked
        # Production sessions have autoflush disabled. The next movie must
        # see newly claimed title/year keys, and averages need the new values.
        db.flush()

    profile.total_reviews = (
        db.query(func.count(Review.id))
        .filter(Review.profile_id == profile.id, Review.removed_at.is_(None))
        .scalar()
        or 0
    )
    db.flush()
    return {
        "items": len(items),
        "superseded_items_skipped": len(items) - len(applied),
        "movies_touched": len(impacted_movies),
        "profile_films_created": created_films,
        "watch_events_created": created_events,
        "ratings_created": created_ratings,
        "reviews_created": created_reviews,
    }, applied


def _add_sync_datasets(
    db: Session,
    *,
    sync: ProfileSync,
    feed_sha256: str,
    items: Sequence[RSSFeedItem],
    applied: Sequence[RSSFeedItem],
    stats: Dict[str, int],
) -> None:
    counts = {
        "films": len({(item.letterboxd_slug, item.release_year) for item in items}),
        "ratings": sum(item.rating is not None for item in items),
        "diary": len(items),
        "reviews": sum(item.has_review for item in items),
        "likes": sum(bool(item.is_liked) for item in items),
    }
    imported = {
        "films": stats["movies_touched"],
        "ratings": sum(item.rating is not None for item in applied),
        "diary": len(applied),
        "reviews": sum(item.has_review for item in applied),
        "likes": sum(bool(item.is_liked) for item in applied),
    }
    for name in ("films", "ratings", "diary", "reviews", "likes"):
        db.add(
            SyncDataset(
                profile_sync_id=sync.id,
                dataset_name=name,
                source_filename=None,
                source_sha256=feed_sha256,
                source_row_count=counts[name],
                imported_row_count=imported[name],
                is_authoritative=False,
                metadata_payload={
                    "source_present": True,
                    "incremental": True,
                    "absence_is_not_a_deletion": True,
                },
            )
        )


def _next_after_failure(
    now: datetime,
    failures: int,
    interval_seconds: int,
    max_backoff_seconds: int,
) -> datetime:
    exponent = min(max(failures - 1, 0), 10)
    delay = min(max(int(interval_seconds), 60) * (2**exponent), max(int(max_backoff_seconds), 60))
    return now + timedelta(seconds=delay)


def _record_poll_failure(
    db: Session,
    *,
    profile_id: int,
    observed_baseline_id: Optional[int],
    now: datetime,
    message: str,
    http_status: Optional[int],
    interval_seconds: int,
    max_backoff_seconds: int,
    requires_full_sync: bool = False,
    reconciliation_reason: Optional[str] = None,
    retry_after_at: Optional[datetime] = None,
) -> Dict[str, Any]:
    db.rollback()
    lock_profile_ingestion(db, profile_id)
    profile = db.query(Profile).filter(Profile.id == profile_id).one()
    state = _ensure_feed_state(db, profile)
    latest_baseline = _authoritative_baseline(db, profile_id)
    baseline_advanced = bool(
        observed_baseline_id is not None
        and latest_baseline is not None
        and latest_baseline.id != observed_baseline_id
    )
    if requires_full_sync and baseline_advanced:
        # The failed request began against an older snapshot. A full import won
        # the lock after the rollback and established a newer reconciliation
        # boundary, so this stale overflow must not overwrite its immediate RSS
        # reseed schedule or surface a failure in operational health.
        state.lease_until = None
        db.commit()
        return {
            "status": "reconciled",
            "profile_id": profile_id,
            "username": profile.username,
            "requires_full_sync": False,
            "reconciled_by_profile_sync_id": latest_baseline.id,
            "next_poll_at": state.next_poll_at.isoformat() if state.next_poll_at else None,
        }
    failures = int(state.consecutive_failures or 0) + 1
    state.last_polled_at = now
    state.consecutive_failures = failures
    state.last_http_status = http_status
    state.last_error = clean_text(message, max_length=4000) or "RSS poll failed"
    if requires_full_sync and not baseline_advanced:
        state.requires_full_sync = True
        state.reconciliation_reason = clean_text(reconciliation_reason, max_length=4000)
    state.next_poll_at = _next_after_failure(
        now,
        failures,
        interval_seconds,
        max_backoff_seconds,
    )
    if retry_after_at is not None and retry_after_at > _aware_utc(state.next_poll_at):
        state.next_poll_at = retry_after_at
    state.lease_until = None
    db.commit()
    result = {
        "status": "failed",
        "profile_id": profile_id,
        "username": profile.username,
        "http_status": http_status,
        "error": state.last_error,
        "consecutive_failures": failures,
        "next_poll_at": state.next_poll_at.isoformat(),
        "requires_full_sync": bool(state.requires_full_sync),
    }
    return result


def _mark_success(
    db: Session,
    profile: Profile,
    state: ProfileFeedState,
    *,
    now: datetime,
    interval_seconds: int,
    http_status: int,
    etag: Optional[str] = None,
    last_modified: Optional[str] = None,
) -> None:
    # Recompute the cached summary even on a 304. Older pollers could read
    # the previous ratings before flushing; a quiet feed should heal too.
    average = (
        db.query(func.avg(ProfileFilm.rating))
        .filter(
            ProfileFilm.profile_id == profile.id,
            ProfileFilm.removed_at.is_(None),
            ProfileFilm.rating.between(0.5, 5.0),
        )
        .scalar()
    )
    profile.avg_rating = float(average) if average is not None else 0.0
    state.last_polled_at = now
    state.last_success_at = now
    state.next_poll_at = now + timedelta(seconds=max(int(interval_seconds), 60))
    state.lease_until = None
    state.consecutive_failures = 0
    state.last_http_status = http_status
    state.last_error = None
    state.requires_full_sync = False
    state.reconciliation_reason = None
    # A new representation replaces the old validators, including when
    # the origin stopped sending them. A 304 can omit unchanged headers.
    if http_status == 200 or etag:
        state.etag = etag
    if http_status == 200 or last_modified:
        state.last_modified = last_modified


def poll_profile_feed(
    db: Session,
    profile: Profile,
    *,
    session: Optional[requests.Session] = None,
    now: Optional[datetime] = None,
    interval_seconds: int = DEFAULT_INTERVAL_SECONDS,
    max_backoff_seconds: int = DEFAULT_MAX_BACKOFF_SECONDS,
    max_bytes: int = MAX_RSS_BYTES,
) -> Dict[str, Any]:
    """Conditionally poll and atomically apply one profile's recent RSS window.

    The operation is intentionally additive. A completed authoritative films +
    diary baseline is mandatory, and missing RSS entries never remove or
    supersede rows. If the finite feed no longer overlaps known GUIDs, the
    function reports ``overflow`` and requires another full load.
    """

    instant = _aware_utc(now)
    effective_max_bytes = min(max(int(max_bytes), 1), MAX_RSS_BYTES)
    profile_id = profile.id
    lock_profile_ingestion(db, profile_id)
    state = _ensure_feed_state(db, profile)
    baseline = _authoritative_baseline(db, profile_id)
    if baseline is None:
        state.last_error = "authoritative films and diary baseline required before RSS polling"
        state.requires_full_sync = True
        state.reconciliation_reason = "authoritative_baseline_required"
        state.next_poll_at = instant + timedelta(seconds=max(int(interval_seconds), 60))
        state.lease_until = None
        db.commit()
        return {
            "status": "baseline_required",
            "profile_id": profile_id,
            "username": profile.username,
            "error": state.last_error,
        }

    # A failed flush expires ORM objects, including baseline. Reading its
    # ID before rollback in the exception handler would crash the worker.
    baseline_id = baseline.id
    if state.requires_full_sync:
        baseline_completed_at = _comparable_utc(baseline.completed_at)
        reconciliation_detected_at = _comparable_utc(state.last_polled_at)
        if (
            state.reconciliation_reason == "rss_window_no_overlap"
            and reconciliation_detected_at is not None
            and (baseline_completed_at is None or baseline_completed_at <= reconciliation_detected_at)
        ):
            state.next_poll_at = instant + timedelta(seconds=max(int(interval_seconds), 60))
            state.lease_until = None
            db.commit()
            return {
                "status": "full_sync_required",
                "profile_id": profile_id,
                "username": profile.username,
                "requires_full_sync": True,
                "error": state.last_error,
            }
        # A newer authoritative snapshot reconciles the finite-window gap. The
        # next request must be unconditional and seeds a fresh GUID window.
        state.requires_full_sync = False
        state.reconciliation_reason = None
        state.last_error = None
        state.activity_guids = []
        state.latest_item_guid = None
        state.latest_item_published_at = None
        state.content_sha256 = None
        state.etag = None
        state.last_modified = None

    initial_seed = bool(
        not state.content_sha256
        and not (state.activity_guids or [])
        and not state.latest_item_guid
    )

    http_status: Optional[int] = None
    retry_after_at: Optional[datetime] = None
    response = None
    client = session or requests.Session()
    owns_session = session is None
    try:
        _validate_feed_url(state.feed_url, profile.username)
        session_headers = getattr(client, "headers", {}) or {}
        configured_user_agent = clean_text(
            session_headers.get("User-Agent"),
            max_length=500,
        ) or _USER_AGENT
        headers = {
            "Accept": "application/rss+xml, application/xml;q=0.9",
            "User-Agent": configured_user_agent,
        }
        if state.etag:
            headers["If-None-Match"] = state.etag
        if state.last_modified:
            headers["If-Modified-Since"] = state.last_modified
        response = client.get(
            state.feed_url,
            headers=headers,
            timeout=_HTTP_TIMEOUT,
            stream=True,
            allow_redirects=False,
        )
        http_status = int(response.status_code)
        etag = _response_header(response, "ETag", 500)
        last_modified = _response_header(response, "Last-Modified", 200)
        if http_status == 304:
            _mark_success(
                db,
                profile,
                state,
                now=instant,
                interval_seconds=interval_seconds,
                http_status=http_status,
                etag=etag,
                last_modified=last_modified,
            )
            db.commit()
            return {
                "status": "not_modified",
                "profile_id": profile_id,
                "username": profile.username,
                "items": 0,
            }
        if http_status != 200:
            if http_status in {429, 503}:
                retry_after_at = _parse_retry_after(
                    _response_header(response, "Retry-After", 200),
                    instant,
                )
            raise RSSFeedError(f"Letterboxd RSS returned HTTP {http_status}")

        body = _read_limited_content(response, effective_max_bytes)
        body_sha256 = hashlib.sha256(body).hexdigest()
        items = parse_letterboxd_rss(body, max_bytes=effective_max_bytes)
        newest = items[0] if items else None

        current_guids = [item.guid for item in items]
        previous_guids = {
            str(guid)
            for guid in (state.activity_guids or [])
            if clean_text(guid, max_length=200)
        }
        no_window_overlap = bool(previous_guids and previous_guids.isdisjoint(current_guids))
        legacy_no_overlap = bool(
            not previous_guids
            and state.latest_item_guid
            and state.latest_item_guid not in set(current_guids)
            and not _has_feed_overlap(db, profile_id, items)
        )
        if no_window_overlap or legacy_no_overlap:
            result = _record_poll_failure(
                db,
                profile_id=profile_id,
                observed_baseline_id=baseline_id,
                now=instant,
                message="RSS recent window has no overlap with stored GUIDs; full sync required",
                http_status=http_status,
                interval_seconds=interval_seconds,
                max_backoff_seconds=max_backoff_seconds,
                requires_full_sync=True,
                reconciliation_reason="rss_window_no_overlap",
            )
            result["status"] = "overflow" if result["requires_full_sync"] else "reconciled"
            return result

        if state.content_sha256 == body_sha256 and (
            newest is None or state.latest_item_guid == newest.guid
        ):
            _mark_success(
                db,
                profile,
                state,
                now=instant,
                interval_seconds=interval_seconds,
                http_status=http_status,
                etag=etag,
                last_modified=last_modified,
            )
            db.commit()
            return {
                "status": "unchanged",
                "profile_id": profile_id,
                "username": profile.username,
                "items": len(items),
            }

        activity_sha256 = hashlib.sha256(
            "\n".join(
                sorted(f"{item.guid}:{item.content_sha256}" for item in items)
            ).encode("utf-8")
        ).hexdigest()
        # Only the immediately preceding observation establishes a replay.
        # A member can revise a rating and later return it to the original
        # value. Looking up any matching window in history lost that edit.
        previous = (
            db.query(ProfileSync.id, ProfileSync.manifest)
            .filter(
                ProfileSync.profile_id == profile_id,
                ProfileSync.source_kind == "rss_incremental",
                ProfileSync.id > baseline_id,
                ProfileSync.status.in_(("completed", "skipped")),
            )
            .order_by(ProfileSync.id.desc())
            .first()
        )
        previous_manifest = previous.manifest if previous and not initial_seed else {}
        if previous_manifest.get("activity_sha256") == activity_sha256:
            _mark_success(
                db,
                profile,
                state,
                now=instant,
                interval_seconds=interval_seconds,
                http_status=http_status,
                etag=etag,
                last_modified=last_modified,
            )
            state.content_sha256 = body_sha256
            state.activity_guids = current_guids[:250]
            if newest is not None:
                state.latest_item_guid = newest.guid
                state.latest_item_published_at = newest.published_at
            db.commit()
            return {
                "status": "unchanged",
                "profile_id": profile_id,
                "username": profile.username,
                "items": len(items),
                "profile_sync_id": previous.id,
            }

        if not items:
            _mark_success(
                db,
                profile,
                state,
                now=instant,
                interval_seconds=interval_seconds,
                http_status=http_status,
                etag=etag,
                last_modified=last_modified,
            )
            state.content_sha256 = body_sha256
            state.activity_guids = []
            db.commit()
            return {
                "status": "unchanged",
                "profile_id": profile_id,
                "username": profile.username,
                "items": 0,
            }

        before_state = capture_profile_state(db, profile_id)
        # Include the predecessor in the unique source key so returning to
        # an earlier window is a distinct transition. Item digests include
        # the GUID and exclude feed order. No review prose is archived here.
        predecessor_id = previous.id if previous else baseline_id
        fingerprint = f"rss:{predecessor_id}:{activity_sha256}"
        previous_items = set(previous_manifest.get("item_sha256", []))
        # Pre-v2 manifests cannot say which member field changed. Seed their
        # known entries once, while still applying genuinely new viewings.
        previous_observations = previous_manifest.get("member_observations", {})
        changed_items = [item for item in items if item.content_sha256 not in previous_items]
        guid_digest = hashlib.sha256(
            "\n".join(item.guid for item in items).encode("utf-8")
        ).hexdigest()
        sync = ProfileSync(
            profile_id=profile_id,
            source_kind="rss_incremental",
            source_fingerprint=fingerprint,
            importer_version=RSS_IMPORTER_VERSION,
            status="running",
            started_at=instant,
            manifest={
                "schema_version": 1,
                "source": "letterboxd_rss",
                "feed_url": state.feed_url,
                "feed_sha256": body_sha256,
                "activity_sha256": activity_sha256,
                "item_sha256": [item.content_sha256 for item in items[:250]],
                "member_observations": _member_observations(items, previous_observations),
                "item_guids_sha256": guid_digest,
                "item_count": len(items),
                "baseline_profile_sync_id": baseline_id,
                "absence_is_not_a_deletion": True,
            },
            coverage={
                "mode": "rss_incremental",
                "source": "letterboxd_rss",
                "is_partial": True,
                "baseline_profile_sync_id": baseline_id,
                "summary": "Recent RSS activity layered onto an authoritative full snapshot.",
            },
            stats={},
        )
        db.add(sync)
        db.flush()
        stats, applied = _upsert_rss_items(
            db,
            profile=profile,
            sync=sync,
            items=changed_items,
            previous_observations=previous_observations,
            initial_seed=initial_seed,
        )
        stats["items"] = len(items)
        stats["unchanged_items_skipped"] = len(items) - len(changed_items)
        after_state = capture_profile_state(db, profile_id)
        change_count = record_profile_changes(
            db,
            profile_id=profile_id,
            profile_sync=sync,
            before=before_state,
            after=after_state,
            authoritative={
                "films": True,
                "ratings": True,
                "likes": True,
                "diary": True,
                "reviews": True,
            },
            has_baseline=True,
        )
        stats["initial_seed"] = initial_seed
        stats["changes"] = change_count
        _add_sync_datasets(
            db,
            sync=sync,
            feed_sha256=activity_sha256,
            items=items,
            applied=applied,
            stats=stats,
        )
        sync.stats = stats
        sync.status = "completed" if change_count else "skipped"
        sync.completed_at = instant
        sync.error_message = None
        if change_count:
            profile.last_profile_sync_id = sync.id

        _mark_success(
            db,
            profile,
            state,
            now=instant,
            interval_seconds=interval_seconds,
            http_status=http_status,
            etag=etag,
            last_modified=last_modified,
        )
        state.content_sha256 = body_sha256
        state.activity_guids = current_guids[:250]
        state.latest_item_guid = newest.guid
        state.latest_item_published_at = newest.published_at
        if change_count:
            state.last_changed_at = instant
        db.commit()
        return {
            "status": "updated" if change_count else "unchanged",
            "profile_id": profile_id,
            "username": profile.username,
            "profile_sync_id": sync.id,
            **stats,
        }
    except Exception as exc:
        return _record_poll_failure(
            db,
            profile_id=profile_id,
            observed_baseline_id=baseline_id,
            now=instant,
            message="RSS database write failed" if isinstance(exc, SQLAlchemyError) else str(exc) or exc.__class__.__name__,
            http_status=http_status,
            interval_seconds=interval_seconds,
            max_backoff_seconds=max_backoff_seconds,
            retry_after_at=retry_after_at,
        )
    finally:
        if response is not None:
            close = getattr(response, "close", None)
            if callable(close):
                close()
        if owns_session:
            client.close()
