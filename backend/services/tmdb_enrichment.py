"""Opt-in TMDB enrichment service; never imported by the profile ingestion path."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import os
import time
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence

import requests
from sqlalchemy import select, union
from sqlalchemy.orm import Session

from database.models import Movie, MovieEnrichment, MovieWatchProvider, ProfileFilm, WatchEvent, WatchlistItem
from services.catalogue_checkpoint import fingerprint, projection, refresh_checkpoint
from services.film_identity import FilmLink, fetch_link, verify_link
from services.film_verification import review_fields, verify_prepared
from services.import_contracts import normalize_title
from services.provider_http import ProviderResponseTooLarge
from services.tmdb_client import TMDBClient, TMDBError, TMDBNotFoundError


DEFAULT_CACHE_DAYS = 30
DEFAULT_REGION = "DE"
DEFAULT_IMAGE_BASE_URL = "https://image.tmdb.org/t/p/w500"
DEFAULT_PROVIDER_LOGO_BASE_URL = "https://image.tmdb.org/t/p/original"
PROVIDER_TYPES = ("flatrate", "rent", "buy", "free", "ads")
TMDB_LOOKUP_MATCHER_VERSION = 4


@dataclass(frozen=True)
class EnrichmentCandidate:
    movie_id: int
    title: str
    release_year: Optional[int]
    tmdb_id: Optional[int]
    needs_details: bool
    needs_providers: bool
    slug: str | None = None
    letterboxd_id: str | None = None
    tv_id: int | None = None
    episode_id: int | None = None
    imdb_id: str | None = None
    proof: FilmLink | None = None
    verify_first_link: bool = False


@dataclass(frozen=True)
class PreparedEnrichment:
    candidate: EnrichmentCandidate
    tmdb_id: int
    details: Optional[Dict[str, Any]]
    providers: Optional[Dict[str, Any]]
    media_type: str = "movie"
    link: FilmLink | None = None
    runtime_proof: dict | None = None


@dataclass
class EnrichmentStats:
    selected: int = 0
    searched: int = 0
    details_fetched: int = 0
    provider_fetches: int = 0
    enriched: int = 0
    not_found: int = 0
    not_found_cached: int = 0
    identity_conflicts: int = 0
    identity_conflicts_cached: int = 0
    failed: int = 0
    provider_rows: int = 0
    dry_run: bool = False
    identity_conflict_details: List[Dict[str, Any]] = field(default_factory=list)
    errors: List[Dict[str, Any]] = field(default_factory=list)
    catalogue_reviews: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _aware_utc(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _parse_iso_datetime(value: Any) -> Optional[datetime]:
    if not value:
        return None
    try:
        return _aware_utc(datetime.fromisoformat(str(value).replace("Z", "+00:00")))
    except (TypeError, ValueError):
        return None


def _parse_iso_date(value: Any) -> Optional[date]:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _as_dict(value: Any) -> Dict[str, Any]:
    return dict(value) if isinstance(value, Mapping) else {}


def _as_list(value: Any) -> List[Any]:
    return list(value) if isinstance(value, list) else []


def _positive_int(value: Any) -> Optional[int]:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed >= 0 else None


def _provider_region_expiry(raw_payload: Any, region: str) -> Optional[datetime]:
    metadata = _as_dict(_as_dict(raw_payload).get("_spyboxd"))
    expiries = _as_dict(metadata.get("provider_region_expires_at"))
    return _parse_iso_datetime(expiries.get(region.upper()))


def _tmdb_lookup_key(
    title: str,
    release_year: Optional[int],
    language: str,
    *,
    slug: str | None = None,
    letterboxd_id: str | None = None,
    imdb_id: str | None = None,
) -> str:
    """Fingerprint every input that can change a cached identity-search result."""
    payload = {
        "language": language.strip().casefold(),
        "matcher_version": TMDB_LOOKUP_MATCHER_VERSION,
        "normalized_title": normalize_title(title),
        "release_year": release_year,
        "slug": slug,
        "letterboxd_id": letterboxd_id,
        "imdb_id": imdb_id,
    }
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _certification_for_region(details: Mapping[str, Any], region: str) -> Optional[str]:
    releases = _as_dict(details.get("release_dates"))
    country_groups = _as_list(releases.get("results"))
    matching_groups = [
        group
        for group in country_groups
        if isinstance(group, Mapping) and str(group.get("iso_3166_1") or "").upper() == region.upper()
    ]
    for group in matching_groups:
        release_rows = sorted(
            (row for row in _as_list(group.get("release_dates")) if isinstance(row, Mapping)),
            key=lambda row: (
                0 if row.get("type") in {3, 4} else 1,
                str(row.get("release_date") or ""),
            ),
        )
        for row in release_rows:
            certification = str(row.get("certification") or "").strip()
            if certification:
                return certification
    return None


# Cast kept in the summary, by billing order. The panels read the top five and
# insights reads the top eight; eight is the larger, so eight is what is kept.
SUMMARY_CAST_LIMIT = 8


def summarize_credits(credits: Any) -> Dict[str, Any]:
    """The three facts the panels read out of a TMDB credits document.

    A full credits payload averages 22KB — a hundred-plus crew entries and
    forty cast, each carrying `profile_path`, `credit_id`, `popularity` and
    `known_for_department`. Every panel that touches it reads names, job
    titles, and the gender of directors. Loading one profile's library shipped
    36MB of JSON to use about a sixth of it, which is what made the stats panel
    take seven seconds in production.

    Crew is kept whole rather than filtered to the job titles used today: a
    whitelist would silently return nothing the first time a panel asked for a
    job nobody had listed, and the fields are what cost, not the rows.
    """

    payload = _as_dict(credits)
    crew = [
        {"name": member.get("name"), "job": member.get("job"), "gender": member.get("gender")}
        for member in _as_list(payload.get("crew"))
        if isinstance(member, Mapping) and member.get("name")
    ]
    # `order` is carried, not dropped. TMDB's order values skip -- a film can
    # bill 0,1,2,3,5 -- so "the first five entries" and "order below five" are
    # different sets, and a reader that had to fall back on position would
    # quietly bill a sixth actor. Keeping the number lets every caller apply
    # the same rule it applied to the full document.
    cast = [
        {"name": member.get("name"), "order": order}
        for index, member in enumerate(_as_list(payload.get("cast")))
        if isinstance(member, Mapping)
        and member.get("name")
        and (order := member.get("order") if isinstance(member.get("order"), int) else index)
        < SUMMARY_CAST_LIMIT
    ]
    return {"crew": crew, "cast": cast}


def collection_name(payload: Any) -> Optional[str]:
    """The franchise TMDB places a film in, if any.

    Most films belong to none, which is why this is nullable rather than a
    bucket: a standalone film is not a one-film franchise.
    """

    if not isinstance(payload, Mapping):
        return None
    return str(payload.get("name") or "").strip() or None


def build_enrichment_values(details: Mapping[str, Any]) -> Dict[str, Any]:
    """Map a TMDB detail response to typed MovieEnrichment fields."""
    keywords_payload = _as_dict(details.get("keywords"))
    keywords = _as_list(keywords_payload.get("keywords") or keywords_payload.get("results"))
    credits_payload = _as_dict(details.get("credits"))
    credits = {
        "cast": _as_list(credits_payload.get("cast"))[:40],
        "crew": _as_list(credits_payload.get("crew"))[:120],
    }
    return {
        "original_title": str(details.get("original_title") or "").strip() or None,
        "overview": str(details.get("overview") or "").strip() or None,
        # TMDB writes 0 for a runtime nobody has filled in, and `_positive_int`
        # keeps zero because other callers (display_priority) legitimately use
        # it. A film of zero minutes does not exist, so store the absence: 55
        # rows arrived as 0 before this and had to be defended against on every
        # read, once landing 27 films in a "Under 90 min" taste bucket.
        "runtime_minutes": _positive_int(details.get("runtime")) or None,
        "original_language": str(details.get("original_language") or "").strip() or None,
        "release_date": _parse_iso_date(details.get("release_date")),
        "genres": _as_list(details.get("genres")),
        "keywords": keywords,
        "credits": credits,
        # Written alongside the full document, not instead of it: the whole
        # payload stays the record of what TMDB said, and this is the part the
        # panels read without paying for the rest.
        "credits_summary": summarize_credits(credits),
        "production_countries": _as_list(details.get("production_countries")),
        "origin_countries": _as_list(details.get("origin_country")),
        # Promoted out of raw_payload. Reading them back by JSON path made
        # Postgres detoast the whole payload, which was 65% of the film query.
        "production_companies": _as_list(details.get("production_companies")),
        "spoken_languages": _as_list(details.get("spoken_languages")),
        "collection_name": collection_name(details.get("belongs_to_collection")),
        "poster_path": str(details.get("poster_path") or "").strip() or None,
        "backdrop_path": str(details.get("backdrop_path") or "").strip() or None,
    }


def provider_rows_for_region(
    payload: Mapping[str, Any],
    *,
    region: str,
    logo_base_url: str = DEFAULT_PROVIDER_LOGO_BASE_URL,
) -> List[Dict[str, Any]]:
    """Flatten TMDB's per-country watch-provider payload for one region."""
    normalized_region = region.upper()
    country_payload = _as_dict(_as_dict(payload.get("results")).get(normalized_region))
    link = str(country_payload.get("link") or "").strip() or None
    records: List[Dict[str, Any]] = []
    seen = set()
    for provider_type in PROVIDER_TYPES:
        for provider in _as_list(country_payload.get(provider_type)):
            if not isinstance(provider, Mapping):
                continue
            provider_id = _positive_int(provider.get("provider_id"))
            provider_name = str(provider.get("provider_name") or "").strip()
            if provider_id is None or not provider_name:
                continue
            identity = (provider_id, provider_type)
            if identity in seen:
                continue
            seen.add(identity)
            raw_logo = str(provider.get("logo_path") or "").strip()
            logo_path = (
                f"{logo_base_url.rstrip('/')}/{raw_logo.lstrip('/')}"
                if raw_logo
                else None
            )
            records.append(
                {
                    "region": normalized_region,
                    "provider_id": provider_id,
                    "provider_name": provider_name,
                    "provider_type": provider_type,
                    "logo_path": logo_path,
                    "display_priority": _positive_int(provider.get("display_priority")),
                    "link": link,
                }
            )
    return records


