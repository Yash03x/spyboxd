"""Films, Tonight and Data: what these panels are allowed to claim.

The recurring theme is the difference between a zero and an absence. A runtime
band nobody queued has no ratio, not a ratio of zero. A surface that was never
read is not a surface that came back empty. A profile whose header was never
fetched does not have zero films. Each of those is a sentence in the product's
copy, and each is pinned below.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from itertools import count
from typing import Optional

import pytest
from sqlalchemy import BigInteger, Integer, create_engine, event
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from database.models import (
    LostEntry,
    Movie,
    MovieEnrichment,
    MovieList,
    MovieListItem,
    MovieWatchProvider,
    AppUser,
    Profile,
    ProfileAccessRequest,
    ProfileFeedState,
    ProfileFilm,
    ProfileSync,
    Rating,
    Review,
    SyncDataset,
    WatchEvent,
    WatchlistItem,
)
from services.data_health import (
    INCREMENTAL_SOURCE_KIND,
    IMPORTER_VERSION,
    SURFACE_ORDER,
    build_counts,
    build_feeds,
    build_importers,
    build_ledger,
    build_lost_list_films,
    build_request_latency,
    build_watch_event_freshness,
)
from services.first_watches import build_shared_firsts
from services.films import (
    build_atlas,
    build_collections,
    build_filmographies,
    build_keywords,
    build_liked_vs_rated,
    build_match_rate,
    build_metadata_gaps,
    build_queue_age,
    build_runtime,
)
from services.tonight import (
    build_availability,
    build_blind_spot_favourites,
    build_list_cadence,
    build_list_only_films,
)


@compiles(BigInteger, "sqlite")
def _compile_big_integer_as_sqlite_integer(_type, _compiler, **_kwargs):
    return Integer().compile(dialect=_compiler.dialect)


TABLES = (
    AppUser.__table__,
    Profile.__table__,
    ProfileAccessRequest.__table__,
    ProfileSync.__table__,
    SyncDataset.__table__,
    ProfileFeedState.__table__,
    Movie.__table__,
    MovieEnrichment.__table__,
    MovieWatchProvider.__table__,
    ProfileFilm.__table__,
    Rating.__table__,
    WatchEvent.__table__,
    WatchlistItem.__table__,
    MovieList.__table__,
    MovieListItem.__table__,
    LostEntry.__table__,
    Review.__table__,
)


@pytest.fixture()
def database() -> Session:
    engine = create_engine(
        "sqlite:///:memory:",
        future=True,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    # `movie_watch_providers` pins its region to two characters with a
    # `char_length` check. SQLite has no such function, so the CHECK would fail
    # at insert rather than at create -- register it instead of dropping the
    # constraint, so the test exercises the same guard production does.
    @event.listens_for(engine, "connect")
    def _register_char_length(connection, _record):  # noqa: ANN001
        connection.create_function("char_length", 1, lambda value: len(value or ""))

    for table in TABLES:
        table.create(engine, checkfirst=True)
    db = sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        yield db
    finally:
        db.close()
        engine.dispose()


_IDS = count(1)


def _profile(database: Session, username: str, **kwargs) -> Profile:
    profile = Profile(username=username, scraping_status="completed", is_active=True, **kwargs)
    database.add(profile)
    database.commit()
    return profile


def _movie(
    database: Session,
    title: str,
    *,
    runtime: Optional[int] = None,
    collection: Optional[str] = None,
    enrich: bool = True,
    crowd: Optional[float] = None,
    year: int = 2000,
) -> Movie:
    movie_id = next(_IDS)
    movie = Movie(
        id=movie_id,
        canonical_key=f"letterboxd:{title}-{movie_id}",
        title=title,
        normalized_title=title.casefold(),
        release_year=year,
        tmdb_id=movie_id if enrich else None,
        letterboxd_average_rating=crowd,
    )
    database.add(movie)
    if enrich:
        # TMDB's response is nested under `details`, and this fixture used to
        # put the collection at the top level instead. Both the fixture and the
        # service agreed on a shape production never stores, so the panel was
        # empty on real data while the test passed.
        payload = (
            {"details": {"belongs_to_collection": {"name": collection}}} if collection else {}
        )
        database.add(
            MovieEnrichment(movie_id=movie_id, runtime_minutes=runtime, raw_payload=payload)
        )
    database.commit()
    return movie


def _film(
    database: Session,
    profile: Profile,
    movie: Movie,
    *,
    rating: Optional[float] = None,
    liked: bool = False,
) -> None:
    database.add(
        ProfileFilm(
            profile_id=profile.id,
            movie_id=movie.id,
            rating=rating,
            is_liked=liked,
            tags=[],
            watch_count=1,
        )
    )
    database.commit()


def _film_first(
    database: Session, profile: Profile, movie: Movie, first: Optional[date]
) -> None:
    database.add(
        ProfileFilm(
            profile_id=profile.id,
            movie_id=movie.id,
            tags=[],
            watch_count=1,
            first_watched_date=first,
        )
    )
    database.commit()


def _queued(database: Session, profile: Profile, movie: Movie, added: Optional[date]) -> None:
    database.add(
        WatchlistItem(profile_id=profile.id, movie_id=movie.id, added_date=added)
    )
    database.commit()


def _sync(database: Session, profile: Profile, *, datasets: dict[str, int]) -> ProfileSync:
    sync = ProfileSync(
        profile_id=profile.id,
        source_kind="full_html_upload",
        source_fingerprint=f"fingerprint-{next(_IDS)}",
        importer_version="v5",
        status="completed",
        completed_at=datetime(2026, 8, 3, 8, tzinfo=timezone.utc),
        started_at=datetime(2026, 8, 3, 7, tzinfo=timezone.utc),
    )
    database.add(sync)
    database.commit()
    for name, rows in datasets.items():
        database.add(
            SyncDataset(
                profile_sync_id=sync.id,
                dataset_name=name,
                source_row_count=rows,
                imported_row_count=rows,
                is_authoritative=True,
            )
        )
    database.commit()
    return sync



def _fulfilled_request(
    database: Session, profile: Profile, *, waited: timedelta
) -> ProfileAccessRequest:
    """Somebody asked, and `waited` later the profile was available."""

    user = AppUser(clerk_user_id=f"user_{next(_IDS)}")
    database.add(user)
    database.commit()
    requested_at = datetime(2026, 8, 1, 9, tzinfo=timezone.utc)
    request = ProfileAccessRequest(
        user_id=user.id,
        requested_username=profile.username,
        normalized_username=profile.username.casefold(),
        status="fulfilled",
        fulfilled_profile_id=profile.id,
        requested_at=requested_at,
        resolved_at=requested_at + waited,
    )
    database.add(request)
    database.commit()
    return request


def test_a_runtime_band_nobody_queued_has_no_ratio(database: Session) -> None:
    """Null rather than infinity. Dividing by an empty queue would print a
    ratio that describes nothing, and printing zero would claim the opposite."""

    viewer = _profile(database, "viewer")
    _film(database, viewer, _movie(database, "Long", runtime=200))

    band = next(
        entry for entry in build_runtime(database, [viewer])["bands"] if entry["label"] == "over 150"
    )

    assert band["watched"] == 1
    assert band["queued"] == 0
    assert band["ratio"] is None


def test_metadata_coverage_distinguishes_one_unmatched_film_from_an_empty_library(database: Session) -> None:
    viewer = _profile(database, "viewer")
    assert "Nothing imported" in build_keywords(database, [viewer])["caveat"]
    _film(database, viewer, _movie(database, "Alone", enrich=False))
    assert "0 of 1 distinct film (0%)" in build_keywords(database, [viewer])["caveat"]


def test_a_single_film_is_not_a_series(database: Session) -> None:
    viewer = _profile(database, "viewer")
    _film(database, viewer, _movie(database, "Alone", collection="Lonely Collection"))
    for title in ("First", "Second"):
        _film(database, viewer, _movie(database, title, collection="Real Collection"))

    series = build_collections(database, [viewer])["series"]

    assert [entry["name"] for entry in series] == ["Real Collection"]
    assert series[0]["films"] == 2


def test_no_films_panel_ships_the_whole_tmdb_payload(database: Session) -> None:
    """`raw_payload` is the entire TMDB response, watch providers included.

    Selecting it as a column pulled tens of megabytes per request, and the five
    Films panels all fire on first paint, which was enough to stop the API
    answering anything at all. The one fragment anybody needs out of it is
    extracted by JSON path in the database, so the bare column must never
    appear in a SELECT again.
    """

    viewer = _profile(database, "viewer")
    for title in ("First", "Second"):
        _film(database, viewer, _movie(database, title, runtime=100, collection="Series"))

    statements: list[str] = []

    @event.listens_for(database.get_bind(), "before_cursor_execute")
    def _record(_conn, _cursor, statement, _params, _context, _executemany):
        statements.append(statement)

    for build in (
        build_keywords,
        build_runtime,
        build_atlas,
        build_collections,
        build_filmographies,
        build_metadata_gaps,
        build_match_rate,
        build_liked_vs_rated,
    ):
        build(database, [viewer])

    event.remove(database.get_bind(), "before_cursor_execute", _record)

    mentions = 0
    for statement in statements:
        for index in _offsets(statement, "movie_enrichments.raw_payload"):
            mentions += 1
            preceding = statement[:index]
            assert preceding.rstrip().endswith("JSON_EXTRACT("), (
                "raw_payload was selected whole rather than by path:\n" + statement
            )

    # Otherwise the loop above passes by never running, and stays passing after
    # somebody drops the column back into a SELECT under a different name.
    assert mentions, "no panel read raw_payload at all — this guard has stopped guarding"


def _offsets(haystack: str, needle: str):
    start = haystack.find(needle)
    while start != -1:
        yield start
        start = haystack.find(needle, start + 1)


def test_an_unrated_series_has_no_average(database: Session) -> None:
    viewer = _profile(database, "viewer")
    for title in ("One", "Two"):
        _film(database, viewer, _movie(database, title, collection="Unrated Collection"))

    assert build_collections(database, [viewer])["series"][0]["average_rating"] is None


def test_the_match_rate_states_the_ceiling_it_imposes(database: Session) -> None:
    viewer = _profile(database, "viewer")
    _film(database, viewer, _movie(database, "Enriched"))
    _film(database, viewer, _movie(database, "Bare", enrich=False))

    result = build_match_rate(database, [viewer])

    assert result["films"] == 2
    assert result["enriched"] == 1
    assert result["ratio"] == 0.5
    assert "it is their maximum" in result["caveat"]


def test_an_unrated_film_lands_in_neither_and_the_caveat_says_so(database: Session) -> None:
    """An unrated film has no score, so it cannot be told apart from a film
    rated low by this panel alone. Saying so is the difference between a
    quadrant and a claim."""

    viewer = _profile(database, "viewer")
    _film(database, viewer, _movie(database, "Unrated"))

    result = build_liked_vs_rated(database, [viewer])
    neither = next(quad for quad in result["quadrants"] if quad["tag"] == "NEITHER")

    assert neither["films"] == 1
    assert "an unrated film has no score" in result["caveat"].lower()


def test_queue_age_excludes_entries_with_no_added_date(database: Session) -> None:
    viewer = _profile(database, "viewer")
    _queued(database, viewer, _movie(database, "Dated"), date(2019, 3, 4))
    _queued(database, viewer, _movie(database, "Undated"), None)

    result = build_queue_age(database, [viewer])

    assert result["dated"] == 1
    assert result["total"] == 2
    assert [film["title"] for film in result["films"]] == ["Dated"]
    assert "excluded rather than guessed at" in result["caveat"]


def test_a_blind_spot_favourite_needs_exactly_one_holder(database: Session) -> None:
    left = _profile(database, "left")
    right = _profile(database, "right")
    solo = _movie(database, "Solo")
    shared = _movie(database, "Shared")

    _film(database, left, solo, rating=5.0)
    _film(database, left, shared, rating=5.0)
    _film(database, right, shared, rating=5.0)

    films = build_blind_spot_favourites(database, [left, right])["films"]

    assert [film["title"] for film in films] == ["Solo"]


def test_an_unrated_film_cannot_be_a_blind_spot_favourite(database: Session) -> None:
    left = _profile(database, "left")
    right = _profile(database, "right")
    _film(database, left, _movie(database, "Loved But Unrated"))

    assert build_blind_spot_favourites(database, [left, right])["count"] == 0


def test_list_only_films_need_more_than_one_list(database: Session) -> None:
    viewer = _profile(database, "viewer")
    once = _movie(database, "On One List")
    twice = _movie(database, "On Two Lists")

    for index, name in enumerate(("A", "B")):
        movie_list = MovieList(profile_id=viewer.id, name=name, is_public=True)
        database.add(movie_list)
        database.commit()
        database.add(MovieListItem(movie_list_id=movie_list.id, movie_id=twice.id, position=1))
        if index == 0:
            database.add(MovieListItem(movie_list_id=movie_list.id, movie_id=once.id, position=2))
        database.commit()

    films = build_list_only_films(database, [viewer])["films"]

    assert [film["title"] for film in films] == ["On Two Lists"]


def test_a_blind_spot_is_drawn_from_the_selection_s_own_public_lists(database: Session) -> None:
    """Three panels on this tab said "readable lists" and meant three things.

    Unscoped, this counted every list in the store: other people's, and the
    private ones an account export brings in. Both are now excluded, so the
    word means the same thing everywhere on the tab.
    """

    viewer = _profile(database, "viewer")
    stranger = _profile(database, "stranger")
    theirs = _movie(database, "On A Stranger's Lists")
    hidden = _movie(database, "On Private Lists")

    for index in range(2):
        outside = MovieList(profile_id=stranger.id, name=f"Stranger {index}", is_public=True)
        private = MovieList(profile_id=viewer.id, name=f"Private {index}", is_public=False)
        database.add_all([outside, private])
        database.commit()
        database.add(MovieListItem(movie_list_id=outside.id, movie_id=theirs.id, position=1))
        database.add(MovieListItem(movie_list_id=private.id, movie_id=hidden.id, position=1))
        database.commit()

    payload = build_list_only_films(database, [viewer])

    assert payload["films"] == []
    assert "own public lists" in payload["caveat"]


def test_a_profile_with_no_lists_is_named_rather_than_ranked_last(database: Session) -> None:
    viewer = _profile(database, "viewer")

    entry = build_list_cadence(database, [viewer])["profiles"][0]

    assert entry["lists"] == 0
    assert entry["read"] == "No lists observed"
    assert entry["last_edit_days"] is None


def test_list_cadence_uses_valid_source_edit_days_even_after_recent_imports(database: Session) -> None:
    now = datetime.now(timezone.utc)
    old = _profile(database, "old")
    missing = _profile(database, "missing")
    future = _profile(database, "future")
    database.add_all([
        MovieList(profile_id=old.id, name="Past", updated_date=now.date() - timedelta(days=390), updated_at=now),
        MovieList(profile_id=old.id, name="Bad date", updated_date=now.date() + timedelta(days=5), updated_at=now),
        MovieList(profile_id=old.id, name="Removed", updated_date=now.date(), removed_at=now),
        MovieList(profile_id=missing.id, name="No date", updated_at=now),
        MovieList(profile_id=future.id, name="Future", updated_date=now.date() + timedelta(days=5), updated_at=now),
    ])
    database.commit()
    cadence = build_list_cadence(database, [old, missing, future])
    entries = {row["username"]: row for row in cadence["profiles"]}
    assert entries["old"]["last_edit_days"] == 390
    assert entries["old"]["lists"] == 2
    for name in ("missing", "future"):
        assert entries[name]["last_edit_days"] is None
        assert entries[name]["read"] == "No valid edit date"


def test_availability_reports_staleness_and_claims_no_countdown(database: Session) -> None:
    viewer = _profile(database, "viewer")
    movie = _movie(database, "Streaming")
    _queued(database, viewer, movie, date(2025, 1, 1))
    database.add(
        MovieWatchProvider(
            movie_id=movie.id,
            region="IN",
            provider_id=8,
            provider_name="Netflix",
            provider_type="flatrate",
            fetched_at=datetime.now(timezone.utc) - timedelta(days=30),
        )
    )
    database.commit()

    result = build_availability(database, [viewer], region="IN")

    assert result["films"][0]["providers"] == ["Netflix"]
    stale = next(entry for entry in result["regions"] if entry["region"] == "IN")
    assert stale["stale"] is True
    # The whole point of the panel: no expiry is claimed anywhere.
    assert "days left" in result["caveat"]
    assert "invented rather than read" in result["caveat"]


def test_a_region_never_fetched_is_not_a_region_that_carries_nothing(database: Session) -> None:
    """The shortlist read "Nothing queued is carried in IN".

    Only DE had ever been fetched. Reporting a region we have never read as one
    that carries none of the queue is the single thing this section is not
    allowed to do, and the freshness panel beside it already said as much.
    """

    viewer = _profile(database, "viewer")
    movie = _movie(database, "Streaming")
    _queued(database, viewer, movie, date(2025, 1, 1))
    database.add(
        MovieWatchProvider(
            movie_id=movie.id,
            region="DE",
            provider_id=8,
            provider_name="Netflix",
            provider_type="flatrate",
            fetched_at=datetime.now(timezone.utc),
        )
    )
    database.commit()

    result = build_availability(database, [viewer], region="IN")

    assert result["films"] == []
    assert result["region_read"] is False
    assert "never been read" in result["caveat"]
    assert "DE" in result["caveat"]

    read = build_availability(database, [viewer], region="DE")
    assert read["region_read"] is True
    assert "never been read" not in read["caveat"]


def test_worldwide_availability_reads_cached_countries_not_only_materialized_rows(database: Session) -> None:
    viewer = _profile(database, "viewer")
    movie = _movie(database, "Cached worldwide offer")
    _queued(database, viewer, movie, date(2025, 1, 1))
    enrichment = database.get(MovieEnrichment, movie.id)
    enrichment.fetched_at = datetime.now(timezone.utc)
    enrichment.raw_payload = {"_spyboxd": {"provider_payload_fetched_at": datetime.now(timezone.utc).isoformat()}, "watch_providers": {"results": {
            "DE": {"flatrate": [{"provider_id": 8, "provider_name": "Netflix"}]},
            "IN": {"flatrate": [{"provider_id": 9, "provider_name": "Prime"}]},
            "GB": {},
        }}}
    database.commit()
    worldwide = build_availability(database, [viewer], region="ALL")
    assert worldwide["region_read"] is True
    assert worldwide["films"][0]["providers"] == ["Netflix", "Prime"]
    assert worldwide["films"][0]["provider_regions"] == ["DE", "IN"]
    assert build_availability(database, [viewer], region="IN")["films"][0]["providers"] == ["Prime"]
    empty = build_availability(database, [viewer], region="GB")
    assert empty["region_read"] is True
    assert empty["films"] == []
    assert build_availability(database, [viewer], region="FR")["region_read"] is False


def test_one_fresh_provider_cannot_hide_another_stale_offer(database: Session) -> None:
    viewer = _profile(database, "viewer")
    movie = _movie(database, "Mixed age offers")
    _queued(database, viewer, movie, date(2025, 1, 1))
    for provider_id, days in ((8, 30), (9, 1)):
        database.add(MovieWatchProvider(movie_id=movie.id, region="DE", provider_id=provider_id,
            provider_name=f"Provider {provider_id}", provider_type="flatrate",
            fetched_at=datetime.now(timezone.utc) - timedelta(days=days)))
    database.commit()
    result = build_availability(database, [viewer], region="DE")
    assert result["films"][0]["stale"] is True
    assert result["regions"][0]["stale"] is True


def test_undated_cached_offers_are_known_but_not_presented_as_fresh(database: Session) -> None:
    viewer = _profile(database, "viewer")
    movie = _movie(database, "Undated offer")
    _queued(database, viewer, movie, date(2025, 1, 1))
    enrichment = database.get(MovieEnrichment, movie.id)
    enrichment.fetched_at = datetime.now(timezone.utc)
    enrichment.raw_payload = {"watch_providers": {"results": {
        "DE": {"flatrate": [{"provider_id": 8, "provider_name": "Netflix"}]},
    }}}
    database.commit()

    result = build_availability(database, [viewer], region="DE")
    assert result["region_read"] is True
    assert result["films"][0]["providers"] == ["Netflix"]
    assert result["films"][0]["checked_at"] is None
    assert result["regions"][0]["unknown"] is True
    assert result["regions"][0]["checked_at"] is None


def test_a_private_list_is_counted_for_its_owner_and_named_as_unshown(database: Session) -> None:
    """Curating is curating, but the other panels on the tab cannot see it.

    A bare list count here read as a flat contradiction of "Work through a
    list", which only ever shows public ones.
    """

    viewer = _profile(database, "viewer")
    database.add_all(
        [
            MovieList(profile_id=viewer.id, name="Shown", is_public=True),
            MovieList(profile_id=viewer.id, name="Hidden", is_public=False),
        ]
    )
    database.commit()

    payload = build_list_cadence(database, [viewer])
    entry = payload["profiles"][0]

    assert entry["lists"] == 2
    assert entry["public_lists"] == 1
    assert payload["private_lists"] == 1
    assert "appear in no other panel on this tab" in payload["caveat"]


def test_a_refresh_that_skips_a_surface_does_not_unread_it(database: Session) -> None:
    """The ledger said "Follows: never read" beside a rendered follow graph.

    Scoped to each profile's single latest sync, a surface an older run had
    read and a newer one did not touch fell out of the ledger entirely and was
    reported as never read.
    """

    viewer = _profile(database, "viewer")
    _sync(database, viewer, datasets={"following": 35})
    later = _sync(database, viewer, datasets={"films": 500})
    later.completed_at = datetime(2026, 8, 3, 12, tzinfo=timezone.utc)
    database.commit()

    surfaces = {row["dataset"]: row for row in build_ledger(database, [viewer])["surfaces"]}

    assert surfaces["films"]["rows"] == 500
    assert surfaces["following"]["rows"] == 35
    assert surfaces["following"]["result"] != "Never read for any selected profile"
    # A surface genuinely never read still says so.
    assert surfaces["comments"]["result"] == "Never read for any selected profile"


def test_every_ledger_surface_is_a_name_the_importer_actually_writes(
    database: Session,
) -> None:
    """The ledger asked for a dataset called "follows".

    The importer has only ever written "following" and "followers", so that row
    could report nothing but "never read" for the life of the product — beside
    a follow graph drawing 35 edges. A surface nobody can ever fill is worse
    than a missing row: it reads as a finding.
    """

    from services.ingestion import _upsert_sync_datasets  # noqa: PLC0415

    written = _upsert_sync_datasets.__code__.co_consts
    names = {value for const in written if isinstance(const, tuple) for value in const}

    for dataset, _label in SURFACE_ORDER:
        assert dataset in names, f"the ledger reads {dataset!r}, which no importer writes"


def test_a_header_never_read_holds_no_film_total_rather_than_zero(database: Session) -> None:
    """Data › Profiles showed "0" beside a profile's own 299 watches.

    The count came from the tracked-profile list, which does not cover every
    profile the panel renders, and a miss fell through to zero. It travels with
    the row now, and stays null when the profile header has never been read.
    """

    read = _profile(database, "read", reported_total_films=564)
    unread = _profile(database, "unread")

    payload = build_watch_event_freshness(database, [read, unread])
    by_name = {entry["username"]: entry for entry in payload["profiles"]}

    assert by_name["read"]["films_held"] == 564
    assert by_name["unread"]["films_held"] is None
    assert "holds no number rather than a zero" in payload["caveat"]


def test_a_surface_never_read_is_not_a_surface_that_came_back_empty(database: Session) -> None:
    viewer = _profile(database, "viewer")
    _sync(database, viewer, datasets={"films": 1_200})

    surfaces = {row["dataset"]: row for row in build_ledger(database, [viewer])["surfaces"]}

    assert surfaces["films"]["rows"] == 1_200
    assert surfaces["films"]["authoritative_profiles"] == 1
    assert surfaces["likes"]["result"] == "Never read for any selected profile"


def test_a_profile_with_no_stated_total_has_no_gap(database: Session) -> None:
    """Never read is not zero. A gap of 0 would claim we had checked."""

    read = _profile(database, "read", reported_total_films=10)
    unread = _profile(database, "unread")
    _film(database, read, _movie(database, "One"))

    entries = {entry["username"]: entry for entry in build_counts(database, [read, unread])["profiles"]}

    assert entries["read"]["gap"] == 9
    assert entries["unread"]["theirs"] is None
    assert entries["unread"]["gap"] is None


def test_a_backing_off_feed_reports_why(database: Session) -> None:
    viewer = _profile(database, "viewer")
    database.add(
        ProfileFeedState(
            profile_id=viewer.id,
            feed_url="https://letterboxd.com/viewer/rss/",
            consecutive_failures=4,
            last_http_status=429,
        )
    )
    database.commit()

    feed = build_feeds(database, [viewer])["feeds"][0]

    assert feed["tone"] == "bad"
    assert "429" in feed["why"]


@pytest.mark.parametrize("minutes_from_now,expected_tone,reason", [
    (-60, "warn", "Poll overdue"),
    (-1, "ok", "poll scheduled"),
    (20, "ok", "poll scheduled"),
    (None, "warn", "No next poll scheduled"),
])
def test_feed_health_does_not_call_a_stopped_schedule_healthy(database: Session, minutes_from_now, expected_tone, reason) -> None:
    viewer = _profile(database, "viewer")
    database.add(ProfileFeedState(
        profile_id=viewer.id,
        feed_url="https://letterboxd.com/viewer/rss/",
        consecutive_failures=0,
        next_poll_at=datetime.now(timezone.utc) + timedelta(minutes=minutes_from_now) if minutes_from_now is not None else None,
    ))
    database.commit()
    feed = build_feeds(database, [viewer])["feeds"][0]
    assert feed["tone"] == expected_tone
    assert reason in feed["why"]


def test_latency_refuses_to_estimate_without_a_fulfilled_request(database: Session) -> None:
    viewer = _profile(database, "viewer")

    result = build_request_latency(database, [viewer])

    assert result["median_seconds"] is None
    assert "a promise rather than a figure" in result["caveat"]


def test_a_deleted_list_keeps_the_films_and_the_order(database: Session) -> None:
    owner = _profile(database, "owner")
    movie = _movie(database, "Recovered")
    movie_list = MovieList(
        profile_id=owner.id,
        name="2023 ranked",
        removed_at=datetime(2026, 7, 1, tzinfo=timezone.utc),
    )
    database.add(movie_list)
    database.commit()
    database.add(MovieListItem(movie_list_id=movie_list.id, movie_id=movie.id, position=3))
    database.commit()

    films = build_lost_list_films(database, [owner])["films"]

    assert films[0]["title"] == "Recovered"
    assert films[0]["position"] == 3
    assert films[0]["list_name"] == "2023 ranked"


def test_queue_conversion_counts_the_selection_not_the_first_profile(
    database: Session,
) -> None:
    """The Taste map stats used to come from profiles[0]'s watchlist insights.

    Selection-wide: distinct queued films, and how many of those at least one
    selected profile has rated — the vouching the panel is about.
    """

    left = _profile(database, "left")
    right = _profile(database, "right")
    queued_only = _movie(database, "Queued Only")
    vouched = _movie(database, "Vouched For")

    _queued(database, left, queued_only, date(2026, 1, 1))
    _queued(database, left, vouched, date(2026, 1, 2))
    # The SECOND profile rated it — invisible to a profiles[0]-only count.
    _film(database, right, vouched, rating=4.5)

    payload = build_queue_age(database, [left, right])

    assert payload["distinct_queued"] == 2
    assert payload["rated_by_selection"] == 1


def test_shared_firsts_caveat_counts_distinct_films(database: Session) -> None:
    """A film shared-first by two pairs on two days is one qualifying film."""

    a = _profile(database, "a")
    b = _profile(database, "b")
    c = _profile(database, "c")
    d = _profile(database, "d")
    movie = _movie(database, "Twice First")
    _film_first(database, a, movie, date(2026, 1, 1))
    _film_first(database, b, movie, date(2026, 1, 1))
    _film_first(database, c, movie, date(2026, 2, 2))
    _film_first(database, d, movie, date(2026, 2, 2))

    payload = build_shared_firsts(database, [a, b, c, d])

    assert len(payload["shared_firsts"]) == 2
    assert "1 qualifying film in total" in payload["caveat"]


def _incremental_sync(
    database: Session, profile: Profile, *, datasets: dict[str, int], minutes_after: int = 60
) -> ProfileSync:
    """An RSS top-up: newest, sub-second, non-authoritative, own importer."""

    started = datetime(2026, 8, 3, 9, tzinfo=timezone.utc) + timedelta(minutes=minutes_after)
    sync = ProfileSync(
        profile_id=profile.id,
        source_kind=INCREMENTAL_SOURCE_KIND,
        source_fingerprint=f"fingerprint-{next(_IDS)}",
        importer_version="1",
        status="completed",
        started_at=started,
        completed_at=started,
    )
    database.add(sync)
    database.commit()
    for name, rows in datasets.items():
        database.add(
            SyncDataset(
                profile_sync_id=sync.id,
                dataset_name=name,
                source_row_count=rows,
                imported_row_count=rows,
                is_authoritative=False,
            )
        )
    database.commit()
    return sync


def test_a_feed_top_up_does_not_make_a_current_importer_look_old(
    database: Session,
) -> None:
    """The RSS top-up stamps its own importer version and runs every few
    minutes, so reading the newest sync of any kind flagged every healthy
    profile in the product as needing a full refresh it did not need."""

    viewer = _profile(database, "viewer")
    full = _sync(database, viewer, datasets={"films": 400})
    full.importer_version = IMPORTER_VERSION
    database.commit()
    _incremental_sync(database, viewer, datasets={"films": 3})

    entry = build_importers(database, [viewer])["profiles"][0]

    assert entry["importer_version"] == IMPORTER_VERSION
    assert entry["missing"] == "Up to date"


def test_latency_measures_the_wait_a_person_had_rather_than_the_import(
    database: Session,
) -> None:
    """A sync row times the ingestion of a bundle the runner already produced
    -- seconds, for work that waited days on a human. Timing those answered
    "a request takes 0s" beside a queue whose real answer is days."""

    viewer = _profile(database, "viewer")
    _sync(database, viewer, datasets={"films": 400})
    for offset in range(5):
        _incremental_sync(database, viewer, datasets={"films": 1}, minutes_after=offset)
    _fulfilled_request(database, viewer, waited=timedelta(days=2))

    result = build_request_latency(database, [viewer])

    assert result["runs"] == 1
    assert result["median_seconds"] == int(timedelta(days=2).total_seconds())
    assert "asking to available" in result["caveat"]


def test_a_top_up_never_stands_in_for_the_snapshot_beneath_it(
    database: Session,
) -> None:
    """Ranking the ledger purely by recency let a handful of RSS items
    represent a whole library, and reported the surfaces RSS touches as
    non-authoritative while the ones it skips told the truth."""

    viewer = _profile(database, "viewer")
    _sync(database, viewer, datasets={"films": 400, "lists": 12})
    _incremental_sync(database, viewer, datasets={"films": 3})

    surfaces = {row["dataset"]: row for row in build_ledger(database, [viewer])["surfaces"]}

    assert surfaces["films"]["rows"] == 400
    assert surfaces["films"]["authoritative_profiles"] == 1
    # The surface RSS never touches must be unaffected by the change.
    assert surfaces["lists"]["rows"] == 12


def test_a_surface_only_ever_topped_up_still_reports_what_it_has(
    database: Session,
) -> None:
    """Falling back to the incremental row matters: preferring authority must
    not turn a surface that was genuinely read into "never read"."""

    viewer = _profile(database, "viewer")
    _incremental_sync(database, viewer, datasets={"films": 3})

    surfaces = {row["dataset"]: row for row in build_ledger(database, [viewer])["surfaces"]}

    assert surfaces["films"]["rows"] == 3
    assert surfaces["films"]["authoritative_profiles"] == 0
    assert "none authoritative" in surfaces["films"]["result"]


def test_a_film_with_no_recorded_runtime_is_not_a_short_film(database: Session) -> None:
    """TMDB stores an unfilled runtime as 0, not as null. Counting those put
    every unmeasured film in the shortest band, so the panel reported a taste
    for films under 90 minutes that was really a gap in enrichment."""

    viewer = _profile(database, "viewer")
    _film(database, viewer, _movie(database, "Unmeasured", runtime=0))
    _film(database, viewer, _movie(database, "Genuinely Short", runtime=80))

    bands = {band["label"]: band for band in build_runtime(database, [viewer])["bands"]}

    assert bands["under 90"]["watched"] == 1


def test_queued_and_watched_are_the_same_unit(database: Session) -> None:
    """QUEUED counted watchlist rows while WATCHED counted distinct films, so
    one film four people had queued arrived as four and the ratio beside them
    divided one unit by another."""

    first = _profile(database, "first")
    second = _profile(database, "second")
    movie = _movie(database, "Everybody Queued It", runtime=100)
    _queued(database, first, movie, date(2026, 1, 1))
    _queued(database, second, movie, date(2026, 1, 2))

    bands = {band["label"]: band for band in build_runtime(database, [first, second])["bands"]}

    assert bands["90–110"]["queued"] == 1
