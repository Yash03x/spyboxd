"""Inspectable catalogue categories shared by film and anime insights.

These are metadata combinations, independent of Nanocrowd's audience-reaction
dataset. A category never implies a mood, a review sentiment, or a prediction.
"""

from dataclasses import dataclass
import json
import logging
from pathlib import Path
import re
from unicodedata import normalize

THEME_EXCLUSIONS = {
    "aftercreditsstinger", "duringcreditsstinger", "woman director", "women directors",
    "female director", "based on novel or book", "based on true story", "based on comic",
    "based on young adult novel", "live action remake", "remake", "sequel", "prequel",
    "imax", "3d", "silent film",
    "2d animation", "3d animation", "computer animation", "cgi", "short film",
    "beforecreditsstinger", "post-credits scene", "animated credits", "credits cookie",
    "bloopers in credits", "black and white", "spin off", "spin-off", "live action and animation",
    "reboot", "adaptation", "nonbinary director", "gay director", "literary adaptation",
    "faithful adaptation", "directorial debut", "cgi-live action hybrid", "part live action",
    "semi-prequel", "unofficial remake", "remakes", "horror remake", "inspired by real events",
    "modern day adaptation", "official adaptation", "foreign language adaptation",
    "stage adaptation", "musical adaptation",
}

# Explicit aliases only. Removing punctuation indiscriminately joins unrelated words.
ALIASES = {
    "roadtrip": "road trip", "shoot out": "shootout", "light-hearted": "lighthearted",
    "super villain": "supervillain", "fairytale": "fairy tale", "gun fight": "gunfight",
    "mid-life crisis": "midlife crisis", "night club": "nightclub", "fist fight": "fistfight",
    "video tape": "videotape", "business man": "businessman", "cellphone": "cell phone",
    "popstar": "pop star", "conman": "con artist", "avant garde": "avant-garde",
    "man hunt": "manhunt", "motor sport": "motorsport", "school teacher": "schoolteacher",
    "stock broker": "stockbroker", "brain washing": "brainwashing", "toy maker": "toymaker",
    "art house": "arthouse", "wild fire": "wildfire", "bath tub": "bathtub",
    "heart warming": "heartwarming", "machinegun": "machine gun", "stake out": "stakeout",
    "strip tease": "striptease", "voice-over": "voiceover", "smart phone": "smartphone",
    "psycho-sexual": "psychosexual", "business woman": "businesswoman", "roof-top": "rooftop",
    "web cam": "webcam", "photoshoot": "photo shoot", "sky diving": "skydiving",
    "weight lifting": "weightlifting", "deepsea": "deep sea", "healthcare": "health care",
    "multi generational": "multigenerational", "payphone": "pay phone", "land mine": "landmine",
    "boom town": "boomtown", "blood bath": "bloodbath", "jetski": "jet ski",
    "space walk": "spacewalk", "kick boxing": "kickboxing", "rom-com": "romcom",
    "romantic comedy": "romcom", "ghosts": "ghost", "coming-of-age": "coming of age",
    "office romance": "workplace romance", "break-up": "breakup", "child labor": "child labour",
    "teen romance": "teenage romance", "teenage love": "teenage romance",
    "con man": "con artist", "doppelgängers": "doppelgänger",
    "childhood sweethearts": "childhood sweetheart", "study abroad": "studying abroad",
    "family secret": "family secrets", "meet the parents": "meeting the parents",
    "false accusation": "false accusations", "financial problems": "financial problem",
}

# Keep the more specific theme too. Do not match substrings ("ghost writer",
# "ghost town", "ghosts of the past") or infer ghosts from horror or a setting.
GHOST_SUBTYPES = {
    "ghost story", "ghost child", "vengeful ghost", "ghost in the woods",
    "ghost pirates", "ghostly hauntings", "poltergeist",
}

# A review is bound to the exact numeric Letterboxd identity AND the current
# provider target (including its namespace). A relink invalidates it. If no TMDB
# entry exists, only a specifically reviewed Letterboxd record is eligible.
_REVIEW_PATH = Path(__file__).resolve().parents[2] / "data/catalogue/reviewed-themes.json"


@dataclass(frozen=True)
class OriginReview:
    previous: frozenset[str]
    countries: tuple[str, ...]
    url: str

    def applies(self, current):
        current = [] if current is None else current
        return isinstance(current, list) and all(isinstance(s, str) for s in current) and (
            frozenset(current) == self.previous
        )


