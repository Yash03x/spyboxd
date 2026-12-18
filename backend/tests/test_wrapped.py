from datetime import date, datetime, timezone

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from database.models import (
    Base, MemberComment, Movie, MovieEnrichment, MovieList, Profile, ProfileFilm, Review, WatchEvent, WatchlistItem,
)
from services.film_artwork import attach_event_artwork
from services.discovery import build_discovery
from services.insights import InsightRequestError, InsightsService
from services.wrapped import build_wrapped


@pytest.fixture()
def diary():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine, tables=[
        model.__table__ for model in (Movie, MovieEnrichment, Profile, WatchEvent, WatchlistItem,
                                     MemberComment, MovieList, Review, ProfileFilm)
    ])
    with Session(engine) as db:
        db.add_all(Profile(id=i, username=name, is_active=True, scraping_status="completed")
                   for i, name in enumerate(["alpha", "bravo", "charlie", "private"], 1))
        db.add_all(Movie(id=i, canonical_key=f"key{i}", title=f"Title {i}",
                         normalized_title=f"title {i}", release_year=2026 if i == 1 else None)
                   for i in range(1, 21))
        db.commit()
        counter = 0

        def add(person, movie, rating=None, day="2026-01-01", **kwargs):
            nonlocal counter
            counter += 1
            db.add(WatchEvent(id=counter, profile_id=person, movie_id=movie, rating=rating,
                              watched_date=date.fromisoformat(day), source_kind="diary_csv",
                              event_key=str(counter), **kwargs))

        yield InsightsService(db, allowed_profile_ids=[1, 2, 3]), add
    engine.dispose()


def run(service, **kwargs):
    return build_wrapped(service, "ALPHA", 2026, today=date(2026, 3, 14), **kwargs)


def test_calendar_cutoffs_and_event_grain(diary):
    service, add = diary
    service.db.add(MovieEnrichment(
        movie_id=1, genres=["Drama", {"name": "Drama"}], keywords=["island"],
        production_countries=[{"name": "France", "iso_3166_1": "FR"}, "France", "Unknown region"],
        credits={"crew": [{"job": "Director", "name": "A. Maker"}]}, runtime_minutes=90,
    ))
    service.db.add(MovieEnrichment(movie_id=2, runtime_minutes=0))
    add(1, 1, 4, is_liked=True)
    add(1, 1, 5, "2026-01-02", is_rewatch=True, has_review=True)
    add(1, 2, day="2026-01-02")
    add(1, 3, 2, "2026-03-14")
    add(1, 4, 3, "2026-03-15")
    add(1, 5, 1, superseded_at=datetime.now(timezone.utc))
    add(1, 1, 3, "2025-03-14")
    add(1, 2, 4, "2025-12-31")
    add(1, 3, 3, "2024-12-31")
    result = run(service)
    now = result["current"]
    assert now["watches"] == 4 and now["films"] == 3
    assert now["streak"] == {"days": 2, "start": date(2026, 1, 1), "end": date(2026, 1, 2)}
    assert now["months"] == [3, 0, 1] + [None] * 9
    assert sum(now["weekdays"]) == 4
    assert now["rewatches"] == now["liked"] == now["reviewed"] == 1
    assert now["rated"] == sum(now["stars"]) == 3 and now["average_rating"] == 3.667
    assert now["busiest_count"] == 2 and now["repeat"]["count"] == 2
    assert now["top_rated"][0]["rating"] == 5
    assert now["timed_watches"] == 2 and now["runtime_minutes"] == 180
    assert now["taste"]["genres"]["top"] == [{"label": "Drama", "films": 1}]
    assert now["taste"]["directors"]["top"][0]["label"] == "A. Maker"
    assert now["taste"]["microgenres"]["top"][0]["label"] == "Drama · island"
    assert now["taste"]["countries"]["locations"] == [
        {"label": "France", "code": "FR", "films": 1},
        {"label": "Unknown region", "code": None, "films": 1},
    ]
    assert result["previous"]["watches"] == 1 and result["previous_full"]["watches"] == 2
    assert result["previous"]["through"] == date(2025, 3, 14)
    assert result["encore"] == {
        "returning_films": 1, "rated_both_years": 1,
        "change_of_heart": {"title": "Title 1", "year": 2026, "before": 3, "after": 5},
    }
    complete = build_wrapped(service, "alpha", 2025, today=date(2026, 1, 1))
    assert complete["current"] == result["previous_full"]
    assert complete["previous_full"] is None


