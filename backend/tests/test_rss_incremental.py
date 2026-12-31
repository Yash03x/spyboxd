from __future__ import annotations

import hashlib
import os
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import BigInteger, create_engine, text
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker

from backend.database.models import (
    Base,
    Movie,
    LostEntry,
    MemberComment,
    MemberContentLike,
    MovieList,
    MovieListItem,
    Profile,
    ProfileDataChange,
    ProfileFeedState,
    ProfileFavoriteMovie,
    ProfileFilm,
    ProfileFollowEdge,
    ProfileSync,
    Rating,
    Review,
    SyncDataset,
    WatchEvent,
    WatchlistItem,
)
from backend.services.import_contracts import MovieIdentity, diary_event_key
from backend.services.rss_incremental import (
    MAX_RSS_BYTES,
    RSSFeedError,
    RSSFeedTooLarge,
    _record_poll_failure,
    acquire_profile_feed_lease,
    due_profiles,
    parse_letterboxd_rss,
    poll_profile_feed,
)


@compiles(BigInteger, "sqlite")
def _compile_bigint_as_integer(_type, _compiler, **_kwargs):
    # SQLite only auto-increments columns whose declared type is exactly INTEGER.
    return "INTEGER"


def _item(
    *,
    guid: str,
    title: str,
    slug: str,
    watched_date: str,
    published: str,
    year: int = 2026,
    rating: float = 4.5,
    rewatch: str = "No",
    liked: str = "Yes",
    description: str = "<p>Watched.</p>",
) -> str:
    return f"""
      <item>
        <title>{title}, {year}</title>
        <link>https://letterboxd.com/viewer/film/{slug}/</link>
        <guid isPermaLink="false">{guid}</guid>
        <pubDate>{published}</pubDate>
        <letterboxd:watchedDate>{watched_date}</letterboxd:watchedDate>
        <letterboxd:rewatch>{rewatch}</letterboxd:rewatch>
        <letterboxd:filmTitle>{title}</letterboxd:filmTitle>
        <letterboxd:filmYear>{year}</letterboxd:filmYear>
        <letterboxd:memberRating>{rating}</letterboxd:memberRating>
        <letterboxd:memberLike>{liked}</letterboxd:memberLike>
        <tmdb:movieId>42</tmdb:movieId>
        <description><![CDATA[{description}]]></description>
      </item>
    """


def _feed(*items: str, list_item: bool = False) -> bytes:
    extra = """
      <item>
        <title>A public list</title>
        <link>https://letterboxd.com/viewer/list/a-public-list/</link>
        <guid isPermaLink="false">letterboxd-list-77</guid>
        <pubDate>Tue, 28 Jul 2026 05:00:00 +1200</pubDate>
        <description><![CDATA[<p>Not a watch event.</p>]]></description>
      </item>
    """ if list_item else ""
    return f"""<?xml version="1.0" encoding="utf-8"?>
    <rss version="2.0"
      xmlns:letterboxd="https://letterboxd.com"
      xmlns:tmdb="https://themoviedb.org">
      <channel><title>Letterboxd - viewer</title>{''.join(items)}{extra}</channel>
    </rss>""".encode("utf-8")


ARRIVAL_ITEM = _item(
    guid="letterboxd-review-200",
    title="Arrival",
    slug="arrival",
    year=2016,
    watched_date="2026-07-17",
    published="Tue, 28 Jul 2026 04:51:43 +1200",
    description=(
        '<p><img src="https://a.ltrbxd.com/resized/arrival.jpg" /></p>'
        '<p>Loved <b>it</b>.<br />This may contain spoilers.</p>'
        '<script>alert("never store me")</script>'
    ),
)

HEAT_ITEM = _item(
    guid="letterboxd-watch-100",
    title="Heat",
    slug="heat-1995",
    year=1995,
    watched_date="2026-07-10",
    published="Sat, 11 Jul 2026 01:00:00 +1200",
    rating=4.0,
    liked="No",
)


class FakeResponse:
    def __init__(self, body: bytes = b"", *, status: int = 200, headers=None):
        self.status_code = status
        self.headers = dict(headers or {})
        self._body = body
        self.closed = False

    def iter_content(self, chunk_size: int):
        for offset in range(0, len(self._body), chunk_size):
            yield self._body[offset : offset + chunk_size]

    def close(self):
        self.closed = True


class FakeSession:
    def __init__(self, *responses: FakeResponse):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.responses.pop(0)


@pytest.fixture()
def database():
    engine = create_engine("sqlite:///:memory:")
    for table in (
        Profile.__table__,
        ProfileSync.__table__,
        ProfileFeedState.__table__,
        SyncDataset.__table__,
        Movie.__table__,
        Rating.__table__,
        ProfileFilm.__table__,
        ProfileFollowEdge.__table__,
        WatchEvent.__table__,
        Review.__table__,
        WatchlistItem.__table__,
        LostEntry.__table__,
        MemberComment.__table__,
        MemberContentLike.__table__,
        MovieList.__table__,
        MovieListItem.__table__,
        ProfileFavoriteMovie.__table__,
        ProfileDataChange.__table__,
    ):
        table.create(engine, checkfirst=True)
    db = sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        yield db
    finally:
        db.close()
        engine.dispose()


@pytest.fixture()
def postgres_rss():
    """Run the collision against actual constraints and production session settings."""
    from backend.tests.test_additive_migrations import _validated_test_database_url

    url = os.getenv("SPYBOXD_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set SPYBOXD_TEST_DATABASE_URL to test RSS on PostgreSQL.")
    schema = f"spyboxd_rss_test_{uuid.uuid4().hex[:16]}"
    engine = create_engine(
        _validated_test_database_url(url),
        connect_args={"options": f"-csearch_path={schema}"},
    )
    try:
        # Keep schema creation and the session's commits inside one outer
        # transaction. Rollback at connection close leaves no test schema.
        with engine.connect() as conn:
            conn.execute(text(f'CREATE SCHEMA "{schema}"'))
            Base.metadata.create_all(conn)
            with sessionmaker(
                bind=conn, autoflush=False, expire_on_commit=False, join_transaction_mode="create_savepoint",
            )() as db:
                yield db
    finally:
        engine.dispose()