def _select_candidates(
    db: Session,
    *,
    region: str,
    now: datetime,
    refresh: bool,
    limit: Optional[int],
    movie_ids: Optional[Sequence[int]],
    language: str,
) -> List[EnrichmentCandidate]:
    query = (
        db.query(
            Movie.id,
            Movie.title,
            Movie.release_year,
            Movie.tmdb_id,
            MovieEnrichment.movie_id,
            MovieEnrichment.expires_at,
            MovieEnrichment.raw_payload["_spyboxd"].label("provider_metadata"),
            Movie.tmdb_lookup_attempted_at,
            Movie.tmdb_lookup_expires_at,
            Movie.tmdb_lookup_key,
            Movie.letterboxd_slug, Movie.letterboxd_id, Movie.tmdb_tv_id, Movie.tmdb_episode_id, Movie.imdb_id,
            Movie.intake_status,
        )
        .outerjoin(MovieEnrichment, MovieEnrichment.movie_id == Movie.id)
        .order_by(Movie.id)
    )
    if movie_ids:
        query = query.filter(Movie.id.in_(list(dict.fromkeys(int(value) for value in movie_ids))))

    existing_provider_movie_ids = {
        movie_id
        for (movie_id,) in (
            db.query(MovieWatchProvider.movie_id)
            .filter(MovieWatchProvider.region == region)
            .distinct()
            .all()
        )
    }

    ranked_candidates: List[tuple[tuple[int, int, int, int], EnrichmentCandidate]] = []
    for (
        movie_id,
        title,
        release_year,
        tmdb_id,
        enrichment_movie_id,
        expires_at,
        provider_metadata,
        tmdb_lookup_attempted_at,
        tmdb_lookup_expires_at,
        tmdb_lookup_key,
        slug, letterboxd_id, tv_id, episode_id, imdb_id, intake_status,
    ) in query.all():
        if intake_status and (not (slug or letterboxd_id) or intake_status == "checking"):
            # Never run the legacy name search on a new arrival.
            continue
        lookup_attempted_at = _aware_utc(tmdb_lookup_attempted_at)
        lookup_expiry = _aware_utc(tmdb_lookup_expires_at)
        current_lookup_key = _tmdb_lookup_key(
            title, release_year, language, slug=slug, letterboxd_id=letterboxd_id, imdb_id=imdb_id,
        )
        lookup_inputs_match = tmdb_lookup_key == current_lookup_key
        if (
            tmdb_id is None
            and tv_id is None and episode_id is None
            and not refresh
            and lookup_expiry is not None
            and lookup_expiry > now
            and lookup_inputs_match
        ):
            continue
        details_expiry = _aware_utc(expires_at)
        details_are_stale = details_expiry is None or details_expiry <= now
        provider_expiry = _provider_region_expiry({"_spyboxd": provider_metadata}, region)
        providers_are_stale = provider_expiry is None or provider_expiry <= now
        if provider_expiry is None and movie_id in existing_provider_movie_ids and not details_are_stale:
            providers_are_stale = False

        needs_details = refresh or not (tmdb_id or tv_id or episode_id) or details_are_stale
        # Streaming availability for an entire show isn't evidence for a specific episode.
        needs_providers = not episode_id and (refresh or needs_details or providers_are_stale)
        if not needs_details and not needs_providers:
            continue
        candidate = EnrichmentCandidate(
            movie_id=int(movie_id),
            title=title,
            release_year=release_year,
            tmdb_id=int(tmdb_id) if tmdb_id is not None else None,
            needs_details=needs_details,
            needs_providers=needs_providers,
            slug=slug, letterboxd_id=letterboxd_id, tv_id=tv_id,
            episode_id=episode_id, imdb_id=imdb_id, proof=_recorded_link(provider_metadata),
            # Older RSS imports could supply an ID before full enrichment. It is not a
            # verified cross-link, even when the title and year match.
            verify_first_link=bool(enrichment_movie_id is None and (letterboxd_id or slug)
                                   and (tmdb_id or tv_id or episode_id)),
        )
        # A bounded timer must not let newly imported movies wait behind a
        # large synchronized cache-expiry backlog or expired negative lookups.
        # Manual/unbounded runs still receive every eligible candidate; this
        # changes only processing order.
        ranked_candidates.append(
            (
                (
                    0 if enrichment_movie_id is None else 1,
                    0 if lookup_attempted_at is None or not lookup_inputs_match else 1,
                    0 if not (tmdb_id or tv_id or episode_id) else 1,
                    int(movie_id),
                ),
                candidate,
            )
        )
    # Full loads can retire a feed-only alias without deleting its past
    # events. Never promote such a slug or let it block the bounded queue.
    pending = {c.movie_id for _, c in ranked_candidates if c.slug and not c.letterboxd_id}
    if pending:
        active = set(db.scalars(union(
            select(ProfileFilm.movie_id).where(ProfileFilm.movie_id.in_(pending), ProfileFilm.removed_at.is_(None)),
            select(WatchlistItem.movie_id).where(WatchlistItem.movie_id.in_(pending), WatchlistItem.removed_at.is_(None)),
            select(WatchEvent.movie_id).where(WatchEvent.movie_id.in_(pending), WatchEvent.superseded_at.is_(None)),
        )))
        ranked_candidates = [(rank, c) for rank, c in ranked_candidates
                             if c.movie_id not in pending or c.movie_id in active]
    ranked_candidates.sort(key=lambda item: item[0])
    candidates = [candidate for _, candidate in ranked_candidates]
    return candidates[:limit] if limit is not None else candidates


