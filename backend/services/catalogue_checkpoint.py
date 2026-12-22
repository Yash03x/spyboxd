"""Private film fingerprints: never return checkpoint records or peer-only IDs."""
from __future__ import annotations

from functools import lru_cache
from hashlib import sha256
import json
import os
from pathlib import Path
import re

from services.content_traits import REVIEW_STATUS, THEME_RULES, _REVIEW_PATH
from services.wrapped_pairs import RULES as PAIR_RULES, read_register

DIRECTORY = _REVIEW_PATH.parent
VERSION = 1


def required_years():
    """Keep the live requirement outside the directory it protects."""
    setting = os.getenv("SPYBOXD_REVIEWED_WRAPPED_YEARS", "").strip()
    if not setting:
        return set()
    years = set()
    for token in setting.split(","):
        if not re.fullmatch(r"[0-9]{4}", token.strip()) or int(token) < 1901:
            raise ValueError("Invalid reviewed year")
        years.add(int(token))
    return years


def fingerprint(value):
    """Use a stable digest for equality checks. Not a signature or proof of truth."""
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), default=str,
                             allow_nan=False).encode()).hexdigest()


def projection(film):
    traits = film["traits"]
    original = film.get("catalogue_tags")
    # Reordering a set or refreshing a poster/availability/expiry is not a
    # changed credit. Retain the namespace even if two numeric IDs coincide.
    fields = {
        "identity": film["_identity"],
        "edition": [film["title"], film["year"], str(film["release"]) if film["release"] else None],
        "runtime": [film["minutes"], film["runtime_basis"], film["runtime_source"]],
        "language": [traits["languages"], film["no_spoken_language"], film["language_source"]],
        "countries": [film["origin_source"], *[sorted(traits[k]) for k in (
            "origins", "shared_origins", "countries", "coproductions")]],
        "genres": [sorted(traits["genres"]), film["genre_source"]],
        "themes": [sorted((original or traits)["themes"]), (original or film)["theme_sources"]],
        "microgenres": sorted((original or traits)["microgenres"]),
        "credits": {k: sorted(v) for k, v in traits.items() if k not in (
            "origins", "shared_origins", "countries", "coproductions", "genres", "themes",
            "microgenres", "languages", "decades")},
    }
    if original is not None:
        fields["pairings"] = [film["_pair_basis"], film["pair_status"],
                              traits["microgenres"], film["theme_sources"]]
        if "pair_method" in film:
            fields["pairings"].append(film["pair_method"])
    notes = film.get("credit_notes", {})
    if "origin" in notes:
        fields["countries"].append(notes["origin"])
    for key in ("runtime", "episode_seconds"):
        if key in notes:
            fields["runtime"].append(notes[key])
    return fields


def film_record(film):
    return {k: fingerprint(v) for k, v in projection(film).items()}


def valid_edition(value):
    return isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,47}", value) is not None


def checkpoint_path(directory, year, edition):
    if not valid_edition(edition) or type(year) is not int or not 1901 <= year <= 9999:
        raise ValueError("Invalid checkpoint")
    return directory / f"wrapped-{year}-{edition}.json"


@lru_cache(maxsize=2)
def _load(path: Path, year, digest, stamp):
    """Cache only the verified movie map. No diary data in the shared cache."""
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise ValueError("Checkpoint changed")
    payload = json.loads(raw)
    if (not isinstance(payload, dict) or payload.get("version") != VERSION
            or payload.get("year") != year or not isinstance(payload.get("films"), dict)
            or not payload["films"]):
        raise ValueError("Invalid checkpoint or different rules")
    return payload["films"], payload.get("rules")


def rules_for(register):
    if register is None:
        return THEME_RULES
    return {"themes": THEME_RULES, "pairs": PAIR_RULES, "digest": register.digest}


def active_reference(directory, year):
    """Return a verified reference, or None before the first activation."""
    pointer = directory / f"wrapped-{year}.active"
    if not pointer.exists() and not pointer.is_symlink():
        return None
    if pointer.is_symlink() or not pointer.is_file() or directory.resolve() != directory:
        raise ValueError
    active = json.loads(pointer.read_text(encoding="ascii"))
    if not isinstance(active, dict):
        raise ValueError
    edition, digest = active.get("edition"), active.get("digest")
    if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise ValueError
    path = checkpoint_path(directory, year, edition)
    if path.is_symlink() or not path.is_file():
        raise ValueError
    return edition, digest, path


def _active(year):
    reference = active_reference(DIRECTORY, year)
    if reference is None:
        # A saved edition but no pointer means activation is pending or the
        # pointer has been lost. Do not silently drop back to provider-only.
        if any(DIRECTORY.glob(f"wrapped-{year}-*.json")):
            raise ValueError
        return None
    if REVIEW_STATUS != "pinned":
        raise ValueError
    _, digest, path = reference
    stat = path.stat()
    return _load(path, year, digest, (stat.st_ino, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size))


def active_titles(year):
    current = _active(year)
    required = year in required_years()
    if current is None:
        if required:
            raise ValueError("Missing reviewed edition")
        return None
    films, rules = current
    register = read_register(DIRECTORY, year)
    if (required and register is None) or rules != rules_for(register):
        raise ValueError("Different catalogue rules")
    return films


def pairing_register(year):
    """Never let an activated reviewed edition fall back to generated tags."""
    register = read_register(DIRECTORY, year)
    required = year in required_years()
    try:
        current = _active(year)
    except (OSError, ValueError, TypeError, RecursionError):
        if required:
            raise
        # A damaged legacy checkpoint already has an explicit report warning.
        # If reviews were installed, continue showing only the pinned decisions.
        return register
    if required and (not current or not register):
        raise ValueError("Missing reviewed edition")
    if current and current[1] != rules_for(register):
        raise ValueError("Different catalogue rules")
    return register


def refresh_checkpoint():
    """Only the newest activated checkpoint protects the writable catalogue."""
    try:
        required = required_years()
        if not required and not DIRECTORY.exists() and not DIRECTORY.is_symlink():
            return {}
        if DIRECTORY.resolve() != DIRECTORY:
            raise ValueError
        years = [int(match[1]) for path in DIRECTORY.iterdir()
                 if (match := re.fullmatch(r"wrapped-([0-9]{4})(?:\.active|-.+\.json)", path.name))]
        if not years and not required:
            return {}
        latest = max(required.union(years))
        for year in required - {latest}:
            active_titles(year)
        protected = active_titles(latest)
        if not protected:
            raise ValueError
        return protected
    except (OSError, ValueError, TypeError, RecursionError):
        raise ValueError("Check the active catalogue checkpoint before refreshing metadata") from None


def scoped_checkpoint(year, films):
    """Compare only this report's already authorized distinct films.

    A new diary entry is not itself a metadata regression. New movies need
    first review; changes to scoped titles include the specific field names.
    """
    try:
        expected = active_titles(year)
        if expected is None:
            return {"status": "not_configured"}
        changes = {}
        for i, film in films.items():
            previous = expected.get(str(i))
            if previous is None:
                changes[str(i)] = ["new"]
                continue
            current = film_record(film)
            # A previously unwatched catalogue title can now have an edition
            # decision (including "pending") for the first time.
            if not isinstance(previous, dict) or (previous.keys() ^ current.keys()) - {"pairings"}:
                raise ValueError
            fields = sorted(k for k in current.keys() | previous.keys() if current.get(k) != previous.get(k))
            if fields:
                changes[str(i)] = fields
        return {"status": "changed" if changes else "unchanged", "checked": len(films), "changes": changes}
    except (OSError, ValueError, TypeError, RecursionError):
        return {"status": "unavailable"}