def _read_origin(entry):
    if not isinstance(entry, dict):
        raise ValueError
    for field in ("previous", "countries"):
        codes = entry.get(field)
        if (not isinstance(codes, list) or not all(isinstance(code, str)
                and re.fullmatch(r"[A-Z]{2}", code) for code in codes) or len(set(codes)) != len(codes)):
            raise ValueError
    return OriginReview(frozenset(entry["previous"]), tuple(entry["countries"]), _source_url(entry.get("url")))


@dataclass(frozen=True)
class LanguageReview:
    previous: str | None
    code: str | None
    url: str


def _read_language(entry):
    if not isinstance(entry, dict) or not {"previous", "code", "url"} <= entry.keys():
        raise ValueError
    for value in (entry["previous"], entry["code"]):
        if value is not None and (not isinstance(value, str) or not re.fullmatch(r"[a-z]{2}", value)):
            raise ValueError
    return LanguageReview(entry["previous"], entry["code"], _source_url(entry["url"]))


@dataclass(frozen=True)
class FilmReview:
    genres: tuple[str, ...] = ()
    genres_url: str | None = None
    sources: tuple[tuple[tuple[str, ...], str, str], ...] = ()
    episode_url: str | None = None
    origin: OriginReview | None = None
    language: LanguageReview | None = None
    runtime: tuple[int, str] | None = None

    def runtime_for(self, provider):
        if provider and provider > 0:
            return int(provider), None
        return self.runtime or (None, None)

    def language_for(self, provider):
        """xx denotes an explicit no-spoken-language credit. None is unknown."""
        if self.language and provider == self.language.previous:
            return self.language.code, self.language.url
        return provider, None

    def origin_for(self, provider):
        if self.origin and self.origin.applies(provider):
            return list(self.origin.countries), self.origin.url
        return provider, None

    def genres_for(self, provider):
        return catalogue_labels(provider) or list(self.genres)


def _theme_key(value):
    key = " ".join(normalize("NFKC", value).casefold().split())
    return "" if key in THEME_EXCLUSIONS or key.startswith("based on ") else key


def _labels(values, *, genres=False):
    if not isinstance(values, list) or not 1 <= len(values) <= 12:
        raise ValueError
    terms = set()
    for value in values:
        if not isinstance(value, str) or not 1 <= len(value) <= 100 or not value.isprintable():
            raise ValueError
        term = " ".join(value.split()) if genres else _theme_key(value)
        if not term or not term[0].isalnum() or any(ch in term for ch in "<>·"):
            raise ValueError
        terms.add(term if genres else ALIASES.get(term, term))
    return tuple(sorted(terms))


def _source_url(link):
    if (not isinstance(link, str) or len(link) > 1024
            or not re.fullmatch(r"https://[a-z0-9.-]+\.[a-z]{2,}/[A-Za-z0-9._~%/-]+(?:\?[A-Za-z0-9_=&.-]+)?(?:#page=[0-9]+)?", link)):
        raise ValueError
    return link


def _read_review(record):
    if not isinstance(record, dict):
        raise ValueError
    mid, lid = record.get("tmdb_id"), record.get("letterboxd_id")
    kind = record.get("type", "movie")
    if not isinstance(lid, str) or not re.fullmatch(r"[1-9][0-9]{0,16}", lid):
        raise ValueError
    if kind == "letterboxd":
        if mid is not None or "review" in record:
            raise ValueError
    elif kind not in ("movie", "tv", "episode") or type(mid) is not int or mid <= 0:
        raise ValueError
    url = f"https://letterboxd.com/film/film:{lid}/"
    episode_url = None
    if kind == "episode":
        show, season, episode = record.get("coordinates", ())
        if any(type(n) is not int or n < 0 for n in (show, season, episode)) or not show or not episode:
            raise ValueError
        episode_url = f"https://www.themoviedb.org/tv/{show}/season/{season}/episode/{episode}"
    sources = []
    if "synopsis" in record:
        title_url = (url if kind == "letterboxd" else
                     episode_url or f"https://www.themoviedb.org/{kind}/{mid}")
        label = "Letterboxd synopsis" if kind == "letterboxd" else "TMDB synopsis"
        sources.append((_labels(record["synopsis"]), label, title_url))
    if "review" in record:
        review = record["review"]
        if not isinstance(review, dict):
            raise ValueError
        link, name = review.get("url"), review.get("source")
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 .&'-]{0,59}", name):
            raise ValueError
        sources.append((_labels(review.get("themes")), name, _source_url(link)))
    genres = _labels(record["letterboxd_genres"], genres=True) if "letterboxd_genres" in record else ()
    if "genre_credit" in record:
        credit = record["genre_credit"]
        if genres or not isinstance(credit, dict) or kind != "movie":
            raise ValueError
        genres, url = _labels(credit.get("genres"), genres=True), _source_url(credit.get("url"))
    origin = _read_origin(record["origin"]) if "origin" in record else None
    language = _read_language(record["language"]) if "language" in record else None
    runtime = None
    if "runtime" in record:
        credit = record["runtime"]
        if (not isinstance(credit, dict) or type(credit.get("minutes")) is not int
                or not 1 <= credit["minutes"] <= 10080):
            raise ValueError
        runtime = (credit["minutes"], _source_url(credit.get("url")))
    if not sources and not genres and not origin and not language and not runtime:
        raise ValueError
    return (kind, mid, lid), FilmReview(genres, url if genres else None, tuple(sources), episode_url, origin, language, runtime)