def _chunks(values: Sequence[Any], size: int) -> Iterable[Sequence[Any]]:
    for start in range(0, len(values), size):
        yield values[start : start + size]


def _existing_tmdb_owners(
    db: Session,
    tmdb_ids: Iterable[int],
    *, kind: str = "movie",
) -> Dict[int, tuple[int, str]]:
    unique_ids = list(dict.fromkeys(int(tmdb_id) for tmdb_id in tmdb_ids))
    if not unique_ids:
        return {}
    column = {"movie": Movie.tmdb_id, "tv": Movie.tmdb_tv_id, "episode": Movie.tmdb_episode_id}[kind]
    return {
        int(tmdb_id): (int(movie_id), str(title or ""))
        for tmdb_id, movie_id, title in (
            db.query(column, Movie.id, Movie.title)
            .filter(column.in_(unique_ids))
            .all()
        )
        if tmdb_id is not None
    }


def season_runtime(details: Mapping[str, Any], season: Mapping[str, Any]) -> dict | None:
    """An ended, single-season title, every regular episode once, never an estimate."""
    total = details.get("number_of_episodes")
    if (details.get("status") != "Ended" or details.get("number_of_seasons") != 1
            or type(total) is not int or not 1 <= total <= 2000 or not details.get("id")):
        return None
    regular = [s for s in _as_list(details.get("seasons"))
               if isinstance(s, dict) and s.get("season_number") == 1]
    if (len(regular) != 1 or regular[0].get("episode_count") != total
            or not season.get("id") or regular[0].get("id") != season["id"]
            or season.get("season_number") != 1):
        return None
    episodes = _as_list(season.get("episodes"))
    if len(episodes) != total:
        return None
    minutes = []
    ids = set()
    for expected, ep in enumerate(episodes, 1):
        if (not isinstance(ep, dict) or ep.get("episode_number") != expected
                or ep.get("season_number") != 1 or ep.get("show_id") != details["id"]
                or type(ep.get("id")) is not int or ep["id"] < 1 or ep["id"] in ids
                or type(ep.get("runtime")) is not int or not 0 < ep["runtime"] <= 1440):
            return None
        ids.add(ep["id"])
        minutes.append(ep["runtime"])
    return {"season_id": season["id"], "episode_minutes": minutes, "total": sum(minutes)}


