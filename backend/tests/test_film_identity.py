from dataclasses import replace
import json
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import pytest
import requests
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from database.models import Base, Movie, MovieEnrichment, MovieWatchProvider
from services.film_identity import (
    MAX_FILM_PAGE_BYTES,
    FilmLink,
    fetch_link,
    film_url,
    read_link,
    verify_link,
)
from services.provider_http import ProviderResponseTooLarge
from services.tmdb_client import TMDBClient, TMDBError, TMDBNotFoundError, select_best_movie_match
from services.tmdb_enrichment import (
    CatalogueReviewRequired, EnrichmentCandidate, _persist_prepared, _prepare_candidate,
    _select_candidates, enrich_movies,
)

PAGE = """
<meta property="og:url" content="https://letterboxd.com/film/the-stairs/">
<body data-type="film" data-tmdb-type="movie" data-tmdb-id="">
<script>data.viewingable.uid = 'film:12345';</script>
<a data-track-action="TMDB" href="https://www.themoviedb.org/tv/84/">More</a>
<a data-track-action="IMDb" href="https://www.imdb.com/title/tt1000001/maindetails">IMDb</a>
<a href="https://www.themoviedb.org/movie/83/">Other title</a>
<p class="text-footer">147&nbsp;mins More</p></body>
"""
LINK = FilmLink("the-stairs", "12345", "tv", 84, "tt1000001", 147)
CANDIDATE = EnrichmentCandidate(1, "The Stairs", 2021, 84, True, True,
                                "the-stairs", "12345", imdb_id="tt1000002")
NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


class FakeProviderResponse:
    def __init__(self, body="", *, redirect=None, status=200, headers=None):
        self._body = body.encode("utf-8")
        self.status_code = status
        self.headers = dict(headers or {})
        if redirect is not None:
            self.headers["Location"] = redirect
        self.is_redirect = redirect is not None
        self.encoding = "utf-8"
        self.closed = False

    def iter_content(self, chunk_size):
        for offset in range(0, len(self._body), chunk_size):
            yield self._body[offset : offset + chunk_size]

    def raise_for_status(self):
        if self.status_code >= 400:
            error = requests.HTTPError(f"HTTP {self.status_code}")
            error.response = self
            raise error

    def close(self):
        self.closed = True


def test_main_identity_not_other_titles_or_slug_reuse():
    assert read_link(PAGE) == LINK
    session = Mock()
    session.get.side_effect = [
        FakeProviderResponse(PAGE.replace("film:12345", "film:12346")),
        FakeProviderResponse(redirect="/film/the-stairs/"),
        FakeProviderResponse(PAGE),
    ]
    assert verify_link(session, "the-old-stairs", "12345") == LINK
    assert session.get.call_args_list[1].args[0] == film_url("film:12345")
    session.get.side_effect = [FakeProviderResponse(redirect="https://example.org/film/test/")]
    with pytest.raises(ValueError):
        fetch_link(session, "test")
    for value in ("../profiles", "film:0", "//example.org", "title?key=123"):
        with pytest.raises(ValueError):
            film_url(value)
    with pytest.raises(ValueError):
        read_link(PAGE.replace('data-tmdb-id=""', 'data-tmdb-id="84"'))
    with pytest.raises(ValueError):
        read_link(PAGE.replace("data.viewingable.uid", "other"))


def test_numeric_permalinks_are_tied_to_the_main_film_id():
    page = PAGE.replace("/film/the-stairs/", "/film/film:12345/")
    expected = replace(LINK, slug="film:12345")
    assert read_link(page) == expected
    with pytest.raises(ValueError, match="numeric"):
        read_link(page.replace("/film/film:12345/", "/film/film:999/"))
    session = Mock()
    session.get.side_effect = [
        FakeProviderResponse(redirect="/film/film:12345/"),
        FakeProviderResponse(page),
    ]
    assert verify_link(session, "the-stairs", "12345") == expected


def test_film_page_rejects_oversized_stream_and_closes_response():
    response = FakeProviderResponse(
        PAGE,
        headers={"Content-Length": str(MAX_FILM_PAGE_BYTES + 1)},
    )
    session = Mock()
    session.get.return_value = response

    with pytest.raises(ProviderResponseTooLarge):
        fetch_link(session, "the-stairs")

    assert response.closed
    assert session.get.call_args.kwargs["stream"] is True