def test_twin_is_positive_sample_adjusted_and_scoped(diary):
    service, add = diary
    for i in range(1, 13):
        stars = 1 + i % 5
        add(1, i, stars)
        add(2, i, stars if i != 1 else 2.5)
        add(4, i, stars)  # perfect but inaccessible
        if i <= 5:
            add(3, i, stars)
        add(1, i, 1, "2025-01-01")
    add(1, 1, 4, "2026-01-02")
    add(1, 1, None, "2026-01-03")
    add(2, 1, 4, "2026-01-02")
    add(2, 1, 3, "2026-01-02")
    service.db.commit()
    queries = []
    event.listen(service.db.bind, "before_cursor_execute", lambda *args: queries.append(args[2]))
    result = run(service)
    assert len(queries) == 5
    now = result["current"]
    twin = now["twin"]
    assert twin["username"] == "bravo"
    assert 0.9 < twin["correlation"] < 1 and twin["score"] > 0.5
    assert twin["exact"] == 11 and twin["rated"] == twin["same_day"] == 12
    assert len(twin["evidence"]) == 12
    assert twin["evidence"][0] == {"title": "Title 1", "year": 2026, "rating": 4, "their_rating": 3}
    assert now["peers"] == 2 and now["overlap"]["username"] == "bravo"
    assert result["previous"]["twin"] is None
    limited = run(service, profiles=["alpha", "charlie"])["current"]
    assert limited["peers"] == 1 and limited["twin"]["username"] == "charlie"


@pytest.mark.parametrize("ratings", [[1, 2, 3, 4], [4] * 5, [5, 4, 3, 2, 1], [None] * 5])
def test_no_false_twin(diary, ratings):
    service, add = diary
    for i, rating in enumerate(ratings, 1):
        add(1, i, i)
        add(2, i, rating)
    now = run(service)["current"]
    assert now["twin"] is None and now["overlap"]["shared"] == len(ratings)


def test_empty_leap_day_scope_and_year(diary):
    service, add = diary
    add(4, 1, 5)
    result = build_wrapped(service, "alpha", 2024, today=date(2024, 2, 29))
    assert result["previous"]["through"] == date(2023, 2, 28)
    now = result["current"]
    assert now["average_rating"] is now["runtime_minutes"] is now["overlap"] is None
    assert now["watches"] == now["streak"]["days"] == 0
    with pytest.raises(InsightRequestError) as forbidden:
        run(service, profiles=["alpha", "private"])
    assert forbidden.value.status_code == 403
    with pytest.raises(InsightRequestError):
        build_wrapped(service, "private", 2025)
    with pytest.raises(InsightRequestError):
        run(InsightsService(service.db, allowed_profile_ids=[]))
    with pytest.raises(InsightRequestError):
        build_wrapped(service, "alpha", 2027, today=date(2026, 12, 31))


def test_group_counts_people_not_replays_and_keeps_quiet_members(diary):
    service, add = diary
    add(1, 1, 2)
    add(1, 1, 5)
    add(2, 1, 3)
    add(4, 1, 1)
    add(4, 2, 1)
    add(1, 3, 5)
    add(2, 3, 3, "2026-01-03")
    result = run(service, group=True, profiles=["alpha", "bravo", "charlie"])
    now, social = result["current"], result["current"]["social"]
    assert now["watches"] == 5 and now["films"] == 2 and now["repeat_plays"] == 1
    assert now["top_rated"][0]["rating"] == 4
    assert social["same_day"] == 1 and social["encounters"][0]["viewers"] == 2
    assert social["members"][-1]["watches"] == 0
    assert len(social["board"]) == 3 and social["favourite"] is None
    assert now["habits"]["fastest"]["days"] == 0
    assert "private" not in str(result)
    pair = run(service, group=True, profiles=["alpha", "bravo"])["current"]["social"]
    assert pair["split"]["ratings"] == {"alpha": 5, "bravo": 3}
    for invalid in ([], ["alpha", "ALPHA"], ["alpha", "private"], [" "], None):
        with pytest.raises(InsightRequestError):
            run(service, group=True, profiles=invalid)


def test_timing_and_social_awards(diary):
    service, add = diary
    for i in range(1, 11):
        value = i % 5 + 1
        add(1, i, value)
        add(2, i, value, "2026-01-08")
        add(3, i, 6 - value, "2026-01-09")
        add(1, i, value, "2025-01-01")
        add(2, i, 6 - value, "2025-01-03")
    add(1, 12, 3)
    add(1, 13, 4)
    add(2, 13, 4)
    add(3, 13, 4)
    result = run(service)
    network = result["current"]["social"]
    assert network["nemesis"]["username"] == "charlie"
    assert network["soulmate"]["exact"] == 11
    assert network["shadow"] == "bravo" and network["shadow_count"] == 10
    assert network["solo"] == 1 and network["first_count"] == 10
    assert network["popular"] == 11 and network["three_same_day"] == 1
    assert network["favourite"]["mean"] == 4 and network["split"]["range"] == 4
    assert result["evolution"]["friendship"]["delta"] == 2
    group = run(service, group=True, profiles=["alpha", "bravo", "charlie"])
    assert group["current"]["social"]["clusters"] == [["alpha", "bravo"]]
    assert group["current"]["habits"]["fastest"] is None