def _recorded_link(metadata: Any) -> FilmLink | None:
    raw = _as_dict(_as_dict(metadata).get("film_link"))
    if not raw:
        return None
    try:
        values = {k: raw[k] for k in FilmLink.__dataclass_fields__ if k in raw}
        directors = values.get("directors", [])
        if not isinstance(directors, (list, tuple)) or not all(isinstance(d, str) for d in directors):
            return None
        values["directors"] = tuple(directors)
        return FilmLink(**values)
    except TypeError:
        return None


def _episode_link(client, candidate: EnrichmentCandidate, link: FilmLink) -> FilmLink | None:
    """A missing /movie entry is not permission to substitute a similarly named series."""
    if not link.imdb_id:
        return None
    matches = client.find_imdb(link.imdb_id)
    episodes = _as_list(matches.get("tv_episode_results"))
    alternatives = any(matches.get(k) for k in ("tv_results", "movie_results", "tv_season_results"))
    if not episodes and not alternatives and matches.get("tv_episode_results") == []:
        # A retired ID with no replacement is a cacheable miss. Conflicting
        # identities and transient service errors must remain visible failures.
        return None
    if len(episodes) != 1 or alternatives:
        raise TMDBError("Ambiguous external identifier, review required")
    ep = _as_dict(episodes[0])
    title = normalize_title(ep.get("name") or "")
    aired = _parse_iso_date(ep.get("air_date"))
    if (not title or not (normalize_title(candidate.title) == title
            or normalize_title(candidate.title).endswith(' ' + title))
            or not aired or aired.year != candidate.release_year):
        raise TMDBError("Episode title or year disagrees, review required")
    return replace(link, media_type="episode", tmdb_id=ep.get("id"), show_id=ep.get("show_id"),
                   season=ep.get("season_number"), episode=ep.get("episode_number"))


def _episode_details(client, link: FilmLink, language: str) -> dict:
    if (not link.imdb_id or not link.tmdb_id or not all(type(v) is int for v in
            (link.show_id, link.season, link.episode))):
        raise TMDBError("Missing episode coordinates")
    details = client.get_episode_details(link.show_id, link.season, link.episode, language=language)
    if (details.get("id") != link.tmdb_id or details.get("season_number") != link.season
            or details.get("episode_number") != link.episode
            or _as_dict(details.get("external_ids")).get("imdb_id") != link.imdb_id):
        raise TMDBError("Episode identifiers disagree, review required")
    return details


def _confirms_slug(candidate: EnrichmentCandidate, link: FilmLink) -> bool:
    """A feed-only slug isn't a permanent ID, and may redirect to a namesake."""
    return bool(
        not candidate.letterboxd_id and candidate.slug and link.slug == candidate.slug
        and candidate.release_year and link.page_year == candidate.release_year
        and link.page_title and normalize_title(link.page_title) == normalize_title(candidate.title)
        and link.letterboxd_id and link.tmdb_id and link.media_type in {"movie", "tv"}
        and (not candidate.imdb_id or link.imdb_id == candidate.imdb_id)
    )


def _prepare_candidate(
    client: TMDBClient,
    candidate: EnrichmentCandidate,
    *,
    language: str,
    link: FilmLink | None = None,
) -> Optional[PreparedEnrichment]:
    media_type = "episode" if candidate.episode_id else "tv" if candidate.tv_id else "movie"
    tmdb_id = candidate.episode_id or candidate.tv_id or candidate.tmdb_id
    if candidate.verify_first_link and (
        not link or (link.media_type, link.tmdb_id) != (media_type, tmdb_id)
        or (candidate.imdb_id and link.imdb_id and candidate.imdb_id != link.imdb_id)
    ):
        raise TMDBError("First provider link is unverified or conflicting, review required")
    if not link and candidate.proof:
        # Cached evidence may validate a refresh, never replace a newer mapping.
        if (candidate.proof.media_type, candidate.proof.tmdb_id) != (media_type, tmdb_id):
            raise TMDBError("Stored proof no longer matches this title")
        link = candidate.proof
    if media_type == "episode" and not link:
        raise TMDBError("Missing episode proof")
    if link:
        confirmed = (link.letterboxd_id == candidate.letterboxd_id if candidate.letterboxd_id
                     else _confirms_slug(candidate, link))
        if (not confirmed or link.media_type not in {"movie", "tv", "episode"}
                or (not candidate.letterboxd_id and (link is candidate.proof or not candidate.needs_details))):
            raise TMDBError("Missing or conflicting Letterboxd identity")
        if not link.tmdb_id:
            link = _episode_link(client, candidate, link)
            if not link:
                return None
        media_type, tmdb_id = link.media_type, link.tmdb_id
        if not tmdb_id or type(tmdb_id) is not int or tmdb_id < 1:
            raise TMDBError("Invalid external identifier")
    elif tmdb_id is None and (candidate.slug or candidate.letterboxd_id):
        # A known Letterboxd title needs an explicit link, not an ambiguous
        # title/year guess. Only legacy records with neither can use search.
        return None
    if tmdb_id is None:
        matched = client.find_movie(
            candidate.title,
            release_year=candidate.release_year,
            language=language,
        )
        if not matched:
            return None
        tmdb_id = _positive_int(matched.get("id"))
        if tmdb_id is None or tmdb_id == 0:
            return None

    details = providers = runtime_proof = None
    if candidate.needs_details:
        fetch = client.get_tv_details if media_type == "tv" else client.get_movie_details
        if media_type == "episode":
            details = _episode_details(client, link, language)
        else:
            try:
                details = fetch(tmdb_id, language=language)
            except TMDBNotFoundError:
                if not link or media_type != "movie":
                    raise
                link = _episode_link(client, candidate, link)
                if not link:
                    return None
                details = _episode_details(client, link, language)
                media_type, tmdb_id = "episode", link.tmdb_id
        if details.get("id") != tmdb_id:
            raise TMDBError("Provider returned a different identity")
        # A fresh, explicit cross-link may supersede an obsolete IMDb ID.
        # A blank or cached link may not. Never prefer one conflicting field.
        ids = [details.get("imdb_id"), _as_dict(details.get("external_ids")).get("imdb_id")]
        if link:
            ids.append(link.imdb_id)
        if not link or not link.imdb_id or link is candidate.proof or candidate.verify_first_link:
            ids.append(candidate.imdb_id)
        if any(value and not isinstance(value, str) for value in ids) or len({v for v in ids if v}) > 1:
            raise TMDBError("Inconsistent external IDs, review required")
        if (media_type == "tv" and link and not link.runtime_minutes
                and details.get("status") == "Ended" and details.get("number_of_seasons") == 1):
            try:
                runtime_proof = season_runtime(details, client.get_first_season(tmdb_id))
            except TMDBNotFoundError:
                pass
    if candidate.needs_providers and media_type != "episode":
        watch = client.get_tv_watch_providers if media_type == "tv" else client.get_movie_watch_providers
        providers = watch(tmdb_id)
        if providers.get("id", tmdb_id) != tmdb_id:
            raise TMDBError("Watch providers belong to a different title")
    return PreparedEnrichment(
        candidate=candidate,
        tmdb_id=tmdb_id,
        details=details,
        providers=providers,
        media_type=media_type, link=link, runtime_proof=runtime_proof,
    )


