"""Direct links from public film pages. Never send a username or use title popularity."""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass

import requests
from bs4 import BeautifulSoup

from services.provider_http import get_streamed, read_limited_body

# Unreleased titles can use the numeric permalink even as their canonical URL.
_SLUG = r"(?:[a-z0-9][a-z0-9-]{0,249}|film:[1-9][0-9]{0,16})"
MAX_FILM_PAGE_BYTES = 2 * 1024 * 1024
FILM_PAGE_DEADLINE_SECONDS = 15


@dataclass(frozen=True)
class FilmLink:
    slug: str
    letterboxd_id: str
    media_type: str
    tmdb_id: int | None
    imdb_id: str | None
    runtime_minutes: int | None = None
    # Verified episode coordinates, never the ID of the parent as a film.
    show_id: int | None = None
    season: int | None = None
    episode: int | None = None
    page_title: str | None = None
    page_year: int | None = None
    directors: tuple[str, ...] = ()


def _directors(page, title, url):
    """Optional corroboration from one top-level film, never related items."""
    if not title:
        return ()
    scripts = page.find_all("script", type="application/ld+json")
    if len(scripts) != 1:
        return ()
    source = (scripts[0].string or "").strip()
    source = source.removeprefix("/* <![CDATA[ */").removesuffix("/* ]]> */").strip()
    try:
        data = json.loads(source)
    except (ValueError, RecursionError):
        return ()
    if (not isinstance(data, dict) or data.get("@type") not in ("Movie", "TVSeries")
            or data.get("url") not in (None, url)
            or (data.get("name") != title and data.get("url") != url)):
        return ()
    people = data.get("director", [])
    people = people if isinstance(people, list) else [people]
    return tuple(sorted({p["name"].strip() for p in people if isinstance(p, dict)
                         and p.get("@type") == "Person" and isinstance(p.get("name"), str)
                         and 0 < len(p["name"].strip()) <= 160}))[:20]


def film_url(slug: str) -> str:
    if not re.fullmatch(_SLUG, slug):
        raise ValueError("Invalid Letterboxd film slug")
    return f"https://letterboxd.com/film/{slug}/"


def read_link(html: str) -> FilmLink:
    """Only trust identifiers attached to the main title, never any related film."""
    page = BeautifulSoup(html, "html.parser")
    body = page.find("body", attrs={"data-type": "film"})
    canonical = page.find("meta", property="og:url")
    url = str(canonical.get("content")) if canonical else ""
    slug = re.fullmatch(rf"https://letterboxd\.com/film/({_SLUG})/", url)
    ids = {value for script in page.find_all("script") if not script.get("src")
           for value in re.findall(r"""\bdata\.viewingable\.uid\s*=\s*['"]film:([1-9]\d*)['"]""",
                                   script.string or "")}
    if not slug or not body or len(ids) != 1:
        raise ValueError("Missing or ambiguous film identity")
    letterboxd_id = ids.pop()
    if slug[1].startswith("film:") and slug[1] != "film:" + letterboxd_id:
        raise ValueError("Conflicting numeric film permalink")
    media_type = str(body.get("data-tmdb-type", ""))
    raw = str(body.get("data-tmdb-id", ""))
    tmdb = int(raw) if re.fullmatch(r"[1-9][0-9]{0,15}", raw) else None
    # A miniseries can have data-tmdb-type="movie" and an empty ID on
    # the body. The outbound TMDB link still carries its TV namespace.
    links = {(match[1], int(match[2])) for a in page.find_all("a", attrs={"data-track-action": "TMDB"})
             if (match := re.fullmatch(r"https?://(?:www\.)?themoviedb\.org/(movie|tv)/([1-9]\d{0,15})/?",
                                       str(a.get("href"))))}
    if tmdb:
        links.add((media_type, tmdb))
    if len(links) > 1:
        raise ValueError("Conflicting TMDB links")
    if links:
        media_type, tmdb = links.pop()
    imdb = {match[1] for a in page.find_all("a", attrs={"data-track-action": "IMDb"})
            if (match := re.fullmatch(r"https?://(?:www\.)?imdb\.com/title/(tt[0-9]{5,12})/.*", str(a.get("href"))))}
    if len(imdb) > 1:
        raise ValueError("Conflicting IMDb links")
    # For limited series Letterboxd reports the whole entry, not an
    # episode duration. Never multiply a sample runtime by episode count.
    footer = page.select_one("p.text-footer")
    duration = re.match(r"^([1-9]\d{0,4})\s+mins?\b", footer.get_text(" ", strip=True)) if footer else None
    title = page.find("meta", property="og:title")
    named = re.fullmatch(r"(.{1,300}) \(([0-9]{4})\)", str(title.get("content")) if title else "")
    return FilmLink(slug[1], letterboxd_id, media_type, tmdb, next(iter(imdb), None),
                    int(duration[1]) if duration else None,
                    page_title=named[1] if named else None, page_year=int(named[2]) if named else None,
                    directors=_directors(page, named[1] if named else None, url))


def fetch_link(http: requests.Session, slug: str) -> FilmLink:
    """Opt-in single lookup. Only allow canonical redirects within Letterboxd."""
    url = film_url(slug)
    deadline = time.monotonic() + FILM_PAGE_DEADLINE_SECONDS
    for _ in range(4):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise requests.Timeout("Film page lookup exceeded the transfer deadline")
        response = get_streamed(
            http, url, timeout=(min(5, remaining), remaining),
            headers={"User-Agent": "Spyboxd/1.0 (personal catalogue identity check)"},
        )
        try:
            if response.is_redirect:
                target = re.fullmatch(rf"(?:https://letterboxd\.com)?/film/({_SLUG})/", response.headers["Location"])
                if not target:
                    raise ValueError("Unexpected film redirect")
                url = film_url(target[1])
                continue
            response.raise_for_status()
            body = read_limited_body(
                response,
                max_bytes=MAX_FILM_PAGE_BYTES,
                deadline=deadline,
            )
            encoding = response.encoding or "utf-8"
            try:
                html = body.decode(encoding, errors="replace")
            except (LookupError, TypeError):
                html = body.decode("utf-8", errors="replace")
            return read_link(html)
        finally:
            response.close()
    raise ValueError("Too many film redirects")


def verify_link(http: requests.Session, slug: str, expected: str) -> FilmLink:
    """Slugs change and are reused. The numeric Letterboxd ID is authoritative."""
    if not re.fullmatch(r"[1-9][0-9]{0,16}", expected):
        raise ValueError("Invalid Letterboxd film ID")
    permalink = "film:" + expected
    try:
        link = fetch_link(http, slug)
        if link.letterboxd_id == expected:
            return link
    except requests.HTTPError as error:
        if slug == permalink or error.response is None or error.response.status_code != 404:
            raise
    if slug == permalink:
        raise ValueError("Reassigned Letterboxd permalink")
    link = fetch_link(http, permalink)
    if link.letterboxd_id != expected:
        raise ValueError("Reassigned Letterboxd slug")
    return link
