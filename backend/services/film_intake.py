"""One small durable queue consumed by the existing RSS worker, never by a request."""
from __future__ import annotations

import logging
import os
import time
from datetime import datetime, timedelta, timezone

import requests
from sqlalchemy import or_, select, union_all
from sqlalchemy.exc import DataError, IntegrityError

from database.models import (
    Movie, MovieEnrichment, MovieList, MovieListItem, Profile, ProfileFavoriteMovie,
    ProfileFilm, Review, WatchEvent, WatchlistItem,
)
from services.catalogue_checkpoint import refresh_checkpoint
from services.content_traits import REVIEW_STATUS
from services.film_identity import fetch_link, verify_link
from services.film_verification import FilmConflict
from services.provider_http import ProviderResponseTooLarge
from services.tmdb_client import (
    DEFAULT_API_BASE_URL, DEFAULT_LANGUAGE, TMDBClient, TMDBError, TMDBNotFoundError, TMDBRequestError,
    TMDBResponseTooLarge,
)
from services.tmdb_enrichment import (
    DEFAULT_CACHE_DAYS, DEFAULT_REGION, EnrichmentCandidate, _persist_prepared, _prepare_candidate,
)

LOG = logging.getLogger(__name__)
MAX_ATTEMPTS = 5
PENDING = ("queued", "retry", "checking")


def enabled():
    return os.getenv("SPYBOXD_ENRICH_NEW_FILMS", "").strip().lower() in {"true", "1", "yes"}


def configuration():
    if not enabled():
        return "disabled"
    if REVIEW_STATUS not in ("pinned", "provider_only"):
        return "register"
    try:
        client = TMDBClient.from_env(timeout_seconds=6, max_retries=0)
        client.session.close()
        if (client.base_url != DEFAULT_API_BASE_URL or len(os.getenv("TMDB_DEFAULT_REGION", DEFAULT_REGION)) != 2
                or not os.getenv("TMDB_DEFAULT_REGION", DEFAULT_REGION).isalpha()):
            return "provider"
        try:
            days = int(os.getenv("TMDB_CACHE_DAYS", DEFAULT_CACHE_DAYS))
            if not 1 <= days <= 3650:
                return "provider"
        except ValueError:
            return "provider"
        refresh_checkpoint()
    except TMDBError:
        return "provider"
    except ValueError:
        return "checkpoint"
    return "enabled"


def in_scope(ids):
    """Match active holdings only. Never disclose a profile or the path to a film."""
    sources = [
        select(model.movie_id).where(model.profile_id.in_(ids), model.removed_at.is_(None))
        for model in (ProfileFilm, Review, WatchlistItem)
    ]
    sources.extend((
        select(WatchEvent.movie_id).where(WatchEvent.profile_id.in_(ids), WatchEvent.superseded_at.is_(None)),
        select(ProfileFavoriteMovie.movie_id).where(ProfileFavoriteMovie.profile_id.in_(ids)),
        select(MovieListItem.movie_id).join(MovieList, MovieList.id == MovieListItem.movie_list_id).where(
            MovieList.profile_id.in_(ids), MovieList.is_public.is_(True),
            MovieList.removed_at.is_(None), MovieListItem.removed_at.is_(None)),
    ))
    return Movie.id.in_(union_all(*sources))


def _active():
    return in_scope(select(Profile.id).where(Profile.is_active.is_(True), Profile.scraping_status == "completed"))


def _candidate(movie):
    return EnrichmentCandidate(
        movie.id, movie.title, movie.release_year, movie.tmdb_id, True, True,
        movie.letterboxd_slug, movie.letterboxd_id, movie.tmdb_tv_id, movie.tmdb_episode_id, movie.imdb_id,
        verify_first_link=bool(movie.tmdb_id or movie.tmdb_tv_id or movie.tmdb_episode_id),
    )


def _claim(db, now):
    due = (Movie.intake_status.in_(PENDING),
           or_(Movie.intake_next_at.is_(None), Movie.intake_next_at <= now))
    if not db.query(Movie.id).filter(*due).first():
        return None
    # Carry a host-level pause across worker restarts and across titles.
    if db.query(Movie.id).filter(Movie.intake_status.in_(("review", "retry")), Movie.intake_next_at > now,
                                 Movie.intake_issues[0].as_string() == "paused").first():
        return None
    movie = (db.query(Movie).filter(*due, _active())
             .order_by(Movie.intake_next_at.asc().nullsfirst(), Movie.id)
             .with_for_update(skip_locked=True).first())
    if not movie:
        return None
    movie.intake_attempts = (movie.intake_attempts or 0) + 1
    movie.intake_status = "checking"
    movie.intake_next_at = now + timedelta(minutes=5)
    claim = _candidate(movie), movie.intake_attempts, movie.intake_next_at
    db.commit()  # No open transaction while either service is on the wire.
    return claim


