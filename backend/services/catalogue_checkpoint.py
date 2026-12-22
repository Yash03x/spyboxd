"""Private film fingerprints: never return checkpoint records or peer-only IDs."""
from __future__ import annotations

from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re

from services.content_traits import REVIEW_STATUS, THEME_RULES, _REVIEW_PATH

DIRECTORY = _REVIEW_PATH.parent
VERSION = 1


def fingerprint(value):
    """Use a stable digest for equality checks. Not a signature or proof of truth."""
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), default=str,
                             allow_nan=False).encode()).hexdigest()


def projection(film):
    traits = film["traits"]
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
        "themes": [sorted(traits["themes"]), film["theme_sources"]],
        "microgenres": sorted(traits["microgenres"]),
        "credits": {k: sorted(v) for k, v in traits.items() if k not in (
            "origins", "shared_origins", "countries", "coproductions", "genres", "themes",
            "microgenres", "languages", "decades")},
    }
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
            or not payload["films"] or payload.get("rules") != THEME_RULES):
        raise ValueError("Invalid checkpoint or different rules")
    return payload["films"]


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


def active_titles(year):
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


def refresh_checkpoint():
    """Only the newest activated checkpoint protects the writable catalogue."""
    try:
        if not DIRECTORY.exists() and not DIRECTORY.is_symlink():
            return {}
        if DIRECTORY.resolve() != DIRECTORY:
            raise ValueError
        years = [int(match[1]) for path in DIRECTORY.iterdir()
                 if (match := re.fullmatch(r"wrapped-([0-9]{4})(?:\.active|-.+\.json)", path.name))]
        if not years:
            return {}
        protected = active_titles(max(years))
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
            if not isinstance(previous, dict) or previous.keys() != current.keys():
                raise ValueError
            fields = sorted(k for k in current if current[k] != previous[k])
            if fields:
                changes[str(i)] = fields
        return {"status": "changed" if changes else "unchanged", "checked": len(films), "changes": changes}
    except (OSError, ValueError, TypeError, RecursionError):
        return {"status": "unavailable"}
