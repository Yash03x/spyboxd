"""Cross-check Tonight, Research and activity on the same scoped PostgreSQL diary."""
from __future__ import annotations

import os
from datetime import date, datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session

from backend.tests.test_additive_migrations import _validated_test_database_url
from database.models import (
    Base, Movie, MovieEnrichment, MovieList, MovieListItem, MovieWatchProvider,
    Profile, ProfileFilm, ProfileSync, Rating, SyncDataset, WatchEvent, WatchlistItem,
)
from services.group_activity import build_season_shape, build_weekday_rhythm
from services.insights import InsightRequestError, InsightsService
from services.research import build_research
from services.tonight import build_blind_spot_favourites, build_list_only_films, build_list_progress


@pytest.fixture(scope="module")
def connection():
    url = os.getenv("SPYBOXD_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set SPYBOXD_TEST_DATABASE_URL for PostgreSQL diary checks.")
    schema = f"spyboxd_tonight_test_{uuid4().hex[:16]}"
    engine = create_engine(_validated_test_database_url(url), connect_args={"options": f"-csearch_path={schema}"})
    try:
        # The outer transaction rolls back the schema and all synthetic data.
        with engine.connect() as conn:
            conn.execute(text(f'CREATE SCHEMA "{schema}"'))
            Base.metadata.create_all(conn)
            yield conn
    finally:
        engine.dispose()


@pytest.fixture()
def diary(connection):
    with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
        profiles = [
            Profile(id=i, username=name, is_active=True, scraping_status="completed" if i != 5 else "pending")
            for i, name in enumerate(("alpha", "bravo", "charlie", "other", "pending"), 1)
        ]
        db.add_all(profiles)
        today = datetime.now(timezone.utc)
        for i, title in enumerate(("Diary only", "Favourite", "Next", "Outside", "Pending"), 1):
            db.add(Movie(id=i, canonical_key=f"test:{i}", title=title, normalized_title=title.lower(), release_year=2020))
            db.add(MovieEnrichment(movie_id=i, runtime_minutes=100, genres=["Drama"], raw_payload={
                "watch_providers": {"results": {("FR" if i == 4 else "US" if i == 5 else "DE"): {
                    "flatrate": [{"provider_id": 10, "provider_name": "Test"}],
                }}},
                "_spyboxd": {"provider_payload_fetched_at": today.isoformat()},
            }))
        db.flush()
        db.add_all([
            WatchlistItem(profile_id=1, movie_id=i) for i in (1, 2, 3)
        ] + [
            ProfileFilm(profile_id=1, movie_id=2, rating=5, watch_count=1),
            ProfileFilm(profile_id=1, movie_id=3, rating=4, removed_at=today),
            ProfileFilm(profile_id=4, movie_id=4, rating=5),
            ProfileFilm(profile_id=5, movie_id=5, rating=5),
            WatchlistItem(profile_id=4, movie_id=4),
            WatchlistItem(profile_id=5, movie_id=5),
            MovieList(id=1, profile_id=1, name="Left", is_public=True, movie_count=3),
            MovieList(id=2, profile_id=2, name="Right", is_public=True, movie_count=3),
            MovieList(id=3, profile_id=1, name="Private", is_public=False, movie_count=1),
        ])
        db.flush()
        for i, (profile, film) in enumerate(((1, 1), (1, 1), (2, 1), (2, 2), (1, 3), (4, 3)), 1):
            db.add(WatchEvent(profile_id=profile, movie_id=film, watched_date=date(2025, 6, 1),
                              event_key=f"watch-{i}", source_kind="diary", is_rewatch=i == 2,
                              superseded_at=today if i == 5 else None))
        for i in (1, 2):
            db.add(MovieWatchProvider(movie_id=1, provider_name=f"Alternate {i}", provider_id=i,
                                      provider_type="flatrate", region="DE", fetched_at=today))
            for film in (1, 2, 3):
                db.add(MovieListItem(movie_list_id=i, movie_id=film, position=film))
        db.add(MovieListItem(movie_list_id=3, movie_id=4, position=1))
        db.flush()
        yield db, profiles[:3], InsightsService(db, allowed_profile_ids=[1, 2, 3, 5])


