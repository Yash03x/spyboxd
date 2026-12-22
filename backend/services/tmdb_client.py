"""Small, synchronous TMDB API client used only by the opt-in enrichment job."""

from __future__ import annotations

from difflib import SequenceMatcher
import json
import math
import os
import re
import time
import unicodedata
from typing import Any, Callable, Dict, List, Mapping, Optional

import requests

from services.provider_http import (
    ProviderResponseDeadlineExceeded,
    ProviderResponseTooLarge,
    get_streamed,
    read_limited_body,
)


DEFAULT_API_BASE_URL = "https://api.themoviedb.org/3"
DEFAULT_LANGUAGE = "en-US"
DETAIL_APPEND_ENDPOINTS = "credits,keywords,external_ids,release_dates"
MAX_TMDB_RESPONSE_BYTES = 2 * 1024 * 1024


class TMDBError(RuntimeError):
    """Base error for an opt-in TMDB enrichment operation."""


class TMDBConfigurationError(TMDBError):
    """Raised when no supported TMDB credential is configured."""


class TMDBNotFoundError(TMDBError):
    """Raised when TMDB returns a 404 for a requested resource."""


class TMDBRequestError(TMDBError):
    """Raised after an HTTP or response-decoding failure."""

    def __init__(self, message: str, *, status_code: Optional[int] = None):
        super().__init__(message)
        self.status_code = status_code


class TMDBResponseTooLarge(TMDBRequestError):
    """A permanent limit for one resource, not a provider outage."""


def _normalized_title(value: Any) -> str:
    decomposed = unicodedata.normalize("NFKD", str(value or ""))
    without_marks = "".join(character for character in decomposed if not unicodedata.combining(character))
    return " ".join(re.sub(r"[^\w]+", " ", without_marks.casefold()).split())


def _release_year(value: Any) -> Optional[int]:
    match = re.match(r"^(\d{4})", str(value or ""))
    return int(match.group(1)) if match else None


def _numbered_title_markers(value: Any) -> tuple[int, ...]:
    """Return standalone Arabic and Roman numerals that distinguish title entries.

    A lone ``I`` is deliberately excluded because it is commonly the English
    pronoun (for example, ``Here I Come``). Other Roman numerals retain their
    original uppercase requirement so ordinary words are not interpreted as
    sequel numbers.
    """
    text = unicodedata.normalize("NFKC", str(value or ""))
    markers: List[int] = []
    for match in re.finditer(r"(?<!\w)(\d+|[IVXLCDM]+)(?!\w)", text):
        token = match.group(1)
        if token.isdigit():
            markers.append(int(token))
            continue
        if token == "I" or token != token.upper():
            continue

        total = 0
        previous = 0
        for character in reversed(token):
            value = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}[character]
            if value < previous:
                total -= value
            else:
                total += value
                previous = value
        markers.append(total)
    return tuple(markers)


def select_best_movie_match(
    results: List[Mapping[str, Any]],
    *,
    title: str,
    release_year: Optional[int],
) -> Optional[Dict[str, Any]]:
    """Choose a conservative title/year match from TMDB search results."""
    wanted_title = _normalized_title(title)
    if not wanted_title:
        return None
    wanted_markers = _numbered_title_markers(title)

    plausible: dict[int, Dict[str, Any]] = {}
    for raw_result in results:
        result = dict(raw_result)
        try:
            tmdb_id = int(result.get("id"))
        except (TypeError, ValueError):
            continue
        if tmdb_id <= 0:
            continue

        candidate_titles = {
            normalized
            for normalized in (
                _normalized_title(result.get("title")),
                _normalized_title(result.get("original_title")),
            )
            if normalized
        }
        if not candidate_titles:
            continue

        # Numbered installments are especially prone to false-positive fuzzy
        # matches (``II`` and ``III`` differ by one character). If both titles
        # explicitly identify an installment, those markers must agree. A
        # marker may still be absent from one title because TMDB sometimes
        # publishes a subtitle-only variant (for example, ``Ready or Not 2:
        # Here I Come`` versus ``Ready or Not: Here I Come``).
        candidate_marker_variants = {
            markers
            for markers in (
                _numbered_title_markers(result.get("title")),
                _numbered_title_markers(result.get("original_title")),
            )
            if markers
        }
        if (
            wanted_markers
            and candidate_marker_variants
            and wanted_markers not in candidate_marker_variants
        ):
            continue

        exact_title = wanted_title in candidate_titles
        title_similarity = max(
            SequenceMatcher(None, wanted_title, candidate_title).ratio()
            for candidate_title in candidate_titles
        )
        candidate_year = _release_year(result.get("release_date"))
        exact_year = release_year is not None and candidate_year == release_year
        near_year = (
            release_year is not None
            and candidate_year is not None
            and abs(candidate_year - release_year) <= 1
        )

        # Reject plausible-looking but wrong remakes. A fuzzy title is accepted
        # only with an exact year; an exact title tolerates a one-year festival /
        # territory release discrepancy.
        if release_year is not None and candidate_year is not None:
            if exact_title and not near_year:
                continue
            if not exact_title and not (exact_year and title_similarity >= 0.92):
                continue
        elif not exact_title and title_similarity < 0.96:
            continue

        plausible[tmdb_id] = result

    # Popularity and result order cannot disambiguate namesakes. The
    # caller may try a wider year, but never accept a tie on narrower data.
    return next(iter(plausible.values())) if len(plausible) == 1 else None


