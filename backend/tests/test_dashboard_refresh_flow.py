"""Anonymous coverage and cache invalidation across the PostgreSQL import path."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.auth import ClerkUser
from backend.database.models import Movie, Profile, ProfileFavoriteMovie, ProfileFilm, Rating, Review, WatchEvent
from backend.database.repository import AnalyticsRepository
from backend.tests.test_rss_incremental import (
    FakeResponse,
    FakeSession,
    _feed,
    _item,
    poll_profile_feed,
    postgres_rss,
)
from backend.tests.test_scraped_tags_flow import _import_bundle


@pytest.fixture()
def dashboard_client(postgres_rss, monkeypatch):
    monkeypatch.setattr(main, "init_db", lambda: None)
    monkeypatch.setitem(main.app.dependency_overrides, main.get_db, lambda: postgres_rss)
    with TestClient(main.app) as client:
        yield client


def test_dashboard_refreshes_after_an_import_and_rss_replay(tmp_path, postgres_rss, dashboard_client):
    db = postgres_rss

    def dashboard():
        response = dashboard_client.get("/api/public/dashboard")
        assert response.status_code == 200
        assert response.headers["cache-control"] == "public, max-age=60, stale-while-revalidate=300"
        assert response.headers["x-content-type-options"] == "nosniff"
        for private_field in ("viewer", "Challengers", "Test Fixture Movie", "username", "profile_id"):
            assert private_field not in response.text
        return response.json()

    denied = dashboard_client.get("/api/me")
    assert denied.status_code == 401
    assert "no-store" in denied.headers["cache-control"]
    assert denied.headers["x-content-type-options"] == "nosniff"

    assert dashboard()["system_stats"]["total_profiles"] == 0
    for name in ("initial", "replay"):
        profile = _import_bundle(tmp_path, name, db, with_tags=True)
        initial = dashboard()
        assert initial["system_stats"]["library"]["films"] == 1
        assert db.query(WatchEvent).count() == 1
    last_full = profile.last_scraped_at
    now = datetime.now(timezone.utc)
    body = _feed(_item(
        guid="letterboxd-review-550000",
        title="Test Fixture Movie",
        slug="test-fixture-movie",
        watched_date=now.date().isoformat(),
        published=format_datetime(now),
    ))
    feed = FakeSession(FakeResponse(body), FakeResponse(body))
    for attempt, expected in enumerate(("updated", "unchanged")):
        result = poll_profile_feed(db, profile, session=feed, now=now + timedelta(minutes=15 * attempt))
        assert result["status"] == expected
        assert db.query(WatchEvent).count() == db.query(ProfileFilm).count() == 2
        assert profile.last_scraped_at == last_full
        # PostgreSQL keeps now() fixed through this outer transaction, like
        # an import that started before the previous snapshot was generated.
        updated = dashboard()
        assert updated["system_stats"]["library"] == {
            "films": 2, "average_rating": 4.25, "rating_distribution": {"4.0": 1, "4.5": 1},
        }
        assert updated["data_health"]["completed_profiles"] == 1
        assert updated["data_health"]["last_synced_at"] == initial["data_health"]["last_synced_at"]
        assert updated["activity_data"][-1]["movies_watched"] >= 1


def _seed_library(db, names):
    profiles = [
        Profile(id=i, username=name, is_active=True, scraping_status="completed", total_reviews=0)
        for i, name in enumerate(names, 1)
    ]
    db.add_all(profiles)
    for i, title in enumerate(("Sun", "Sea"), 1):
        db.add(Movie(
            id=i, canonical_key=f"fixture:{i}", title=title,
            normalized_title=title.lower(), letterboxd_slug=title.lower(),
        ))
    db.flush()
    return profiles


def _analysis(db, username):
    user = ClerkUser(user_id="admin_fixture", session_id="session", is_admin=True)
    return asyncio.run(main.get_analysis(username, db=db, user=user))


def test_mixed_library_keeps_unmapped_ratings_without_restoring_removed_films(postgres_rss, dashboard_client):
    db = postgres_rss
    now = datetime.now(timezone.utc)
    day = (now - timedelta(days=10)).date()
    profiles = _seed_library(db, ["alpha"])
    db.add_all([
        Rating(id=1, profile_id=1, movie_title="Sea", movie_id=2, rating=1, is_liked=True, watched_date=day),
        Rating(id=2, profile_id=1, movie_title="Old", rating=3, watched_date=day, tags=["matinee"]),
        Review(id=1, profile_id=1, movie_title="Sun", movie_id=1, rating=2, published_date=day),
    ])
    db.flush()
    db.add_all([
        ProfileFilm(profile_id=1, movie_id=1, latest_watched_date=day, rating=5, tags=["matinee"]),
        ProfileFilm(profile_id=1, movie_id=2, rating=1, removed_at=now, legacy_rating_id=1),
    ])
    db.commit()

    result = dashboard_client.get("/api/public/dashboard")
    assert result.status_code == 200
    assert "matinee" not in result.text and "alpha" not in result.text
    data = result.json()
    stats = data["system_stats"]
    # The original records remain available for older clients.
    assert data["rating_distribution"] == {"1.0": 1, "3.0": 1}
    assert stats["library"] is None
    assert stats["mixed_library"] == {
        "films": 2, "average_rating": 4, "rating_distribution": {"3.0": 1, "5.0": 1},
    }
    roster = main._serialize_profiles(db, profiles)["profiles"][0]
    analysis = _analysis(db, "alpha")
    for row in (roster, analysis):
        assert (row["total_films"], row["avg_rating"], row["total_reviews"]) == (2, 4, 1)
    assert analysis["profile_header"]["avg_rating"] == 4
    assert analysis["liked_films"] == 0
    assert analysis["rating_distribution"] == stats["mixed_library"]["rating_distribution"]
    assert {entry["movie_title"] for entry in analysis["recent_ratings"]} == {"Sun", "Old"}
    assert analysis["tag_counts"] == [{"tag": "matinee", "count": 2}]


def test_unique_slug_and_duplicate_aliases_count_once_per_member(postgres_rss):
    db = postgres_rss
    names = ["alpha", "bravo", "charlie"]
    _seed_library(db, names)
    now = datetime.now(timezone.utc)
    day = (now - timedelta(days=10)).date()
    db.add_all([
        Rating(id=1, profile_id=1, movie_id=2, movie_title="Sea", rating=1, watched_date=day),
        Rating(id=2, profile_id=2, movie_title="Sea", film_slug="sea", rating=3, watched_date=day),
        Rating(id=3, profile_id=3, movie_title="Sea", film_slug="sea", rating=2, watched_date=day),
        Rating(id=4, profile_id=3, movie_title="Sea", film_slug="sea", rating=5,
               watched_date=day + timedelta(days=1)),
        ProfileFavoriteMovie(profile_id=2, movie_id=2, position=1),
    ])
    db.commit()
    snapshot = AnalyticsRepository(db).build_dashboard_analytics_snapshot(usernames=names, now=now)
    assert snapshot["system_stats"]["mixed_library"] == {
        "films": 1, "average_rating": 3, "rating_distribution": {"1.0": 1, "3.0": 1, "5.0": 1},
    }
    assert snapshot["top_rated_movies"] == [
        {"movie_id": 2, "title": "Sea", "year": None, "average_rating": 3, "total_ratings": 3},
    ]
    assert snapshot["group_signals"]["summary"]["same_day_events"] == 1
    assert _analysis(db, "bravo")["profile_header"]["favorites"][0]["own_rating"] == 3


def test_future_dates_cannot_create_a_shared_watch_or_recent_activity(postgres_rss):
    db = postgres_rss
    names = ["alpha", "bravo"]
    profiles = _seed_library(db, names)
    now = datetime.now(timezone.utc)
    future = (now + timedelta(days=10)).date()
    for index, profile in enumerate(profiles):
        publication = {"published_date": future} if index else {"published_at": now + timedelta(days=10)}
        db.add_all([
            ProfileFilm(profile_id=profile.id, movie_id=1, rating=4, latest_watched_date=future),
            WatchEvent(event_key=profile.username, profile_id=profile.id, movie_id=1,
                       source_kind="diary_csv", watched_date=future),
            Review(profile_id=profile.id, movie_title="Sun", movie_id=1, **publication),
        ])
    db.commit()
    snapshot = AnalyticsRepository(db).build_dashboard_analytics_snapshot(usernames=names, now=now)
    summary = snapshot["group_signals"]["summary"]
    assert snapshot["system_stats"]["total_reviews"] == 0
    assert summary["shared_titles"] == 1
    assert summary["same_day_events"] == summary["profiles_with_diary_dates"] == 0
    assert all(p["first_logged_date"] is None for p in main._serialize_profiles(db, profiles)["profiles"])
    analysis = _analysis(db, "alpha")
    assert analysis["total_reviews"] == 0
    assert analysis["rating_distribution"] == {"4.0": 1}
    assert analysis["recent_ratings"] == analysis["recent_watching_trend"] == analysis["recent_reviews"] == []


def test_cleared_library_and_invalid_stars_do_not_create_ratings(postgres_rss):
    db = postgres_rss
    profile, = _seed_library(db, ["alpha"])
    now = datetime.now(timezone.utc)
    profile.avg_rating = 4.5
    db.add_all([
        ProfileFilm(profile_id=1, movie_id=1, rating=4.5, removed_at=now),
        WatchEvent(profile_id=1, movie_id=2, event_key="test", source_kind="diary_csv",
                   watched_date=now.date(), rating=3.3),
        Review(profile_id=1, movie_title="Sea", movie_id=2, rating=3.3, published_at=now),
    ])
    db.commit()
    analysis = _analysis(db, "alpha")
    assert analysis["total_films"] == 0
    assert analysis["profile_header"]["avg_rating"] is analysis["avg_rating"] is None
    assert analysis["recent_reviews"][0]["published_date"] == now.date().isoformat()
    assert analysis["recent_reviews"][0]["rating"] is analysis["recent_watching_trend"][0]["rating"] is None
    assert analysis["monthly_stats"][-1]["movies_watched"] == 1
    assert analysis["monthly_stats"][-1]["average_rating"] is None


def test_timing_preserves_last_valid_diary_date_and_counts_empty_members(postgres_rss):
    db = postgres_rss
    names = ["alpha", "bravo", "empty"]
    _seed_library(db, names)
    now = datetime.now(timezone.utc)
    day = (now - timedelta(days=4)).date()
    future = (now + timedelta(days=4)).date()
    db.add_all([
        ProfileFilm(profile_id=1, movie_id=1, rating=3, latest_watched_date=future),
        ProfileFilm(profile_id=2, movie_id=1, rating=4, latest_watched_date=day),
        WatchEvent(profile_id=1, movie_id=1, event_key="first", source_kind="diary_csv", watched_date=day),
        WatchEvent(profile_id=1, movie_id=1, event_key="removed", source_kind="diary_csv",
                   watched_date=day + timedelta(days=1), superseded_at=now),
        WatchEvent(profile_id=1, movie_id=1, event_key="future", source_kind="diary_csv", watched_date=future),
    ])
    db.commit()
    repo = AnalyticsRepository(db)
    for source in ("ratings", "events"):
        signals = repo.get_group_correlation_metrics(usernames=names, event_source=source)
        assert signals["summary"]["profiles_analyzed"] == len(names)
        assert signals["summary"]["profiles_with_diary_dates"] == 2
        assert signals["summary"]["same_day_events"] == 1