def _seed_authoritative_baseline(db):
    completed_at = datetime(2026, 7, 28, 12, tzinfo=timezone.utc)
    profile = Profile(
        id=1,
        username="viewer",
        is_active=True,
        scraping_status="completed",
        total_reviews=0,
    )
    db.add(profile)
    db.flush()
    baseline = ProfileSync(
        profile_id=1,
        source_kind="full_html_upload",
        source_fingerprint="full-baseline",
        importer_version="3",
        status="completed",
        completed_at=completed_at,
        coverage={},
        stats={},
        manifest={},
    )
    db.add(baseline)
    db.flush()
    profile.last_profile_sync_id = baseline.id
    db.add_all(
        [
            SyncDataset(
                profile_sync_id=baseline.id,
                dataset_name="films",
                source_row_count=1,
                imported_row_count=1,
                is_authoritative=True,
                metadata_payload={},
            ),
            SyncDataset(
                profile_sync_id=baseline.id,
                dataset_name="diary",
                source_row_count=1,
                imported_row_count=1,
                is_authoritative=True,
                metadata_payload={},
            ),
        ]
    )
    movie = Movie(
        id=10,
        canonical_key="letterboxd-slug:heat-1995",
        letterboxd_slug="heat-1995",
        title="Heat",
        normalized_title="heat",
        release_year=1995,
        letterboxd_url="https://letterboxd.com/film/heat-1995/",
        first_seen_profile_sync_id=baseline.id,
        last_seen_profile_sync_id=baseline.id,
    )
    rating = Rating(
        id=10,
        profile_id=profile.id,
        movie_id=movie.id,
        movie_title=movie.title,
        movie_year=movie.release_year,
        rating=4.0,
        watched_date=date(2026, 7, 10),
        is_liked=False,
        first_seen_profile_sync_id=baseline.id,
        last_seen_profile_sync_id=baseline.id,
        tags=[],
    )
    db.add_all([movie, rating])
    db.flush()
    profile_film = ProfileFilm(
        id=10,
        profile_id=profile.id,
        movie_id=movie.id,
        legacy_rating_id=rating.id,
        rating=4.0,
        is_liked=False,
        tags=[],
        first_watched_date=date(2026, 7, 10),
        latest_watched_date=date(2026, 7, 10),
        watch_count=1,
        rewatch_count=0,
        has_review=False,
        first_seen_profile_sync_id=baseline.id,
        last_seen_profile_sync_id=baseline.id,
    )
    db.add(profile_film)
    db.flush()
    identity = MovieIdentity(
        title=movie.title,
        release_year=movie.release_year,
        letterboxd_slug=movie.letterboxd_slug,
        letterboxd_url=movie.letterboxd_url,
    )
    db.add(
        WatchEvent(
            id=10,
            profile_id=profile.id,
            movie_id=movie.id,
            profile_film_id=profile_film.id,
            event_key=diary_event_key(
                username=profile.username,
                identity=identity,
                watched_date=date(2026, 7, 10),
                occurrence=1,
                source_entry_id="100",
            ),
            watched_date=date(2026, 7, 10),
            rating=4.0,
            is_rewatch=False,
            is_liked=False,
            has_review=False,
            tags=[],
            source_kind="full_html_upload",
            source_entry_id="100",
            first_seen_profile_sync_id=baseline.id,
            last_seen_profile_sync_id=baseline.id,
        )
    )
    db.commit()
    return profile


def test_parser_uses_watched_date_and_sanitizes_review_html():
    items = parse_letterboxd_rss(_feed(ARRIVAL_ITEM, list_item=True))

    assert len(items) == 1
    item = items[0]
    assert item.watched_date == date(2026, 7, 17)
    assert item.published_date == date(2026, 7, 28)
    assert item.published_at == datetime(2026, 7, 27, 16, 51, 43, tzinfo=timezone.utc)
    assert item.has_review is True
    assert item.review_text == "Loved\nit\n.\nThis may contain spoilers."
    assert item.contains_spoilers is True
    assert "<" not in item.review_text
    assert "alert" not in item.review_text
    assert item.poster_url == "https://a.ltrbxd.com/resized/arrival.jpg"
    assert len(item.content_sha256) == 64


def test_parser_never_uses_pubdate_as_a_missing_watch_date():
    payload = _feed(
        """
        <item>
          <title>Heat, 1995</title>
          <link>https://letterboxd.com/viewer/film/heat-1995/</link>
          <guid>letterboxd-review-1</guid>
          <pubDate>Tue, 28 Jul 2026 04:51:43 +1200</pubDate>
          <letterboxd:filmTitle>Heat</letterboxd:filmTitle>
          <letterboxd:filmYear>1995</letterboxd:filmYear>
        </item>
        """
    )

    assert parse_letterboxd_rss(payload) == []


def test_parser_rejects_oversize_and_entity_documents():
    with pytest.raises(RSSFeedTooLarge):
        parse_letterboxd_rss(b"x" * (MAX_RSS_BYTES + 1))
    with pytest.raises(RSSFeedTooLarge):
        parse_letterboxd_rss(
            b"x" * (MAX_RSS_BYTES + 1),
            max_bytes=MAX_RSS_BYTES * 2,
        )
    with pytest.raises(RSSFeedError, match="declarations"):
        parse_letterboxd_rss(b'<?xml version="1.0"?><!DOCTYPE rss [<!ENTITY x "x">]><rss/>')


def test_parser_rejects_conflicting_content_for_one_guid():
    changed_arrival = ARRIVAL_ITEM.replace(
        "<letterboxd:memberRating>4.5</letterboxd:memberRating>",
        "<letterboxd:memberRating>1.0</letterboxd:memberRating>",
    )

    with pytest.raises(RSSFeedError, match="conflicting entries"):
        parse_letterboxd_rss(_feed(ARRIVAL_ITEM, changed_arrival))


def test_poll_requires_authoritative_films_and_diary_before_fetch(database):
    profile = Profile(id=1, username="viewer", is_active=True)
    database.add(profile)
    database.commit()
    client = FakeSession(FakeResponse(_feed(ARRIVAL_ITEM)))

    result = poll_profile_feed(database, profile, session=client)

    assert result["status"] == "baseline_required"
    assert client.calls == []
    assert database.query(ProfileSync).count() == 0


def test_feed_hint_never_reinstates_a_retired_or_unverified_provider_link(database):
    profile = _seed_authoritative_baseline(database)
    film = database.get(Movie, 10)
    film.letterboxd_id = "12345"
    film.imdb_id = "tt1000001"
    film.tmdb_lookup_attempted_at = datetime(2026, 7, 28, tzinfo=timezone.utc)
    database.commit()
    result = poll_profile_feed(database, profile, session=FakeSession(FakeResponse(_feed(HEAT_ITEM, ARRIVAL_ITEM))))
    assert result["status"] == "updated"
    assert result["watch_events_created"] == 1
    database.expire_all()
    assert database.get(Movie, 10).imdb_id == "tt1000001"
    assert database.query(Movie).count() == 2
    assert database.query(Movie).filter(Movie.tmdb_id.isnot(None)).count() == 0


