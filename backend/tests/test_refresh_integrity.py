"""Cross-source regression cases for full imports, replay and RSS polling."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest
from sqlalchemy import event

from backend.database.models import (
    Movie,
    MovieList,
    MovieListItem,
    Profile,
    ProfileFeedState,
    ProfileFilm,
    ProfileSync,
    Rating,
    SyncDataset,
    WatchEvent,
    WatchlistItem,
)
from backend.services.data_health import (
    build_counts,
    build_feeds,
    build_importers,
    build_ledger,
    build_lost_list_films,
    build_private,
    build_removed,
    build_watch_event_freshness,
)
from backend.services.insights import InsightsService
from backend.services.profile_loader import load_profile_data
from backend.services.rss_incremental import RSSFeedError, parse_letterboxd_rss, poll_profile_feed
from backend.tests.test_full_sync_incremental import (
    _create_profile,
    _import_bundle,
    _movie,
    _watchlist_item,
    _write_full_html_bundle,
    database,
)
from backend.tests.test_rss_incremental import (
    ARRIVAL_ITEM,
    HEAT_ITEM,
    FakeResponse,
    FakeSession,
    _feed,
    _seed_authoritative_baseline,
    postgres_rss,
)


def _add_diary(bundle, rows):
    pd.DataFrame(rows).to_csv(bundle / "diary.csv", index=False)
    manifest = json.loads((bundle / "manifest.json").read_text())
    manifest["counts"]["diary"] = len(rows)
    (bundle / "manifest.json").write_text(json.dumps(manifest))


@pytest.mark.parametrize("db_name", ["database", "postgres_rss"])
def test_full_snapshot_keeps_same_title_films_separate_through_reordering(request, db_name, tmp_path):
    db = request.getfixturevalue(db_name)
    db.autoflush = False
    profile = _create_profile(db)
    first = _movie("Shared Title", 2026, "100", rating=4.5)
    second = _movie("Shared Title", 2026, "101", rating=2.5)
    second.update(Slug="another", Film_URL="https://letterboxd.com/film/another/")
    for index, films in enumerate(([first, second], [second, first])):
        bundle = tmp_path / str(index)
        _write_full_html_bundle(bundle, films=films)
        _add_diary(bundle, [
            {**film, "Watched Date": "2026-01-01", "Diary_Entry_ID": f"9{film['Film_ID']}"}
            for film in films
        ])
        _import_bundle(db, profile, bundle)
        states = {
            movie.letterboxd_id: (film.rating, movie.letterboxd_slug, film.legacy_rating_id)
            for film, movie in db.query(ProfileFilm, Movie)
            .join(Movie, ProfileFilm.movie_id == Movie.id)
            .filter(ProfileFilm.removed_at.is_(None))
        }
        # The legacy compatibility table can represent one title/year owner.
        # Its presence or absence must have no bearing on the canonical films.
        legacy = db.query(Rating).one()
        assert states == {"100": (4.5, "shared-title", legacy.id), "101": (2.5, "another", None)}
        assert legacy.letterboxd_id == "100"
        assert legacy.rating == 4.5
        assert profile.avg_rating == 3.5
        assert db.get(ProfileSync, profile.last_profile_sync_id).stats["films"] == 2
        events = (
            db.query(WatchEvent.source_entry_id, Movie.letterboxd_id)
            .join(Movie, WatchEvent.movie_id == Movie.id)
            .filter(WatchEvent.superseded_at.is_(None))
            .all()
        )
        assert sorted(events) == [("9100", "100"), ("9101", "101")]


@pytest.mark.parametrize("db_name", ["database", "postgres_rss"])
def test_resolved_film_aliases_share_current_ratings_likes_and_history(request, db_name, tmp_path):
    db = request.getfixturevalue(db_name)
    db.autoflush = False
    profile = _create_profile(db)
    # A title-only library, a numeric rating and a slug-only diary entry can
    # all describe one work. A replay must also keep the same row identities.
    initial_ids = None
    for step, stars in enumerate((4.5, 3.0, None)):
        root = tmp_path / str(step)
        root.mkdir()
        (root / "films.csv").write_text("Name,Year,Tags\nFixture,2010,Library\n")
        (root / "ratings.csv").write_text(
            "Name,Year,Film_ID,Slug,Rating\n"
            + (f"Fixture,2010,701,fixture,{stars}\n" if stars else "")
        )
        (root / "likes.csv").write_text(
            "Name,Year,Film_ID,Slug\n" + ("Fixture,2010,701,fixture\n" if stars else "")
        )
        (root / "diary.csv").write_text(
            "Name,Year,Slug,Watched Date,Rating,Tags\nFixture,2010,fixture,2024-01-02,2.5,diary\n"
        )
        (root / "reviews.csv").write_text(
            "Name,Year,Film_ID,Slug,Date,Review,Tags\n"
            'Fixture,2010,701,fixture,2024-01-02,Text,"LIBRARY,review"\n'
        )
        _import_bundle(db, profile, root)
        _import_bundle(db, profile, root)

        movie = db.query(Movie).one()
        film = db.query(ProfileFilm).one()
        legacy = db.query(Rating).one()
        watch = db.query(WatchEvent).filter_by(superseded_at=None).one()
        ids = (movie.id, film.id, legacy.id, watch.id)
        if initial_ids is None:
            initial_ids = ids
        assert ids == initial_ids
        assert film.movie_id == legacy.movie_id == watch.movie_id == movie.id
        assert movie.letterboxd_id == legacy.letterboxd_id == "701"
        assert legacy.film_slug == "fixture"
        assert film.rating == legacy.rating == stars
        assert film.is_liked == legacy.is_liked == bool(stars)
        assert film.has_review
        assert film.tags == legacy.tags == ["Library", "diary", "review"]
        assert watch.rating == 2.5
        assert film.latest_watched_date == legacy.watched_date == watch.watched_date


@pytest.mark.parametrize("db_name", ["database", "postgres_rss"])
def test_diary_refresh_clears_omitted_dates_without_retiring_library_rows(request, db_name, tmp_path):
    db = request.getfixturevalue(db_name)
    profile = _create_profile(db)
    initial = tmp_path / "initial"
    films = [_movie("One", 2020, "71", rating=3.5), _movie("Two", 2021, "72", rating=4.0)]
    _write_full_html_bundle(initial, films=films)
    _add_diary(initial, [
        {**film, "Watched Date": "2025-03-02", "Rewatch": "Yes"} for film in films
    ])
    _import_bundle(db, profile, initial)
    assert all(film.rewatch_count == 1 for film in db.query(ProfileFilm))

    for i, data in enumerate(("One,2020,71,2025-03-05\n", "")):
        root = tmp_path / str(i)
        root.mkdir()
        (root / "diary.csv").write_text("Name,Year,Film_ID,Watched Date\n" + data)
        _import_bundle(db, profile, root)
        assert db.query(WatchEvent).filter_by(superseded_at=None).count() == 1 - i
        rows = db.query(ProfileFilm, Rating).join(Rating, Rating.id == ProfileFilm.legacy_rating_id).all()
        assert len(rows) == 2
        for film, legacy in rows:
            keep = legacy.movie_title == "One" and i == 0
            expected = datetime(2025, 3, 5).date() if keep else None
            assert film.first_watched_date == film.latest_watched_date == legacy.watched_date == expected
            assert film.watch_count == int(keep)
            assert film.rewatch_count == 0 and not legacy.is_rewatch
            assert film.removed_at is None
            assert film.rating == legacy.rating == (3.5 if legacy.movie_title == "One" else 4.0)


def test_mixed_csv_ids_remain_literal_even_when_a_neighbor_is_blank(database, tmp_path):
    profile = _create_profile(database)
    bundle = tmp_path / "ids"
    first = _movie("One", 2026, "4000", rating=3.0)
    second = _movie("Two", 2026, "", rating=4.5)
    _write_full_html_bundle(bundle, films=[first, second])
    _add_diary(bundle, [
        {**first, "Watched Date": "2026-01-01", "Diary_Entry_ID": "9007199254740993"},
        {**second, "Watched Date": "2026-01-02", "Diary_Entry_ID": ""},
    ])
    _import_bundle(database, profile, bundle)
    assert database.query(Movie).filter_by(title="One").one().letterboxd_id == "4000"
    event = database.query(WatchEvent).filter(WatchEvent.source_entry_id.isnot(None)).one()
    assert event.source_entry_id == "9007199254740993"


def test_invalid_authoritative_diary_cannot_retire_history_or_acknowledge_gap(database, tmp_path):
    profile = _create_profile(database)
    film = _movie("One", 2026, "4000", rating=3.0)
    good = tmp_path / "good"
    _write_full_html_bundle(good, films=[film])
    _add_diary(good, [{**film, "Watched Date": "2026-01-01", "Diary_Entry_ID": "123"}])
    _import_bundle(database, profile, good)
    original_id = profile.last_profile_sync_id
    database.add(ProfileFeedState(
        profile_id=profile.id, feed_url="https://letterboxd.com/viewer/rss/",
        requires_full_sync=True, reconciliation_reason="rss_window_no_overlap",
    ))
    database.commit()
    bad = tmp_path / "bad"
    _write_full_html_bundle(bad, films=[film])
    _add_diary(bad, [{**film, "Watched Date": "broken", "Diary_Entry_ID": "123"}])
    with pytest.raises(ValueError, match="diary"):
        _import_bundle(database, profile, bad)
    assert profile.last_profile_sync_id == original_id
    assert database.query(WatchEvent).one().superseded_at is None
    assert database.query(ProfileFeedState).one().requires_full_sync
    failed = database.query(ProfileSync).filter_by(status="failed").one()
    failed.started_at = datetime(2020, 1, 1, tzinfo=timezone.utc)
    database.commit()
    with pytest.raises(ValueError, match="diary"):
        _import_bundle(database, profile, bad)
    database.refresh(failed)
    assert failed.started_at.year > 2020
    assert failed.started_at <= failed.completed_at
    assert database.query(ProfileSync).filter_by(status="failed").count() == 1


@pytest.mark.parametrize("contents", [
    'Name,Year\n"unterminated\n',
    "Name,Year\n,2026\n",
    "Wrong header,Year\n",
    "Name,Year\nextra,Shifted,2026\n",
    "Name,Year\nFirst,2026\nTruncated\n",
    "Name,Year,Name\nFirst,2026,Other\n",
    "Name,Year, year \nFirst,2026,2025\n",
    "Name,Year\nFirst,2026\nName,Year\n",
    "Name,Year\nFirst\x00cut,2026\n",
])
def test_unreadable_csv_is_never_an_authoritative_empty_watchlist(database, tmp_path, contents):
    profile = _create_profile(database)
    film = _movie("One", 2026, "4000")
    good = tmp_path / "good"
    _write_full_html_bundle(good, films=[], watchlist=[_watchlist_item(film)])
    _import_bundle(database, profile, good)
    original_id = profile.last_profile_sync_id
    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "watchlist.csv").write_text(contents)
    with pytest.raises(ValueError, match="watchlist.csv"):
        _import_bundle(database, profile, bad)
    assert profile.last_profile_sync_id == original_id
    assert database.query(WatchlistItem).one().removed_at is None


def test_csv_reader_preserves_quoted_records_and_header_only_empties(tmp_path):
    (tmp_path / "reviews.csv").write_bytes(
        b'\xef\xbb\xbfName,Year,Review\r\n"One, Two",2026,"Line 1\r\nLine ""2"", continued"\r\n'
    )
    (tmp_path / "watchlist.csv").write_text("Name,Year\n")
    data = load_profile_data(str(tmp_path), "viewer")
    assert data.reviews.iloc[0].to_dict() == {
        "Name": "One, Two", "Year": 2026, "Review": 'Line 1\r\nLine "2", continued',
    }
    assert data.source_files["reviews.csv"]["row_count"] == 1
    assert data.source_files["watchlist.csv"]["row_count"] == 0
    assert "likes.csv" not in data.source_files


@pytest.mark.parametrize("body", [
    "",
    "Date,Name\n",
    "Date,Name\n2026-01-01\n\nPosition,Name\n",
    "Date,Name\n2026-01-01,One,Two\n\nPosition,Name\n",
    "Date,Name,Name\n2026-01-01,One,Two\n\nPosition,Name\n",
    "Date,Name\n2026-01-01,\n\nPosition,Name\n",
    "Date,Name\n2026-01-01,One\n\n",
    "Date,Name\n2026-01-01,One\nPosition,Name\n1,First\n",
    "Date,Name\n2026-01-01,One\n\nPosition\n",
    "Date,Name\n2026-01-01,One\n\nPosition,Name,Name\n",
    "Date,Name\n2026-01-01,One\n\nPosition,Name,Year\n1,First\n",
    "Date,Name\n2026-01-01,One\n\nPosition,Name\n1,First,2026\n",
    'Date,Name\n2026-01-01,One\n\nPosition,Name\n1,"First\n',
])
def test_incomplete_official_list_export_is_not_an_empty_snapshot(tmp_path, body):
    (tmp_path / "lists").mkdir()
    (tmp_path / "lists" / "broken.csv").write_text("Letterboxd list export v7\n" + body)
    with pytest.raises(ValueError, match="broken.csv"):
        load_profile_data(str(tmp_path), "viewer")


def test_rss_rejects_conflicting_aliases_before_filtering_unchanged_items():
    review = HEAT_ITEM.replace("letterboxd-watch-100", "letterboxd-review-100")
    with pytest.raises(RSSFeedError, match="same diary entry"):
        parse_letterboxd_rss(_feed(HEAT_ITEM, review))


@pytest.mark.parametrize(("key", "value"), [
    ("completed_datasets", None),
    ("requested_datasets", "all"),
    ("unavailable_datasets", {"tags": None}),
])
def test_malformed_manifest_dataset_declarations_are_rejected(database, tmp_path, key, value):
    profile = _create_profile(database)
    bundle = tmp_path / "full"
    _write_full_html_bundle(bundle, films=[])
    manifest = json.loads((bundle / "manifest.json").read_text())
    manifest[key] = value
    (bundle / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="dataset"):
        _import_bundle(database, profile, bundle)
    assert profile.last_profile_sync_id is None


def test_feed_churn_does_not_apply_a_stale_value_from_the_first_window(database):
    profile = _seed_authoritative_baseline(database)
    stale = HEAT_ITEM.replace("Rating>4.0", "Rating>1.0")
    client = FakeSession(FakeResponse(_feed(stale)), FakeResponse(_feed(ARRIVAL_ITEM, stale)))
    poll_profile_feed(database, profile, session=client)
    result = poll_profile_feed(database, profile, session=client)
    assert result["watch_events_created"] == 1
    assert database.get(WatchEvent, 10).rating == 4.0
    assert database.get(ProfileFilm, 10).rating == 4.0
    assert database.get(Rating, 10).rating == 4.0


def test_return_to_a_previous_rss_rating_is_a_real_change(database):
    profile = _seed_authoritative_baseline(database)
    revised = HEAT_ITEM.replace("Rating>4.0", "Rating>3.5")
    for item, expected in [(HEAT_ITEM, 4.0), (revised, 3.5), (HEAT_ITEM, 4.0)]:
        poll_profile_feed(database, profile, session=FakeSession(FakeResponse(_feed(item))))
        assert database.get(ProfileFilm, 10).rating == expected


@pytest.mark.parametrize("db_name", ["database", "postgres_rss"])
def test_ledger_distinguishes_unread_from_empty_and_films_from_diary(request, db_name, tmp_path):
    database = request.getfixturevalue(db_name)
    profile = _create_profile(database)
    bundle = tmp_path / "initial"
    _write_full_html_bundle(bundle, films=[_movie("One", 2026, "1", rating=3.5)])
    _import_bundle(database, profile, bundle)
    rows = {row["dataset"]: row for row in build_ledger(database, [profile])["surfaces"]}
    assert rows["comments"]["profiles_covered"] == 0
    assert rows["comments"]["last_run"] is None
    assert rows["films"]["surface"] == "Films"
    assert rows["films"]["rows"] == 1
    assert rows["diary"]["rows"] == 0
    assert rows["diary"]["profiles_covered"] == 1
    assert rows["diary"]["count_mismatches"] == 0

    # A discrepancy in a historical authoritative read must not be shown
    # as complete merely because the import itself finished.
    database.query(SyncDataset).filter_by(dataset_name="films").one().source_row_count = 2
    database.flush()
    film = next(row for row in build_ledger(database, [profile])["surfaces"] if row["dataset"] == "films")
    assert film["count_mismatches"] == 1
    assert "counts differ" in film["result"]


def test_feed_activity_does_not_advance_the_profile_read_date(database):
    profile = _seed_authoritative_baseline(database)
    baseline = database.get(ProfileSync, profile.last_profile_sync_id)
    poll_profile_feed(database, profile, session=FakeSession(FakeResponse(_feed(ARRIVAL_ITEM))))
    freshness = build_watch_event_freshness(database, [profile])["profiles"][0]
    assert freshness["watch_events"] == 2
    assert datetime.fromisoformat(freshness["last_read_at"]) == baseline.completed_at.replace(tzinfo=timezone.utc)


def test_seed_cannot_downgrade_a_current_rating_to_an_old_diary_value(database):
    profile = _seed_authoritative_baseline(database)
    database.get(ProfileFilm, 10).rating = 4.5
    database.get(Rating, 10).rating = 4.5
    database.commit()
    poll_profile_feed(database, profile, session=FakeSession(FakeResponse(_feed(HEAT_ITEM))))
    assert database.get(WatchEvent, 10).rating == 4.0
    assert database.get(ProfileFilm, 10).rating == database.get(Rating, 10).rating == 4.5


def test_omitted_rss_flags_and_new_response_validators(database):
    profile = _seed_authoritative_baseline(database)
    first = HEAT_ITEM.replace("Like>No", "Like>Yes").replace("rewatch>No", "rewatch>Yes")
    missing = first.replace("<letterboxd:memberLike>Yes</letterboxd:memberLike>", "").replace(
        "<letterboxd:rewatch>Yes</letterboxd:rewatch>", ""
    ).replace("Rating>4.0", "Rating>3.0")
    client = FakeSession(
        FakeResponse(_feed(HEAT_ITEM)),
        FakeResponse(_feed(first), headers={"ETag": '"a"', "Last-Modified": "Wed, 29 Jul 2026 10:00:00 GMT"}),
        FakeResponse(_feed(missing)),
        FakeResponse(_feed(missing)),
    )
    for _ in range(4):
        poll_profile_feed(database, profile, session=client)
    event = database.get(WatchEvent, 10)
    assert event.is_liked and event.is_rewatch
    assert database.get(ProfileFilm, 10).is_liked
    assert database.get(Rating, 10).is_liked
    assert event.rating == 3.0
    assert "If-None-Match" in client.calls[2][1]["headers"]
    assert "If-None-Match" not in client.calls[3][1]["headers"]
    assert "If-Modified-Since" not in client.calls[3][1]["headers"]


@pytest.mark.parametrize("username", ["0007", "none", "null", "nan"])
def test_official_export_keeps_literal_username(tmp_path, username):
    (tmp_path / "profile.csv").write_text(f"Username\n{username}\n")
    assert load_profile_data(str(tmp_path), "filename").username == username


def test_log_date_cannot_fill_a_missing_watch_date(database, tmp_path):
    profile = _create_profile(database)
    (tmp_path / "diary.csv").write_text("Date,Name,Year,Watched Date\n2026-01-01,One,2026,\n")
    with pytest.raises(ValueError, match="diary"):
        _import_bundle(database, profile, tmp_path)
    assert database.query(WatchEvent).count() == 0


def test_historical_ratings_stay_on_the_diary_when_a_current_rating_is_cleared(database, tmp_path):
    profile = _create_profile(database)
    for stage, rating in (("rated", 4.0), ("cleared", None)):
        film = _movie("One", 2026, "4000", rating=rating)
        bundle = tmp_path / stage
        _write_full_html_bundle(bundle, films=[film])
        _add_diary(bundle, [{**film, "Rating": 3.5, "Watched Date": "2026-01-01"}])
        _import_bundle(database, profile, bundle)
        assert database.query(WatchEvent).one().rating == 3.5
        assert database.query(ProfileFilm).one().rating == rating
        assert database.query(Rating).one().rating == rating
        assert database.get(ProfileSync, profile.last_profile_sync_id).stats["ratings"] == int(bool(rating))


def test_out_of_scale_ratings_cannot_enter_the_half_star_distribution(database, tmp_path):
    profile = _create_profile(database)
    (tmp_path / "ratings.csv").write_text("Name,Year,Rating\nOne,2026,4.25\n")
    _import_bundle(database, profile, tmp_path)
    assert database.query(ProfileFilm).one().rating is None
    assert database.query(Rating).one().rating is None
    malformed = HEAT_ITEM.replace("Rating>4.0", "Rating>4.25")
    assert parse_letterboxd_rss(_feed(malformed))[0].rating is None


def test_full_snapshot_rejects_repeated_viewing_ids(database, tmp_path):
    profile = _create_profile(database)
    one = _movie("One", 2026, "4000")
    two = _movie("Two", 2026, "4001")
    bundle = tmp_path / "full"
    _write_full_html_bundle(bundle, films=[one, two])
    _add_diary(bundle, [
        {**one, "Watched Date": "2026-01-01", "Diary_Entry_ID": "123"},
        {**two, "Watched Date": "2026-01-02", "Diary_Entry_ID": "123"},
    ])
    with pytest.raises(ValueError, match="Duplicate viewing ID"):
        _import_bundle(database, profile, bundle)
    assert database.query(WatchEvent).count() == 0


def test_partial_coverage_preserves_skipped_content_and_rejects_stale_files(database, tmp_path):
    profile = _create_profile(database)
    bundle = tmp_path / "full"
    _write_full_html_bundle(bundle, films=[_movie("One", 2026, "4000")])
    manifest = json.loads((bundle / "manifest.json").read_text())
    manifest["unavailable_datasets"] = {"liked_reviews": "operator skipped"}
    (bundle / "manifest.json").write_text(json.dumps(manifest))
    _import_bundle(database, profile, bundle)
    assert database.get(ProfileSync, profile.last_profile_sync_id).coverage["is_partial"] is True
    (bundle / "likes").mkdir()
    (bundle / "likes" / "reviews.csv").write_text("Date,Content\n,stale\n")
    with pytest.raises(ValueError, match="Unavailable datasets"):
        _import_bundle(database, profile, bundle)


def test_empty_flat_list_retires_members_only_after_memberships_are_observed(database, tmp_path):
    profile = _create_profile(database)
    film = _movie("Echo", 2026, "1")
    for stage in ("present", "skipped", "empty"):
        bundle = tmp_path / stage
        _write_full_html_bundle(bundle, films=[film])
        count = int(stage == "present")
        (bundle / "lists.csv").write_text(
            f"Title,Film_Count,URL\nPicks,{count},/viewer/list/picks/\n"
        )
        manifest = json.loads((bundle / "manifest.json").read_text())
        manifest["counts"].update(lists=1, list_items=count)
        if stage == "present":
            (bundle / "list_items.csv").write_text(
                "List_Name,List_URL,Position,Name,Year,Film_ID\nPicks,/viewer/list/picks/,1,Echo,2026,1\n"
            )
        elif stage == "skipped":
            (bundle / "list_items.csv").unlink()
            manifest["completed_datasets"].remove("list_items")
            manifest["unavailable_datasets"] = {"list_items": "not visible"}
        (bundle / "manifest.json").write_text(json.dumps(manifest))
        _import_bundle(database, profile, bundle)
        assert (database.query(MovieListItem).one().removed_at is None) == (stage != "empty")
    assert build_removed(database, [profile])["removed"][0]["kind"] == "list item"


def _private_picks(db, profile, bundle):
    (bundle / "lists").mkdir(parents=True)
    (bundle / "lists" / "picks.csv").write_text(
        'Letterboxd list export v7\nDate,Name,URL,Description\n'
        '2026-01-01,Picks,https://boxd.it/demoA,"One,\ntwo"\n\n'
        'Position,Name,Year,URL,Description\n'
        '1,Private film,2026,https://boxd.it/demo-one,"Private,\nnotes"\n'
    )
    _import_bundle(db, profile, bundle)
    saved = db.query(MovieList).one()
    assert not saved.is_public
    assert saved.description == "One,\ntwo"
    assert saved.items[0].notes == "Private,\nnotes"
    return saved


def test_public_namesake_never_inherits_private_list_or_notes(postgres_rss, tmp_path):
    db = postgres_rss
    db.autoflush = False
    profile = _create_profile(db)
    private = _private_picks(db, profile, tmp_path / "before")
    assert private.source_list_key == "url:https://boxd.it/demoA"
    # Older versions case-folded every URL when generating the stored key.
    private.source_list_key = private.source_list_key.casefold()
    db.commit()
    # These short URLs denote different lists even though their paths only
    # differ in case. A missing list_items.csv supplies no members.
    public = tmp_path / "public"
    public.mkdir()
    (public / "lists.csv").write_text(
        "Title,URL,Public,Film_Count\nPicks,https://boxd.it/demoa,Yes,4\n"
    )
    _import_bundle(db, profile, public)
    assert not private.is_public and private.removed_at is None
    assert private.letterboxd_url == "https://boxd.it/demoA"
    assert private.source_list_key == "url:https://boxd.it/demoA"
    assert private.items[0].removed_at is None
    assert private.items[0].notes == "Private,\nnotes"
    visible = db.query(MovieList).filter_by(is_public=True).one()
    assert visible.id != private.id and visible.items == []
    peer = Profile(username="other_viewer", is_active=True, scraping_status="completed")
    db.add(peer)
    db.commit()
    service = InsightsService(db, allowed_profile_ids=[profile.id, peer.id])
    group = [profile.username, peer.username]
    assert [row["id"] for row in service.public_lists(group, limit=10)["lists"]] == [visible.id]
    result = service.watch_together(
        group, mode="list_mission", region="ALL", list_id=visible.id,
        limit=10, max_runtime=None, genre=None, availability=None,
    )
    assert result["recommendations"] == []
    ambiguous = tmp_path / "unnamed"
    ambiguous.mkdir()
    (ambiguous / "list_items.csv").write_text("List_Name,Name,Year\nPICKS,Another,2026\n")
    with pytest.raises(ValueError, match="Ambiguous"):
        _import_bundle(db, profile, ambiguous)
    assert visible.items == [] and private.items[0].removed_at is None


@pytest.mark.parametrize("header,row", [
    ("Public", "unknown"),
    ("Private", "unknown"),
    ("Public,Private", "Yes,Yes"),
    ("Public,Is_Public", "Yes,No"),
])
def test_unverified_or_conflicting_publication_flags_remain_private(database, tmp_path, header, row):
    profile = _create_profile(database)
    (tmp_path / "lists.csv").write_text(f"Title,{header}\nPicks,{row}\n")
    (tmp_path / "list_items.csv").write_text("List_Name,Name,Year\nPicks,First,2026\n")
    _import_bundle(database, profile, tmp_path)
    assert database.query(MovieList).one().is_public is False


def test_private_members_require_a_new_membership_read_before_publication(postgres_rss, tmp_path):
    # Replacement at position 1 depends on PostgreSQL's partial unique index.
    db = postgres_rss
    profile = _create_profile(db)
    saved = _private_picks(db, profile, tmp_path / "before")
    for stage in ("missing", "unmatched", "complete"):
        bundle = tmp_path / stage
        bundle.mkdir()
        (bundle / "lists.csv").write_text(
            "Title,URL,Public,Film_Count\nNew title,https://boxd.it/demoA,Yes,1\n"
        )
        if stage != "missing":
            (bundle / "list_items.csv").write_text(
                "List_Name,Name,Year,Notes\n"
                + ("New title,Fresh,2026,Shared note\n" if stage == "complete" else "")
            )
        _import_bundle(db, profile, bundle)
        assert db.query(MovieList).one().id == saved.id
        assert saved.is_public == (stage == "complete")
        active_notes = [item.notes for item in saved.items if item.removed_at is None]
        assert active_notes == (["Shared note"] if stage == "complete" else ["Private,\nnotes"])


def test_ambiguous_missing_url_and_conflicting_visibility_fail_closed(database, tmp_path):
    profile = _create_profile(database)
    (tmp_path / "lists.csv").write_text(
        "Title,URL,Public\nPicks,/viewer/list/one/,Yes\npicks,/viewer/list/two/,Yes\n"
    )
    (tmp_path / "list_items.csv").write_text(
        "List_Name,List_URL,Name,Year,List_Private\n"
        "Picks,/viewer/list/one/,First,2026,No\n"
        "Picks,/viewer/list/one/,Second,2026,Yes\n"
        "picks,/viewer/list/two/,Third,2026,No\n"
    )
    _import_bundle(database, profile, tmp_path)
    public = database.query(MovieList).filter_by(is_public=True).one()
    private = database.query(MovieList).filter_by(is_public=False).one()
    assert len(private.items) == 2 and len(public.items) == 1
    (tmp_path / "list_items.csv").write_text("List_Name,Name,Year\nPicks,New,2026\n")
    with pytest.raises(ValueError, match="Ambiguous"):
        _import_bundle(database, profile, tmp_path)
    assert len(private.items) == 2 and not private.is_public
    assert len(public.items) == 1


def test_official_header_only_list_can_replace_members_but_truncation_cannot(database, tmp_path):
    profile = _create_profile(database)
    saved = _private_picks(database, profile, tmp_path)
    path = tmp_path / "lists" / "picks.csv"
    head = path.read_text().split("Position,Name", 1)[0]
    path.write_text(head)
    with pytest.raises(ValueError, match="picks.csv"):
        _import_bundle(database, profile, tmp_path)
    assert saved.items[0].removed_at is None
    path.write_text(head + "Position,Name,Year,URL,Description\n")
    _import_bundle(database, profile, tmp_path)
    assert saved.items[0].removed_at is not None
    assert saved.movie_count == 0 and not saved.is_public


def test_one_official_list_file_does_not_retire_a_missing_namesake(database, tmp_path):
    profile = _create_profile(database)
    earlier = _private_picks(database, profile, tmp_path / "first")
    later = tmp_path / "second"
    (later / "lists").mkdir(parents=True)
    (later / "lists" / "picks.csv").write_text(
        "Letterboxd list export v7\nDate,Name,URL\n"
        "2026-01-02,Picks,https://boxd.it/demoB\n\nPosition,Name,Year\n1,Other,2026\n"
    )
    _import_bundle(database, profile, later)
    active = database.query(MovieList).filter_by(removed_at=None).all()
    assert len(active) == 2 and all(not row.is_public for row in active)
    assert earlier.items[0].removed_at is None and earlier.items[0].notes == "Private,\nnotes"


def test_official_list_metadata_and_memberships_have_independent_counts(database, tmp_path):
    profile = _create_profile(database)
    (tmp_path / "lists").mkdir()
    (tmp_path / "lists" / "picks.csv").write_text(
        "Letterboxd list export v7\nDate,Name,Tags,URL,Description\n"
        "2026-01-01,Picks,,https://boxd.it/demo-list,\n\n"
        "Position,Name,Year,URL,Description\n"
        "1,First,2026,https://boxd.it/demo-one,\n"
        "2,Second,2026,https://boxd.it/demo-two,\n"
    )
    _import_bundle(database, profile, tmp_path)
    movie_list = database.query(MovieList).one()
    assert movie_list.letterboxd_url == "https://boxd.it/demo-list"
    assert movie_list.is_public is False
    for name, expected in (("lists", 1), ("list_items", 2)):
        dataset = database.query(SyncDataset).filter_by(dataset_name=name).one()
        assert dataset.source_row_count == dataset.imported_row_count == expected
    movie_list.removed_at = datetime.now(timezone.utc)
    database.commit()
    summary = build_lost_list_films(database, [profile], limit=1)
    assert summary["count"] == 2
    assert len(summary["films"]) == 1
    database.query(MovieListItem).filter_by(position=1).one().removed_at = movie_list.removed_at
    database.commit()
    summary = build_lost_list_films(database, [profile])
    assert summary["count"] == 1
    assert summary["films"][0]["position"] == 2


def test_failed_refresh_and_required_reconciliation_take_priority_over_generic_status(database):
    profile = _seed_authoritative_baseline(database)
    baseline = database.get(ProfileSync, profile.last_profile_sync_id)
    database.add(ProfileSync(
        profile_id=profile.id, source_kind="full_html_upload", source_fingerprint="failed",
        importer_version="5", status="failed", started_at=baseline.started_at + timedelta(hours=1),
        error_message="private error details",
    ))
    database.add(ProfileFeedState(
        profile_id=profile.id, feed_url="https://letterboxd.com/viewer/rss/",
        consecutive_failures=1, last_http_status=200, requires_full_sync=True,
        reconciliation_reason="rss_window_no_overlap",
    ))
    database.commit()
    importer = build_importers(database, [profile])["profiles"][0]
    assert importer["importer_version"] == baseline.importer_version
    assert "Latest import failed" in importer["missing"]
    assert "private error details" not in str(importer)
    feed = build_feeds(database, [profile])["feeds"][0]
    assert "full import" in feed["why"]
    assert "HTTP 200" not in feed["why"]


def test_health_counts_have_a_fixed_query_budget_and_ignore_removed_rows(database):
    profiles = [
        Profile(username=f"fixture{i}", is_active=True, reported_total_lists=1)
        for i in range(10)
    ]
    database.add_all(profiles)
    database.flush()
    database.add(MovieList(
        profile_id=profiles[0].id, name="Gone", removed_at=datetime.now(timezone.utc),
    ))
    database.commit()
    selects = []

    def count_selects(_conn, _cursor, statement, *_args):
        if statement.lstrip().startswith("SELECT"):
            selects.append(statement)

    engine = database.get_bind()
    event.listen(engine, "before_cursor_execute", count_selects)
    try:
        build_counts(database, profiles)
        private = build_private(database, profiles)
        build_watch_event_freshness(database, profiles)
        build_ledger(database, profiles)
    finally:
        event.remove(engine, "before_cursor_execute", count_selects)
    assert len(private["profiles"]) == 10
    assert len(selects) == 7


def test_repeat_import_batches_known_movie_lookups_and_rating_writes(postgres_rss, tmp_path):
    db = postgres_rss
    profile = _create_profile(db)
    for pass_number in (1, 2):
        bundle = tmp_path / str(pass_number)
        films = [_movie(f"Title {i}", 2026, str(5000 + i), rating=pass_number) for i in range(32)]
        _write_full_html_bundle(bundle, films=films)
        statements = []

        def record(_conn, _cursor, statement, *_args):
            statements.append(" ".join(statement.split()))

        engine = db.get_bind()
        event.listen(engine, "before_cursor_execute", record)
        try:
            _import_bundle(db, profile, bundle)
        finally:
            event.remove(engine, "before_cursor_execute", record)

    lookups = sum("FROM movies WHERE movies.letterboxd_id" in sql for sql in statements)
    updates = sum(sql.startswith("UPDATE ratings SET") for sql in statements)
    assert (lookups, updates) == (1, 1)
    assert db.query(ProfileFilm).filter_by(rating=2).count() == len(films)
    assert db.query(Rating).filter_by(rating=2).count() == len(films)
