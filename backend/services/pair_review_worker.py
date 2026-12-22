"""Opt-in edition work done after automatic intake by the one RSS poller."""
from __future__ import annotations

from datetime import date, datetime, timezone
import logging
import os
import re

from database.models import Movie, Profile, WatchEvent
from services import automatic_pair_store as store, catalogue_checkpoint as checks, synopsis_review
from services.automatic_pairs import edition, enabled, eligible, review_key, valid_pairs
from services.wrapped import _films

LOG = logging.getLogger(__name__)


def _ids(db, year, today, register):
    rows = (db.query(Movie.id, Movie.letterboxd_id, Movie.tmdb_id, Movie.tmdb_tv_id, Movie.tmdb_episode_id)
            .join(WatchEvent, Movie.id == WatchEvent.movie_id)
            .join(Profile, Profile.id == WatchEvent.profile_id)
            .filter(Profile.is_active.is_(True), Profile.scraping_status == "completed",
                    WatchEvent.watched_date.between(date(year - 1, 1, 1), min(date(year, 12, 31), today)),
                    WatchEvent.superseded_at.is_(None),
                    Movie.intake_status.in_(("verified", "review")) | Movie.intake_status.is_(None))
            .distinct().order_by(Movie.id))
    targets = {decision.target for decision in register.decisions.values()}
    for mid, lid, movie, tv, episode in rows:
        if (re.fullmatch(r"[1-9][0-9]{0,16}", lid or "") and lid not in register.decisions
                and not targets.intersection({("movie", movie), ("tv", tv), ("episode", episode)})):
            yield mid


def _public(film):
    # Source only TMDB's credited genre list and its own overview. No local
    # corrections, keywords, movie title, catalogue IDs or user-authored text.
    genres = film["_source_genres"]
    if not 1 <= len(genres) <= 12:
        return None
    genres = tuple(g for g in genres if g.casefold() != "tv movie")
    text = film["_synopsis"]
    if not genres or not 40 <= len(text) <= 2500 or len(text.split()) < 6:
        return None
    return synopsis_review.Synopsis(text, genres)


def _candidate(db, now, entries, *, only=None):
    today = now.date()
    years = checks.required_years()
    if years and today.year > max(years):
        years.add(today.year)
    for year in sorted(years, reverse=True):
        if year > today.year:
            continue
        register, checkpoint, _ = edition(year, checks.pairing_register(year))
        if not checkpoint:
            continue
        ids = [mid for mid in _ids(db, year, today, register) if only is None or mid == only]
        for start in range(0, len(ids), 100):
            for mid, film in _films(db, ids[start:start + 100]).items():
                if not eligible(film, checkpoint.get(str(mid))):
                    continue
                key = review_key(film)
                previous = entries.get(key)
                if previous and (previous["status"] != "retry" or previous["retry_at"] > now.timestamp()):
                    continue
                public = _public(film)
                if public is not None:
                    return mid, film, public


def _process(factory, data, now, stop, credential):
    day, ts = now.date().isoformat(), int(now.timestamp())
    if data["day"] < day:
        data.update(day=day, used=0)
    if data["day"] != day or data["used"] >= store.DAILY_MAX or data["pause_until"] > ts:
        return
    entries = data["entries"]
    with factory() as db:
        candidate = _candidate(db, now, entries)
    if candidate is None or stop():
        return
    mid, film, public = candidate
    key = review_key(film)
    attempts = entries.get(key, {}).get("attempts", 0) + 1
    entry = {"status": "retry", "retry_at": ts + 900, "attempts": attempts,
             "policy": synopsis_review.POLICY, "model": synopsis_review.MODEL}
    data["used"] += 1
    entries[key] = entry
    store.write(checks.DIRECTORY, data)  # Durable reservation before any paid call.
    try:
        pairs = synopsis_review.review(credential, public, stop=stop)
    except synopsis_review.Unavailable as exc:
        data["pause_until"] = ts + exc.delay
        entry["retry_at"] = ts + max(exc.delay, min(86400, 300 * 2 ** min(attempts - 1, 9)))
        LOG.warning("Automatic pair review paused: %s", str(exc))
    else:
        entry.update(status="held", retry_at=0)
        if pairs:
            # Never grant approval after an identity, scope or evidence change in flight.
            with factory() as db:
                current = _candidate(db, now, {}, only=mid)
            if current and review_key(current[1]) == key and current[2] == public:
                try:
                    valid_pairs(film, pairs)
                except ValueError:
                    pass
                else:
                    entry.update(status="approved", pairs=pairs)
        LOG.info("Automatic pair review: %s", entry["status"])
    store.write(checks.DIRECTORY, data)


def run_reviews(factory, *, stop):
    """At most one film per continuous sweep. An outage must not delay the next import."""
    if not enabled() or stop():
        return
    try:
        key = os.getenv("OPENAI_API_KEY", "").strip()
        if not key or not checks.required_years():
            LOG.warning("Automatic pair review needs API credentials and a reviewed edition.")
            return
        with store.locked(checks.DIRECTORY) as data:
            _process(factory, data, datetime.now(timezone.utc), stop, key)
    except BlockingIOError:
        return
    except Exception as exc:
        LOG.error("Automatic pair review interrupted (%s)", type(exc).__name__)