def test_namesakes_not_resolved_by_popularity_or_wider_search():
    films = [dict(id=i, title="The Stairs", release_date="2021-01-01", popularity=i) for i in [1, 100]]
    assert select_best_movie_match(films, title="The Stairs", release_year=2021) is None
    client = TMDBClient(api_key="local-test")
    client.search_movies = Mock(side_effect=[films, films[:1]])
    assert client.find_movie("The Stairs", release_year=2021) is None
    candidate = replace(CANDIDATE, tmdb_id=None)
    assert _prepare_candidate(client, candidate, language="en") is None
    assert client.search_movies.call_count == 2


def test_verified_tv_replacement_clears_old_metadata_and_keeps_stable_key(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    event.listen(engine, "connect", lambda conn, _: conn.create_function("char_length", 1, len))
    Base.metadata.create_all(engine, tables=[m.__table__ for m in (Movie, MovieEnrichment, MovieWatchProvider)])
    client = Mock()
    client.get_tv_details.return_value = dict(id=84, external_ids={"imdb_id": LINK.imdb_id},
        origin_country=["GB"], original_name="The Stairs", first_air_date="2021-09-11",
        runtime=42, keywords={"results": [{"name": "steps"}]})
    client.get_tv_watch_providers.return_value = {"id": 84, "results": {}}
    with Session(engine) as db:
        db.add_all([Movie(id=1, title=CANDIDATE.title, normalized_title="the stairs", canonical_key="key",
                          letterboxd_id="12345", letterboxd_slug=LINK.slug, tmdb_id=84, imdb_id=CANDIDATE.imdb_id,
                          poster_url="https://image.tmdb.org/t/p/w500/wrong.jpg"),
                    MovieEnrichment(movie_id=1, raw_payload={"legacy": True}, runtime_minutes=55),
                    MovieWatchProvider(id=8, movie_id=1, region="US", provider_id=1, provider_name="Example",
                                       provider_type="buy")])
        db.flush()
        prepared = _prepare_candidate(client, CANDIDATE, language="en", link=LINK)
        kwargs = dict(region="DE", fetched_at=NOW, expires_at=NOW + timedelta(days=1))
        with pytest.raises(ValueError, match="replacement"):
            _persist_prepared(db, replace(prepared, link=None), **kwargs)
        _persist_prepared(db, prepared, **kwargs)
        with pytest.raises(ValueError, match="changed"):
            _persist_prepared(db, prepared, **kwargs)
        movie = db.get(Movie, 1)
        assert movie.tmdb_tv_id == 84 and movie.tmdb_id is None and movie.imdb_id == LINK.imdb_id
        assert movie.letterboxd_id == "12345" and movie.poster_url is None
        assert db.query(MovieWatchProvider).count() == 0
        meta = db.get(MovieEnrichment, 1)
        assert meta.runtime_minutes == 147 and meta.origin_countries == ["GB"]
        assert meta.keywords == [{"name": "steps"}] and "legacy" not in meta.raw_payload
        candidate, = _select_candidates(db, region="DE", now=NOW, refresh=True,
                                          limit=None, movie_ids=None, language="en")
        assert candidate.tv_id == 84 and candidate.proof == LINK
        refreshed = _prepare_candidate(client, candidate, language="en")
        client.get_movie_details.assert_not_called()
        with pytest.raises(ValueError, match="keywords"), db.begin_nested():
            _persist_prepared(db, replace(refreshed, details={**refreshed.details, "keywords": {}}), **kwargs)
        assert meta.keywords == [{"name": "steps"}]
        assert meta.raw_payload["details"]["keywords"]["results"] == meta.keywords
        _persist_prepared(db, refreshed, **kwargs)
        from services.catalogue_checkpoint import film_record
        from services.wrapped import _films
        checked = film_record(_films(db, [1])[1])
        # A synopsis can change the editorial decision without altering a
        # single keyword. Roll it back before the new text becomes visible.
        with pytest.raises(CatalogueReviewRequired, match="review required: pair_basis"), db.begin_nested():
            _persist_prepared(db, replace(refreshed, details={**refreshed.details, "overview": "A new plot."}),
                              checkpoint={**checked, "pairings": "approved"}, **kwargs)
        assert not meta.overview
        extra = {**refreshed.details, "keywords": {"results": [{"name": "steps"}, {"name": "sea"}]}}
        with pytest.raises(CatalogueReviewRequired, match="review required: themes") as pending, db.begin_nested():
            _persist_prepared(db, replace(refreshed, details=extra), checkpoint=checked, **kwargs)
        assert meta.keywords == [{"name": "steps"}]
        with db.begin_nested():
            _persist_prepared(db, refreshed, checkpoint=checked, **kwargs)
        assert film_record(_films(db, [1])[1]) == checked
        review = pending.value.review
        key = review["review_key"]
        assert review["changes"]["themes"]["proposed"][0] == ["sea", "steps"]
        db.commit()
        monkeypatch.setattr("services.tmdb_enrichment.refresh_checkpoint", lambda: {"1": checked})
        options = dict(region="DE", movie_ids=[1], refresh=True)
        client.get_tv_details.return_value = extra
        stats = enrich_movies(db, client, **options)
        assert stats.failed == 1 and stats.enriched == 0
        assert json.loads(json.dumps(stats.to_dict()))["catalogue_reviews"] == [review]
        assert meta.keywords == [{"name": "steps"}]
        client.get_tv_details.return_value = {
            **extra, "keywords": {"results": [{"name": "steps"}, {"name": "ocean"}]},
        }
        stats = enrich_movies(db, client, reviewed_change=key, **options)
        assert stats.failed == 1 and stats.catalogue_reviews[0]["review_key"] != key
        assert meta.keywords == [{"name": "steps"}]
        client.get_tv_details.return_value = extra
        stats = enrich_movies(db, client, reviewed_change=key, **options)
        assert stats.enriched == 1 and not stats.failed
        assert meta.keywords == extra["keywords"]["results"]
        assert film_record(_films(db, [1])[1]) != checked
        stats = enrich_movies(db, client, reviewed_change=key, **options)
        assert stats.failed == 1 and stats.enriched == 0
        with pytest.raises(ValueError, match="No matching movie"):
            enrich_movies(db, client, refresh=True, movie_ids=[999], reviewed_change=key)
    engine.dispose()


@pytest.mark.parametrize("ids,refresh,dry_run,key", [
    (None, True, False, "a" * 64), ([1, 2], True, False, "a" * 64),
    ([1], True, True, "a" * 64), ([1], False, False, "a" * 64), ([1], True, False, "bogus"),
])
def test_no_blanket_review(ids, refresh, dry_run, key):
    with pytest.raises(ValueError, match="review key"):
        enrich_movies(Mock(), Mock(), region="DE", movie_ids=ids, refresh=refresh,
                      dry_run=dry_run, reviewed_change=key)


@pytest.mark.parametrize("change", [
    {"runtime": 0}, {"runtime": 120}, {"original_language": "en"}, {"genres": []},
    {"origin_country": ["FR"]}, {"production_countries": []}, {"credits": {"cast": [{}]}},
    {"keywords": {"keywords": [{"name": "daytime"}]}},
])
def test_refresh_does_not_replace_good_metadata_with_partial_or_conflicting_payloads(change):
    from services.tmdb_enrichment import _guard_catalogue_refresh, build_enrichment_values

    row = dict(runtime=90, original_language="fr", genres=[{"name": "Drama"}],
               origin_country=["FR", "CA"], production_countries=[{"iso_3166_1": "FR"}],
               credits={"cast": [{"name": "Example"}]}, keywords={"keywords": [{"name": "night"}]})
    previous = MovieEnrichment(**build_enrichment_values(row))
    expanded = {**row, "origin_country": ["CA", "FR"], "keywords": {"keywords": ["Night", "island"]}}
    _guard_catalogue_refresh(previous, build_enrichment_values(expanded))
    with pytest.raises(ValueError, match="Catalogue review required"):
        _guard_catalogue_refresh(previous, build_enrichment_values({**row, **change}))


def test_movie_id_disappears_only_exact_episode_accepted():
    client = Mock()
    client.get_movie_details.side_effect = TMDBNotFoundError("gone")
    episode = dict(id=555, show_id=84, name="The Stairs", air_date="2021-08-01",
                   season_number=0, episode_number=2)
    client.find_imdb.return_value = {"tv_episode_results": [episode]}
    client.get_episode_details.return_value = dict(**episode, external_ids={"imdb_id": LINK.imdb_id})
    kwargs = dict(language="en", link=replace(LINK, media_type="movie"))
    prepared = _prepare_candidate(client, CANDIDATE, **kwargs)
    assert prepared.media_type == "episode" and prepared.tmdb_id == 555
    assert prepared.providers is None
    client.get_tv_details.assert_not_called()
    client.get_movie_watch_providers.assert_not_called()
    for bad in ({"air_date": "2022-01-01"}, {"name": "Stair"}, {"episode_number": 3}):
        client.find_imdb.return_value = {"tv_episode_results": [{**episode, **bad}]}
        with pytest.raises(TMDBError):
            _prepare_candidate(client, CANDIDATE, **kwargs)
    client.find_imdb.return_value = {"tv_episode_results": [episode], "movie_results": [{"id": 100}]}
    with pytest.raises(TMDBError, match="Ambiguous"):
        _prepare_candidate(client, CANDIDATE, **kwargs)


def test_disagreement_is_not_overwritten():
    client = Mock()
    client.get_tv_details.return_value = dict(id=84, external_ids={"imdb_id": "tt1111111"})
    with pytest.raises(TMDBError, match="Inconsistent"):
        _prepare_candidate(client, CANDIDATE, language="en", link=LINK)
    with pytest.raises(TMDBError, match="conflicting"):
        _prepare_candidate(client, CANDIDATE, language="en", link=replace(LINK, letterboxd_id="98"))
    with pytest.raises(TMDBError, match="proof"):
        _prepare_candidate(client, replace(CANDIDATE, proof=LINK), language="en")
    client.get_tv_details.return_value = dict(id=84, imdb_id="tt1111111", external_ids={"imdb_id": LINK.imdb_id})
    with pytest.raises(TMDBError, match="Inconsistent"):
        _prepare_candidate(client, CANDIDATE, language="en", link=LINK)
    client.get_tv_details.return_value = dict(id=84, external_ids={"imdb_id": "tt1111111"})
    with pytest.raises(TMDBError, match="Inconsistent"):
        _prepare_candidate(client, CANDIDATE, language="en", link=replace(LINK, imdb_id=None))


def test_retired_provider_ids_do_not_retry_endlessly_or_trigger_title_search():
    client = Mock()
    client.get_movie_details.side_effect = TMDBNotFoundError("gone")
    client.find_imdb.return_value = {"tv_episode_results": [], "movie_results": []}
    for imdb in (None, LINK.imdb_id):
        link = replace(LINK, media_type="movie", imdb_id=imdb)
        assert _prepare_candidate(client, replace(CANDIDATE, tmdb_id=None), language="en", link=link) is None
    client.find_movie.assert_not_called()
    client.get_movie_watch_providers.assert_not_called()
    client.find_imdb.side_effect = TMDBError("temporary error")
    with pytest.raises(TMDBError, match="temporary"):
        _prepare_candidate(client, CANDIDATE, language="en", link=link)


def test_identity_change_invalidates_cached_misses_and_inflight_writes():
    from services.tmdb_enrichment import _persist_lookup_deferral, _tmdb_lookup_key

    args = ("The Stairs", 2021, "en")
    key = _tmdb_lookup_key(*args)
    for field in ("slug", "letterboxd_id", "imdb_id"):
        assert _tmdb_lookup_key(*args, **{field: "new"}) != key
    db = Mock()
    db.get.return_value = Movie(letterboxd_id="12346", letterboxd_slug=LINK.slug, imdb_id=CANDIDATE.imdb_id)
    assert not _persist_lookup_deferral(db, replace(CANDIDATE, tmdb_id=None), attempted_at=NOW,
                                        expires_at=NOW + timedelta(days=1), lookup_key=key)
    db.flush.assert_not_called()


def test_only_complete_regular_single_seasons_supply_a_runtime():
    from services.tmdb_enrichment import season_runtime

    details = dict(id=555, status="Ended", number_of_seasons=1, number_of_episodes=2,
                   seasons=[dict(season_number=1, episode_count=2, id=100)])
    episodes = [dict(id=i, show_id=555, season_number=1, episode_number=i, runtime=i * 10) for i in [1, 2]]
    season = dict(id=100, season_number=1, episodes=episodes)
    assert season_runtime(details, season) == dict(season_id=100, episode_minutes=[10, 20], total=30)
    for patch in ({"number_of_seasons": 2}, {"status": "Returning Series"}, {"id": 13}):
        assert season_runtime({**details, **patch}, season) is None
    for patch in ({"runtime": None}, {"runtime": 0}, {"episode_number": 1}, {"id": 1}, {"season_number": 0}):
        assert season_runtime(details, {**season, "episodes": [episodes[0], {**episodes[1], **patch}]}) is None
    assert season_runtime(details, {**season, "episodes": episodes[:1]}) is None


def test_first_rss_metadata_requires_same_public_link(monkeypatch):
    from services import tmdb_enrichment as service

    engine = create_engine("sqlite:///:memory:")
    event.listen(engine, "connect", lambda conn, _: conn.create_function("char_length", 1, len))
    Base.metadata.create_all(engine, tables=[m.__table__ for m in (Movie, MovieEnrichment, MovieWatchProvider)])
    client = Mock()
    client.get_movie_details.return_value = {"id": 84, "imdb_id": LINK.imdb_id}
    client.get_movie_watch_providers.return_value = {"id": 84, "results": {}}
    verify = Mock(return_value=LINK)  # Identical ID, wrong namespace.
    monkeypatch.setattr(service, "verify_link", verify)
    with Session(engine) as db:
        db.add(Movie(id=1, title=CANDIDATE.title, normalized_title="the stairs", canonical_key="key",
                     letterboxd_id="12345", tmdb_id=84, imdb_id=LINK.imdb_id))
        db.commit()
        selected, = _select_candidates(db, region="DE", now=NOW, refresh=False,
                                        limit=None, movie_ids=None, language="en")
        assert selected.verify_first_link
        for wrong in (None, LINK, replace(LINK, media_type="movie", tmdb_id=85),
                      replace(LINK, media_type="movie", imdb_id="tt1100001")):
            verify.return_value = wrong
            assert service.enrich_movies(db, client).failed == 1
            assert db.get(MovieEnrichment, 1) is None
            client.get_movie_details.assert_not_called()
        assert verify.call_args.args[1:] == ("film:12345", "12345")
        verify.return_value = replace(LINK, media_type="movie")
        assert service.enrich_movies(db, client).enriched == 1
        assert db.get(MovieEnrichment, 1).raw_payload["_spyboxd"]["film_link"]["letterboxd_id"] == "12345"
        verify.reset_mock()
        assert service.enrich_movies(db, client, refresh=True).enriched == 1
        verify.assert_not_called()
    engine.dispose()


def test_feed_only_slug_needs_an_active_diary_and_fresh_title_year_proof(monkeypatch):
    from database.models import ProfileFilm, WatchEvent, WatchlistItem
    from services import tmdb_enrichment as service

    page = PAGE.replace("<body", '<meta property="og:title" content="The Stairs (2021)"><body')
    link = read_link(page)
    assert (link.page_title, link.page_year) == ("The Stairs", 2021)
    fetch = Mock(return_value=link)
    monkeypatch.setattr(service, "fetch_link", fetch)
    client = Mock()
    client.get_tv_details.return_value = {"id": 84, "external_ids": {"imdb_id": LINK.imdb_id}}
    client.get_tv_watch_providers.return_value = {"id": 84, "results": {}}
    engine = create_engine("sqlite:///:memory:")
    event.listen(engine, "connect", lambda conn, _: conn.create_function("char_length", 1, len))
    tables = (Movie, MovieEnrichment, MovieWatchProvider, ProfileFilm, WatchEvent, WatchlistItem)
    Base.metadata.create_all(engine, tables=[m.__table__ for m in tables])
    with Session(engine) as db:
        movie = Movie(id=1, title=CANDIDATE.title, normalized_title="the stairs", canonical_key="slug:the-stairs",
                      letterboxd_slug=link.slug, release_year=2021)
        db.add(movie)
        db.commit()
        assert service.enrich_movies(db, client).selected == 0
        fetch.assert_not_called()
        db.add(ProfileFilm(id=1, movie_id=1, profile_id=1))
        db.commit()
        for bad in (LINK, replace(link, slug="another-slug"), replace(link, page_title="A Stair"),
                    replace(link, page_year=1991), replace(link, tmdb_id=None)):
            fetch.return_value = bad
            assert service.enrich_movies(db, client).failed == 1
            assert movie.letterboxd_id is movie.tmdb_id is movie.tmdb_tv_id is None
            client.get_tv_details.assert_not_called()
        fetch.return_value = link
        assert service.enrich_movies(db, client).enriched == 1
        assert movie.tmdb_tv_id == 84 and movie.tmdb_id is None
        assert movie.letterboxd_id == link.letterboxd_id
        assert movie.canonical_key == "letterboxd:" + link.letterboxd_id
        client.find_movie.assert_not_called()
        fetch.reset_mock()
        assert service.enrich_movies(db, client, refresh=True).enriched == 1
        fetch.assert_not_called()
    engine.dispose()
