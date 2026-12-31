"""The subject, pair and peers all belong to the selected People roster."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routes import obscurity, people, rating_comparison, watchlist_insights
from auth import ClerkUser, get_current_user
from database.connection import get_db
from database.models import AppUser, Movie, Profile, ProfileFilm, UserTrackedProfile, WatchlistItem
from test_profile_access import database  # noqa: F401 - shared synthetic database


@pytest.fixture()
def comparison_client(database):
    app = FastAPI()
    for module in (obscurity, people, rating_comparison, watchlist_insights):
        app.include_router(module.router)
    user = ClerkUser(user_id="fixture", session_id="session", is_admin=True)
    app.dependency_overrides[get_db] = lambda: database
    app.dependency_overrides[get_current_user] = lambda: user
    database.add(AppUser(id=1, clerk_user_id=user.user_id, primary_profile_required=False))
    for i, name in enumerate(("Alpha", "Beta", "Gamma", "Delta", "Pending", "Retired"), 1):
        database.add(Profile(id=i, username=name, is_active=name != "Retired",
                             scraping_status="pending" if name == "Pending" else "completed"))
    database.add_all([
        Movie(id=1, title="Rain", normalized_title="rain", canonical_key="test:rain", letterboxd_rating_count=1000),
        Movie(id=2, title="Snow", normalized_title="snow", canonical_key="test:snow", letterboxd_rating_count=100),
        WatchlistItem(id=1, profile_id=1, movie_id=2),
    ])
    for profile_id in (1, 2, 5, 6):
        database.add(UserTrackedProfile(user_id=1, profile_id=profile_id))
    for i, (profile_id, movie_id, stars) in enumerate([
        (1, 1, 5), (2, 1, 3), (3, 1, 3), (3, 2, 4), (4, 2, 5),
        # Stale data on pending and inactive profiles must never affect either roster.
        (5, 2, 1), (6, 2, 1),
    ], 1):
        database.add(ProfileFilm(id=i, profile_id=profile_id, movie_id=movie_id, rating=stars))
    database.commit()
    with TestClient(app) as client:
        yield client, user


@pytest.mark.parametrize("endpoint", ["rating-comparison", "watchlist-insights", "obscurity", "pair-blind-spots"])
def test_people_scope_changes_the_comparison_not_just_the_cache_key(comparison_client, endpoint):
    client, user = comparison_client
    pair = endpoint == "pair-blind-spots"

    def read(scope=None, subject="Alpha"):
        params = {"scope": scope} if scope is not None else {}
        if pair:
            return client.get("/api/people/pair-blind-spots", params={**params, "profiles": [subject, "Beta"]})
        return client.get(f"/api/profiles/{subject}/{endpoint}", params=params)

    tracked = read("tracked")
    global_result = read("global")
    assert tracked.status_code == global_result.status_code == 200
    limited, expanded = tracked.json(), global_result.json()
    assert read().json() == expanded
    assert read("tracked", "Gamma").status_code == (403 if pair else 404)
    assert read("invalid").status_code == 422
    if pair:
        assert limited["films"] == []
        film, = expanded["films"]
        assert film["raters"] == ["Delta", "Gamma"] and film["average_rating"] == 4.5
        assert read("global", " aLpHa ").json() == expanded
        blank = client.get("/api/people/pair-blind-spots", params={"profiles": [" ", ""]})
        assert blank.status_code == 200 and blank.json()["films"] == []
    elif endpoint == "watchlist-insights":
        assert limited["recommendations"] == []
        film, = expanded["recommendations"]
        assert {r["username"] for r in film["raters"]} == {"Gamma", "Delta"}
    elif endpoint == "rating-comparison":
        assert limited["coverage"]["compared_films"] == 0
        assert expanded["coverage"]["compared_films"] == 1
    else:
        assert limited["index"]["percentile_vs_group"] == 50
        assert expanded["index"]["percentile_vs_group"] < 50

    user.is_admin = False
    assert read().json() == read("tracked").json() == limited
    assert read("tracked", "Gamma").status_code == (403 if pair else 404)
    assert read("global").status_code == 403
