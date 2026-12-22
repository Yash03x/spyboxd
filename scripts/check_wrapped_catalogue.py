#!/usr/bin/env python3
"""Compare the effective film catalogue and diary inputs with a private baseline.

No provider requests, database writes, or user-level output. Never replace a
baseline automatically: a refresh and a review are two separate operations.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import tempfile

from sqlalchemy import text
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))
from database.connection import engine
from scripts.audit_data_quality import CHECKS, catalogue_audit
from services.content_traits import FILM_REVIEWS, REVIEW_STATUS, THEME_RULES, _REVIEW_PATH
from services.film_intake import in_scope
from database.models import Movie
from services.wrapped import _films
from services.automatic_pairs import decisions, edition as pairing_edition
from services.wrapped_pairs import read_register, select_pairs

from services.catalogue_checkpoint import (
    DIRECTORY, VERSION, active_reference, checkpoint_path, film_record, fingerprint, required_years, rules_for, valid_edition,
)


def pair_candidate(movie_id, film):
    """Private review inputs only. No synopsis, profile information or proposed tags."""
    lid, movie, show, episode, *_ = film["_identity"]
    targets = [(k, n) for k, n in (("movie", movie), ("tv", show), ("episode", episode)) if n is not None]
    kind, mid = targets[0] if len(targets) == 1 else (None, None)
    return {
        "movie_id": movie_id, "letterboxd_id": lid, "type": kind, "tmdb_id": mid,
        "status": film.get("pair_status", "pending"), "basis": film["_pair_basis"],
        "genres": film["traits"]["genres"], "url": film["tmdb_url"],
    }


def gather(db, year, today, *, pair_candidates=False):
    failures = {name: db.scalar(text(query)) for name, query in CHECKS.items()}
    catalogue_failures, _ = catalogue_audit(db)
    failures.update(catalogue_failures)
    members = db.execute(text("""
        SELECT id, scraping_status FROM profiles WHERE is_active ORDER BY id
    """)).all()
    failures["no_profiles"] = int(not members)
    failures["unfinished_profiles"] = sum(status != "completed" for _, status in members)
    failures["unpinned_register"] = int(REVIEW_STATUS != "pinned")
    failures["sync_in_progress"] = db.scalar(text("SELECT COUNT(*) FROM profile_syncs WHERE status='running'"))
    scope = [i for i, status in members if status == "completed"]
    events = db.execute(text("""
        SELECT id, event_key, profile_id, movie_id, watched_date, rating, is_rewatch, is_liked, has_review
          FROM watch_events
         WHERE superseded_at IS NULL AND profile_id = ANY(:scope)
         ORDER BY watched_date, id
    """), {"scope": scope}).all()
    # Protect the complete diary history as well as both reported years.
    diaries = {}
    watched = set()
    edition = set()
    invalid = 0
    for event in events:
        y = event.watched_date.year
        if event.watched_date > today or (event.rating is not None and
                (event.rating not in {i / 2 for i in range(1, 11)})):
            invalid += 1
        diaries.setdefault(str(y), {})[str(event.id)] = fingerprint(list(event))
        watched.add(event.movie_id)
        if year - 1 <= y <= year:
            edition.add(event.movie_id)
    failures["invalid_events"] = invalid
    failures["empty_edition"] = int(not edition)
    metadata = db.execute(text("""
        SELECT m.id, m.letterboxd_id, m.tmdb_id, m.tmdb_tv_id, m.tmdb_episode_id, m.imdb_id,
               e.raw_payload #>> '{details,id}' AS details_id,
               e.raw_payload #> '{details,origin_country}' AS raw_origin,
               e.original_language, e.runtime_minutes, e.genres, e.keywords
          FROM movies m LEFT JOIN movie_enrichments e ON e.movie_id=m.id
         ORDER BY m.id
    """)).mappings().all()
    titles = [r["id"] for r in metadata]
    # Archived/private-only films are deliberately ineligible for automatic
    # checks. An unrelated old queue entry must not block a release forever.
    failures["new_films_pending_review"] = db.query(Movie.id).filter(
        Movie.intake_status.isnot(None), Movie.intake_status != "verified", in_scope(scope),
    ).count()
    records, gaps, issues = {}, Counter(), Counter()
    own = read_register(DIRECTORY, year)
    register, baseline, entries = pairing_edition(year, own)
    if register and not own:
        failures["carried_pair_register"] = 1  # Cannot freeze a borrowed register as the new edition.
    review_counts = Counter()
    candidates = []
    seen = set()
    for start in range(0, len(titles), 500):
        films = _films(db, titles[start:start + 500])
        extra = decisions({i: f for i, f in films.items() if i in edition}, register, baseline, entries)
        for row in metadata[start:start + 500]:
            i = row["id"]
            film = films[i]
            traits = film["traits"]
            if register and i in edition:
                # Check the catalogue's original inputs independently of the
                # reviewed ranking. Neither set can conceal gaps in the other.
                traits = traits.copy()
                selection = select_pairs({i: film}, register, automatic=extra)
                review_counts.update({k: n for k, n in selection.items() if k != "rules"})
            if pair_candidates and i in edition and film.get("pair_status") != "reviewed":
                candidates.append(pair_candidate(i, film))
            records[str(i)] = film_record(film)
            ids = [(kind, row[field]) for kind, field in (
                ("movie", "tmdb_id"), ("tv", "tmdb_tv_id"), ("episode", "tmdb_episode_id")
            ) if row[field] is not None]
            key = (*(ids[0] if ids else ("letterboxd", None)), row["letterboxd_id"])
            if key in FILM_REVIEWS:
                seen.add(key)
                review = FILM_REVIEWS[key]
                if (review.origin and not review.origin.applies(row["raw_origin"])) or (
                        review.language and review.language.previous != row["original_language"]):
                    issues["stale_review"] += 1
            issues["ambiguous_target"] += len(ids) > 1
            if i not in watched:
                continue
            if not row["letterboxd_id"] or len(ids) != 1 or str(ids[0][1]) != row["details_id"]:
                issues["missing_diary_identity"] += 1
            if len(row["keywords"] or []) > 128 or len(row["genres"] or []) > 128:
                issues["truncated_inputs"] += 1
            for field in ("genres", "themes", "microgenres"):
                if not traits[field]:
                    issues["missing_diary_" + field] += 1
            for field, absent in (
                ("runtime", not film["minutes"]),
                ("origin", not (traits["origins"] or traits["shared_origins"])),
                ("language", not (film["no_spoken_language"] or traits["languages"])),
            ):
                if absent:
                    gaps["diary_" + field] += 1
                    if i in edition:
                        gaps["edition_" + field] += 1
    issues["orphan_review"] = len(FILM_REVIEWS.keys() - seen)
    if register:
        issues["pending_pair_reviews"] = review_counts["pending"]
        issues["stale_pair_reviews"] = review_counts["changed"]
    issues["missing_diary_title"] = len(watched - set(titles))
    failures.update(issues)
    baseline = {
        "version": VERSION, "year": year, "rules": rules_for(register),
        "register": _REVIEW_PATH.with_suffix(".sha256").read_text(encoding="ascii").strip()
        if REVIEW_STATUS == "pinned" else None,
        "scope": fingerprint(scope), "films": records, "diaries": diaries, "gaps": dict(gaps),
    }
    return baseline, {k: v for k, v in failures.items() if v}, {
        "profiles": len(scope), "titles": len(records), "diary_titles": len(watched),
        **({"pair_review": dict(review_counts)} if register else {}),
        **({"pair_candidates": candidates} if pair_candidates else {}),
        "edition_titles": len(edition), "watches": len(events),
        "yearly_watches": {str(n): len(diaries.get(str(n), {})) for n in (year, year - 1)},
    }


def differences(before, after):
    """Only report aggregate counts by default. Local movie IDs are for private review."""
    if not isinstance(before, dict) or set(before) != set(after) or before.get("version") != VERSION:
        raise ValueError("Unrecognized baseline")
    summary, review = {}, {}
    for key in ("year", "scope", "register", "rules", "gaps"):
        if before[key] != after[key]:
            summary[key] = "changed"
    for field in ("films", "diaries"):
        if not isinstance(before[field], dict) or not all(isinstance(v, dict) for v in before[field].values()):
            raise ValueError("Malformed baseline")
    old, new = before["films"], after["films"]
    counts = Counter()
    for key in sorted(old.keys() | new.keys()):
        if key not in old:
            changed = ["added"]
        elif key not in new:
            changed = ["removed"]
        else:
            changed = sorted(k for k in old[key].keys() | new[key].keys() if old[key].get(k) != new[key].get(k))
        if changed:
            review[key] = changed
            counts.update(changed)
    if counts:
        summary["films"] = dict(counts)
    years = sorted(before["diaries"].keys() | after["diaries"].keys())
    for y in years:
        a, b = before["diaries"].get(y, {}), after["diaries"].get(y, {})
        if a != b:
            summary.setdefault("diaries", {})[y] = {
                "added": len(b.keys() - a.keys()), "removed": len(a.keys() - b.keys()),
                "changed": sum(a[k] != b[k] for k in a.keys() & b.keys()),
            }
    if before != after and not summary:
        raise ValueError("Unexplained baseline change")
    return summary, review


def save_new(path, data, *, replace_inode=None):
    # Exclusive publication: readers never see a partially written baseline.
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", delete=False) as handle:
        temp = Path(handle.name)
        try:
            json.dump(data, handle, sort_keys=True, separators=(",", ":"), allow_nan=False)
            handle.flush()
            os.fsync(handle.fileno())
            os.fchmod(handle.fileno(), 0o400)
            if replace_inode is None:
                os.link(temp, path)
            else:
                if path.is_symlink() or not os.path.samestat(path.stat(), replace_inode):
                    raise ValueError("Pointer changed during review")
                os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def activate(directory, year, edition, digest, previous=None):
    pointer = directory / f"wrapped-{year}.active"
    data = {"edition": edition, "digest": digest}
    if previous is None:
        save_new(pointer, data)
        return
    if previous == edition or pointer.is_symlink() or not pointer.is_file():
        raise ValueError("Expected a different previous edition")
    # Serialize local operators replacing the same pointer. Never replace a
    # baseline, a corrupt reference or a newer pointer that won the race.
    import fcntl
    with pointer.open("rb") as current:
        fcntl.flock(current, fcntl.LOCK_EX)
        ref = active_reference(directory, year)
        if not ref or ref[0] != previous or sha256(ref[2].read_bytes()).hexdigest() != ref[1]:
            raise ValueError("Active edition does not match")
        save_new(pointer, data, replace_inode=os.fstat(current.fileno()))


def run(args, snapshot, directory):
    baseline, failures, counts = snapshot
    failures = dict(failures)
    result = {"scope": counts, "issues": failures, "unknown": baseline["gaps"]}
    if (getattr(args, "require_pairs", False) or args.year in required_years()) and "pair_review" not in counts:
        failures["missing_pair_register"] = 1
    if args.strict and baseline["gaps"]:
        failures["incomplete_diary_fields"] = sum(
            n for key, n in baseline["gaps"].items() if key.startswith("diary_")
        )
    edition = args.edition
    if args.check:
        ref = active_reference(directory, args.year)
        if ref and sha256(ref[2].read_bytes()).hexdigest() != ref[1]:
            raise ValueError("Active edition checksum mismatch")
        result["active"] = ref[0] if ref else None
        if not edition:
            if not ref:
                raise ValueError("No active checkpoint; specify an edition to preview")
            edition = ref[0]
    edition = edition or "first"
    path = checkpoint_path(directory, args.year, edition)
    if args.freeze:
        if not failures:
            save_new(path, baseline)
            result["baseline"] = "created"
        else:
            result["baseline"] = "not created"
    elif args.check or getattr(args, "activate", False):
        if path.is_symlink() or not path.is_file():
            raise ValueError("A regular baseline is required")
        raw = path.read_bytes()
        changes, review = differences(json.loads(raw), baseline)
        if getattr(args, "activate", False) and not changes and not failures:
            activate(directory, args.year, edition, sha256(raw).hexdigest(), getattr(args, "replace_active", None))
            result["baseline"] = "activated"
            result["active"] = edition
        result["changes"] = changes
        if changes:
            failures["baseline_drift"] = True
        if args.show_films:
            result["local_movie_ids"] = review
    else:
        result["baseline"] = "not compared"
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year", type=int, required=True, help="Compare this year with the full prior year.")
    parser.add_argument("--edition", help="Defaults to the active edition for --check, first otherwise.")
    parser.add_argument("--replace-active", metavar="PREVIOUS", help="Switch from this exact edition with --activate.")
    parser.add_argument("--strict", action="store_true", help="Also fail on unknown diary origins, runtimes or languages.")
    parser.add_argument("--require-pairs", action="store_true", help="Require a pinned pair review for every edition film.")
    parser.add_argument("--pair-candidates", action="store_true", help="List private review targets and evidence hashes with --audit.")
    parser.add_argument("--show-films", action="store_true", help="Show local movie IDs and changed fields, never handles.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--audit", action="store_true", help="Read-only diagnostics without an existing baseline.")
    group.add_argument("--freeze", action="store_true", help="Record a NEW reviewed local checkpoint, never overwrite.")
    group.add_argument("--activate", action="store_true", help="Enable an unchanged checkpoint for this year in Wrapped.")
    group.add_argument("--check", action="store_true", help="Compare with the specified checkpoint.")
    args = parser.parse_args()
    today = datetime.now(timezone.utc).date()
    if not 1901 <= args.year <= today.year:
        parser.error("Choose an existing diary year")
    if args.edition is not None and not valid_edition(args.edition):
        parser.error("Use a short alphanumeric edition name with optional hyphens")
    if args.replace_active is not None and (
            not args.activate or not args.edition or not valid_edition(args.replace_active)):
        parser.error("Use --replace-active PREVIOUS only with --activate and an explicit --edition")
    if args.show_films and not args.check:
        parser.error("Use --show-films with --check")
    if args.pair_candidates and not args.audit:
        parser.error("Use --pair-candidates only with --audit")
    if DIRECTORY.resolve() != DIRECTORY:
        parser.error("Use the local catalogue directory, not a symlink")
    try:
        with Session(engine) as db:
            db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
            snapshot = gather(db, args.year, today, pair_candidates=args.pair_candidates)
        result = run(args, snapshot, DIRECTORY)
    except FileExistsError:
        parser.error("Checkpoint or active pointer already exists. Review it before changing editions.")
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        parser.error("Cannot verify the catalogue or checkpoint. Check the private register, file paths and baseline.")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 1 if result["issues"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