def test_credits_audience_and_day_units(diary):
    service, add = diary
    for i in range(1, 5):
        movie = service.db.get(Movie, i)
        movie.letterboxd_rating_count = 500 if i == 1 else 120000
        movie.letterboxd_average_rating = 3.5
        service.db.add(MovieEnrichment(
            movie_id=i, genres=["Comedy" if i == 4 else "Drama"], runtime_minutes=90,
            production_companies=[{"name": "Studio"}], collection_name="Collection",
            original_language="fr" if i == 4 else "en",
            release_date=date(2025, 12, 31),
            credits_summary={"cast": [{"name": "Hero"}, {"name": "Outside", "order": 10}],
                             "crew": [{"job": "Director", "name": "Maker"},
                                      {"job": "Screenplay", "name": "Maker"}]},
        ))
    add(1, 4, 5, "2025-02-01")
    add(1, 1, 5)
    add(1, 2, 4)
    add(1, 3, 3, "2026-01-03")
    add(1, 1, 1, "2026-01-11")
    result = run(service)
    now = result["current"]
    h, c = now["habits"], now["cinema"]
    assert h["drought"]["days"] == 7 and h["week"]["watches"] == 3
    assert h["fastest"]["days"] == 10 and h["marathon"]["minutes"] == 180
    assert h["weekend_mean"] == 2 and h["weekday_mean"] == 4.5
    assert h["swing"]["delta"] == -2 and h["double"] == 1
    assert c["delay"] == 1 and c["obscure"] == 1 and c["mainstream"] == 2
    assert c["actor"] == {"label": "Hero", "average": 2.67, "films": 3}
    assert c["above"]["gap"] == 0.5 and c["below"]["gap"] == -2.5
    assert now["taste"]["actor_director"]["top"] == [{"label": "Hero / Maker", "films": 3}]
    assert result["evolution"]["traits"]["genres"] == {
        "new": ["Drama"], "gone": ["Comedy"], "new_count": 1, "gone_count": 1,
    }
    assert result["evolution"]["traits"]["languages"]["new"] == ["EN"]


def test_microgenre_and_calendar_evidence(diary):
    service, add = diary
    for i in range(1, 5):
        service.db.add(MovieEnrichment(movie_id=i, genres=["Drama", "Drama"],
                                      keywords=["island", "Island", "remake"]))
        add(1, i, 3 if i < 4 else None, f"2026-01-{i * 7:02}")
        add(2, i, 5, "2026-01-08")
    add(1, 2, 1, "2026-01-15")
    now = run(service)["current"]
    assert now["habits"]["week_streak"] == 4
    assert sum(w["watches"] for w in now["habits"]["weeks"]) == 5
    assert now["releases"]["premieres"][0]["film"] == "Title 1 (2026)"
    tags = now["taste"]["microgenres"]
    assert tags["top"] == [{"label": "Drama · island", "films": 4}]
    assert tags["highest"] == [{"label": "Drama · island", "films": 3, "average": 2.33}]
    assert len(tags["examples"]["Drama · island"]) == 4
    group = run(service, group=True, profiles=["alpha", "bravo"])["current"]
    assert group["taste"]["microgenres"]["highest"][0]["average"] == 4


def test_account_activity_is_scoped_dated_and_not_a_watch(diary):
    service, add = diary
    day = date(2026, 1, 2)
    for i in (1, 2, 4):
        service.db.add(WatchlistItem(id=i, profile_id=i, movie_id=1, added_date=day))
        service.db.add(MovieList(id=i, profile_id=1, name="List", is_public=i == 2, published_date=day))
        service.db.add(Review(id=i, profile_id=i, movie_title=f"Film {i}", likes_count=i, published_date=day))
    add(1, 1, day="2026-01-01")
    add(2, 1, day="2026-01-02")
    now = run(service)["current"]
    assert now["watches"] == 1
    assert now["activity"] == {"added": 1, "watched": 0, "lists": 1, "comments": None,
                               "published": 1, "review": {"film": "Film 1", "likes": 1}}
    group = run(service, group=True, profiles=["alpha", "bravo"])["current"]["activity"]
    assert group["watched"] == 1 and group["added"] == 2 and group["review"]["likes"] == 2


def test_still_to_see_is_a_current_scoped_queue_not_past_state(diary):
    service, add = diary
    for i in range(1, 5):
        movie = service.db.get(Movie, i)
        movie.release_year = 2026
        movie.letterboxd_average_rating = 4
        service.db.add(WatchlistItem(id=i, profile_id=i, movie_id=i))
    add(2, 1, day="2025-01-01")
    service.db.add(ProfileFilm(id=1, profile_id=1, movie_id=2))
    assert [f["title"] for f in run(service)["unseen"]] == ["Title 1"]
    group = run(service, group=True, profiles=["alpha", "bravo", "charlie"])
    assert [f["title"] for f in group["unseen"]] == ["Title 3"]


