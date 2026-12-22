"""Private editorial pairings. A keyword match never confers approval.

The register stores decisions against a specific edition, not a generic
genre × keyword rule. The synopsis is hashed locally, never copied to reports.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re

from services.content_traits import _labels, _source_url

RULES = "reviewed-pairs-v1"


@dataclass(frozen=True)
class Decision:
    target: tuple[str, int]
    evidence: str
    pairs: tuple[tuple[str, str], ...]
    sources: dict


@dataclass(frozen=True)
class Register:
    digest: str
    decisions: dict[str, Decision]


def _object(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("Duplicate field")
    return result


def _decision(item):
    if not isinstance(item, dict) or set(item) != {"letterboxd_id", "type", "tmdb_id", "basis", "pairs", "sources"}:
        raise ValueError
    lid, kind, mid = item["letterboxd_id"], item["type"], item["tmdb_id"]
    if not isinstance(lid, str) or not re.fullmatch(r"[1-9][0-9]{0,16}", lid):
        raise ValueError
    if kind not in ("movie", "tv", "episode") or type(mid) is not int or mid <= 0:
        raise ValueError
    digest = item["basis"]
    if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise ValueError
    pairs, sources = item["pairs"], item["sources"]
    if not isinstance(pairs, list) or not 1 <= len(pairs) <= 12 or not isinstance(sources, dict):
        raise ValueError
    seen = set()
    for pair in pairs:
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError
        genre, theme = pair
        if (_labels([genre], genres=True) != (genre,) or _labels([theme]) != (theme,)
                or genre.casefold() in ("tv movie", theme) or theme in seen):
            raise ValueError
        seen.add(theme)
    for name, source in sources.items():
        if (name not in seen or not isinstance(source, dict) or set(source) != {"source", "url"}
                or not isinstance(source["source"], str)
                or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 .&'-]{0,59}", source["source"])):
            raise ValueError
        _source_url(source["url"])
    return lid, Decision((kind, mid), digest, tuple(sorted(map(tuple, pairs))), sources)


@lru_cache(maxsize=3)
def _read(path: Path, year, digest, stamp):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise ValueError("Pair register checksum mismatch")
    data = json.loads(raw.decode("utf-8"), object_pairs_hook=_object)
    if (not isinstance(data, dict) or set(data) != {"rules", "year", "films"} or data["rules"] != RULES
            or type(data["year"]) is not int or data["year"] != year
            or not isinstance(data["films"], list) or not data["films"]):
        raise ValueError
    decisions, targets = {}, set()
    for item in data["films"]:
        lid, decision = _decision(item)
        if lid in decisions or decision.target in targets:
            raise ValueError("Duplicate film identity")
        decisions[lid] = decision
        targets.add(decision.target)
    return Register(digest, decisions)


def read_register(directory: Path, year: int):
    if type(year) is not int or not 1901 <= year <= 9999:
        raise ValueError
    path = directory / f"reviewed-pairs-{year}.json"
    pin = path.with_suffix(".sha256")
    if path.is_symlink() or pin.is_symlink() or directory.resolve() != directory:
        raise ValueError
    if not path.exists() and not pin.exists():
        return None
    if not path.is_file() or not pin.is_file():
        raise ValueError
    digest = pin.read_text(encoding="ascii").strip()
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError
    stat = path.stat()
    return _read(path, year, digest, (stat.st_ino, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size))


def review_basis(film, overview, original):
    """Bind the text, original themes and genres reviewed, not volatile artwork or votes."""
    lid, movie, show, episode, _, detail = film["_identity"]
    ids = [i for i in (movie, show, episode) if i is not None]
    if (not lid or len(ids) != 1 or str(ids[0]) != detail or not film["tmdb_url"]
            or not isinstance(overview, str) or not overview.strip()
            or not isinstance(original, str) or " ".join(original.split()) != " ".join(overview.split())):
        return None
    traits = film["traits"]
    data = [RULES, film["_identity"], film["tmdb_url"], film["title"], film["year"],
            sorted(traits["genres"]), film["genre_source"], " ".join(overview.split()),
            sorted(traits["themes"]), film["theme_sources"]]
    return sha256(json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _status(film, decision, *, automatic=False):
    if not decision:
        return "pending"
    _, movie, show, episode, *_ = film["_identity"]
    target = ("movie", movie) if movie else ("tv", show) if show else ("episode", episode)
    if (target != decision.target or decision.evidence != film["_pair_basis"]
            or any(g not in film["traits"]["genres"] for g, _ in decision.pairs)):
        return "changed"
    if film["_intake"] not in (None, "verified") and not (automatic and film["_tag_gap_only"]):
        return "pending"
    return "reviewed"


def select_pairs(films, register, *, automatic=None):
    """Replace the ranking inputs once, before both periods, preserving inspectable candidates."""
    counts = {"reviewed": 0, "pending": 0, "changed": 0, "pairs": 0}
    for film in films.values():
        decision = register.decisions.get(film["letterboxd_id"])
        auto = not decision and bool(automatic)
        if auto:
            decision = automatic.get(film["letterboxd_id"])
        status = _status(film, decision, automatic=auto)
        if auto and status == "reviewed":
            film["pair_method"] = "automatic"
            counts["automatic"] = counts.get("automatic", 0) + 1
        counts[status] += 1
        traits = film["traits"]
        film["catalogue_tags"] = {
            "themes": traits["themes"], "microgenres": traits["microgenres"],
            "theme_sources": film["theme_sources"], "keywords": film["_keywords"],
        }
        film["pair_status"] = status
        pairs = decision.pairs if status == "reviewed" else ()
        counts["pairs"] += len(pairs)
        traits["microgenres"] = [f"{g} · {t}" for g, t in pairs]
        traits["themes"] = sorted({t for _, t in pairs})
        sources = {}
        for theme in traits["themes"]:
            name = "TMDB synopsis and tags" if theme in film["catalogue_tags"]["themes"] else "TMDB synopsis"
            evidence = decision.sources.get(theme, {"source": name, "url": film["tmdb_url"]})
            sources[theme] = {"kind": "reviewed", **evidence}
        film["theme_sources"] = sources
    return {"rules": RULES, **counts}
