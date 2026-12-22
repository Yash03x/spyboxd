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
    assert result["previous"]["watches"] == 2 and result["previous_full"] is None
    assert result["previous"]["through"] == date(2025, 12, 31)
    assert result["encore"] == {
        "returning_films": 2, "rated_both_years": 1,
        "change_of_heart": {"title": "Title 1", "year": 2026, "before": 3, "after": 5},
    }
    complete = build_wrapped(service, "alpha", 2025, today=date(2026, 1, 1))
    assert complete["current"] == result["previous"]
    assert complete["previous_full"] is None


@pytest.mark.parametrize("group", [False, True])
def test_prior_december_counts_in_comparisons_and_peers(diary, group):
    service, add = diary
    for i in range(1, 6):
        add(1, i, i, "2025-12-31")
        add(2, i, i, "2025-12-31")
    add(1, 1, 4)
    add(1, 2, 1, "2026-01-02")
    data = build_wrapped(service, None if group else "alpha", 2026, today=date(2026, 1, 1),
                         profiles=["alpha", "bravo"], group=group)
    assert data["current"]["watches"] == 1
    assert data["previous"]["months"] == [0] * 11 + [10 if group else 5]
    previous = data["previous"]
    match = previous["social"]["board"][0] if group else previous["twin"]
    assert match["rated"] == 5
    assert data["encore"]["rated_both_years"] == 1
    assert data["evolution"]["rating"] == 1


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
    assert result["previous"]["through"] == date(2023, 12, 31)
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


def test_country_traits_are_not_production_order_or_release_location():
    from services.countries import country_traits

    produced = [{"iso_3166_1": "FI", "name": "Finland"}, {"iso_3166_1": "US", "name": "USA"}]
    single, codes = country_traits(["us", "US"], produced)
    assert single["origins"] == ["United States"] and codes["United States"] == "US"
    assert single["coproductions"] == ["Finland"] and single["shared_origins"] == []
    assert country_traits(["US", "FI"], produced) == country_traits(["FI", "US"], produced[::-1])
    shared = country_traits(["FI", "US"], produced)[0]
    assert shared["shared_origins"] == ["Finland", "United States"]
    assert shared["coproductions"] == shared["origins"] == []
    # A sole country credited for production may be different from origin.
    separate, _ = country_traits(["GB"], produced)
    assert separate["origins"] == ["United Kingdom"]
    assert separate["coproductions"] == [] and separate["countries"] == ["Finland", "United States"]
    for missing in (None, [], ["ZZ"], ["US", None], ["US", "invalid"], "US"):
        labels, _ = country_traits(missing, produced)
        assert not labels["origins"] and not labels["shared_origins"] and not labels["coproductions"]
        assert labels["countries"] == ["Finland", "United States"]


@pytest.mark.parametrize("group", [True, False])
def test_distinct_scoped_contributors_for_tag_and_country_comparisons(diary, group, monkeypatch):
    from services import content_traits

    service, add = diary
    monkeypatch.setitem(content_traits.FILM_REVIEWS, ("movie", 4567, "55"), content_traits.FilmReview(
        sources=((("ghost",), "Review", "https://example.org"),),
    ))
    db = service.db
    db.get(Movie, 1).tmdb_id = 4567
    db.get(Movie, 1).letterboxd_id = "55"
    db.get(Movie, 2).tmdb_tv_id = 4567
    for i, origin in [(1, ["IN"]), (2, ["IN", "GB"]), (3, ["FI"]), (4, ["GB"])]:
        db.add(MovieEnrichment(movie_id=i, genres=["Horror"], keywords=["ghost writer"],
            raw_payload={"details": {"origin_country": origin}},
            production_countries=[{"iso_3166_1": "AT"}, {"iso_3166_1": "IN"}]))
    add(1, 1, 1)
    add(1, 1, 5, "2026-03-10", is_rewatch=True)
    add(1, 2, 2)
    add(2, 1, 3)
    add(2, 3, 5)
    add(3, 4, 4)
    add(4, 4, 1)
    add(1, 2, 1, "2025-12-31")
    report = build_wrapped(service, None if group else "alpha", 2026, profiles=["alpha", "bravo"],
                           today=date(2026, 3, 14), group=group)
    now = report["current"]
    evidence = {f["movie_id"]: f for f in now["evidence"]}
    assert set(evidence) == ({1, 2, 3} if group else {1, 2})
    assert len(evidence) == now["films"]
    assert sum(f["watches"] for f in evidence.values()) == now["watches"]
    assert evidence[1]["rating"] == (4 if group else 5)
    counts = evidence[1]["contributions"]
    assert counts["rated"] == (3 if group else 2)
    assert counts["rewatches"] == counts["repeat_plays"] == counts["month:3"] == 1
    assert counts["star:2"] == counts["star:10"] == 1
    assert counts["shared"] == counts["same_day"] == counts["divisive"] == 1
    assert "solo" not in counts
    assert report["encore"]["rated_both_years"] == report["encore"]["returning_films"] == 1
    for f in (evidence[2], report["previous"]["evidence"][0]):
        assert f["contributions"]["solo"] == 1
    for field in ("rated", "rewatches", "repeat_plays", "liked", "reviewed", "timed_watches", "busiest_count"):
        assert sum(f["contributions"].get(field, 0) for f in evidence.values()) == now[field]
    for field in ("solo", "shared", "popular", "same_day", "contenders", "loved", "divisive"):
        assert sum(f["contributions"].get(field, 0) for f in evidence.values()) == now["social"][field]
    assert evidence[1]["theme_sources"]["ghost"]["kind"] == "reviewed"
    assert evidence[1]["traits"]["origins"] == ["India"]
    assert evidence[1]["traits"]["coproductions"] == ["Austria"]
    assert evidence[2]["traits"]["origins"] == []
    assert evidence[2]["traits"]["themes"] == ["ghost writer"]
    assert evidence[2]["traits"]["shared_origins"] == ["India", "United Kingdom"]
    assert report["previous"]["evidence"][0]["last"] == date(2025, 12, 31)
    assert report["evolution"]["traits"]["themes"]["new"] == ["ghost"]
    for field, counts in now["taste"].items():
        for row in counts.get("locations", []) + counts["top"]:
            assert sum(row["label"] in f["traits"].get(field, []) for f in evidence.values()) == row["films"]


