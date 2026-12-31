"""Mixed-library identity must agree across the roster, dashboard and Overlaps."""
from datetime import date, datetime, timedelta, timezone

import pytest

from backend.database.film_state import active_films, profile_film_totals
from backend.database.models import Movie, Profile, ProfileFilm, ProfileSync, Rating, SyncDataset, WatchEvent
from backend.database.repository import AnalyticsRepository
from backend.tests.test_rss_incremental import postgres_rss  # noqa: F401


@pytest.fixture
def library(postgres_rss):
    db = postgres_rss
    db.add_all([
        Profile(id=i, username=name, is_active=True, scraping_status="completed")
        for i, name in enumerate(("alpha", "bravo", "charlie", "outside"), 1)
    ])
    db.add_all([
        Movie(id=i, title=title, normalized_title=title.lower(), release_year=year,
              letterboxd_id=number, letterboxd_slug=slug, canonical_key=f"fixture:{i}")
        for i, (title, year, number, slug) in enumerate([
            ("Echo", 2001, None, "echo"), ("Day", 2020, "202", "day"),
            ("Old", 1952, "303", "alias"), ("New", 2009, "404", "alias"),
        ], 1)
    ])
    db.flush()
    return db, AnalyticsRepository(db)


def test_event_fallback_cannot_restore_a_removed_film_or_duplicate_a_member(library):
    db, repo = library
    day = date(2025, 1, 3)
    db.add_all([
        Rating(id=1, profile_id=1, movie_title="Day", movie_id=2, watched_date=day, rating=4.5),
        Rating(id=2, profile_id=2, movie_title="Day", movie_id=2, watched_date=day, rating=3),
        Rating(id=3, profile_id=3, movie_title="Day", film_slug="day", watched_date=day, rating=1),
        Rating(id=4, profile_id=3, movie_title="Day alias", film_slug="day", watched_date=day, rating=5),
        Rating(id=5, profile_id=4, movie_title="Day", movie_id=2, watched_date=day, rating=2),
    ])
    db.flush()
    db.add(ProfileFilm(profile_id=1, movie_id=2, legacy_rating_id=1, removed_at=datetime.now(timezone.utc)))
    db.flush()
    for source in ("ratings", "events"):
        result = repo.get_group_correlation_metrics(["alpha", "bravo", "charlie"], event_source=source)
        assert result["summary"]["shared_titles"] == result["summary"]["same_day_events"] == 1
        row, = result["same_day_events"]
        assert row["profiles"] == ["bravo", "charlie"]
        assert row["average_rating"] == 4
        if source == "events":
            assert row["movie_id"] == 2
    assert repo.get_group_correlation_metrics(["alpha", "bravo"], event_source="events")["aligned_pairs"] == []


def test_authoritative_diary_joins_a_legacy_slug_and_never_falls_back_if_empty(library):
    db, repo = library
    day = date(2025, 1, 3)
    for i in (1, 2):
        db.add(ProfileSync(id=i, profile_id=i, status="completed", source_kind="letterboxd_export",
                           source_fingerprint=f"fixture-{i}", importer_version="test"))
    db.flush()
    db.add_all([
        SyncDataset(profile_sync_id=i, dataset_name="diary", is_authoritative=True,
                    source_row_count=2 if i == 1 else 0, imported_row_count=2 if i == 1 else 0)
        for i in (1, 2)
    ])
    db.add_all([
        WatchEvent(profile_id=1, movie_id=2, event_key="first", source_kind="diary",
                   watched_date=day, rating=4.2),
        WatchEvent(profile_id=1, movie_id=2, event_key="repeat", source_kind="diary",
                   watched_date=day + timedelta(days=1), is_rewatch=True),
        Rating(profile_id=2, movie_id=2, movie_title="Day", watched_date=day),
        Rating(profile_id=3, movie_title="Day", film_slug="day", watched_date=day, rating=4),
    ])
    db.flush()
    result = repo.get_group_correlation_metrics(["alpha", "bravo", "charlie"], event_source="events", gap_days=1)
    same, = result["same_day_events"]
    later, = result["one_day_gap_events"]
    assert same["profiles"] == later["profiles"] == ["alpha", "charlie"]
    assert same["movie_id"] == later["movie_id"] == 2
    assert same["average_rating"] == later["average_rating"] == 4
    assert later["rewatch_count"] == 1