def test_poll_is_additive_sanitized_and_idempotent(database):
    profile = _seed_authoritative_baseline(database)
    body = _feed(ARRIVAL_ITEM, HEAT_ITEM, list_item=True)
    first_response = FakeResponse(
        body,
        headers={"ETag": '"feed-v1"', "Last-Modified": "Tue, 28 Jul 2026 05:00:00 GMT"},
    )
    second_response = FakeResponse(body, headers={"ETag": '"feed-v1"'})
    client = FakeSession(first_response, second_response)
    instant = datetime(2026, 7, 29, 10, tzinfo=timezone.utc)

    first = poll_profile_feed(database, profile, session=client, now=instant)

    assert first["status"] == "updated"
    assert first["initial_seed"] is True
    assert first["watch_events_created"] == 1
    assert first["profile_films_created"] == 1
    assert first["ratings_created"] == 1
    assert first["reviews_created"] == 1
    assert database.query(ProfileFeedState).one().next_poll_at == (
        instant + timedelta(minutes=10)
    ).replace(tzinfo=None)
    assert database.query(WatchEvent).count() == 2
    assert database.query(ProfileFilm).count() == 2
    assert database.query(Rating).count() == 2
    assert database.query(Review).count() == 1

    arrival_event = (
        database.query(WatchEvent)
        .join(Movie, Movie.id == WatchEvent.movie_id)
        .filter(Movie.letterboxd_slug == "arrival")
        .one()
    )
    assert arrival_event.watched_date == date(2026, 7, 17)
    assert arrival_event.source_kind == "rss_incremental"
    assert arrival_event.source_entry_id == "letterboxd-review-200"
    assert database.query(WatchEvent).filter(WatchEvent.source_entry_id == "100").count() == 1

    review = database.query(Review).one()
    assert review.published_date == date(2026, 7, 17)
    assert review.published_at == datetime(2026, 7, 27, 16, 51, 43)
    assert review.review_text == "Loved\nit\n.\nThis may contain spoilers."
    assert "<" not in review.review_text
    assert "alert" not in review.review_text
    assert review.contains_spoilers is False
    expected_key_material = "1|letterboxd-slug:arrival|2026-07-17|1"
    assert review.source_review_key == (
        "review:" + hashlib.sha256(expected_key_material.encode("utf-8")).hexdigest()
    )

    rss_sync = database.query(ProfileSync).filter(ProfileSync.source_kind == "rss_incremental").one()
    assert rss_sync.status == "completed"
    assert rss_sync.manifest["absence_is_not_a_deletion"] is True
    assert all(dataset.is_authoritative is False for dataset in rss_sync.datasets)
    assert {change.change_type for change in database.query(ProfileDataChange).all()} >= {
        "film_added",
        "diary_added",
        "review_added",
    }
    assert all("<" not in str(change.after_payload) for change in database.query(ProfileDataChange).all())

    second = poll_profile_feed(
        database,
        profile,
        session=client,
        now=instant + timedelta(hours=2),
    )

    assert second["status"] == "unchanged"
    assert database.query(ProfileSync).filter(ProfileSync.source_kind == "rss_incremental").count() == 1
    assert database.query(WatchEvent).count() == 2
    assert client.calls[1][1]["headers"]["If-None-Match"] == '"feed-v1"'
    assert first_response.closed is True
    assert second_response.closed is True


def test_initial_seed_preserves_known_authoritative_values(database):
    profile = _seed_authoritative_baseline(database)
    movie = database.get(Movie, 10)
    event = database.get(WatchEvent, 10)
    profile_film = database.get(ProfileFilm, 10)
    event.has_review = True
    profile_film.has_review = True
    baseline_review = Review(
        id=10,
        profile_id=profile.id,
        movie_id=movie.id,
        first_seen_profile_sync_id=1,
        last_seen_profile_sync_id=1,
        source_review_key="baseline-heat-review",
        source_url="https://letterboxd.com/viewer/film/heat-1995/",
        published_at=datetime(2026, 7, 10, 12, tzinfo=timezone.utc),
        published_date=date(2026, 7, 10),
        movie_title=movie.title,
        movie_year=movie.release_year,
        review_text="Authoritative baseline prose.",
        rating=4.0,
        contains_spoilers=True,
        likes_count=3,
        comments_count=1,
        tags=[],
    )
    database.add(baseline_review)
    database.commit()
    conflicting_seed = _item(
        guid="letterboxd-review-100",
        title="Heat",
        slug="heat-1995",
        year=1995,
        watched_date="2026-07-10",
        published="Wed, 29 Jul 2026 01:00:00 +1200",
        rating=1.0,
        liked="Yes",
        description="<p>Different RSS formatting that says spoilers.</p>",
    )

    result = poll_profile_feed(
        database,
        profile,
        session=FakeSession(FakeResponse(_feed(conflicting_seed))),
        now=datetime(2026, 7, 29, 10, tzinfo=timezone.utc),
    )
    database.expire_all()

    assert result["status"] == "unchanged"
    assert result["initial_seed"] is True
    assert result["changes"] == 0
    assert database.get(WatchEvent, 10).rating == 4.0
    assert database.get(WatchEvent, 10).is_liked is False
    assert database.get(ProfileFilm, 10).rating == 4.0
    assert database.get(ProfileFilm, 10).is_liked is False
    assert database.get(Rating, 10).rating == 4.0
    assert database.get(Rating, 10).is_liked is False
    review = database.get(Review, 10)
    assert review.review_text == "Authoritative baseline prose."
    assert review.contains_spoilers is True
    assert review.published_at == datetime(2026, 7, 28, 13)
    assert review.likes_count == 3
    assert review.comments_count == 1
    rss_sync = database.query(ProfileSync).filter(ProfileSync.source_kind == "rss_incremental").one()
    assert rss_sync.status == "skipped"
    assert database.query(ProfileDataChange).count() == 0
    assert database.get(Profile, profile.id).last_profile_sync_id == 1


def test_later_feed_revision_updates_known_rating_and_like(database):
    profile = _seed_authoritative_baseline(database)
    instant = datetime(2026, 7, 29, 10, tzinfo=timezone.utc)
    initial = poll_profile_feed(
        database,
        profile,
        session=FakeSession(FakeResponse(_feed(HEAT_ITEM))),
        now=instant,
    )
    changed_heat = HEAT_ITEM.replace(
        "<letterboxd:memberRating>4.0</letterboxd:memberRating>",
        "<letterboxd:memberRating>4.5</letterboxd:memberRating>",
    ).replace(
        "<letterboxd:memberLike>No</letterboxd:memberLike>",
        "<letterboxd:memberLike>Yes</letterboxd:memberLike>",
    )

    changed = poll_profile_feed(
        database,
        profile,
        session=FakeSession(FakeResponse(_feed(changed_heat))),
        now=instant + timedelta(hours=2),
    )

    assert initial["status"] == "unchanged"
    assert initial["initial_seed"] is True
    assert changed["status"] == "updated"
    assert changed["initial_seed"] is False
    assert database.get(WatchEvent, 10).rating == 4.5
    assert database.get(WatchEvent, 10).is_liked is True
    assert database.get(ProfileFilm, 10).rating == 4.5
    assert database.get(ProfileFilm, 10).is_liked is True
    assert database.get(Rating, 10).rating == 4.5
    assert database.get(Rating, 10).is_liked is True
    assert {change.change_type for change in database.query(ProfileDataChange).all()} == {
        "rating_changed",
        "like_changed",
    }