def load_film_reviews(path: Path):
    """Read public film identifiers and cited credits, never profiles or free-form notes."""
    reviews = {}
    try:
        entries = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(entries, list):
            raise ValueError
        for record in entries:
            key, review = _read_review(record)
            if key in reviews:
                raise ValueError
            reviews[key] = review
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, TypeError, RecursionError):
        logging.getLogger(__name__).warning("Invalid local theme catalogue; showing provider tags only")
        return {}
    return reviews


FILM_REVIEWS = load_film_reviews(_REVIEW_PATH)
_EMPTY_REVIEW = FilmReview()


def film_review(letterboxd_id, tmdb_id=None, tmdb_tv_id=None, tmdb_episode_id=None):
    if not letterboxd_id or sum(i is not None for i in (tmdb_id, tmdb_tv_id, tmdb_episode_id)) > 1:
        return _EMPTY_REVIEW
    kind = "episode" if tmdb_episode_id else "tv" if tmdb_tv_id else "movie" if tmdb_id else "letterboxd"
    return FILM_REVIEWS.get((kind, tmdb_episode_id or tmdb_tv_id or tmdb_id, letterboxd_id), _EMPTY_REVIEW)


def review_for_movie(movie):
    """Supports ORM movies and lightweight rows with optional identifiers."""
    return film_review(getattr(movie, "letterboxd_id", None), getattr(movie, "tmdb_id", None),
                       getattr(movie, "tmdb_tv_id", None), getattr(movie, "tmdb_episode_id", None))


def catalogue_labels(values):
    if not isinstance(values, list):
        return []
    labels = {}
    for value in values[:128]:
        name = value.get("name") if isinstance(value, dict) else value
        if isinstance(name, str) and name.strip() and len(name) <= 100:
            label = " ".join(name.split())
            labels.setdefault(label.casefold(), label)
    return sorted(labels.values(), key=str.casefold)


def theme_evidence(keywords, review: FilmReview = _EMPTY_REVIEW):
    """Return canonical tags and provenance for each non-verbatim addition."""
    terms = set()
    sources = {}
    raw = set()
    for name in catalogue_labels(keywords):
        key = _theme_key(name)
        if not key:
            continue
        label = ALIASES.get(key, key)
        raw.add(key)
        terms.add(label)
        if label != key:
            sources[label] = {"kind": "alias", "source": key}
    for key in raw:
        sources.pop(key, None)
    if "ghost" not in terms and (subtypes := terms & GHOST_SUBTYPES):
        terms.add("ghost")
        sources["ghost"] = {"kind": "subtype", "source": min(subtypes)}
    for additions, name, url in review.sources:
        for label in additions:
            if label not in terms:
                sources[label] = {"kind": "reviewed", "source": name, "url": url}
                terms.add(label)
    return sorted(terms), sources


def film_themes(keywords, review: FilmReview = _EMPTY_REVIEW):
    return theme_evidence(keywords, review)[0]


def microgenres(genres, themes):
    return [f"{genre} · {theme}" for genre in catalogue_labels(genres)
            for theme in catalogue_labels(themes) if genre.casefold() != theme.casefold()]