def picks(service, mode="watchlist_overlap", **filters):
    return service.watch_together(
        ["alpha", "bravo", "charlie"], mode=mode, region="ALL", max_runtime=120,
        genre="Drama", availability="flatrate", limit=20, **filters,
    )["recommendations"]


def test_diary_watches_exclude_proposed_rewatches_and_never_add_rating_votes(diary):
    _, _, service = diary
    by_id = {item["movie"]["movie_id"]: item for item in picks(service)}
    assert by_id[1]["watched_by"] == ["alpha", "bravo"]
    assert by_id[1]["unseen_by"] == ["charlie"]
    assert by_id[1]["score_breakdown"]["unseen"] == 8.33
    assert by_id[1]["score_breakdown"]["rated_members"] == 0
    assert by_id[2]["watched_by"] == ["alpha", "bravo"]
    assert by_id[2]["score_breakdown"]["rated_members"] == 1
    assert [item["movie"]["movie_id"] for item in picks(service, rewatch="unseen")] == [3]
    assert [item["movie"]["movie_id"] for item in picks(service, mode="unseen_pick")] == [3]
    assert picks(service, mode="collective_blind_spots") == []


def test_future_diary_rows_do_not_move_the_calendar_or_complete_a_list(diary):
    db, profiles, service = diary
    future = datetime.now(timezone.utc).date() + timedelta(days=600)
    for movie in (2, 3, 4):
        db.add(WatchEvent(profile_id=3, movie_id=movie, watched_date=future,
                          event_key=f"future-{movie}", source_kind="diary"))
    db.flush()
    calendar = service.signal_calendar(["alpha", "bravo", "charlie"], gap_days=0, from_date=None, to_date=None)
    assert calendar["to"] == "2025-06-01"
    assert len(calendar["events"]) == 1
    assert calendar["coverage"]["dated_watch_events"] == 4
    assert build_weekday_rhythm(db, profiles)["total"] == build_season_shape(db, profiles)["total"] == 4
    assert all(row["seen"] == 2 for row in build_list_progress(db, profiles)["lists"])
    assert build_blind_spot_favourites(db, [profiles[0], profiles[2]])["count"] == 1
    assert [row["movie"]["movie_id"] for row in picks(service, rewatch="unseen")] == [3]
    assert service.watch_provider_regions()["regions"] == [{"code": "DE", "movie_count": 3}]


def test_legacy_ratings_resolve_once_for_picks_blind_spots_and_list_progress(diary):
    db, profiles, service = diary
    db.get(Movie, 3).letterboxd_slug = "next"
    db.add_all([
        # The removed library row still owns this alias.
        Rating(profile_id=1, movie_title="Next", film_slug="next", rating=5),
        Rating(profile_id=2, movie_title="Next", movie_id=3, rating=4.5, watched_date=date(2025, 6, 2)),
        Rating(profile_id=2, movie_title="Older title", film_slug="next", rating=1, watched_date=date(2025, 6, 1)),
        Rating(profile_id=3, movie_title="Favourite", movie_id=2, rating=4),
        Rating(profile_id=3, movie_title="Unresolved", rating=3),
    ])
    db.flush()
    rows = {row["movie"]["movie_id"]: row for row in picks(service)}
    assert rows[3]["watched_by"] == ["bravo"]
    assert rows[3]["unseen_by"] == ["alpha", "charlie"]
    assert rows[3]["score_breakdown"]["rated_members"] == 1
    assert any("Rated 4.5" in text for text in rows[3]["reasons"])
    assert picks(service, mode="unseen_pick") == picks(service, rewatch="unseen") == []
    assert build_blind_spot_favourites(db, [profiles[0], profiles[2]])["count"] == 0
    assert all(row["seen"] == 3 for row in build_list_progress(db, profiles)["lists"])
    assert build_list_only_films(db, profiles)["films"] == []
    # A NULL ID must not exclude every other catalogue film via NOT IN.
    only = build_list_only_films(db, [profiles[0], profiles[2]], min_lists=1)
    assert [row["title"] for row in only["films"]] == ["Next"]