@pytest.mark.parametrize("session_fixture", ["database", "postgres_rss"])
@pytest.mark.parametrize("edited", ["like", "rating"])
def test_feed_revision_does_not_replay_the_other_member_field(request, session_fixture, edited):
    db = request.getfixturevalue(session_fixture)
    profile = _seed_authoritative_baseline(db)
    # The current film can differ from both the old diary and the feed.
    for record in (db.get(ProfileFilm, 10), db.get(Rating, 10)):
        record.rating = 4.5
        record.is_liked = edited == "rating"
    db.commit()
    revised = (
        HEAT_ITEM.replace("Like>No", "Like>Yes")
        if edited == "like"
        else HEAT_ITEM.replace("Rating>4.0", "Rating>3.5")
    )
    client = FakeSession(FakeResponse(_feed(HEAT_ITEM)), FakeResponse(_feed(revised)))
    assert poll_profile_feed(db, profile, session=client)["status"] == "unchanged"
    assert poll_profile_feed(db, profile, session=client)["status"] == "updated"

    db.expire_all()
    event = db.get(WatchEvent, 10)
    assert event.rating == (4.0 if edited == "like" else 3.5)
    assert event.is_liked is (edited == "like")
    for record in (db.get(ProfileFilm, 10), db.get(Rating, 10)):
        assert record.rating == (4.5 if edited == "like" else 3.5)
        assert record.is_liked is True
    assert profile.avg_rating == db.get(ProfileFilm, 10).rating
    assert db.query(ProfileDataChange).one().change_type == f"{edited}_changed"


def test_stale_seed_values_do_not_replay_after_omission_and_reordering(database):
    profile = _seed_authoritative_baseline(database)
    stale = HEAT_ITEM.replace("Rating>4.0", "Rating>1.0").replace("Like>No", "Like>Yes")
    omitted = stale.replace("<letterboxd:memberRating>1.0</letterboxd:memberRating>", "").replace(
        "<letterboxd:memberLike>Yes</letterboxd:memberLike>", ""
    )
    # The first RSS values disagree with the full snapshot. Later edits
    # must compare against the previous feed, not the values we retained.
    for body in (_feed(stale), _feed(ARRIVAL_ITEM, omitted), _feed(stale, ARRIVAL_ITEM)):
        result = poll_profile_feed(database, profile, session=FakeSession(FakeResponse(body)))
        assert result["status"] in {"updated", "unchanged"}
        for model in (WatchEvent, ProfileFilm, Rating):
            assert database.get(model, 10).rating == 4.0
            assert database.get(model, 10).is_liked is False

    revised = stale.replace("Rating>1.0", "Rating>3.5")
    result = poll_profile_feed(database, profile, session=FakeSession(FakeResponse(_feed(revised))))
    assert result["status"] == "updated"
    for model in (WatchEvent, ProfileFilm, Rating):
        assert database.get(model, 10).rating == 3.5
        assert database.get(model, 10).is_liked is False


def test_old_feed_manifest_seeds_existing_entries_and_imports_new_viewings(database):
    profile = _seed_authoritative_baseline(database)
    stale = HEAT_ITEM.replace("Rating>4.0", "Rating>1.0")
    poll_profile_feed(database, profile, session=FakeSession(FakeResponse(_feed(stale))))
    sync = database.query(ProfileSync).filter_by(source_kind="rss_incremental").one()
    sync.importer_version = "1"
    sync.manifest = {k: v for k, v in sync.manifest.items() if k != "member_observations"}
    database.commit()

    revised = stale.replace("Like>No", "Like>Yes")
    client = FakeSession(
        FakeResponse(_feed(ARRIVAL_ITEM, revised)),
        FakeResponse(_feed(ARRIVAL_ITEM, revised.replace("Rating>1.0", "Rating>3.0"))),
    )
    assert poll_profile_feed(database, profile, session=client)["watch_events_created"] == 1
    assert database.get(ProfileFilm, 10).rating == 4.0
    assert database.get(ProfileFilm, 10).is_liked is False
    assert poll_profile_feed(database, profile, session=client)["status"] == "updated"
    assert database.get(ProfileFilm, 10).rating == 3.0
    assert database.get(ProfileFilm, 10).is_liked is False


def test_omitted_feed_rating_never_clears_a_known_rating(database):
    profile = _seed_authoritative_baseline(database)
    instant = datetime(2026, 7, 29, 10, tzinfo=timezone.utc)
    poll_profile_feed(
        database,
        profile,
        session=FakeSession(FakeResponse(_feed(HEAT_ITEM))),
        now=instant,
    )
    without_rating = HEAT_ITEM.replace(
        "        <letterboxd:memberRating>4.0</letterboxd:memberRating>\n",
        "",
    )

    result = poll_profile_feed(
        database,
        profile,
        session=FakeSession(FakeResponse(_feed(without_rating))),
        now=instant + timedelta(hours=2),
    )

    assert result["status"] == "unchanged"
    assert database.get(WatchEvent, 10).rating == 4.0
    assert database.get(ProfileFilm, 10).rating == 4.0
    assert database.get(Rating, 10).rating == 4.0
    assert database.query(ProfileDataChange).count() == 0


def test_missing_feed_entries_are_never_deleted_or_superseded(database):
    profile = _seed_authoritative_baseline(database)
    instant = datetime(2026, 7, 29, 10, tzinfo=timezone.utc)
    poll_profile_feed(
        database,
        profile,
        session=FakeSession(FakeResponse(_feed(ARRIVAL_ITEM, HEAT_ITEM))),
        now=instant,
    )

    result = poll_profile_feed(
        database,
        profile,
        session=FakeSession(FakeResponse(_feed(ARRIVAL_ITEM))),
        now=instant + timedelta(hours=2),
    )

    assert result["status"] == "unchanged"
    assert database.query(WatchEvent).count() == 2
    assert database.query(WatchEvent).filter(WatchEvent.superseded_at.is_not(None)).count() == 0
    assert database.query(ProfileFilm).filter(ProfileFilm.removed_at.is_not(None)).count() == 0
    assert database.query(Review).filter(Review.removed_at.is_not(None)).count() == 0
    rss_syncs = (
        database.query(ProfileSync)
        .filter(ProfileSync.source_kind == "rss_incremental")
        .order_by(ProfileSync.id.asc())
        .all()
    )
    assert [sync.status for sync in rss_syncs] == ["completed", "skipped"]
    assert database.query(Profile).one().last_profile_sync_id == rss_syncs[0].id


def test_no_overlap_marks_overflow_without_mutating_profile_data(database):
    profile = _seed_authoritative_baseline(database)
    instant = datetime(2026, 7, 29, 10, tzinfo=timezone.utc)
    poll_profile_feed(
        database,
        profile,
        session=FakeSession(FakeResponse(_feed(ARRIVAL_ITEM, HEAT_ITEM))),
        now=instant,
    )
    events_before = database.query(WatchEvent).count()
    syncs_before = database.query(ProfileSync).count()
    stranger = _item(
        guid="letterboxd-watch-999",
        title="Stranger Than Fiction",
        slug="stranger-than-fiction-2006",
        year=2006,
        watched_date="2026-07-29",
        published="Wed, 29 Jul 2026 12:00:00 +1200",
    )

    result = poll_profile_feed(
        database,
        profile,
        session=FakeSession(FakeResponse(_feed(stranger))),
        now=instant + timedelta(hours=2),
    )

    assert result["status"] == "overflow"
    assert result["requires_full_sync"] is True
    assert database.query(WatchEvent).count() == events_before
    assert database.query(ProfileSync).count() == syncs_before
    feed_state = database.query(ProfileFeedState).one()
    assert "full sync required" in feed_state.last_error
    assert feed_state.requires_full_sync is True
    assert feed_state.reconciliation_reason == "rss_window_no_overlap"

    blocked_client = FakeSession(FakeResponse(_feed(stranger)))
    blocked = poll_profile_feed(
        database,
        profile,
        session=blocked_client,
        now=instant + timedelta(hours=4),
    )
    assert blocked["status"] == "full_sync_required"
    assert blocked_client.calls == []