def _guard_catalogue_refresh(previous: MovieEnrichment, values: Mapping[str, Any]) -> None:
    """A successful HTTP response can still be partial or for a different cut.

    Raise inside the existing per-title savepoint. Never splice old credits
    into a new provider document, and never carry them across a verified relink.
    """
    def labels(entries, key="name"):
        names = (item.get(key) if isinstance(item, dict) else item for item in _as_list(entries))
        return {" ".join(name.casefold().split()) for name in names if isinstance(name, str) and name.strip()}

    changed = []
    for field in ("runtime_minutes", "original_language"):
        old = getattr(previous, field)
        if old and old != values[field]:
            changed.append(field)
    origin = labels(previous.origin_countries or _as_dict(_as_dict(previous.raw_payload).get("details")).get("origin_country"))
    if origin and origin != labels(values["origin_countries"]):
        changed.append("origin_countries")
    for field, key in (("keywords", "name"), ("genres", "name"), ("production_countries", "iso_3166_1")):
        if labels(getattr(previous, field), key) - labels(values[field], key):
            changed.append(field)
    for role in ("cast", "crew"):
        if labels(_as_dict(previous.credits).get(role)) and not labels(values["credits"].get(role)):
            changed.append(role)
    if changed:
        raise ValueError("Catalogue review required: " + ", ".join(changed))


class CatalogueReviewRequired(ValueError):
    """Report only the changed catalogue fields, never a provider response."""

    def __init__(self, movie_id, checkpoint, before, after, changed):
        super().__init__("Catalogue checkpoint review required: " + ", ".join(changed))
        self.review = {
            "movie_id": movie_id,
            "changes": {k: {"stored": before[k], "proposed": after[k]} for k in changed},
            "review_key": fingerprint([movie_id, checkpoint, before, after]),
        }