def test_permitted_peer_diary_can_suggest_a_film_without_casting_a_vote(diary):
    db, _, service = diary
    db.add(Rating(profile_id=3, movie_title="Outside", movie_id=4, rating=4.5))
    for index, movie in enumerate((4, 4, 5)):
        db.add(WatchEvent(profile_id=3, movie_id=movie, watched_date=date(2025, 6, 1),
                          event_key=f"peer-{index}", source_kind="diary", rating=1))
    db.flush()
    result = service.watch_together(["alpha", "bravo"], mode="unseen_pick", region="ALL",
                                    max_runtime=None, genre=None, availability=None, limit=20)
    rows = {row["movie"]["movie_id"]: row for row in result["recommendations"]}
    assert set(rows) == {3, 4, 5}
    assert any("Rated 4.5" in text for text in rows[4]["reasons"])
    assert not any("Rated" in text for text in rows[5]["reasons"])


def test_public_list_membership_counts_each_viewer_and_movie_once(diary):
    db, profiles, service = diary
    assert build_blind_spot_favourites(db, profiles)["count"] == 0
    only = build_blind_spot_favourites(db, [profiles[0], profiles[2]])
    assert only["count"] == 1
    assert only["caveat"].startswith("1 film rated 4.5")
    assert [row["title"] for row in build_list_only_films(db, profiles)["films"]] == ["Next"]
    progress = build_list_progress(db, profiles)["lists"]
    assert len(progress) == 2
    assert all((row["total"], row["seen"], row["contributors"]) == (3, 2, 2) for row in progress)
    remaining = picks(service, mode="list_mission", list_id=1, rewatch="unseen")
    assert [row["movie"]["movie_id"] for row in remaining] == [3]
    with pytest.raises(InsightRequestError) as denied:
        picks(service, mode="list_mission", list_id=3)
    assert denied.value.status_code == 404


def test_region_counts_exclude_untracked_incomplete_and_private_only_titles(diary):
    db, _, service = diary
    assert service.watch_provider_regions()["regions"] == [{"code": "DE", "movie_count": 3}]
    assert InsightsService(db, allowed_profile_ids=[]).watch_provider_regions()["regions"] == []
    names = InsightsService(db, allowed_usernames=["bravo"])
    assert names.watch_provider_regions()["regions"] == [{"code": "DE", "movie_count": 3}]


def test_same_diary_and_film_traits_across_groups_do_not_multiply_joins(diary):
    db, profiles, service = diary
    result = build_research(
        service, ["alpha", "bravo", "charlie"], comparison=["bravo", "charlie"],
        start=date(2025, 6, 1), end=date(2025, 6, 30), movie_id=1, trait="Drama",
    )
    selected, comparison = [row["current"] for row in result["groups"]]
    assert selected["watches"] == 3
    assert selected["films"] == 1
    assert selected["active_members"] == 2
    assert selected["members"] == 3
    assert selected["watches_per_member_30_days"] == 1
    assert comparison["watches"] == 1
    assert result["evidence"]["total"] == 3
    assert result["coverage"]["undated_known_watches"] == 1
    assert build_weekday_rhythm(db, profiles)["days"][-1]["watches"] == 4
    assert build_season_shape(db, profiles)["months"][5]["watches"] == 4


def test_recommendation_filtering_does_not_fetch_full_credits_or_per_member_queries(diary, connection):
    db, _, service = diary
    queries = []

    def record(_conn, _cursor, sql, *_):
        queries.append(sql.lower())

    def request(profiles):
        db.expunge_all()
        queries.clear()
        service.watch_together(profiles, mode="watchlist_overlap", region="DE", max_runtime=120,
                               genre="Drama", availability="flatrate", limit=1)
        return list(queries)

    event.listen(connection, "before_cursor_execute", record)
    try:
        pair = request(["alpha", "bravo"])
        group = request(["alpha", "bravo", "charlie"])
    finally:
        event.remove(connection, "before_cursor_execute", record)
    assert len(pair) == len(group)
    assert not any("movie_enrichments.credits" in sql for sql in group)
    assert sum("from movie_watch_providers" in sql for sql in group) == 1