def test_stale_overflow_cannot_override_a_newer_authoritative_refresh(database):
    profile = _seed_authoritative_baseline(database)
    state = ProfileFeedState(
        profile_id=profile.id,
        feed_url="https://letterboxd.com/viewer/rss/",
        activity_guids=["old-guid"],
        requires_full_sync=False,
        consecutive_failures=0,
    )
    database.add(state)
    expected_next_poll_at = datetime(2026, 7, 29, 11, 1, tzinfo=timezone.utc)
    state.next_poll_at = expected_next_poll_at
    newer = ProfileSync(
        id=2,
        profile_id=profile.id,
        source_kind="full_html_upload",
        source_fingerprint="newer-full-baseline",
        importer_version="4",
        status="completed",
        completed_at=datetime(2026, 7, 29, 11, tzinfo=timezone.utc),
        coverage={},
        stats={},
        manifest={},
    )
    database.add(newer)
    database.flush()
    database.add_all(
        [
            SyncDataset(
                profile_sync_id=newer.id,
                dataset_name=name,
                source_row_count=1,
                imported_row_count=1,
                is_authoritative=True,
                metadata_payload={},
            )
            for name in ("films", "diary")
        ]
    )
    database.commit()

    result = _record_poll_failure(
        database,
        profile_id=profile.id,
        observed_baseline_id=1,
        now=datetime(2026, 7, 29, 10, tzinfo=timezone.utc),
        message="RSS recent window has no overlap with stored GUIDs; full sync required",
        http_status=200,
        interval_seconds=600,
        max_backoff_seconds=3600,
        requires_full_sync=True,
        reconciliation_reason="rss_window_no_overlap",
    )

    database.refresh(state)
    assert result["requires_full_sync"] is False
    assert result["reconciled_by_profile_sync_id"] == newer.id
    assert state.requires_full_sync is False
    assert state.reconciliation_reason is None
    assert state.last_error is None
    assert state.consecutive_failures == 0
    assert state.next_poll_at.replace(tzinfo=timezone.utc) == expected_next_poll_at


def test_http_body_cap_fails_before_any_incremental_sync(database):
    profile = _seed_authoritative_baseline(database)
    response = FakeResponse(
        b"not read",
        headers={"Content-Length": str(MAX_RSS_BYTES + 1)},
    )

    result = poll_profile_feed(database, profile, session=FakeSession(response))

    assert result["status"] == "failed"
    assert "exceeds" in result["error"]
    assert database.query(ProfileSync).filter(ProfileSync.source_kind == "rss_incremental").count() == 0


def test_due_profiles_and_committed_lease(database):
    profile = _seed_authoritative_baseline(database)
    instant = datetime(2026, 7, 29, 10, tzinfo=timezone.utc)

    assert [row.id for row in due_profiles(database, now=instant)] == [profile.id]
    assert acquire_profile_feed_lease(database, profile.id, now=instant, lease_seconds=300) is True
    assert acquire_profile_feed_lease(database, profile.id, now=instant, lease_seconds=300) is False
    assert due_profiles(database, now=instant) == []
    assert [row.id for row in due_profiles(database, now=instant + timedelta(seconds=301))] == [profile.id]


@pytest.mark.parametrize(
    ("retry_after", "expected"),
    [
        ("10800", datetime(2026, 7, 29, 13, tzinfo=timezone.utc)),
        ("Wed, 29 Jul 2026 15:00:00 GMT", datetime(2026, 7, 29, 15, tzinfo=timezone.utc)),
    ],
)
def test_rate_limit_retry_after_wins_over_shorter_backoff(database, retry_after, expected):
    profile = _seed_authoritative_baseline(database)
    instant = datetime(2026, 7, 29, 10, tzinfo=timezone.utc)

    result = poll_profile_feed(
        database,
        profile,
        session=FakeSession(FakeResponse(status=429, headers={"Retry-After": retry_after})),
        now=instant,
        interval_seconds=3600,
    )

    assert result["status"] == "failed"
    assert result["error"].endswith("HTTP 429")
    assert database.query(ProfileFeedState).one().next_poll_at == expected.replace(tzinfo=None)


@pytest.mark.parametrize("session_fixture", ["database", "postgres_rss"])
def test_refresh_does_not_revive_a_retired_alias_for_an_existing_diary_entry(request, session_fixture):
    database = request.getfixturevalue(session_fixture)
    profile = _seed_authoritative_baseline(database)
    # A full import has since linked the viewing to a film with a stable ID.
    # RSS still lists the translated title and old slug, just like the legacy
    # rating. The older, retired profile-film row sorts first at flush time.
    film = database.get(Movie, 10)
    film.letterboxd_id = "12345"
    film.tmdb_id = 42
    film.canonical_key = "letterboxd:12345"
    film.title = "Original Title"
    film.normalized_title = "original title"
    film.letterboxd_slug = "original-title"
    rating = database.get(Rating, 10)
    rating.film_slug = "heat-1995"
    rating.letterboxd_id = film.letterboxd_id
    database.flush()
    database.add(Movie(
        id=1, canonical_key="letterboxd-slug:heat-1995", letterboxd_slug="heat-1995",
        title="Heat", normalized_title="heat", release_year=1995,
    ))
    database.add(ProfileFilm(
        id=1, profile_id=profile.id, movie_id=1, rating=4.0, watch_count=1,
        removed_at=datetime(2026, 7, 28, tzinfo=timezone.utc),
    ))
    database.commit()

    seeded = poll_profile_feed(database, profile, session=FakeSession(FakeResponse(_feed(HEAT_ITEM))))
    assert seeded["status"] == "unchanged"
    assert seeded["changes"] == 0
    revised = HEAT_ITEM.replace("Rating>4.0", "Rating>3.5")
    changed = poll_profile_feed(database, profile, session=FakeSession(FakeResponse(_feed(revised))))
    assert changed["status"] == "updated"
    assert changed["ratings_created"] == changed["profile_films_created"] == changed["watch_events_created"] == 0
    database.expire_all()

    assert database.get(ProfileFilm, 1).removed_at is not None
    assert database.get(ProfileFilm, 1).legacy_rating_id is None
    assert database.get(ProfileFilm, 10).legacy_rating_id == 10
    assert database.get(ProfileFilm, 10).rating == 3.5
    assert database.query(WatchEvent).one().movie_id == 10
    assert database.query(WatchEvent).one().profile_film_id == 10
    assert database.query(Rating).one().movie_id == 10
    assert database.query(Rating).one().rating == 3.5
    assert database.query(Rating).one().movie_title == "Heat"
    assert database.query(Movie).count() == 2

    # A *new* viewing of the old slug is not a new film either. Here the
    # stable TMDB ID and the linked rating's slug agree on its identity.
    follow_up = (
        HEAT_ITEM.replace("watch-100", "watch-101")
        .replace("2026-07-10", "2026-07-20")
        .replace("rewatch>No", "rewatch>Yes")
        .replace("Rating>4.0", "Rating>4.5")
    )
    rewatch = poll_profile_feed(database, profile, session=FakeSession(FakeResponse(_feed(follow_up, revised))))
    assert rewatch["status"] == "updated"
    assert rewatch["watch_events_created"] == 1
    assert rewatch["profile_films_created"] == rewatch["ratings_created"] == 0
    database.expire_all()
    assert database.get(ProfileFilm, 1).removed_at is not None
    assert database.get(ProfileFilm, 10).watch_count == 2
    assert database.get(ProfileFilm, 10).rewatch_count == 1
    assert database.query(WatchEvent).filter_by(movie_id=10, profile_film_id=10).count() == 2
    assert database.query(Rating).one().rating == 4.5