def test_discovery_uses_the_same_authorized_grain_as_research_and_wrapped(diary):
    service, add = diary
    service.db.add(MovieEnrichment(movie_id=1, poster_path="/poster.jpg", backdrop_path="/wide.jpg"))
    add(1, 1, 4, day="2026-01-01")
    add(1, 1, 4, day="2026-01-02")
    add(1, 1, 5, day="2026-01-08", is_rewatch=True)
    add(2, 1, 1, day="2026-01-08")
    add(3, 1, 2, day="2026-01-08", superseded_at=datetime.now(timezone.utc))
    add(3, 1, 2, day="2026-01-09")
    add(4, 2, 3, day="2026-01-08")
    queries = []
    event.listen(service.db.get_bind(), "before_cursor_execute",
                 lambda _conn, _cursor, stmt, *_: queries.append(stmt) if stmt.startswith("SELECT") else None)
    data = build_discovery(service, ["alpha", "bravo", "charlie"], days=7, today=date(2026, 1, 8))
    assert len(queries) == 3
    assert data["summary"]["watches"] == 3 and data["summary"]["rewatches"] == 1
    assert data["summary"]["films"] == 1 and data["summary"]["active_members"] == 2
    assert data["summary"]["rated"] == 3 and data["summary"]["members"] == 3
    assert data["featured"]["viewers"] == 2 and data["featured"]["previous_viewers"] == 1
    assert data["featured"]["backdrop_url"] == "https://image.tmdb.org/t/p/w1280/wide.jpg"
    assert data["rising"] == data["split"] == data["featured"] == data["shared"][0]
    assert data["split"]["ratings"] == {"alpha": 5, "bravo": 1}
    assert [d["watches"] for d in data["days"]] == [1, 0, 0, 0, 0, 0, 2]
    assert data["days"][-1]["films"] == len(data["days"][-1]["examples"]) == 1
    assert [r["event_id"] for r in data["recent"]] == [4, 3, 2]
    assert data["match"] is None
    assert run(service)["current"]["top_rated"][0]["poster_url"] == "https://image.tmdb.org/t/p/w500/poster.jpg"


def test_discovery_limits_selection_and_never_uses_an_implicit_group(diary):
    service, add = diary
    add(1, 1)
    with pytest.raises(InsightRequestError) as error:
        build_discovery(service, ["alpha", "private"])
    assert error.value.status_code == 403
    for profiles in ([], [""], [" "], ["alpha", ""]):
        with pytest.raises(InsightRequestError):
            build_discovery(service, profiles)
    with pytest.raises(InsightRequestError):
        build_discovery(service, ["alpha"], days=91)
    data = build_discovery(service, ["bravo"], days=90)
    assert data["summary"]["watches"] == 0 and data["summary"]["average_rating"] is None
    assert data["featured"] is None and data["recent"] == []
    assert len(data["days"]) == 90


def test_discovery_match_evidence_is_latest_rated_per_film_and_selection(diary):
    service, add = diary
    for i in range(1, 7):
        add(1, i, 0.5 * i)
        add(2, i, 0.5 * i)
        add(4, i, 0.5 * i)
    add(1, 1, None, is_rewatch=True)
    data = build_discovery(service, ["alpha", "bravo"], days=30, today=date(2026, 1, 2))
    match = data["match"]
    assert match["rated"] == len(match["evidence"]) == 6 and match["correlation"] == 1
    assert match["left"] == "alpha" and match["username"] == "bravo"
    assert data["split"] is None and len(data["recent"]) == 7
    assert all(film["viewers"] == 2 for film in data["shared"])


def test_event_artwork_only_decorates_supplied_films_in_one_query(diary):
    service, _ = diary
    service.db.add(MovieEnrichment(movie_id=1, poster_path="/poster.jpg", backdrop_path="/wide.jpg"))
    service.db.commit()
    queries = []
    event.listen(service.db.get_bind(), "before_cursor_execute",
                 lambda _conn, _cursor, stmt, *_: queries.append(stmt) if stmt.startswith("SELECT") else None)
    signals = {"same_day_events": [{"movie_id": 1}], "gap_events": [{"movie_id": 1}, {"title": "No match"}]}
    attach_event_artwork(service.db, {})
    attach_event_artwork(service.db, signals)
    assert len(queries) == 1
    assert signals["same_day_events"][0] == signals["gap_events"][0]
    assert signals["gap_events"][0]["poster_url"] == "https://image.tmdb.org/t/p/w500/poster.jpg"
    assert signals["gap_events"][1] == {"title": "No match"}