def test_blank_or_mixed_groups_cannot_build_candidates_or_evidence(diary):
    _, _, service = diary
    for group, status in (([" "], 400), (["alpha", "other"], 403), (["alpha", "pending"], 400)):
        with pytest.raises(InsightRequestError) as error:
            service.watch_together(group, mode="watchlist_overlap", region="ALL", max_runtime=None,
                                   genre=None, availability=None, limit=10)
        assert error.value.status_code == status
        with pytest.raises(InsightRequestError) as error:
            build_research(service, group)
        assert error.value.status_code == status


def test_only_the_shortlist_needs_provider_data_without_an_offer_filter(diary, monkeypatch):
    _, _, service = diary
    original = service._pick_offers
    checked = []

    def collect(movie_ids, region):
        checked.extend(movie_ids)
        return original(movie_ids, region)

    monkeypatch.setattr(service, "_pick_offers", collect)
    result = service.watch_together(["alpha", "bravo"], mode="watchlist_overlap", region="ALL",
                                    max_runtime=100, genre="Drama", availability=None, limit=1)
    assert result["summary"]["candidates"] == 3
    assert checked == [result["recommendations"][0]["movie"]["movie_id"]]


def test_public_lists_keep_scoped_totals_and_stable_ties_across_pages(diary):
    db, _, service = diary
    empty = service.public_lists(["charlie"], limit=20)
    assert empty["lists"] == []
    assert empty["summary"] == {"available_lists": 0, "total_movie_items": 0}
    now = datetime.now(timezone.utc)
    # Case-insensitive ties span the page boundary. No import order, list
    # item joins or invisible owners should influence the IDs or totals.
    db.add_all([
        MovieList(id=i, profile_id=1, name="Batch" if i % 2 else "batch", movie_count=2)
        for i in reversed(range(4, 105))
    ] + [
        MovieList(id=105, profile_id=1, name="Archive", removed_at=now, movie_count=99),
        MovieList(id=106, profile_id=3, name="Unselected", movie_count=99),
        MovieList(id=107, profile_id=4, name="Outside", movie_count=99),
        MovieList(id=108, profile_id=5, name="Pending", movie_count=99),
    ])
    db.flush()
    db.add_all([MovieListItem(movie_list_id=104, movie_id=i, position=i) for i in (1, 3)])
    db.flush()
    group = ["bravo", "alpha", "ALPHA"]
    first = service.public_lists(group, limit=100)
    last = service.public_lists(group, limit=100, offset=100)
    empty = service.public_lists(group, limit=100, offset=200)
    for page, offset in ((first, 0), (last, 100), (empty, 200)):
        assert page["summary"] == {"available_lists": 103, "total_movie_items": 208}
        assert (page["offset"], page["limit"]) == (offset, 100)
    assert [row["id"] for row in first["lists"]] == list(range(4, 104))
    assert [row["id"] for row in last["lists"]] == [104, 1, 2]
    assert empty["lists"] == []
    assert service.public_lists(["alpha", "bravo"], limit=3, offset=100)["lists"] == last["lists"]
    remaining = picks(service, mode="list_mission", list_id=104, rewatch="unseen")
    assert [item["movie"]["movie_id"] for item in remaining] == [3]
    with pytest.raises(InsightRequestError) as denied:
        service.public_lists(["alpha", "other"], limit=20, offset=100)
    assert denied.value.status_code == 403
    with pytest.raises(InsightRequestError, match="Choose an available profile"):
        service.public_lists([" "], limit=20)


