#!/usr/bin/env python3
"""Read-only, repeatable checks of the database actually served by Spyboxd.

Counts are kept at their stated grain. Undated films are a coverage gap, never
invented diary entries. Exit 1 only for broken invariants, not source sparsity.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from datetime import datetime, timezone
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from database.connection import engine
from services.content_traits import film_review, microgenres, theme_evidence
from services.countries import country_traits
from sqlalchemy import text


CHECKS = {
    "duplicate_profile_films": "SELECT COUNT(*) FROM (SELECT profile_id,movie_id FROM profile_films GROUP BY 1,2 HAVING COUNT(*)>1) d",
    "duplicate_event_keys": "SELECT COUNT(*) FROM (SELECT profile_id,event_key FROM watch_events WHERE superseded_at IS NULL GROUP BY 1,2 HAVING COUNT(*)>1) d",
    "orphan_events": "SELECT COUNT(*) FROM watch_events w LEFT JOIN profiles p ON p.id=w.profile_id LEFT JOIN movies m ON m.id=w.movie_id WHERE p.id IS NULL OR m.id IS NULL",
    "invalid_ratings": "SELECT COUNT(*) FROM profile_films WHERE rating IS NOT NULL AND (rating < 0.5 OR rating > 5 OR rating <> floor(rating * 2) / 2)",
    "impossible_watch_counts": "SELECT COUNT(*) FROM profile_films WHERE watch_count<0 OR rewatch_count<0 OR rewatch_count>watch_count",
    # A linked rating is optional (two titles can share a legacy key). When
    # present it must belong to this same film and person. Also verify the
    # independent Letterboxd ID: a slug transfer can move both links together.
    "mislinked_ratings": """
        SELECT COUNT(*) FROM profile_films f JOIN ratings r ON r.id=f.legacy_rating_id
        WHERE f.removed_at IS NULL AND (r.profile_id<>f.profile_id OR r.removed_at IS NOT NULL
            OR r.movie_id IS DISTINCT FROM f.movie_id OR r.rating IS DISTINCT FROM f.rating)
    """,
    "misowned_source_ids": """
        SELECT COUNT(*) FROM ratings r JOIN movies owner ON owner.letterboxd_id=r.letterboxd_id
        WHERE r.removed_at IS NULL AND r.movie_id IS NOT NULL AND r.movie_id<>owner.id
    """,
    "mislinked_events": """
        SELECT COUNT(*) FROM watch_events w LEFT JOIN profile_films f ON f.id=w.profile_film_id
        WHERE w.superseded_at IS NULL AND (f.id IS NULL OR f.removed_at IS NOT NULL
            OR f.profile_id<>w.profile_id OR f.movie_id<>w.movie_id)
    """,
    # A legacy snapshot can say "rewatched" without supplying the earlier
    # dates. Only compare counts to events where we have a complete diary.
    "diary_rollup_drift": """
        WITH entries AS (
            SELECT profile_film_id, COUNT(*) watches, COUNT(*) FILTER (WHERE is_rewatch) rewatches,
                   MIN(watched_date) first_date, MAX(watched_date) last_date
            FROM watch_events WHERE superseded_at IS NULL GROUP BY profile_film_id
        )
        SELECT COUNT(*) FROM profile_films f
        JOIN profile_syncs s ON s.id=f.last_seen_profile_sync_id AND s.profile_id=f.profile_id
        JOIN sync_datasets d ON d.profile_sync_id=s.id AND d.dataset_name='diary'
        LEFT JOIN entries e ON e.profile_film_id=f.id
        WHERE f.removed_at IS NULL AND s.status IN ('completed','skipped')
          AND (d.is_authoritative OR s.source_kind='rss_incremental')
          AND (f.watch_count<>COALESCE(e.watches,0) OR f.rewatch_count<>COALESCE(e.rewatches,0)
               OR f.first_watched_date IS DISTINCT FROM e.first_date
               OR f.latest_watched_date IS DISTINCT FROM e.last_date)
    """,
}


def catalogue_audit(connection):
    """Scan once per catalogue row (including archives), never per viewer.

    Internal consistency checks cannot establish that an external source is
    correct. An unlinked title is a coverage gap, not a conflicting link.
    """
    failures = dict.fromkeys(("provider_identity_drift", "origin_cache_drift", "duplicate_traits"), 0)
    stats = Counter()
    rows = connection.execute(text("""
        SELECT m.letterboxd_id, m.tmdb_id, m.tmdb_tv_id, m.tmdb_episode_id, m.imdb_id,
               e.movie_id AS cached, e.genres, e.keywords, e.origin_countries, e.production_countries,
               e.original_language, e.runtime_minutes,
               e.raw_payload #>> '{details,id}' AS details_id,
               e.raw_payload #>> '{details,imdb_id}' AS film_imdb,
               e.raw_payload #>> '{details,external_ids,imdb_id}' AS external_imdb,
               e.raw_payload #>> '{watch_providers,id}' AS provider_id,
               e.raw_payload #> '{details,origin_country}' AS source_origin,
               e.raw_payload #> '{_spyboxd,film_link}' AS proof
        FROM movies m LEFT JOIN movie_enrichments e ON m.id=e.movie_id
    """)).mappings()
    for r in rows:
        stats["titles"] += 1
        stats["cached"] += r["cached"] is not None
        kind = "episode" if r["tmdb_episode_id"] else "tv" if r["tmdb_tv_id"] else "movie"
        target = r["tmdb_episode_id"] or r["tmdb_tv_id"] or r["tmdb_id"]
        proof = r["proof"] if isinstance(r["proof"], dict) else {}
        stats["stored_crosslinks"] += bool(proof)
        ids = (r["imdb_id"], r["film_imdb"], r["external_imdb"], proof.get("imdb_id"))
        conflict = len({str(i) for i in ids if i}) > 1 or any(
            i and i != str(target) for i in (r["details_id"], r["provider_id"])
        )
        if proof:
            conflict |= (proof.get("letterboxd_id"), proof.get("media_type"), proof.get("tmdb_id")) != (
                r["letterboxd_id"], kind, target,
            )
        failures["provider_identity_drift"] += conflict
        source = r["source_origin"] if isinstance(r["source_origin"], list) else []
        origin = r["origin_countries"] if r["origin_countries"] is not None else source
        failures["origin_cache_drift"] += origin != source
        review = film_review(r["letterboxd_id"], r["tmdb_id"], r["tmdb_tv_id"], r["tmdb_episode_id"])
        origin, origin_source = review.origin_for(origin)
        stats["reviewed_origins"] += bool(origin_source)
        minutes, runtime_source = review.runtime_for(r["runtime_minutes"])
        stats["reviewed_runtimes"] += bool(runtime_source)
        stats["with_runtime"] += bool(minutes)
        language, language_source = review.language_for(r["original_language"])
        stats["reviewed_languages"] += bool(language_source)
        stats["spoken_language"] += bool(language and language != "xx")
        stats["no_spoken_language"] += language == "xx"
        stats["unknown_language"] += not language
        countries, _ = country_traits(origin, r["production_countries"])
        stats["single_origin"] += bool(countries["origins"])
        stats["shared_origins"] += bool(countries["shared_origins"])
        stats["unknown_origin"] += not (countries["origins"] or countries["shared_origins"])
        themes, _ = theme_evidence(r["keywords"], review)
        combinations = microgenres(review.genres_for(r["genres"]), themes)
        stats["with_themes"] += bool(themes)
        stats["with_microgenres"] += bool(combinations)
        failures["duplicate_traits"] += len(set(themes)) != len(themes) or len(set(combinations)) != len(combinations)
    return failures, dict(stats)


def audit(connection):
    failures = {name: connection.execute(text(query)).scalar_one() for name, query in CHECKS.items()}
    mismatches, catalogue = catalogue_audit(connection)
    failures.update(mismatches)
    profiles = [dict(row) for row in connection.execute(text("""
        WITH films AS (
          SELECT profile_id, COUNT(*) films, COUNT(*) FILTER (WHERE rating IS NOT NULL) rated,
            COUNT(*) FILTER (WHERE first_watched_date IS NULL AND latest_watched_date IS NULL) undated_films
          FROM profile_films WHERE removed_at IS NULL GROUP BY profile_id
        ), events AS (
          SELECT profile_id, COUNT(*) diary_events, MAX(watched_date) latest_watch,
            COUNT(*) FILTER (WHERE watched_date > CURRENT_DATE) future_events
          FROM watch_events WHERE superseded_at IS NULL GROUP BY profile_id
        ) SELECT p.username,p.scraping_status,p.last_scraped_at,
          COALESCE(f.films,0) films,COALESCE(f.rated,0) rated,
          COALESCE(f.undated_films,0) undated_films,COALESCE(e.diary_events,0) diary_events,
          e.latest_watch,COALESCE(e.future_events,0) future_events
        FROM profiles p LEFT JOIN films f ON f.profile_id=p.id LEFT JOIN events e ON e.profile_id=p.id
        WHERE p.is_active ORDER BY p.username
    """)).mappings()]
    metadata = dict(connection.execute(text("""
        WITH relevant AS (
          SELECT movie_id FROM profile_films WHERE removed_at IS NULL
          UNION SELECT movie_id FROM watchlist_items WHERE removed_at IS NULL
        ) SELECT COUNT(*) movies, COUNT(e.movie_id) enriched,
          COUNT(*) FILTER (WHERE e.movie_id IS NULL) missing_metadata,
          COUNT(*) FILTER (WHERE e.movie_id IS NOT NULL AND (e.runtime_minutes IS NULL OR e.runtime_minutes=0)) missing_runtime,
          COUNT(*) FILTER (WHERE e.movie_id IS NOT NULL AND NULLIF(e.original_language,'') IS NULL) missing_language,
          COUNT(*) FILTER (WHERE e.expires_at < NOW()) expired_metadata
        FROM relevant r LEFT JOIN movie_enrichments e ON e.movie_id=r.movie_id
    """)).mappings().one())
    datasets = [dict(row) for row in connection.execute(text("""
        SELECT p.username,s.completed_at,d.dataset_name,d.source_row_count,d.imported_row_count,
          d.is_authoritative,d.metadata
        FROM profiles p JOIN profile_syncs s ON s.id=p.last_profile_sync_id
        JOIN sync_datasets d ON d.profile_sync_id=s.id
        WHERE NOT d.is_authoritative OR d.source_row_count<>d.imported_row_count
        ORDER BY p.username,d.dataset_name
    """)).mappings()]
    return {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "invariant_failures": failures, "profiles": profiles, "metadata": metadata,
        "datasets_requiring_review": datasets, "catalogue": catalogue,
        "notes": [
            "Film state is one profile-film pair; diary events are individual watches, including rewatches.",
            "A missing watch date may mean the person never logged a diary entry. Do not infer a date from a film release or import timestamp.",
            "Non-authoritative or unequal dataset row counts require source-contract review; they are not automatically a failed import.",
            "Catalogue counts include archived titles. Stored crosslinks count direct page proofs, not every verified match.",
        ],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    with engine.connect() as connection:
        connection.execute(text("SET TRANSACTION READ ONLY"))
        result = audit(connection)
    rendered = json.dumps(result, indent=2, default=str)
    if args.output:
        args.output.write_text(rendered + "\n")
    print(json.dumps({key: result[key] for key in ("checked_at", "invariant_failures", "metadata", "catalogue")}, indent=2))
    print(f"Profiles: {len(result['profiles'])}; datasets requiring review: {len(result['datasets_requiring_review'])}")
    raise SystemExit(1 if any(result["invariant_failures"].values()) else 0)