def _persist_prepared(
    db: Session,
    prepared: PreparedEnrichment,
    *,
    region: str,
    fetched_at: datetime,
    expires_at: datetime,
    checkpoint: dict | None = None,
    reviewed_change: str | None = None,
) -> int:
    candidate = prepared.candidate
    movie = db.get(Movie, candidate.movie_id, with_for_update=True, populate_existing=True)
    if movie is None:
        raise ValueError(f"Movie {prepared.candidate.movie_id} disappeared during enrichment")
    if (movie.tmdb_id, movie.tmdb_tv_id, movie.tmdb_episode_id, movie.letterboxd_id,
            movie.letterboxd_slug, movie.imdb_id) != (
            candidate.tmdb_id, candidate.tv_id, candidate.episode_id, candidate.letterboxd_id,
            candidate.slug, candidate.imdb_id):
        raise ValueError("Movie identity changed during lookup")
    # Manual jobs must not bypass intake checks or change a newly verified
    # film silently in the interval before the next Wrapped checkpoint.
    intake = bool(movie.intake_status and prepared.details is not None)
    if intake:
        from services.wrapped import _films

        verify_prepared(prepared)
        if movie.title != candidate.title or movie.release_year != candidate.release_year:
            raise ValueError("Edition changed during lookup")
        if checkpoint is None and db.get(MovieEnrichment, movie.id) is not None:
            checkpoint = {"intake": movie.id}
    check = checkpoint is not None and prepared.details is not None
    if reviewed_change and not check:
        raise ValueError("No matching checkpoint for this change")
    if check:
        from services.wrapped import _films

        initial = _films(db, [movie.id])[movie.id]
        before = projection(initial)
        if "pairings" in checkpoint:
            before["pair_basis"] = initial["_pair_basis"]
    tv = prepared.media_type == "tv"
    episode = prepared.media_type == "episode"
    target = tuple(prepared.tmdb_id if prepared.media_type == kind else None
                   for kind in ("movie", "tv", "episode"))
    if not any(target) or (prepared.link and (
            (prepared.link.letterboxd_id != candidate.letterboxd_id and not _confirms_slug(candidate, prepared.link))
            or (prepared.link.media_type, prepared.link.tmdb_id) != (prepared.media_type, prepared.tmdb_id))):
        raise ValueError("Mismatched identity proof")
    if prepared.link and not candidate.letterboxd_id:
        if (not _confirms_slug(candidate, prepared.link)
                or movie.release_year != candidate.release_year
                or normalize_title(movie.title) != normalize_title(candidate.title)):
            raise ValueError("Unconfirmed film slug, review required")
        linked_id = prepared.link.letterboxd_id
        key = "letterboxd:" + linked_id
        # A retired alias may point to a different, active row. Never merge
        # identities or transfer diary events as a side effect of enrichment.
        if db.query(Movie.id).filter(Movie.id != movie.id, (
            (Movie.letterboxd_id == linked_id) | (Movie.canonical_key == key)
            | (Movie.letterboxd_slug == candidate.slug)
        )).first():
            raise ValueError("Letterboxd film identity already owned, review required")
        movie.letterboxd_id, movie.canonical_key = linked_id, key
    original = (movie.tmdb_id, movie.tmdb_tv_id, movie.tmdb_episode_id)
    replacing = any(original) and original != target
    if replacing:
        if not (prepared.link and prepared.details and (episode or prepared.providers is not None)):
            raise ValueError("A replacement requires verified identity, details and providers")
        # Stale regional rows, cached artwork and IMDb identifiers belong to
        # the previous work. Keep Letterboxd-owned data and diary keys intact.
        db.query(MovieWatchProvider).filter_by(movie_id=movie.id).delete(synchronize_session=False)
        if (movie.poster_url or "").startswith("https://image.tmdb.org/"):
            movie.poster_url = None
        movie.imdb_id = None
    movie.tmdb_id, movie.tmdb_tv_id, movie.tmdb_episode_id = target
    movie.tmdb_lookup_attempted_at = None
    movie.tmdb_lookup_expires_at = None
    movie.tmdb_lookup_key = None

    enrichment = db.get(MovieEnrichment, movie.id)
    if enrichment is None:
        enrichment = MovieEnrichment(movie_id=movie.id)
        db.add(enrichment)

    raw_payload = {} if replacing else dict(enrichment.raw_payload or {})
    proof = dict(_as_dict(raw_payload.get("_spyboxd")))
    if prepared.link and prepared.link is not candidate.proof:
        proof["film_link"] = {**asdict(prepared.link), "checked_at": fetched_at.isoformat()}
        raw_payload["_spyboxd"] = proof
    if prepared.details is not None:
        details = prepared.details
        values = build_enrichment_values(details)
        if tv:
            values["original_title"] = details.get("original_name") or None
            values["release_date"] = _parse_iso_date(details.get("first_air_date"))
            values["runtime_minutes"] = _as_dict(proof.get("film_link")).get("runtime_minutes")
            proof.pop("season_runtime", None)
            if prepared.runtime_proof and not values["runtime_minutes"]:
                proof["season_runtime"] = prepared.runtime_proof
                values["runtime_minutes"] = prepared.runtime_proof["total"]
            raw_payload["_spyboxd"] = proof
        if episode:
            values["release_date"] = _parse_iso_date(details.get("air_date"))
            values["runtime_minutes"] = prepared.link.runtime_minutes or values["runtime_minutes"]
            values["backdrop_path"] = details.get("still_path")
        if not replacing:
            _guard_catalogue_refresh(enrichment, values)
        for key, value in values.items():
            setattr(enrichment, key, value)
        external_ids = _as_dict(details.get("external_ids"))
        imdb_id = str(external_ids.get("imdb_id") or details.get("imdb_id") or "").strip()
        if not imdb_id and prepared.link:
            imdb_id = prepared.link.imdb_id
        if imdb_id:
            movie.imdb_id = imdb_id
        # Letterboxd resolves posters client-side, so a scraped poster may be
        # their static empty-poster placeholder. Treat that as absent, or the
        # placeholder permanently blocks the real artwork.
        poster_is_placeholder = bool(movie.poster_url) and "empty-poster" in movie.poster_url
        if (not movie.poster_url or poster_is_placeholder) and values.get("poster_path"):
            image_base_url = os.getenv("TMDB_IMAGE_BASE_URL", DEFAULT_IMAGE_BASE_URL)
            movie.poster_url = f"{image_base_url.rstrip('/')}/{str(values['poster_path']).lstrip('/')}"
        raw_payload["details"] = details
        raw_payload["certification"] = _certification_for_region(details, region)
        enrichment.fetched_at = fetched_at
        enrichment.expires_at = expires_at

    inserted_provider_rows = 0
    if prepared.providers is not None:
        provider_rows = provider_rows_for_region(
            prepared.providers,
            region=region,
            logo_base_url=os.getenv(
                "TMDB_PROVIDER_LOGO_BASE_URL",
                DEFAULT_PROVIDER_LOGO_BASE_URL,
            ),
        )
        (
            db.query(MovieWatchProvider)
            .filter(
                MovieWatchProvider.movie_id == movie.id,
                MovieWatchProvider.region == region,
            )
            .delete(synchronize_session=False)
        )
        for provider_row in provider_rows:
            db.add(
                MovieWatchProvider(
                    movie_id=movie.id,
                    fetched_at=fetched_at,
                    **provider_row,
                )
            )
        inserted_provider_rows = len(provider_rows)
        raw_payload["watch_providers"] = prepared.providers
        metadata = dict(_as_dict(raw_payload.get("_spyboxd")))
        region_expiries = dict(_as_dict(metadata.get("provider_region_expires_at")))
        region_expiries[region] = expires_at.isoformat()
        metadata["provider_region_expires_at"] = region_expiries
        metadata["provider_payload_fetched_at"] = fetched_at.isoformat()
        metadata["provider_payload_expires_at"] = expires_at.isoformat()
        metadata["last_provider_region"] = region
        raw_payload["_spyboxd"] = metadata

    enrichment.raw_payload = raw_payload
    db.flush()
    if check:
        # Still inside the per-film savepoint: compare the exact projection
        # Wrapped would read BEFORE commit. No write can update the baseline.
        refreshed = _films(db, [movie.id])[movie.id]
        after = projection(refreshed)
        if "pairings" in checkpoint:
            after["pair_basis"] = refreshed["_pair_basis"]
        # A reversion to the original checkpoint can itself undo an approved fix.
        changed = sorted(k for k in after if before[k] != after[k])
        if changed:
            review = CatalogueReviewRequired(movie.id, checkpoint, before, after, changed)
            if reviewed_change != review.review["review_key"]:
                raise review
        elif reviewed_change:
            raise ValueError("The reviewed change is no longer applicable")
    if intake:
        film = _films(db, [movie.id])[movie.id]
        movie.intake_issues = review_fields(film, prepared)
        movie.intake_status = "review" if movie.intake_issues else "verified"
        movie.intake_checked_at = fetched_at
        movie.intake_next_at = None
        db.flush()
    return inserted_provider_rows