def _lookup(client, c):
    if not c.release_year or not (c.letterboxd_id or c.slug):
        raise FilmConflict("source_missing")
    # Never reuse the authorized TMDB session (or a profile's feed session).
    with requests.Session() as public:
        if c.letterboxd_id:
            link = verify_link(public, c.slug or "film:" + c.letterboxd_id, c.letterboxd_id)
        else:
            link = fetch_link(public, c.slug)
    if not link.tmdb_id and not (c.letterboxd_id and link.imdb_id):
        raise FilmConflict("link_missing")
    if c.imdb_id and link.imdb_id and c.imdb_id != link.imdb_id:
        raise FilmConflict("identity")
    return _prepare_candidate(client, c, language=os.getenv("TMDB_LANGUAGE", DEFAULT_LANGUAGE), link=link)


def _finish(db, claim, prepared=None, issue=None, delay=0):
    c, attempt, lease = claim
    movie = db.get(Movie, c.movie_id, with_for_update=True, populate_existing=True)
    if (not movie or movie.intake_status != "checking" or movie.intake_attempts != attempt
            or movie.intake_next_at != lease):
        return "superseded"
    now = datetime.now(timezone.utc)
    if _candidate(movie) != c or not db.query(Movie.id).filter(Movie.id == c.movie_id, _active()).first():
        movie.intake_status, movie.intake_next_at = "queued", None
        movie.intake_issues = []
    else:
        if not issue:
            try:
                if str(movie.id) in refresh_checkpoint() or db.get(MovieEnrichment, movie.id) is not None:
                    issue = "protected"
            except ValueError:
                issue = "protected"
        if issue:
            retry = delay and attempt < MAX_ATTEMPTS
            movie.intake_status = "retry" if retry else "review"
            movie.intake_checked_at = now
            movie.intake_next_at = (now + timedelta(seconds=delay)
                                    if retry or (delay and issue == "paused") else None)
            movie.intake_issues = [issue]
        else:
            days = int(os.getenv("TMDB_CACHE_DAYS", DEFAULT_CACHE_DAYS))
            _persist_prepared(db, prepared, region=os.getenv("TMDB_DEFAULT_REGION", DEFAULT_REGION).upper(),
                              fetched_at=now, expires_at=now + timedelta(days=days))
    status = movie.intake_status
    db.commit()
    return status


def _process(session_factory, client, claim):
    candidate, attempt, _ = claim
    delay = 0
    backoff = min(21600, 300 * 2 ** min(attempt - 1, 7))
    try:
        prepared = _lookup(client, candidate)
        with session_factory() as db:
            if prepared is None:
                return _finish(db, claim, issue="link_missing", delay=86400), False
            return _finish(db, claim, prepared), False
    except FilmConflict as exc:
        issue = str(exc)
    except (ProviderResponseTooLarge, TMDBResponseTooLarge):
        # A single large resource should not pause the entire intake queue.
        issue = "invalid_data"
    except (requests.RequestException, TMDBRequestError, TMDBNotFoundError) as exc:
        response = getattr(exc, "response", None)
        code = response.status_code if response is not None else getattr(exc, "status_code", None)
        if code == 404 or isinstance(exc, TMDBNotFoundError):
            issue, delay = "link_missing", 86400
        else:
            issue, delay = "paused", max(3600 if code in (401, 403, 429) else 300, backoff)
            after = response.headers.get("Retry-After", "") if response is not None else ""
            if after.isascii() and after.isdigit():
                delay = max(delay, min(86400, int(after[:8])))
    except IntegrityError:
        issue = "duplicate"
    except (TMDBError, ValueError):
        issue = "identity"
    except (DataError, TypeError, KeyError, AttributeError, OverflowError):
        issue = "invalid_data"
    # Always use a new transaction after failure. The failed cache write and
    # ID promotion have both rolled back, the committed watch never changes.
    with session_factory() as db:
        return _finish(db, claim, issue=issue, delay=delay), issue == "paused"


def run_intake(session_factory, *, stop):
    """Bound the work between RSS sweeps. Never let a provider break polling."""
    if not enabled() or stop():
        return
    client = None
    try:
        if configuration() != "enabled":
            LOG.warning("Film verification paused. Check local provider and catalogue configuration.")
            return
        start = time.monotonic()
        client = TMDBClient.from_env(timeout_seconds=6, max_retries=0)
        for index in range(3):
            if stop() or time.monotonic() - start > 15:
                break
            with session_factory() as db:
                claim = _claim(db, datetime.now(timezone.utc))
            if claim is None:
                break
            if index:
                time.sleep(1.1)
            status, pause = _process(session_factory, client, claim)
            LOG.info("New film verification: %s", status)
            if pause:
                break
    except Exception as exc:
        # A crash leaves a recoverable five-minute lease. No URLs, SQL, tokens
        # or titles in logs, including when a provider returns malformed data.
        LOG.error("Film verification interrupted (%s)", type(exc).__name__)
    finally:
        if client:
            client.session.close()