def test_unique_slug_can_bridge_a_missing_number_but_never_a_conflicting_one(library):
    db, repo = library
    day = date(2025, 1, 3)
    db.add_all([
        ProfileFilm(profile_id=1, movie_id=1, rating=4, latest_watched_date=day),
        ProfileFilm(profile_id=2, movie_id=1, rating=4, removed_at=datetime.now(timezone.utc)),
        ProfileFilm(profile_id=1, movie_id=2, rating=3, latest_watched_date=day),
        Rating(profile_id=3, movie_title="Day", movie_year=2020, letterboxd_id="999",
               film_slug="day", watched_date=day, rating=1),
        # A real numeric match outranks even a unique slug on a different film.
        Rating(profile_id=4, movie_title="Echo", movie_year=2001, letterboxd_id="202",
               film_slug="echo", watched_date=day, rating=5),
    ] + [
        Rating(profile_id=i, movie_title="Echo", movie_year=2001, letterboxd_id="101",
               film_slug="echo", watched_date=day, rating=4.5)
        for i in (1, 2, 3)
    ])
    db.flush()
    totals = profile_film_totals(db, [1, 2, 3])
    assert [totals[i].total_films for i in (1, 2, 3)] == [2, 0, 2]
    for source in ("ratings", "events"):
        result = repo.get_group_correlation_metrics(["alpha", "bravo", "charlie"], event_source=source)
        shared, = result["same_day_events"]
        assert shared["title"] == "Echo"
        assert shared["profiles"] == ["alpha", "charlie"]
    row, = db.query(active_films(db, [4], include_legacy=True)).all()
    assert row.movie_id == 2
    # Two independent numbers competing for one unnumbered slug are not
    # evidence of a match. Members outside the query never affect the result.
    db.query(Rating).filter_by(profile_id=4).one().letterboxd_id = "909"
    db.flush()
    for source in ("ratings", "events"):
        assert not repo.get_group_correlation_metrics(
            ["charlie", "outside"], event_source=source,
        )["same_day_events"]
        assert repo.get_group_correlation_metrics(
            ["alpha", "charlie"], event_source=source,
        )["summary"]["same_day_events"] == 1


def test_another_profiles_reused_slug_cannot_revive_a_removed_alias(library):
    db, repo = library
    day = date(2025, 1, 3)
    db.add_all([
        ProfileFilm(profile_id=1, movie_id=1, removed_at=datetime.now(timezone.utc)),
        ProfileFilm(profile_id=2, movie_id=1, rating=4, latest_watched_date=day),
        Rating(profile_id=3, movie_title="Other", movie_year=1980, letterboxd_id="702",
               film_slug="echo", watched_date=day, rating=1),
    ] + [
        Rating(profile_id=i, movie_title="Echo", movie_year=2001, letterboxd_id="701",
               film_slug="echo", watched_date=day, rating=4.5)
        for i in (1, 2)
    ])
    db.flush()
    for ids in ([1, 2], [1, 2, 3]):
        totals = profile_film_totals(db, ids)
        assert totals[1].total_films == 0
        assert totals[2].total_films == 1
        assert totals[2].avg_rating == 4
    for source in ("ratings", "events"):
        result = repo.get_group_correlation_metrics(["alpha", "bravo", "charlie"], event_source=source)
        assert result["summary"]["shared_titles"] == result["summary"]["same_day_events"] == 0


def test_blank_identifiers_and_ambiguous_slugs_do_not_manufacture_consensus(library):
    db, repo = library
    day = date(2025, 1, 3)
    db.add_all([
        Rating(profile_id=1, movie_title="Old", movie_year=1952, film_slug="alias", rating=4, watched_date=day),
        Rating(profile_id=2, movie_title="New", movie_year=2009, film_slug="alias", rating=5, watched_date=day),
        Rating(profile_id=1, movie_title="Short", film_slug="", rating=4, watched_date=day),
        Rating(profile_id=2, movie_title="Long", film_slug="", rating=5, watched_date=day),
    ] + [
        Rating(profile_id=i, movie_title=f"Different {i}", film_slug=f"title-{i}",
               letterboxd_id=" ", watched_date=day, rating=4)
        for i in (1, 2, 3)
    ])
    db.flush()
    names = ["alpha", "bravo", "charlie"]
    snapshot = repo.build_dashboard_analytics_snapshot(usernames=names)
    assert snapshot["system_stats"]["mixed_library"]["films"] == 7
    assert snapshot["top_rated_movies"] == []
    assert snapshot["group_signals"]["summary"]["shared_titles"] == 0
    assert repo.get_group_correlation_metrics(names, event_source="events")["same_day_events"] == []


def test_future_duplicate_alias_cannot_displace_a_valid_observation(library):
    db, repo = library
    now = datetime.now(timezone.utc)
    day = now.date() - timedelta(days=3)
    db.add_all([
        Rating(profile_id=1, movie_title="Past", film_slug="missing", watched_date=day, rating=4),
        Rating(profile_id=1, movie_title="Future", film_slug="missing", rating=1,
               watched_date=now.date() + timedelta(days=7)),
        Rating(profile_id=2, movie_title="Past", film_slug="missing", watched_date=day, rating=5),
    ])
    db.flush()
    assert profile_film_totals(db, [1])[1].avg_rating == 4
    for source in ("ratings", "events"):
        result = repo.get_group_correlation_metrics(["alpha", "bravo"], event_source=source)
        shared, = result["same_day_events"]
        assert shared["average_rating"] == 4.5
        assert shared["start_date"] == day.isoformat()

    # An explicit snapshot date must also govern the alias ranking. The
    # second read is in the past today but still ahead of that snapshot.
    db.query(Rating).filter_by(movie_title="Future").one().watched_date = day + timedelta(days=1)
    db.add(Rating(profile_id=3, movie_title="Past", film_slug="missing", watched_date=day, rating=3))
    db.flush()
    snapshot = repo.build_dashboard_analytics_snapshot(
        usernames=["alpha", "bravo", "charlie"], now=now - timedelta(days=3),
    )
    assert snapshot["system_stats"]["mixed_library"]["average_rating"] == 4
    assert snapshot["top_rated_movies"][0]["average_rating"] == 4
    assert snapshot["group_signals"]["same_day_events"][0]["average_rating"] == 4