def test_distinct_same_day_viewing_id_keeps_the_original_watch(database):
    profile = _seed_authoritative_baseline(database)
    rewatch = HEAT_ITEM.replace("watch-100", "watch-101").replace("rewatch>No", "rewatch>Yes")
    result = poll_profile_feed(database, profile, session=FakeSession(FakeResponse(_feed(rewatch))))
    assert result["status"] == "updated"
    assert result["watch_events_created"] == 1
    assert result["ratings_created"] == 0
    database.expire_all()
    assert database.get(WatchEvent, 10).source_entry_id == "100"
    assert database.query(WatchEvent).count() == 2
    assert database.query(ProfileFilm).one().watch_count == 2
    assert database.query(ProfileFilm).one().rewatch_count == 1
    assert database.query(Rating).one().movie_id == 10


def test_same_title_and_year_do_not_transfer_a_rating_across_movies(database):
    profile = _seed_authoritative_baseline(database)
    database.autoflush = False  # production settings
    other = (
        HEAT_ITEM.replace("watch-100", "watch-101")
        .replace("heat-1995", "a-different-heat")
        .replace("Rating>4.0", "Rating>2.5")
        .replace("movieId>42", "movieId>999")
    )
    result = poll_profile_feed(database, profile, session=FakeSession(FakeResponse(_feed(other, HEAT_ITEM))))
    assert result["status"] == "updated"
    assert result["watch_events_created"] == result["profile_films_created"] == 1
    assert result["ratings_created"] == 0
    database.expire_all()
    assert database.query(Rating).one().movie_id == 10
    assert database.query(Rating).one().rating == 4.0
    assert database.get(ProfileFilm, 10).legacy_rating_id == 10
    other_film = database.query(ProfileFilm).filter(ProfileFilm.movie_id != 10).one()
    assert other_film.rating == 2.5
    assert other_film.legacy_rating_id is None
    assert database.query(WatchEvent).filter_by(movie_id=other_film.movie_id).one().rating == 2.5
    assert profile.avg_rating == 3.25


@pytest.mark.parametrize("session_fixture", ["database", "postgres_rss"])
def test_failed_flush_rolls_back_releases_lease_and_allows_next_poll(request, session_fixture, monkeypatch):
    from backend.services import rss_incremental

    database = request.getfixturevalue(session_fixture)
    profile = _seed_authoritative_baseline(database)
    instant = datetime(2026, 7, 29, 10, tzinfo=timezone.utc)
    assert acquire_profile_feed_lease(database, profile.id, now=instant)

    def simulate_conflict(db, **kwargs):
        db.add(ProfileFilm(profile_id=1, movie_id=10))  # deliberately violates the unique key
        db.flush()

    with monkeypatch.context() as patch:
        patch.setattr(rss_incremental, "_upsert_rss_items", simulate_conflict)
        result = poll_profile_feed(
            database, profile, session=FakeSession(FakeResponse(_feed(HEAT_ITEM))), now=instant,
        )

    assert result["status"] == "failed"
    state = database.query(ProfileFeedState).one()
    assert state.last_error == result["error"] == "RSS database write failed"
    assert state.lease_until is None
    assert state.consecutive_failures == 1
    assert database.query(ProfileSync).count() == 1
    assert database.query(ProfileFilm).one().legacy_rating_id == 10

    retry = state.next_poll_at
    if retry.tzinfo is None:
        retry = retry.replace(tzinfo=timezone.utc)
    assert retry > instant
    assert acquire_profile_feed_lease(database, profile.id, now=retry)
    recovered = poll_profile_feed(
        database, profile, session=FakeSession(FakeResponse(_feed(HEAT_ITEM))), now=retry,
    )
    assert recovered["status"] == "unchanged"
    database.refresh(state)
    assert state.last_error is state.lease_until is None
    assert state.consecutive_failures == 0


@pytest.mark.parametrize("status", [200, 304])
def test_unchanged_poll_repairs_only_the_cached_average(database, status):
    profile = _seed_authoritative_baseline(database)
    database.autoflush = False
    body = _feed(HEAT_ITEM)
    poll_profile_feed(database, profile, session=FakeSession(FakeResponse(body)))
    sync_count = database.query(ProfileSync).count()
    profile.avg_rating = 3.75
    database.commit()

    result = poll_profile_feed(database, profile, session=FakeSession(FakeResponse(body, status=status)))
    assert result["status"] == ("not_modified" if status == 304 else "unchanged")
    database.refresh(profile)
    assert profile.avg_rating == 4.0
    assert database.query(ProfileSync).count() == sync_count
    assert database.query(ProfileDataChange).count() == 0
    assert database.query(WatchEvent).one().rating == 4.0


def test_digest_suffix_cannot_take_over_a_viewing_id(database):
    profile = _seed_authoritative_baseline(database)
    other = ARRIVAL_ITEM.replace("letterboxd-review-200", "letterboxd-content-abc100")
    result = poll_profile_feed(database, profile, session=FakeSession(FakeResponse(_feed(other))))
    assert result["status"] == "updated"
    assert result["watch_events_created"] == 1
    assert database.get(WatchEvent, 10).movie_id == 10
    assert database.get(WatchEvent, 10).source_entry_id == "100"
    assert database.query(WatchEvent).filter_by(source_entry_id="letterboxd-content-abc100").one().movie_id != 10


def test_distinct_new_movies_with_same_title_and_year_share_no_rating(database):
    profile = _seed_authoritative_baseline(database)
    database.autoflush = False
    first = HEAT_ITEM.replace("watch-100", "watch-101").replace("heat-1995", "echo-one").replace("Heat", "Echo")
    second = first.replace("watch-101", "watch-102").replace("echo-one", "echo-two").replace("movieId>42", "movieId>999")
    result = poll_profile_feed(database, profile, session=FakeSession(FakeResponse(_feed(first, second))))
    assert result["status"] == "updated"
    assert result["watch_events_created"] == result["profile_films_created"] == 2
    assert result["ratings_created"] == 1
    database.expire_all()
    legacy = database.query(Rating).filter_by(movie_title="Echo").one()
    assert legacy.profile_film.movie_id == legacy.movie_id
    assert database.query(ProfileFilm).filter_by(legacy_rating_id=None).one().movie_id != legacy.movie_id
    assert database.query(ProfileFilm).filter_by(removed_at=None).count() == 3


