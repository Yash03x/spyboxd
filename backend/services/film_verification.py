"""Deterministic checks on public film evidence, separate from import and I/O."""
from __future__ import annotations

import re
from datetime import date
from unicodedata import normalize

from services.content_traits import catalogue_labels
from services.countries import COUNTRY_NAMES
from services.import_contracts import normalize_title


class FilmConflict(ValueError):
    """Only machine codes may leave this module, never raw provider text."""


def _name(value):
    return "".join(c for c in normalize("NFKD", value.casefold()) if c.isalnum())


def _objects(value):
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise FilmConflict("invalid_data")
    return value


def verify_prepared(prepared):
    """Reject a disputed identity or contradictory credit before any write.

    The outbound link, not title similarity, nominates exactly one typed ID.
    Titles, year, IMDb and director can veto it, never nominate a replacement.
    """
    c, link, d = prepared.candidate, prepared.link, prepared.details
    kind = prepared.media_type
    if (not link or not d or kind not in ("movie", "tv", "episode")
            or type(d.get("id")) is not int or d["id"] != prepared.tmdb_id
            or (link.media_type, link.tmdb_id) != (kind, d["id"])
            or not re.fullmatch(r"[1-9][0-9]{0,16}", link.letterboxd_id)
            or (c.letterboxd_id and c.letterboxd_id != link.letterboxd_id)):
        raise FilmConflict("identity")
    if (not link.page_title or not link.page_year or not c.release_year
            or not normalize_title(c.title)):
        raise FilmConflict("source_missing")
    if normalize_title(link.page_title) != normalize_title(c.title):
        raise FilmConflict("title")
    if link.page_year != c.release_year:
        raise FilmConflict("year")
    external = d.get("external_ids") or {}
    ids = {x for x in [c.imdb_id, link.imdb_id, d.get("imdb_id"), external.get("imdb_id")] if x}
    if len(ids) > 1 or any(not re.fullmatch(r"tt[0-9]{5,12}", i) for i in ids):
        raise FilmConflict("identity")

    key = "title" if kind == "movie" else "name"
    names = {_name(s) for s in (d.get(key), d.get("original_" + key)) if isinstance(s, str) and s}
    page_name = _name(link.page_title)
    if not page_name or page_name not in names:
        if kind != "episode" or not any(name and page_name.endswith(name) for name in names):
            raise FilmConflict("title")
    if kind == "episode" and d.get("show_id") != link.show_id:
        raise FilmConflict("identity")
    release = d.get({"movie": "release_date", "tv": "first_air_date", "episode": "air_date"}[kind])
    try:
        year = date.fromisoformat(release).year
    except (ValueError, TypeError):
        raise FilmConflict("year") from None
    if year != c.release_year:
        raise FilmConflict("year")
    credits = d.get("credits") or {}
    directors = {_name(p) for p in catalogue_labels(
        [x for x in _objects(credits.get("crew")) if x.get("job") == "Director"])}
    directors.discard("")
    matches = directors.intersection(_name(p) for p in link.directors)
    if link.directors and directors and not matches:
        raise FilmConflict("director_conflict")
    provider_imdb = d.get("imdb_id") or external.get("imdb_id")
    if not matches and not (link.imdb_id and provider_imdb == link.imdb_id):
        raise FilmConflict("corroboration")

    runtime = d.get("runtime")
    if runtime is not None and (type(runtime) is not int or runtime < 0):
        raise FilmConflict("invalid_data")
    if kind != "tv" and link.runtime_minutes and runtime and link.runtime_minutes != runtime:
        raise FilmConflict("runtime_conflict")
    origins = d.get("origin_country") or []
    produced = {p.get("iso_3166_1") for p in _objects(d.get("production_countries"))}
    if (not isinstance(origins, list) or not (set(origins) | produced) <= COUNTRY_NAMES.keys()
            or (origins and produced and produced.isdisjoint(origins))):
        raise FilmConflict("country_conflict")
    language = d.get("original_language")
    if language and not re.fullmatch("[a-z]{2}", language):
        raise FilmConflict("language_conflict")
    keywords = d.get("keywords") or {}
    for entries in (d.get("genres"), keywords.get("keywords") or keywords.get("results")):
        values = _objects(entries)
        if len(values) > 128 or any(
            not isinstance(v.get("name"), str) or not 1 <= len(v["name"].strip()) <= 100
            or not v["name"].isprintable() or any(ch in v["name"] for ch in "<>·") for v in values
        ):
            raise FilmConflict("invalid_tags")


def review_fields(film, prepared):
    """Check what Wrapped actually sees, including reviewed corrections.

    A plot hint can request review but cannot create a theme or microgenre.
    """
    t = film["traits"]
    details = prepared.details
    issues = []
    if not film["minutes"]:
        issues.append("runtime")
    if not (t["origins"] or t["shared_origins"]):
        issues.append("origin")
    if not (t["languages"] or film["no_spoken_language"]):
        issues.append("language")
    for field in ("countries", "directors", "genres", "themes", "microgenres"):
        if not t[field]:
            issues.append(field)
    # A haunted setting can imply a missing tag, but it does not prove one.
    if "ghost" not in t["themes"] and ("haunted house" in t["themes"] or re.search(
            r"\b(?:ghosts?(?![\s-]+(?:writer|town|of the past|kitchen|ship)s?\b)|poltergeists?)\b",
            details.get("overview") or "", re.I)):
        issues.append("check_ghost")
    return issues