class TMDBClient:
    """Authenticated TMDB v3 client with bounded retries for 429/5xx failures."""

    def __init__(
        self,
        *,
        bearer_token: Optional[str] = None,
        api_key: Optional[str] = None,
        base_url: str = DEFAULT_API_BASE_URL,
        timeout_seconds: float = 20.0,
        max_retries: int = 3,
        request_pause_seconds: float = 0.0,
        session: Optional[requests.Session] = None,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        self.bearer_token = (bearer_token or "").strip() or None
        self.api_key = (api_key or "").strip() or None
        if not self.bearer_token and not self.api_key:
            raise TMDBConfigurationError(
                "TMDB credentials are missing. Set TMDB_API_TOKEN (or TMDB_BEARER_TOKEN) "
                "for a read-access bearer token, or set TMDB_API_KEY for a v3 API key."
            )
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        if max_retries < 0:
            raise ValueError("max_retries cannot be negative")
        if not math.isfinite(request_pause_seconds) or request_pause_seconds < 0:
            raise ValueError("request_pause_seconds must be a finite non-negative number")

        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.request_pause_seconds = request_pause_seconds
        self.session = session or requests.Session()
        self.sleeper = sleeper
        self.session.headers.setdefault("Accept", "application/json")
        self.session.headers.setdefault("User-Agent", "Spyboxd-TMDB-Enrichment/1.0")
        if self.bearer_token:
            self.session.headers["Authorization"] = f"Bearer {self.bearer_token}"

    @classmethod
    def from_env(cls, **kwargs: Any) -> "TMDBClient":
        bearer_token = (
            os.getenv("TMDB_BEARER_TOKEN")
            or os.getenv("TMDB_API_TOKEN")
            or os.getenv("TMDB_READ_ACCESS_TOKEN")
        )
        request_pause_raw = os.getenv("TMDB_REQUEST_PAUSE_SECONDS", "0")
        try:
            request_pause_seconds = float(request_pause_raw)
        except ValueError as exc:
            raise TMDBConfigurationError(
                "TMDB_REQUEST_PAUSE_SECONDS must be a non-negative number."
            ) from exc
        if not math.isfinite(request_pause_seconds) or request_pause_seconds < 0:
            raise TMDBConfigurationError(
                "TMDB_REQUEST_PAUSE_SECONDS must be a finite non-negative number."
            )
        kwargs.setdefault("request_pause_seconds", request_pause_seconds)
        return cls(
            bearer_token=bearer_token,
            api_key=os.getenv("TMDB_API_KEY"),
            base_url=os.getenv("TMDB_API_BASE_URL", DEFAULT_API_BASE_URL),
            **kwargs,
        )

    def search_movies(
        self,
        title: str,
        *,
        release_year: Optional[int] = None,
        language: str = DEFAULT_LANGUAGE,
    ) -> List[Dict[str, Any]]:
        payload = self._get(
            "/search/movie",
            params={
                "query": title,
                "primary_release_year": release_year,
                "include_adult": "false",
                "language": language,
                "page": 1,
            },
        )
        results = payload.get("results")
        if not isinstance(results, list):
            return []
        return [dict(result) for result in results if isinstance(result, Mapping)]

    def find_movie(
        self,
        title: str,
        *,
        release_year: Optional[int] = None,
        language: str = DEFAULT_LANGUAGE,
    ) -> Optional[Dict[str, Any]]:
        narrow = self.search_movies(title, release_year=release_year, language=language)
        match = select_best_movie_match(
            narrow,
            title=title,
            release_year=release_year,
        )
        if match is not None or release_year is None:
            return match

        # Letterboxd commonly uses a festival or first-premiere year while
        # TMDB's `primary_release_year` reflects a later theatrical release.
        # The matcher already permits an exact title within one year, but an
        # exact-year API filter prevents it from ever seeing that candidate.
        # Retry without the server-side year filter only after the narrow
        # search fails, then apply the same conservative title/year matcher.
        return select_best_movie_match(
            narrow + self.search_movies(title, language=language),
            title=title,
            release_year=release_year,
        )

    def get_movie_details(
        self,
        tmdb_id: int,
        *,
        language: str = DEFAULT_LANGUAGE,
    ) -> Dict[str, Any]:
        return self._get(
            f"/movie/{int(tmdb_id)}",
            params={
                "append_to_response": DETAIL_APPEND_ENDPOINTS,
                "language": language,
            },
        )

    def get_movie_watch_providers(self, tmdb_id: int) -> Dict[str, Any]:
        return self._get(f"/movie/{int(tmdb_id)}/watch/providers")

    def get_tv_details(self, tv_id: int, *, language: str = DEFAULT_LANGUAGE) -> Dict[str, Any]:
        return self._get(f"/tv/{int(tv_id)}", params={
            "append_to_response": "credits,keywords,external_ids", "language": language,
        })

    def get_first_season(self, tv_id: int) -> Dict[str, Any]:
        return self._get(f"/tv/{int(tv_id)}/season/1")

    def find_imdb(self, imdb_id: str) -> Dict[str, Any]:
        if not re.fullmatch(r"tt[0-9]{5,12}", imdb_id):
            raise TMDBError("Invalid IMDb identifier")
        return self._get(f"/find/{imdb_id}", params={"external_source": "imdb_id"})

    def get_episode_details(self, show_id: int, season: int, episode: int, *,
                            language: str = DEFAULT_LANGUAGE) -> Dict[str, Any]:
        if not (show_id > 0 and season >= 0 and episode > 0):
            raise TMDBError("Invalid episode coordinates")
        return self._get(f"/tv/{int(show_id)}/season/{int(season)}/episode/{int(episode)}",
                         params={"append_to_response": "credits,external_ids", "language": language})

    def get_tv_watch_providers(self, tv_id: int) -> Dict[str, Any]:
        return self._get(f"/tv/{int(tv_id)}/watch/providers")

    def _get(self, path: str, *, params: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
        request_params = {
            key: value
            for key, value in dict(params or {}).items()
            if value is not None
        }
        if not self.bearer_token and self.api_key:
            request_params["api_key"] = self.api_key

        url = f"{self.base_url}/{path.lstrip('/')}"
        for attempt in range(self.max_retries + 1):
            if self.request_pause_seconds:
                self.sleeper(self.request_pause_seconds)
            deadline = time.monotonic() + self.timeout_seconds
            try:
                response = get_streamed(
                    self.session, url,
                    params=request_params,
                    timeout=self.timeout_seconds,
                )
            except requests.RequestException:
                if attempt < self.max_retries:
                    self.sleeper(min(2**attempt, 8))
                    continue
                # Request exceptions can embed the prepared URL (including a
                # v3 API key query parameter) or request headers.  Keep that
                # exception out of the public error and its exception chain
                # because callers persist and print this message as enrichment
                # status, while log handlers may retain exception contexts.
                response = None
            if response is None:
                raise TMDBRequestError(
                    "TMDB request failed while contacting the upstream service."
                )

            try:
                if 300 <= response.status_code < 400:
                    raise TMDBRequestError(
                        f"TMDB returned HTTP {response.status_code} for {path}",
                        status_code=response.status_code,
                    )
                if response.status_code == 404:
                    raise TMDBNotFoundError(f"TMDB resource was not found: {path}")
                if response.status_code in {401, 403}:
                    raise TMDBRequestError(
                        "TMDB rejected the configured credential. Check the bearer token or API key.",
                        status_code=response.status_code,
                    )
                if response.status_code == 429 or response.status_code >= 500:
                    if attempt < self.max_retries:
                        retry_after = response.headers.get("Retry-After")
                        try:
                            delay = float(retry_after) if retry_after is not None else float(2**attempt)
                        except (TypeError, ValueError):
                            delay = float(2**attempt)
                        self.sleeper(max(0.0, min(delay, 30.0)))
                        continue
                if not response.ok:
                    raise TMDBRequestError(
                        f"TMDB returned HTTP {response.status_code} for {path}",
                        status_code=response.status_code,
                    )

                try:
                    body = read_limited_body(
                        response,
                        max_bytes=MAX_TMDB_RESPONSE_BYTES,
                        deadline=deadline,
                    )
                    payload = json.loads(body)
                except ProviderResponseTooLarge:
                    raise TMDBResponseTooLarge(
                        f"TMDB response exceeded the size limit for {path}"
                    ) from None
                except ProviderResponseDeadlineExceeded:
                    raise TMDBRequestError(
                        f"TMDB response exceeded the transfer deadline for {path}"
                    ) from None
                except requests.RequestException:
                    if attempt < self.max_retries:
                        self.sleeper(min(2**attempt, 8))
                        continue
                    raise TMDBRequestError(
                        f"TMDB response was interrupted for {path}"
                    ) from None
                except ValueError as exc:
                    raise TMDBRequestError(f"TMDB returned invalid JSON for {path}") from exc
            finally:
                response.close()
            if not isinstance(payload, dict):
                raise TMDBRequestError(f"TMDB returned an unexpected payload for {path}")
            return payload

        raise TMDBRequestError(f"TMDB request failed after retries: {path}")