def test_unkeyed_export_matches_once_then_separates_same_day_rewatch(database):
    profile = _seed_authoritative_baseline(database)
    original = database.get(WatchEvent, 10)
    original.source_entry_id = None
    original.source_kind = "letterboxd_export"
    original.event_key = "diary:export-without-viewing-id"
    database.commit()

    second = HEAT_ITEM.replace("watch-100", "watch-101").replace("rewatch>No", "rewatch>Yes")
    applied = poll_profile_feed(database, profile, session=FakeSession(FakeResponse(_feed(HEAT_ITEM, second))))
    assert applied["status"] == "updated"
    assert applied["watch_events_created"] == 1
    database.refresh(original)
    assert original.source_entry_id == "letterboxd-watch-100"
    assert original.event_key == "diary:export-without-viewing-id"
    assert database.query(ProfileFilm).one().watch_count == 2


def test_stale_feed_never_revives_superseded_diary_entries(database):
    profile = _seed_authoritative_baseline(database)
    removed = datetime(2026, 7, 28, tzinfo=timezone.utc)
    event = database.get(WatchEvent, 10)
    event.superseded_at = removed
    event.superseded_by_profile_sync_id = 1
    database.get(ProfileFilm, 10).removed_at = removed
    database.get(Rating, 10).removed_at = removed
    database.commit()

    result = poll_profile_feed(database, profile, session=FakeSession(FakeResponse(_feed(HEAT_ITEM, ARRIVAL_ITEM))))
    database.expire_all()
    assert result["status"] == "updated"
    assert event.superseded_at is not None
    assert event.superseded_by_profile_sync_id == 1
    assert database.get(ProfileFilm, 10).removed_at is not None
    assert database.get(Rating, 10).removed_at is not None
    assert database.query(WatchEvent).filter_by(superseded_at=None).one().source_entry_id == "letterboxd-review-200"
    assert profile.avg_rating == 4.5
    assert result["superseded_items_skipped"] == 1
    diary = database.query(SyncDataset).filter_by(profile_sync_id=result["profile_sync_id"], dataset_name="diary").one()
    assert diary.source_row_count == 2
    assert diary.imported_row_count == 1


def test_matching_guid_keeps_the_canonical_movie_and_can_fill_missing_art(database):
    profile = _seed_authoritative_baseline(database)
    database.add(Review(
        profile_id=1, movie_id=10, movie_title="Heat",
        source_review_key="unrelated", source_url="https://letterboxd.com/viewer/film/arrival/",
        published_date=date(2026, 7, 9), review_text="Earlier review",
    ))
    database.commit()
    with_art = HEAT_ITEM.replace("<p>Watched.</p>", '<img src="https://a.ltrbxd.com/resized/heat.jpg" />')
    result = poll_profile_feed(database, profile, session=FakeSession(FakeResponse(_feed(ARRIVAL_ITEM, with_art))))
    assert result["status"] == "updated"
    assert result["reviews_created"] == 1
    database.expire_all()
    assert database.get(Movie, 10).poster_url == "https://a.ltrbxd.com/resized/heat.jpg"
    assert database.get(Rating, 10).poster_url == database.get(Movie, 10).poster_url
    assert database.query(Review).filter_by(movie_id=10).one().review_text == "Earlier review"
    assert database.query(Review).filter(Review.movie_id != 10).one().movie_title == "Arrival"


def _identity_failures(db):
    from scripts.audit_data_quality import CHECKS

    db.flush()
    return {name: db.execute(text(CHECKS[name])).scalar_one() for name in (
        "mislinked_events", "mislinked_ratings", "misowned_source_ids", "diary_rollup_drift",
    )}


def test_catalogue_checkpoint_detects_changed_diary_and_credits(postgres_rss, monkeypatch, tmp_path):
    from backend.database.models import MovieEnrichment
    from scripts import check_wrapped_catalogue as checker

    db = postgres_rss
    _seed_authoritative_baseline(db)
    film = db.get(Movie, 10)
    film.tmdb_id, film.letterboxd_id = 123, "444"
    meta = MovieEnrichment(movie_id=10, genres=["Drama"], keywords=["rain", "snow"],
                           raw_payload={"details": {"id": 123}})
    db.add(meta)
    db.flush()
    path = tmp_path / "reviews.json"
    path.with_suffix(".sha256").write_text("test")
    monkeypatch.setattr(checker, "_REVIEW_PATH", path)
    monkeypatch.setattr(checker, "REVIEW_STATUS", "pinned")
    monkeypatch.setattr(checker, "FILM_REVIEWS", {})

    def read():
        return checker.gather(db, 2026, date(2026, 12, 31))

    old, issues, counts = read()
    assert not issues and counts["watches"] == counts["edition_titles"] == 1
    assert old["gaps"]["edition_runtime"] == 1
    meta.keywords = ["snow", "rain"]
    db.flush()
    assert read()[0] == old
    meta.keywords = ["snow", "storm"]
    db.get(WatchEvent, 10).rating = 2.5
    db.flush()
    new, issues, _ = read()
    assert not issues
    changes, review = checker.differences(old, new)
    assert changes["diaries"]["2026"]["changed"] == 1
    assert review == {"10": ["microgenres", "themes"]}
    meta.keywords = []
    db.flush()
    assert read()[1]["missing_diary_themes"] == 1
    monkeypatch.setattr(checker, "REVIEW_STATUS", "invalid")
    assert read()[1]["unpinned_register"] == 1


def test_catalogue_audit_flags_provider_drift_not_sparse_tags(postgres_rss):
    from backend.database.models import MovieEnrichment
    from scripts.audit_data_quality import catalogue_audit

    db = postgres_rss
    _seed_authoritative_baseline(db)
    m = db.get(Movie, 10)
    m.letterboxd_id, m.tmdb_tv_id, m.imdb_id = "135", 750, "tt1234567"
    db.add(Movie(id=20, canonical_key="letterboxd:246", letterboxd_id="246", title="The Tram",
                 normalized_title="the tram", tmdb_id=750))
    db.flush()
    link = {"letterboxd_id": "135", "media_type": "tv", "tmdb_id": 750, "imdb_id": m.imdb_id}
    meta = MovieEnrichment(movie_id=10, origin_countries=["CA", "FR"], genres=["Drama"],
        keywords=["roadtrip", "road trip"], raw_payload={
            "_spyboxd": {"film_link": link}, "details": {"id": 750, "origin_country": ["CA", "FR"]},
        })
    db.add(meta)
    db.flush()
    failures, stats = catalogue_audit(db)
    assert not any(failures.values())
    assert stats == {"titles": 2, "cached": 1, "stored_crosslinks": 1, "single_origin": 0, "shared_origins": 1,
                     "unknown_origin": 1, "with_themes": 1, "with_microgenres": 1, "reviewed_origins": 0,
                     "reviewed_runtimes": 0, "with_runtime": 0,
                     "reviewed_languages": 0, "spoken_language": 0, "no_spoken_language": 0, "unknown_language": 2}
    for bad in ({"_spyboxd": {"film_link": {**link, "media_type": "movie"}}},
                {"_spyboxd": {"film_link": {**link, "letterboxd_id": "246"}}},
                {"watch_providers": {"id": 800}}):
        meta.raw_payload = {"details": {"id": 750, "origin_country": ["GB"]}, **bad}
        db.flush()
        failures, _ = catalogue_audit(db)
        assert failures["origin_cache_drift"] == failures["provider_identity_drift"] == 1