def test_language_evidence_distinguishes_silence_from_missing(diary, monkeypatch):
    from services import content_traits as traits

    service, add = diary
    for i, code in enumerate(("de", "xx"), start=1):
        m = service.db.get(Movie, i)
        m.tmdb_id, m.letterboxd_id = i + 10, str(i + 100)
        link = f"https://example.org/film/{i}"
        review = traits.FilmReview(language=traits.LanguageReview("en", code, link), runtime=(123, link))
        monkeypatch.setitem(traits.FILM_REVIEWS, ("movie", m.tmdb_id, m.letterboxd_id), review)
        service.db.add(MovieEnrichment(movie_id=i, original_language="en"))
        add(1, i)
    add(1, 3)
    y = build_wrapped(service, "alpha", 2026, today=date(2026, 3, 14))["current"]
    assert y["taste"]["languages"]["top"] == [{"label": "DE", "films": 1}]
    assert y["no_spoken_language"] == y["unknown_language"] == 1
    assert y["evidence"][0]["language_source"] == "https://example.org/film/1"
    assert y["evidence"][0]["runtime_source"] == "https://example.org/film/1"
    assert y["runtime_minutes"] == 246 and y["timed_watches"] == 2
    assert y["evidence"][1]["no_spoken_language"] is True
    assert y["evidence"][2]["contributions"]["unknown_language"] == 1


def test_tag_ties_include_labels_beyond_preview_and_one_offs(diary):
    service, add = diary
    common = [f"theme {i}" for i in range(25)]
    for i in range(1, 4):
        service.db.add(MovieEnrichment(movie_id=i, genres=["Drama"], keywords=[*common, f"label {i}"]))
        add(1, i, 3.5)
    tags = run(service)["current"]["taste"]["microgenres"]
    assert tags["singletons"] == 3 and tags["recurring"] == 25
    assert tags["top_ties"] == tags["highest_ties"] == tags["eligible"] == 25
    assert len(tags["highest"]) == 20
    assert tags["distinct"] == tags["singletons"] + tags["recurring"]


def test_runtime_basis_follows_identity_not_just_number(diary):
    service, add = diary
    for i in (1, 2, 3):
        film = service.db.get(Movie, i)
        film.tmdb_tv_id, film.letterboxd_id = i, str(i)
        proof = {"film_link": {"letterboxd_id": "1", "media_type": "tv", "tmdb_id": 1, "runtime_minutes": 60},
                 "season_runtime": {"season_id": 23, "episode_minutes": [30, 30], "total": 60}}
        if i == 3:
            proof["season_runtime"]["episode_minutes"] = [20]
        service.db.add(MovieEnrichment(movie_id=i, runtime_minutes=60, raw_payload={"_spyboxd": proof}))
        add(1, i)
    films = run(service)["current"]["evidence"]
    assert films[0]["runtime_source"] == "https://letterboxd.com/film/film:1/"
    assert films[1]["runtime_source"] == "https://www.themoviedb.org/tv/2/season/1"
    assert films[2]["runtime_source"] is None and films[2]["runtime_basis"] == "Stored runtime"