def test_public_list_route_forwards_and_bounds_paging(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.routes import insights

    class Stub:
        def public_lists(self, profiles, **page):
            return {"profiles": profiles, **page}

    app = FastAPI()
    app.include_router(insights.router)
    app.dependency_overrides[insights.get_db] = lambda: None
    app.dependency_overrides[insights.get_current_user] = lambda: None
    monkeypatch.setattr(insights, "_service", lambda *_: Stub())
    with TestClient(app) as client:
        url = "/api/public-lists?profiles=alpha&profiles=bravo"
        assert client.get(url + "&offset=120&limit=20").json() == {
            "profiles": ["alpha", "bravo"], "offset": 120, "limit": 20,
        }
        assert client.get(url).json() == {"profiles": ["alpha", "bravo"], "offset": 0, "limit": 100}
        for query in ("offset=-1", "offset=2147483648", "limit=0", "limit=101"):
            assert client.get(url + "&" + query).status_code == 422


def test_tonight_uses_the_last_authoritative_read_of_each_surface(diary):
    db, profiles, service = diary
    now = datetime.now(timezone.utc)
    old = now - timedelta(days=120)
    for profile in profiles:
        profile.last_scraped_at = now

    def load(profile, when, rows, *, source="full_html_upload", status="completed"):
        sync = ProfileSync(profile_id=profile.id, source_kind=source, status=status,
                           completed_at=when, source_fingerprint=uuid4().hex, importer_version="test")
        db.add(sync)
        db.flush()
        for name, count in rows.items():
            db.add(SyncDataset(profile_sync_id=sync.id, dataset_name=name,
                               is_authoritative=count is not None and source != "rss_incremental",
                               source_row_count=count or 0, imported_row_count=count or 0,
                               metadata_payload={"source_present": count is not None}))
        db.flush()
        return sync

    load(profiles[0], old, {"watchlist": 3, "ratings": 1, "reviews": 0, "diary": 2}, source="letterboxd_export")
    load(profiles[0], now, {"ratings": 1, "diary": 2, "watchlist": None, "reviews": None, "liked_lists": 2})
    load(profiles[0], now, {"watchlist": 3}, status="failed")
    load(profiles[0], now, {"watchlist": 1, "diary": 1}, source="rss_incremental")
    load(profiles[1], old, {"watchlist": 0, "lists": 1})
    load(profiles[1], now, {"ratings": 0, "watchlist": 0})
    load(profiles[2], now, {"watchlist": 1}, source="rss_incremental")

    data = service.data_coverage(["alpha", "bravo", "charlie"])
    alpha, bravo, charlie = [
        {s["surface"]: s["last_updated"] for s in entry["surfaces"]} for entry in data["profiles"]
    ]
    assert alpha["watchlist"] == alpha["reviews"] == alpha["tags"] == old.isoformat()
    assert alpha["ratings"] == alpha["watch_events"] == alpha["rewatches"] == now.isoformat()
    assert alpha["lists"] is None
    assert bravo["watchlist"] == now.isoformat()  # A real empty read is evidence.
    assert charlie["watchlist"] is None
    ready = {item["feature"]: item for item in data["feature_readiness"]}
    assert ready["watch_together"]["last_updated"] is None

    result = service.watch_together(["alpha", "bravo"], mode="watchlist_overlap", region="ALL",
                                    max_runtime=None, genre=None, availability=None, limit=20)
    assert result["coverage"]["status"] == "partial"
    assert result["coverage"]["last_updated"] == old.isoformat()
    assert any("@alpha watchlist baseline is over 14 days old" in w for w in result["coverage"]["warnings"])
    assert not any("@bravo watchlist baseline" in w for w in result["coverage"]["warnings"])

    mission = service.watch_together(["alpha", "bravo"], mode="list_mission", list_id=2, region="ALL",
                                     max_runtime=None, genre=None, availability=None, limit=20)
    assert any("@bravo lists baseline is over 14 days old" in w for w in mission["coverage"]["warnings"])
    assert not any("watchlist" in w.casefold() for w in mission["coverage"]["warnings"])
    assert [row["surface"] for row in mission["profile_coverage"][1]["surfaces"]] == ["ratings", "lists"]


def test_list_headers_cannot_refresh_or_contradict_the_saved_members(diary):
    db, profiles, service = diary
    old = datetime.now(timezone.utc) - timedelta(days=120)
    saved = db.get(MovieList, 1)
    for stage, when in enumerate([old, datetime.now(timezone.utc)]):
        sync = ProfileSync(profile_id=1, source_kind="full_html_upload", status="completed",
                           completed_at=when, source_fingerprint=uuid4().hex, importer_version="test")
        db.add(sync)
        db.flush()
        saved.last_seen_profile_sync_id = sync.id
        db.add(SyncDataset(profile_sync_id=sync.id, dataset_name="lists", is_authoritative=True,
                           source_row_count=2, imported_row_count=2, metadata_payload={"source_present": True}))
        if stage == 0:
            for item in saved.items:
                item.last_seen_profile_sync_id = sync.id
            db.add(SyncDataset(profile_sync_id=sync.id, dataset_name="list_items", is_authoritative=True,
                               source_row_count=3, imported_row_count=3, metadata_payload={"source_present": True}))
        db.flush()

    def mission():
        return service.watch_together(
            ["alpha", "bravo"], mode="list_mission", list_id=1, region="ALL",
            max_runtime=None, genre=None, availability=None, limit=20,
        )

    retained = mission()
    surface = next(item for item in retained["profile_coverage"][0]["surfaces"] if item["surface"] == "lists")
    assert surface["last_updated"] == old.isoformat()
    assert surface["status"] == "partial"
    assert retained["recommendations"]
    assert any("earlier saved copy" in text for text in retained["coverage"]["warnings"])

    saved.movie_count = 0
    db.flush()
    conflict = mission()
    assert conflict["coverage"]["status"] == "blocked"
    assert any("saved copy has 3" in text for text in conflict["coverage"]["blockers"])
    assert conflict["recommendations"] == []
    assert [row["name"] for row in build_list_progress(db, profiles)["lists"]] == ["Right"]
    assert build_list_only_films(db, profiles)["count"] == 0
    assert len(saved.items) == 3


def test_member_and_admin_scope_cover_discoveries_and_region_counts(diary):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from api.routes import insights
    from auth import ClerkUser
    from database.models import AppUser, UserTrackedProfile

    db, profiles, _ = diary
    account = AppUser(clerk_user_id="fixture_scope", primary_profile_required=False)
    db.add(account)
    db.flush()
    for profile in profiles:
        db.add(UserTrackedProfile(user_id=account.id, profile_id=profile.id, source="direct"))
    db.commit()
    app = FastAPI()
    app.include_router(insights.router)
    app.dependency_overrides[insights.get_db] = lambda: db

    def user(admin):
        return ClerkUser(user_id="fixture_scope", session_id="test", is_admin=admin)

    regions = "/api/watch-provider-regions"
    unseen = "/api/watch-together?mode=unseen_pick&profiles=alpha&profiles=bravo&profiles=charlie"
    with TestClient(app) as client:
        app.dependency_overrides[insights.get_current_user] = lambda: user(True)

        def countries(scope):
            response = client.get(regions + "?scope=" + scope)
            assert response.status_code == 200
            return {row["code"] for row in response.json()["regions"]}

        def proposals(scope):
            response = client.get(unseen + "&scope=" + scope)
            assert response.status_code == 200
            return {row["movie"]["movie_id"] for row in response.json()["recommendations"]}

        assert countries("tracked") == {"DE"}
        assert "FR" in countries("global")
        assert proposals("tracked") == {3}
        assert proposals("global") == {3, 4}
        app.dependency_overrides[insights.get_current_user] = lambda: user(False)
        assert countries("tracked") == {"DE"}
        assert proposals("tracked") == {3}
        assert client.get(regions + "?scope=global").status_code == 403
        assert client.get(unseen + "&scope=global").status_code == 403
        assert client.get(regions + "?scope=invalid").status_code == 422


def test_country_picker_and_offers_reject_the_same_malformed_entries():
    from services.insights import _cached_provider_region_codes, _providers_from_cached_tmdb

    invalid = [None, {"provider_id": 10}, {"provider_id": True, "provider_name": "Bad"},
               {"provider_id": 2.5, "provider_name": "Bad"}, {"provider_id": 7, "provider_name": []}]
    raw = {"watch_providers": {"results": {
        "DE": {"rent": invalid}, "GB": {"buy": [*invalid, {"provider_id": "9", "provider_name": "Good"}]},
    }}}
    assert _cached_provider_region_codes(raw) == ["GB"]
    offers = _providers_from_cached_tmdb(7, raw, region="ALL")
    assert [(offer.provider_name, offer.regions) for offer in offers] == [("Good", ("GB",))]