def test_audit_catches_historical_slug_transfer_even_when_all_foreign_keys_agree(postgres_rss):
    db = postgres_rss
    profile = _seed_authoritative_baseline(db)
    original = db.get(Movie, 10)
    original.letterboxd_id = "735"
    rating = db.get(Rating, 10)
    rating.letterboxd_id = original.letterboxd_id
    event = db.get(WatchEvent, 10)
    before = _identity_failures(db)
    assert not any(before.values())

    # Older pollers successfully moved a diary entry and rating together.
    # All their local keys agree but the full-load owner still counts the watch.
    original_film = db.get(ProfileFilm, 10)
    original_film.legacy_rating_id = None
    db.add(Movie(id=20, canonical_key="letterboxd-slug:variant", letterboxd_slug="variant",
                 title="Variant", normalized_title="variant", release_year=1995))
    db.flush()
    alias = ProfileFilm(
        id=20, profile_id=profile.id, movie_id=20, legacy_rating_id=10, rating=4.0,
        watch_count=1, first_watched_date=event.watched_date, latest_watched_date=event.watched_date,
    )
    db.add(alias)
    rating.movie_id = 20
    db.flush()
    event.movie_id = event.profile_film_id = 20
    assert _identity_failures(db) == dict(before, misowned_source_ids=1, diary_rollup_drift=1)

    # Reattaching only one side should not pass either.
    event.movie_id = rating.movie_id = 10
    split = _identity_failures(db)
    assert split["mislinked_events"] == split["mislinked_ratings"] == 1
    assert split["misowned_source_ids"] == 0

    alias.legacy_rating_id = None
    alias.removed_at = datetime.now(timezone.utc)
    db.flush()
    original_film.legacy_rating_id = event.profile_film_id = 10
    assert _identity_failures(db) == before
    assert db.query(WatchEvent).count() == db.query(Rating).count() == 1


def test_audit_allows_unrated_films_rewatches_and_missing_legacy_links(postgres_rss):
    db = postgres_rss
    profile = _seed_authoritative_baseline(db)
    db.add(Movie(id=21, canonical_key="letterboxd-slug:second", letterboxd_slug="second",
                 title="Heat", normalized_title="heat", release_year=1995))
    db.flush()
    db.add(ProfileFilm(id=21, profile_id=profile.id, movie_id=21, watch_count=0))
    db.flush()
    event = db.get(WatchEvent, 10)
    db.add(WatchEvent(profile_id=profile.id, movie_id=10, profile_film_id=10,
                      event_key="another-viewing", watched_date=event.watched_date,
                      is_rewatch=True, source_kind="rss_incremental"))
    db.add(WatchEvent(profile_id=profile.id, movie_id=21, profile_film_id=None,
                      event_key="retired", watched_date=event.watched_date,
                      superseded_at=datetime.now(timezone.utc), source_kind="full_html_upload"))
    film = db.get(ProfileFilm, 10)
    film.watch_count = 2
    film.rewatch_count = 1
    assert not any(_identity_failures(db).values())
    film.rewatch_count = 0
    assert _identity_failures(db)["diary_rollup_drift"] == 1
    film.rewatch_count = 1
    film.latest_watched_date = date(2026, 8, 1)
    assert _identity_failures(db)["diary_rollup_drift"] == 1
    db.query(SyncDataset).filter_by(dataset_name="diary").one().is_authoritative = False
    assert _identity_failures(db)["diary_rollup_drift"] == 0


def test_legacy_rating_row_ids_are_not_letterboxd_viewing_ids(database):
    """The pre-diary migration used the local ratings PK as source_entry_id."""
    from backend.services.rss_incremental import _has_feed_overlap

    profile = _seed_authoritative_baseline(database)
    old = database.get(WatchEvent, 10)
    old.event_key = "legacy-rating:10"
    old.source_entry_id = "10"
    old.source_kind = "legacy_rating_snapshot"
    database.commit()

    other = ARRIVAL_ITEM.replace("letterboxd-review-200", "letterboxd-review-10")
    items = parse_letterboxd_rss(_feed(other))
    assert not _has_feed_overlap(database, profile.id, items)
    result = poll_profile_feed(database, profile, session=FakeSession(FakeResponse(_feed(other))))
    assert result["status"] == "updated"
    assert result["watch_events_created"] == 1
    database.expire_all()
    assert database.get(WatchEvent, 10).movie_id == 10
    assert database.get(WatchEvent, 10).has_review is False
    assert database.query(Review).one().movie_id != 10
    assert _has_feed_overlap(database, profile.id, items)


@pytest.mark.parametrize("variant", ["confirmed", "missing_identifier", "other_year", "retired", "conflict"])
def test_first_viewing_of_alternate_slug_needs_independent_catalogue_evidence(database, variant):
    profile = _seed_authoritative_baseline(database)
    film = database.get(Movie, 10)
    film.letterboxd_id = "735"
    film.tmdb_id = 42
    film.canonical_key = "letterboxd:735"
    rating = database.get(Rating, 10)
    rating.letterboxd_id = None if variant == "missing_identifier" else film.letterboxd_id
    if variant == "other_year":
        film.release_year = 1985
    if variant == "retired":
        database.get(ProfileFilm, 10).removed_at = datetime.now(timezone.utc)
    rating.film_slug = "translated"
    database.add(Movie(
        id=20, canonical_key="letterboxd-slug:translated", letterboxd_slug="translated",
        letterboxd_id="900" if variant == "conflict" else None,
        title="Translated", normalized_title="translated", release_year=1995,
    ))
    other = Profile(id=2, username="reader", is_active=True, scraping_status="completed")
    database.add(other)
    database.flush()
    database.add(ProfileSync(
        id=2, profile_id=2, source_kind="full_html_upload", source_fingerprint="other-import",
        importer_version="3", status="completed", completed_at=datetime(2026, 7, 28, tzinfo=timezone.utc),
    ))
    database.flush()
    database.add_all([SyncDataset(profile_sync_id=2, dataset_name=name, is_authoritative=True)
                      for name in ("films", "diary")])
    database.commit()

    item = (HEAT_ITEM.replace("heat-1995", "translated").replace("Heat", "Translated")
            .replace("viewer/", "reader/").replace("Rating>4.0", "Rating>2.5"))
    result = poll_profile_feed(database, other, session=FakeSession(FakeResponse(_feed(item))))
    assert result["status"] == "updated"
    assert result["ratings_created"] == result["watch_events_created"] == 1
    database.expire_all()
    new_event = database.query(WatchEvent).filter_by(profile_id=other.id).one()
    new_rating = database.query(Rating).filter_by(profile_id=other.id).one()
    assert new_event.movie_id == new_rating.movie_id == (10 if variant == "confirmed" else 20)
    assert new_rating.rating == 2.5
    assert database.query(Rating).filter_by(profile_id=profile.id).one().rating == 4.0
    assert database.get(WatchEvent, 10).movie_id == 10
    assert database.query(Movie).count() == 2