def test_invalid_catalogue_stops_wrapped_after_scope_check(diary, monkeypatch):
    service, _ = diary
    monkeypatch.setattr("services.wrapped.REVIEW_STATUS", "invalid")
    with pytest.raises(InsightRequestError) as err:
        run(service)
    assert err.value.status_code == 503
    with pytest.raises(InsightRequestError) as err:
        run(service, profiles=["bravo"])
    assert err.value.status_code == 403


def test_catalogue_checkpoint_compares_only_subject_titles_and_hides_fingerprints(diary, tmp_path, monkeypatch):
    from services import catalogue_checkpoint as checks
    from services.wrapped import _films
    from scripts.check_wrapped_catalogue import save_new
    from hashlib import sha256
    import json

    service, add = diary
    monkeypatch.setattr(checks, "DIRECTORY", tmp_path.resolve())
    monkeypatch.setattr(checks, "REVIEW_STATUS", "pinned")
    add(1, 1, 3.5)
    add(1, 1, 4.5, "2025-12-31")
    add(2, 2, 4)
    assert run(service)["catalogue"]["checkpoint"]["status"] == "not_configured"
    files = _films(service.db, [1, 2])
    path = checks.checkpoint_path(tmp_path, 2026, "first")
    payload = {"version": checks.VERSION, "year": 2026, "rules": checks.THEME_RULES,
               "films": {str(i): checks.film_record(f) for i, f in files.items()}}
    save_new(path, payload)
    pointer = tmp_path / "wrapped-2026.active"
    save_new(pointer, {"edition": "first", "digest": sha256(path.read_bytes()).hexdigest()})
    service.db.add(MovieEnrichment(movie_id=2, keywords=["rain"]))
    service.db.flush()
    result = run(service)
    assert result["catalogue"]["checkpoint"] == {"status": "unchanged", "checked": 1, "changes": {}}
    assert "_identity" not in repr(result) and "digest" not in repr(result)
    group = run(service, group=True, profiles=["alpha", "bravo"])
    assert group["catalogue"]["checkpoint"]["changes"] == {"2": ["themes"]}
    monkeypatch.setattr(checks, "REVIEW_STATUS", "unverified")
    assert run(service)["catalogue"]["checkpoint"]["status"] == "unavailable"
    monkeypatch.setattr(checks, "REVIEW_STATUS", "pinned")
    add(1, 3, 5)
    assert run(service)["catalogue"]["checkpoint"]["changes"] == {"3": ["new"]}
    path.unlink()
    assert run(service)["catalogue"]["checkpoint"] == {"status": "unavailable"}
    save_new(path, {"films": {}})
    assert run(service)["catalogue"]["checkpoint"] == {"status": "unavailable"}
    pointer.unlink()
    assert run(service)["catalogue"]["checkpoint"] == {"status": "unavailable"}
    pointer.write_text(json.dumps({"edition": "../unsafe", "digest": "0" * 64}))
    assert run(service)["catalogue"]["checkpoint"] == {"status": "unavailable"}


def test_incomplete_checks_follow_diary_scope_not_peer_visibility(diary):
    service, add = diary
    add(1, 1, 4)
    add(1, 1, 3.5, "2025-12-31")
    add(2, 2, 4)
    service.db.get(Movie, 1).intake_status = "retry"
    service.db.get(Movie, 2).intake_status = "review"
    service.db.get(Movie, 2).intake_issues = ["source_missing"]
    service.db.flush()
    assert run(service)["catalogue"]["intake"] == {"1": "pending"}
    group = build_wrapped(service, None, 2026, today=date(2026, 1, 1), group=True, profiles=["alpha", "bravo"])
    assert group["catalogue"]["intake"] == {"1": "pending", "2": "review"}
    service.db.get(Movie, 1).intake_status = "verified"
    service.db.flush()
    assert not run(service)["catalogue"]["intake"]


