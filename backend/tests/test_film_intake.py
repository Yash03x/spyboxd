"""Production constraints on a rollback-only PostgreSQL schema, public requests mocked."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import pytest
import requests
from sqlalchemy.orm import sessionmaker

from backend.tests.test_rss_incremental import (
    FakeResponse, FakeSession, HEAT_ITEM, _feed, _item, _seed_authoritative_baseline, postgres_rss,
)
from database.models import Movie, MovieEnrichment, Profile, WatchEvent
from services import film_intake as intake
from services.film_identity import FilmLink, read_link
from services.import_contracts import MovieIdentity
from services.movie_resolver import MovieResolver
from services.rss_incremental import poll_profile_feed
from services.tmdb_client import DEFAULT_API_BASE_URL
from services.tmdb_enrichment import enrich_movies
from services.wrapped import _films

NOW = datetime(2026, 8, 1, tzinfo=timezone.utc)
LINK = FilmLink("paper-night", "712345", "movie", 83, "tt8500001", 98,
                page_title="Paper Night", page_year=2026, directors=("Lee Grey",))


@pytest.fixture
def arrival(postgres_rss, monkeypatch):
    db = postgres_rss
    profile = _seed_authoritative_baseline(db)
    item = _item(guid="letterboxd-review-305", title="Paper Night", slug="paper-night",
                 watched_date="2026-07-26", published="Tue, 28 Jul 2026 04:51:43 +1200",
                 rewatch="Yes", rating=3.5)
    result = poll_profile_feed(db, profile, session=FakeSession(FakeResponse(_feed(HEAT_ITEM, item))), now=NOW)
    assert result["watch_events_created"] == 1
    movie = db.query(Movie).filter_by(title="Paper Night").one()
    assert movie.intake_status == "queued" and movie.tmdb_id is None
    assert db.get(Movie, 10).intake_status is None
    db.commit()

    client = Mock(base_url=DEFAULT_API_BASE_URL)
    client.get_movie_details.return_value = {
        "id": 83, "imdb_id": LINK.imdb_id, "release_date": "2026-04-03", "title": movie.title,
        "runtime": 98, "origin_country": ["IN"], "original_language": "te",
        "production_countries": [{"iso_3166_1": "GB"}, {"iso_3166_1": "IN"}],
        "genres": [{"name": "Drama"}], "credits": {"crew": [{"job": "Director", "name": "Lee Grey"}]},
        "keywords": {"keywords": [{"name": "ghost story"}, {"name": "ghosts"}, {"name": "ghost"}]},
    }
    client.get_movie_watch_providers.return_value = {"id": 83, "results": {}}
    client.find_movie.side_effect = AssertionError("Title search is not proof")
    monkeypatch.setenv("SPYBOXD_ENRICH_NEW_FILMS", "true")
    monkeypatch.setattr(intake, "refresh_checkpoint", lambda: {})
    monkeypatch.setattr(intake.TMDBClient, "from_env", Mock(return_value=client))
    monkeypatch.setattr(intake, "fetch_link", Mock(return_value=LINK))
    monkeypatch.setattr(intake, "verify_link", Mock(return_value=LINK))
    factory = sessionmaker(bind=db.get_bind(), autoflush=False, join_transaction_mode="create_savepoint")
    return db, movie.id, client, factory


def _run(arrival):
    db, mid, client, factory = arrival
    intake.run_intake(factory, stop=lambda: False)
    db.expire_all()
    client.find_movie.assert_not_called()
    return db.get(Movie, mid)


def _events(db):
    return db.query(WatchEvent.id, WatchEvent.movie_id, WatchEvent.watched_date, WatchEvent.rating,
                    WatchEvent.is_rewatch, WatchEvent.event_key).order_by(WatchEvent.id).all()


def test_worker_enriches_committed_rss_once_and_preserves_every_event(arrival, monkeypatch):
    db, mid, client, factory = arrival
    before = _events(db)
    movie = _run(arrival)
    assert movie.intake_status == "verified" and movie.intake_issues == []
    assert (movie.letterboxd_id, movie.tmdb_id, movie.imdb_id) == ("712345", 83, "tt8500001")
    assert db.get(MovieEnrichment, mid).raw_payload["_spyboxd"]["film_link"]["directors"] == ["Lee Grey"]
    assert intake.fetch_link.call_args.args[0] is not client.session
    film = _films(db, [mid])[mid]
    assert film["traits"]["origins"] == ["India"] and film["traits"]["coproductions"] == ["United Kingdom"]
    assert film["traits"]["microgenres"].count("Drama · ghost") == 1
    assert film["minutes"] == 98
    _run(arrival)
    client.get_movie_details.assert_called_once()
    assert _events(db) == before
    assert db.get(MovieEnrichment, 10) is None


@pytest.mark.parametrize("changes, issue", [
    ({"imdb_id": "tt1111111"}, "identity"),
    ({"id": 84}, "identity"),
    ({"title": "Another Night"}, "title"),
    ({"release_date": "2025-01-03"}, "year"),
    ({"credits": {"crew": [{"job": "Director", "name": "Somebody Else"}]}}, "director_conflict"),
    ({"runtime": 99}, "runtime_conflict"),
    ({"imdb_id": None, "credits": {}}, "corroboration"),
    ({"runtime": True}, "invalid_data"),
    ({"origin_country": ["ZZ"]}, "country_conflict"),
    ({"origin_country": ["US"]}, "country_conflict"),
    ({"keywords": {"keywords": [{"name": "Drama · writer"}]}}, "invalid_tags"),
])
def test_conflicting_title_or_credit_never_commits_partial_data(arrival, changes, issue):
    db, mid, client, _ = arrival
    before = _events(db)
    client.get_movie_details.return_value.update(changes)
    movie = _run(arrival)
    assert (movie.intake_status, movie.intake_issues) == ("review", [issue])
    assert not movie.letterboxd_id and not movie.tmdb_id and not movie.imdb_id
    assert db.get(MovieEnrichment, mid) is None
    assert _events(db) == before


def test_confirmed_identity_missing_fields_are_explicit(arrival):
    db, mid, client, _ = arrival
    client.get_movie_details.return_value.update(
        runtime=0, origin_country=[], original_language=None, credits={}, genres=[],
        keywords={"keywords": [{"name": "aftercreditsstinger"}]}, overview="A ghost returns.")
    movie = _run(arrival)
    assert movie.tmdb_id == 83 and movie.intake_status == "review"
    assert set(movie.intake_issues) == {
        "runtime", "origin", "language", "directors", "genres", "themes", "microgenres", "check_ghost"}
    traits = _films(db, [mid])[mid]["traits"]
    assert not traits["themes"] and not traits["microgenres"] and not traits["origins"]


def test_haunted_setting_requests_review_without_inventing_ghosts(arrival):
    db, mid, client, _ = arrival
    client.get_movie_details.return_value.update(keywords={"keywords": [{"name": "haunted house"}]})
    assert _run(arrival).intake_issues == ["check_ghost"]
    assert _films(db, [mid])[mid]["traits"]["themes"] == ["haunted house"]


def test_plot_text_does_not_invent_tags(arrival):
    db, mid, client, _ = arrival
    client.get_movie_details.return_value.update(
        keywords={"keywords": [{"name": "ghost writer"}]}, overview="The ghost writer went to a ghost town.")
    assert _run(arrival).intake_issues == []
    assert _films(db, [mid])[mid]["traits"]["themes"] == ["ghost writer"]


def test_no_source_does_not_search_and_full_import_can_repair_identity(arrival):
    db, mid, client, _ = arrival
    movie = db.get(Movie, mid)
    movie.letterboxd_slug = None
    db.commit()
    assert _run(arrival).intake_issues == ["source_missing"]
    intake.fetch_link.assert_not_called()
    client.get_movie_details.assert_not_called()
    assert not enrich_movies(db, client, movie_ids=[mid]).selected
    MovieResolver(db, movie.last_seen_profile_sync_id).resolve(MovieIdentity(
        movie.title, movie.release_year, letterboxd_id=LINK.letterboxd_id, letterboxd_slug=LINK.slug))
    db.commit()
    assert _run(arrival).intake_status == "verified"
    intake.verify_link.assert_called_once()


def test_expired_lease_and_changed_identity_fence_writes(arrival):
    db, mid, client, factory = arrival
    now = datetime.now(timezone.utc)
    with factory() as conn:
        old = intake._claim(conn, now)
        assert not intake._claim(conn, now)
        new = intake._claim(conn, now + timedelta(minutes=6))
        assert old[1] < new[1]
    assert intake._process(factory, client, old)[0] == "superseded"
    db.get(Movie, mid).letterboxd_slug = "renamed"
    db.commit()
    assert intake._process(factory, client, new)[0] == "queued"
    db.expire_all()
    assert db.get(MovieEnrichment, mid) is None
    intake.fetch_link.return_value = replace(LINK, slug="renamed")
    assert _run(arrival).intake_status == "verified"


def test_conflicting_owner_rolls_back_both_slug_promotion_and_details(arrival):
    db, mid, client, _ = arrival
    db.get(Movie, 10).tmdb_id = 83
    db.commit()
    m = _run(arrival)
    assert m.intake_issues == ["duplicate"]
    assert db.get(Movie, 10).tmdb_id == 83 and m.letterboxd_id is None and not m.tmdb_id
    assert db.get(MovieEnrichment, mid) is None


@pytest.mark.parametrize("error", [intake.ProviderResponseTooLarge, intake.TMDBResponseTooLarge])
def test_oversized_resource_needs_review_without_provider_pause(arrival, monkeypatch, error):
    db, mid, client, factory = arrival
    before = _events(db)
    monkeypatch.setattr(intake, "_lookup", Mock(side_effect=error("too large")))
    with factory() as claim_db:
        claim = intake._claim(claim_db, datetime.now(timezone.utc))
    assert intake._process(factory, client, claim) == ("review", False)
    db.expire_all()
    assert db.get(Movie, mid).intake_issues == ["invalid_data"]
    assert db.get(MovieEnrichment, mid) is None
    assert _events(db) == before


def test_rate_limit_backoff_no_secrets_no_storm(arrival, caplog):
    db, mid, client, factory = arrival
    response = requests.Response()
    response.status_code = 429
    response.headers["Retry-After"] = "7200"
    intake.fetch_link.side_effect = requests.HTTPError("sensitive provider message", response=response)
    m = _run(arrival)
    assert m.intake_status == "retry" and m.intake_issues == ["paused"]
    assert m.intake_next_at - m.intake_checked_at >= timedelta(hours=2)
    assert not db.get(MovieEnrichment, mid)
    assert "sensitive provider message" not in caplog.text
    _run(arrival)
    intake.fetch_link.assert_called_once()
    m.intake_next_at = NOW
    m.intake_attempts = intake.MAX_ATTEMPTS - 1
    db.commit()
    assert _run(arrival).intake_status == "review"
    client.get_movie_details.assert_not_called()


def test_no_auto_refresh_of_checkpoint_or_historical_records(arrival, monkeypatch):
    db, mid, client, _ = arrival
    monkeypatch.setattr(intake, "refresh_checkpoint", lambda: {str(mid): {"identity": "historical"}})
    assert _run(arrival).intake_issues == ["protected"]
    assert db.get(MovieEnrichment, mid) is None
    assert db.get(Movie, 10).intake_status is None


def test_disabled_and_inactive_profiles_do_not_call_sources(arrival, monkeypatch):
    db, mid, client, _ = arrival
    monkeypatch.delenv("SPYBOXD_ENRICH_NEW_FILMS")
    assert _run(arrival).intake_status == "queued"
    monkeypatch.setenv("SPYBOXD_ENRICH_NEW_FILMS", "true")
    db.get(Profile, 1).is_active = False
    db.commit()
    assert _run(arrival).intake_status == "queued"
    intake.fetch_link.assert_not_called()
    client.get_movie_details.assert_not_called()


def test_manual_job_cannot_silently_change_a_new_films_themes(arrival):
    db, mid, client, _ = arrival
    assert _run(arrival).intake_status == "verified"
    client.get_movie_details.return_value["keywords"]["keywords"].append({"name": "new evidence"})
    stats = enrich_movies(db, client, movie_ids=[mid], refresh=True)
    assert stats.failed == 1 and len(stats.catalogue_reviews) == 1
    assert "new evidence" not in _films(db, [mid])[mid]["traits"]["themes"]
    result = enrich_movies(db, client, movie_ids=[mid], refresh=True,
                           reviewed_change=stats.catalogue_reviews[0]["review_key"])
    assert result.enriched == 1
    assert "new evidence" in _films(db, [mid])[mid]["traits"]["themes"]


def test_director_only_from_the_primary_film():
    page = """
        <meta property="og:url" content="https://letterboxd.com/film/paper-night/">
        <meta property="og:title" content="Paper Night (2026)">
        <body data-type="film" data-tmdb-type="movie" data-tmdb-id="83">
        <script>data.viewingable.uid = 'film:712345';</script>
        <script type="application/ld+json">/* <![CDATA[ */
        {"@type":"Movie","name":"Paper Night","director":[{"@type":"Person","name":"Lee Grey"}]}
        /* ]]> */</script></body>"""
    assert read_link(page).directors == ("Lee Grey",)
    assert not read_link(page.replace('"Paper Night"', '"Different Film"')).directors
    assert not read_link(page.replace('"Movie"', '"ItemList"')).directors


def test_review_api_auth_scope_retry_and_proof(arrival, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from api.routes import library
    import auth

    db, mid, client, _ = arrival
    app = FastAPI()
    app.include_router(library.router)
    app.dependency_overrides[library.get_db] = lambda: db
    web = TestClient(app)
    url = "/api/data-health/film-intake"
    retry = f"{url}/{mid}/retry"
    assert web.get(url).status_code == 401
    assert web.post(retry).status_code == 401
    monkeypatch.setattr(auth, "get_current_user", lambda _: auth.ClerkUser("reader", "session"))
    assert web.get(url).status_code == web.post(retry).status_code == 403
    monkeypatch.setattr(auth, "get_current_user", lambda _: auth.ClerkUser("owner", "session", is_admin=True))
    db.add(Profile(id=2, username="different", is_active=True, scraping_status="completed"))
    db.commit()
    params = {"profiles": "viewer"}
    assert web.get(url, params=params).json()["counts"] == {"review": 0, "verified": 0, "pending": 1}
    client.get_movie_details.return_value["id"] = 84
    assert _run(arrival).intake_status == "review"
    for other in ({"profiles": "different"}, {}, {"profiles": "untracked"}):
        assert web.get(url, params=other).json()["films"] == []
        assert web.post(retry, params=other).status_code == 404
    response = web.get(url, params=params)
    assert response.headers["cache-control"] == "private, no-store"
    row = response.json()["films"][0]
    assert row["can_retry"] and row["metadata"] is None and row["issues"] == ["identity"]
    assert row["source"] == "https://letterboxd.com/film/paper-night/"
    assert web.post(retry, params=params).status_code == 202
    assert web.post(retry, params=params).status_code == 404
    client.get_movie_details.return_value["id"] = 83
    assert _run(arrival).intake_status == "verified"
    row = web.get(url, params=params).json()["films"][0]
    assert not row["can_retry"] and row["metadata"]["origins"] == ["India"]
    assert row["metadata"]["tmdb_url"] == "https://www.themoviedb.org/movie/83"
    assert web.get(url, params={**params, "state": "review"}).json()["films"] == []
    assert web.post(retry, params=params).status_code == 404


def test_per_film_registration_rolls_back_with_import(postgres_rss):
    db = postgres_rss
    profile = _seed_authoritative_baseline(db)
    db.commit()
    resolver = MovieResolver(db, profile.last_profile_sync_id)
    title = MovieIdentity("A Fictional Premiere", 2026, letterboxd_id="3123")
    created = resolver.resolve(title)
    assert created.intake_status == "queued" and resolver.resolve(title).id == created.id
    db.rollback()
    assert db.query(Movie.id).filter_by(letterboxd_id="3123").first() is None


def test_bad_configuration_does_not_consume_a_claim(arrival):
    db, mid, client, _ = arrival
    client.base_url = "https://example.test/3"
    assert intake.configuration() == "provider"
    assert _run(arrival).intake_status == "queued"
    intake.fetch_link.assert_not_called()


def test_old_pending_titles_without_active_holdings_are_not_sent_to_providers(arrival):
    from database.models import ProfileFilm, Review
    db, mid, client, _ = arrival
    for model, column in ((WatchEvent, WatchEvent.superseded_at), (ProfileFilm, ProfileFilm.removed_at),
                          (Review, Review.removed_at)):
        db.query(model).filter(model.movie_id == mid).update({column: NOW})
    db.commit()
    assert _run(arrival).intake_status == "queued"
    intake.fetch_link.assert_not_called()