def _persist_lookup_deferral(
    db: Session,
    candidate: EnrichmentCandidate,
    *,
    attempted_at: datetime,
    expires_at: datetime,
    lookup_key: str,
) -> bool:
    movie = db.get(Movie, candidate.movie_id, with_for_update=True, populate_existing=True)
    if movie is None:
        raise ValueError(f"Movie {candidate.movie_id} disappeared during enrichment")
    # RSS or another trusted ingestion path may have supplied the identity
    # while the network search was running. Never overwrite that newer fact
    # with a stale negative lookup.
    if (movie.tmdb_id or movie.tmdb_tv_id or movie.tmdb_episode_id
            or (movie.letterboxd_slug, movie.letterboxd_id, movie.imdb_id) != (
                candidate.slug, candidate.letterboxd_id, candidate.imdb_id)):
        return False
    movie.tmdb_lookup_attempted_at = attempted_at
    movie.tmdb_lookup_expires_at = expires_at
    movie.tmdb_lookup_key = lookup_key
    db.flush()
    return True


def enrich_movies(
    db: Session,
    client: Optional[TMDBClient],
    *,
    region: str = DEFAULT_REGION,
    language: str = "en-US",
    cache_days: int = DEFAULT_CACHE_DAYS,
    batch_size: int = 25,
    limit: Optional[int] = None,
    movie_ids: Optional[Sequence[int]] = None,
    refresh: bool = False,
    dry_run: bool = False,
    reviewed_change: str | None = None,
    progress: Optional[Callable[[int, int, EnrichmentCandidate], None]] = None,
) -> EnrichmentStats:
    """Enrich selected canonical movies using a dedicated, caller-owned session.

    The function controls transactions on ``db``. It selects candidates first,
    closes that read transaction, performs HTTP requests without holding database
    locks, and persists each prepared batch atomically with per-movie savepoints.
    """
    if reviewed_change is not None and (not refresh or dry_run or not movie_ids or len(movie_ids) != 1
            or len(reviewed_change) != 64 or any(c not in "abcdef0123456789" for c in reviewed_change)):
        raise ValueError("A reviewed change requires --refresh, one movie ID and its exact review key")
    normalized_region = region.strip().upper()
    if len(normalized_region) != 2 or not normalized_region.isalpha():
        raise ValueError("region must be a two-letter country code")
    if cache_days <= 0:
        raise ValueError("cache_days must be positive")
    if batch_size <= 0:
        raise ValueError("batch_size must be positive")
    if limit is not None and limit <= 0:
        raise ValueError("limit must be positive when provided")

    now = datetime.now(timezone.utc)
    candidates = _select_candidates(
        db,
        region=normalized_region,
        now=now,
        refresh=refresh,
        limit=limit,
        movie_ids=movie_ids,
        language=language,
    )
    # End the read transaction before any potentially slow network request.
    db.rollback()

    stats = EnrichmentStats(selected=len(candidates), dry_run=dry_run)
    if reviewed_change and (len(candidates) != 1 or candidates[0].movie_id != movie_ids[0]):
        raise ValueError("No matching movie selected for this change")
    if dry_run or not candidates:
        return stats
    if client is None:
        raise ValueError("client is required unless dry_run is enabled")

    protected = refresh_checkpoint()
    if reviewed_change and str(movie_ids[0]) not in protected:
        intake = db.query(Movie.id).join(MovieEnrichment, MovieEnrichment.movie_id == Movie.id).filter(
            Movie.id == movie_ids[0], Movie.intake_status.isnot(None)).first()
        db.rollback()
        if not intake:
            raise ValueError("No matching checkpoint for this change")
    completed = 0
    last_lookup = None
    paused = False
    for candidate_batch in _chunks(candidates, batch_size):
        prepared_batch: List[PreparedEnrichment] = []
        missed_batch: List[EnrichmentCandidate] = []
        for candidate in candidate_batch:
            if progress:
                progress(completed + 1, len(candidates), candidate)
            try:
                link = None
                if candidate.verify_first_link or not (candidate.tmdb_id or candidate.tv_id or candidate.episode_id):
                    stats.searched += 1
                    if candidate.letterboxd_id or (candidate.slug and candidate.release_year):
                        if paused:
                            raise TMDBError("Public film identity lookup paused")
                        if last_lookup is not None:
                            time.sleep(max(0, last_lookup + 1.1 - time.monotonic()))
                        last_lookup = time.monotonic()
                        try:
                            with requests.Session() as session:
                                if candidate.letterboxd_id:
                                    link = verify_link(session, candidate.slug or "film:" + candidate.letterboxd_id,
                                                       candidate.letterboxd_id)
                                else:
                                    link = fetch_link(session, candidate.slug)
                        except ProviderResponseTooLarge:
                            raise TMDBError("Public film page exceeded the size limit") from None
                        except requests.RequestException as exc:
                            if exc.response is None or exc.response.status_code != 404:
                                paused = True
                                raise TMDBError("Public film identity lookup unavailable") from None
                        except ValueError:
                            raise TMDBError("Ambiguous public film identity") from None
                prepared = _prepare_candidate(client, candidate, language=language, link=link)
                if prepared is None:
                    stats.not_found += 1
                    missed_batch.append(candidate)
                    completed += 1
                    continue
                if candidate.needs_details:
                    stats.details_fetched += 1
                if prepared.providers is not None:
                    stats.provider_fetches += 1
                prepared_batch.append(prepared)
            except TMDBError as exc:
                stats.failed += 1
                stats.errors.append(
                    {"movie_id": candidate.movie_id, "title": candidate.title, "error": str(exc)}
                )
            completed += 1

        successful_writes = 0
        successful_provider_rows = 0
        successful_miss_writes = 0
        successful_conflict_writes = 0
        owners = {
            kind: _existing_tmdb_owners(db, (p.tmdb_id for p in prepared_batch if p.media_type == kind),
                                         kind=kind)
            for kind in ("movie", "tv", "episode")
        }
        writable_batch: List[PreparedEnrichment] = []
        conflicted_batch: List[EnrichmentCandidate] = []
        for prepared in prepared_batch:
            candidate = prepared.candidate
            tmdb_owners = owners[prepared.media_type]
            owner = tmdb_owners.get(prepared.tmdb_id)
            if owner is not None and owner[0] != candidate.movie_id:
                stats.identity_conflicts += 1
                stats.identity_conflict_details.append(
                    {
                        "movie_id": candidate.movie_id,
                        "title": candidate.title,
                        "tmdb_id": prepared.tmdb_id,
                        "owner_movie_id": owner[0],
                        "owner_title": owner[1],
                        "reason": "tmdb_id_already_owned",
                    }
                )
                conflicted_batch.append(candidate)
                continue
            # Reserve this identity within the prepared batch as well as
            # respecting mappings already persisted in the database.
            tmdb_owners[prepared.tmdb_id] = (candidate.movie_id, candidate.title)
            writable_batch.append(prepared)

        if reviewed_change and not writable_batch:
            # An approval must not become a negative-cache write after a lookup
            # miss or identity conflict. Only a successful exact match counts.
            if not stats.failed:
                stats.failed += 1
                stats.errors.append({"movie_id": movie_ids[0], "error": "Reviewed change unavailable"})
            db.rollback()
            return stats

        for candidate in missed_batch:
            try:
                with db.begin_nested():
                    attempted_at = datetime.now(timezone.utc)
                    if _persist_lookup_deferral(
                        db,
                        candidate,
                        attempted_at=attempted_at,
                        expires_at=attempted_at + timedelta(days=cache_days),
                        lookup_key=_tmdb_lookup_key(
                            candidate.title,
                            candidate.release_year,
                            language,
                            slug=candidate.slug,
                            letterboxd_id=candidate.letterboxd_id,
                            imdb_id=candidate.imdb_id,
                        ),
                    ):
                        successful_miss_writes += 1
            except Exception as exc:
                stats.failed += 1
                stats.errors.append(
                    {
                        "movie_id": candidate.movie_id,
                        "title": candidate.title,
                        "error": f"Search-miss cache write failed: {exc}",
                    }
                )

        for candidate in conflicted_batch:
            try:
                with db.begin_nested():
                    attempted_at = datetime.now(timezone.utc)
                    if _persist_lookup_deferral(
                        db,
                        candidate,
                        attempted_at=attempted_at,
                        expires_at=attempted_at + timedelta(days=cache_days),
                        lookup_key=_tmdb_lookup_key(
                            candidate.title,
                            candidate.release_year,
                            language,
                            slug=candidate.slug,
                            letterboxd_id=candidate.letterboxd_id,
                            imdb_id=candidate.imdb_id,
                        ),
                    ):
                        successful_conflict_writes += 1
            except Exception as exc:
                stats.failed += 1
                stats.errors.append(
                    {
                        "movie_id": candidate.movie_id,
                        "title": candidate.title,
                        "error": f"Identity-conflict cache write failed: {exc}",
                    }
                )

        for prepared in writable_batch:
            try:
                with db.begin_nested():
                    fetched_at = datetime.now(timezone.utc)
                    expires_at = fetched_at + timedelta(days=cache_days)
                    provider_count = _persist_prepared(
                        db,
                        prepared,
                        region=normalized_region,
                        fetched_at=fetched_at,
                        expires_at=expires_at,
                        checkpoint=protected.get(str(prepared.candidate.movie_id)),
                        reviewed_change=reviewed_change,
                    )
                successful_writes += 1
                successful_provider_rows += provider_count
            except CatalogueReviewRequired as exc:
                stats.failed += 1
                stats.catalogue_reviews.append(exc.review)
            except Exception as exc:
                stats.failed += 1
                stats.errors.append(
                    {
                        "movie_id": prepared.candidate.movie_id,
                        "title": prepared.candidate.title,
                        "error": f"Database write failed: {exc}",
                    }
                )
        try:
            db.commit()
            stats.enriched += successful_writes
            stats.not_found_cached += successful_miss_writes
            stats.identity_conflicts_cached += successful_conflict_writes
            stats.provider_rows += successful_provider_rows
        except Exception as exc:
            db.rollback()
            stats.failed += (
                successful_writes
                + successful_miss_writes
                + successful_conflict_writes
            )
            stats.errors.append({"movie_id": None, "title": None, "error": f"Batch commit failed: {exc}"})

    return stats