def test_reviewed_pairs_are_scoped_distinct_and_not_cross_products(diary, tmp_path, monkeypatch):
    import json
    from hashlib import sha256

    from scripts.check_wrapped_catalogue import activate, pair_candidate, save_new
    from services import catalogue_checkpoint as checks
    from services.wrapped import _films
    from services.wrapped_pairs import RULES, read_register, select_pairs

    service, add = diary
    db = service.db
    directory = tmp_path.resolve()
    monkeypatch.setattr(checks, "DIRECTORY", directory)
    monkeypatch.setattr(checks, "REVIEW_STATUS", "pinned")
    for i, plot in [(1, "A spirit haunts an island."), (2, "A ghost writer completes a memoir.")]:
        movie = db.get(Movie, i)
        movie.letterboxd_id, movie.tmdb_id = str(10 + i), i
        db.add(MovieEnrichment(
            movie_id=i, genres=["Drama", "Horror"], keywords=["ghost writer", "island", "sequel"],
            overview=plot, raw_payload={"details": {"id": i, "overview": plot}},
        ))
    add(1, 1, 2, "2025-12-31")
    add(1, 1, 3)
    add(1, 1, 4, "2026-03-10", is_rewatch=True)
    add(2, 1, 5)
    add(2, 2, 3)
    db.flush()
    films = _films(db, [1, 2])
    target = pair_candidate(1, films[1])
    assert target["basis"] and target["type"] == "movie" and "overview" not in target
    record = {k: target[k] for k in ("letterboxd_id", "tmdb_id", "type", "basis")}
    record.update(pairs=[["Horror", "ghost"], ["Drama", "island"]],
                  sources={"ghost": {"source": "Film journal", "url": "https://example.org/article"}})
    path = directory / "reviewed-pairs-2026.json"
    path.write_text(json.dumps({"rules": RULES, "year": 2026, "films": [record]}))
    pin = path.with_suffix(".sha256")
    pin.write_text(sha256(path.read_bytes()).hexdigest())
    register = read_register(directory, 2026)
    select_pairs({1: films[1]}, register)  # 2 was previously on a watchlist only
    saved = checks.checkpoint_path(directory, 2026, "proof")
    save_new(saved, {"version": checks.VERSION, "year": 2026, "rules": checks.rules_for(register),
                     "films": {str(i): checks.film_record(f) for i, f in films.items()}})
    activate(directory, 2026, "proof", sha256(saved.read_bytes()).hexdigest())
    monkeypatch.setenv("SPYBOXD_REVIEWED_WRAPPED_YEARS", "2026")
    assert "pairings" in checks.refresh_checkpoint()["1"]

    result = run(service)
    assert result["catalogue"]["pair_review"] == dict(rules=RULES, reviewed=1, pairs=2, changed=0, pending=0)
    assert result["catalogue"]["checkpoint"]["status"] == "unchanged"
    assert "A spirit haunts" not in repr(result) and target["basis"] not in repr(result)
    for year in ("current", "previous"):
        evidence, = result[year]["evidence"]
        assert evidence["traits"]["microgenres"] == ["Drama · island", "Horror · ghost"]
        assert evidence["traits"]["themes"] == ["ghost", "island"]
        assert evidence["theme_sources"]["ghost"]["source"] == "Film journal"
        assert evidence["theme_sources"]["island"]["source"] == "TMDB synopsis and tags"
        assert "Horror · ghost writer" in evidence["catalogue_tags"]["microgenres"]
        assert "sequel" in evidence["catalogue_tags"]["keywords"]
        assert "sequel" not in evidence["catalogue_tags"]["themes"]
        assert result[year]["taste"]["microgenres"]["top"] == [
            {"label": k, "films": 1} for k in evidence["traits"]["microgenres"]]
    group = run(service, group=True, profiles=["alpha", "bravo"])
    assert group["catalogue"]["pair_review"]["pending"] == 1
    assert group["catalogue"]["checkpoint"]["changes"] == {"2": ["pairings"]}
    assert group["current"]["watches"] == 4 and group["current"]["taste"]["themes"]["known_films"] == 1
    pending = next(f for f in group["current"]["evidence"] if f["movie_id"] == 2)
    assert pending["pair_status"] == "pending" and not pending["traits"]["microgenres"]
    assert "ghost writer" in pending["catalogue_tags"]["themes"]

    db.get(Movie, 1).intake_status = "review"
    assert run(service)["catalogue"]["pair_review"]["pending"] == 1
    db.get(Movie, 1).intake_status = "verified"
    db.get(MovieEnrichment, 1).overview = "A different work."
    stale = run(service)
    assert stale["catalogue"]["pair_review"]["changed"] == 1
    assert stale["catalogue"]["checkpoint"]["changes"] == {"1": ["pairings"]}
    assert stale["current"]["watches"] == 2 and stale["current"]["taste"]["themes"]["distinct"] == 0
    assert not stale["previous"]["taste"]["microgenres"]["top"]
    # Neither a modified file nor removal of both files can silently restore
    # generated rankings while the reviewed edition is active.
    path.write_text("{}")
    with pytest.raises(InsightRequestError) as err:
        run(service, profiles=["bravo"])
    assert err.value.status_code == 403
    with pytest.raises(InsightRequestError) as err:
        run(service)
    assert err.value.status_code == 503
    path.unlink()
    pin.unlink()
    monkeypatch.delenv("SPYBOXD_REVIEWED_WRAPPED_YEARS")
    with pytest.raises(InsightRequestError) as err:
        run(service)
    assert err.value.status_code == 503
