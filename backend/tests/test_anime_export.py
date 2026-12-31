"""Synthetic MAL exports only; no personal attachment belongs in git."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
import gzip
import os
from threading import Barrier
import uuid
from xml.sax.saxutils import escape

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from api.routes.anime import router
from auth import ClerkUser, get_current_user
from database.connection import get_db
from database.models import (
    AppUser, PersonalAnimeImport, AnimeMetadataCache, AnimeMetadataPublication,
    PersonalAnimeSync,
)
from services.anime_export import (
    AnimeImportError, MAX_UPLOAD_BYTES, MAX_XML_BYTES, import_snapshot, parse_export,
    snapshot_response, summarize,
)
from services import anime_export
from services.anime_metadata import publish_metadata_batch


def xml_export(rows=None, **header):
    rows = rows if rows is not None else [{}]
    info = {"user_id": "123", "user_name": "anime_owner", "user_export_type": "1", "user_total_anime": str(len(rows)), **header}
    values = ["<myanimelist><myinfo>", *(f"<{k}>{escape(v)}</{k}>" for k, v in info.items()), "</myinfo>"]
    for i, changes in enumerate(rows, 1):
        row = {"series_animedb_id": str(i), "series_title": f"Fixture Anime {i}", "series_type": "TV", "series_episodes": "12", "my_watched_episodes": "12", "my_start_date": "2025-01-01", "my_finish_date": "2025-01-03", "my_score": "8", "my_status": "Completed", "my_times_watched": "0", "my_rewatching": "0", **changes}
        values += ["<anime>", *(f"<{k}>{escape(v)}</{k}>" for k, v in row.items() if v is not None), "</anime>"]
    return ("".join(values) + "</myanimelist>").encode()


def test_plain_and_gzip_normalize_to_the_same_snapshot():
    raw = xml_export([{"series_title": 'A & B <not markup>', "my_score": "0", "series_episodes": "0", "my_start_date": "0000-00-00"}])
    plain = parse_export(raw)
    assert parse_export(gzip.compress(raw)) == plain
    row = plain['entries'][0]
    assert row['title'] == 'A & B <not markup>'
    assert row['score'] is None and row['episodes'] is None
    assert row['started_date'] is None and row['start_precision'] == 'missing'


@pytest.mark.parametrize('missing', [None, '', '  '])
def test_absent_xml_fields_do_not_claim_low_priority_or_zero_rewatches(missing):
    raw = xml_export([dict(my_priority=missing, my_times_watched=missing, my_rewatching=missing)])
    row, = parse_export(raw)['entries']
    assert row['priority'] == 'UNKNOWN'
    assert row['times_watched_raw'] is None
    assert row['is_rewatching'] is None


def test_explicit_xml_defaults_keep_their_identity_and_only_observed_fields_compare(db):
    owner = db.get(AppUser, 1)
    low = xml_export([dict(my_priority='LOW', my_times_watched='0', my_rewatching='0')])
    high = xml_export([dict(my_priority='HIGH', my_times_watched='2', my_rewatching='1')])
    missing = xml_export([dict(my_times_watched=None, my_rewatching=None)])
    first, _ = import_snapshot(db, owner, high, 'high.xml')
    second, _ = import_snapshot(db, owner, missing, 'missing.xml')
    third, _ = import_snapshot(db, owner, low, 'low.xml')
    # Digests of the original normalized entries with explicit source values.
    assert first.source_hash == '5f3bc47dd8856327406b92af32fa9871a789e00fe88bf38040d54ebd324f996c'
    assert third.source_hash == 'ea78eda2b739864301e094080a0d9480a213d7dc23b289fbb77e49db98206bdd'
    assert first.id < second.id < third.id
    duplicate, created = import_snapshot(db, owner, gzip.compress(missing), 'missing.xml.gz')
    assert not created and duplicate.id == second.id
    for before, after in ((first, second), (second, third)):
        comparison = anime_export.compare_snapshots(db, owner.id, before.id, after.id)
        assert comparison['counts']['unchanged'] == 1
        assert comparison['changes'] == []
    change, = anime_export.compare_snapshots(db, owner.id, first.id, third.id)['changes']
    assert change['fields'] == ['is_rewatching', 'priority', 'times_watched_raw']
    assert change['before']['is_rewatching'] is True and change['after']['is_rewatching'] is False
    assert change['before']['times_watched_raw'] == 2 and change['after']['times_watched_raw'] == 0


@pytest.mark.parametrize('value,precision', [('2025', 'partial'), ('2025-04', 'partial'), ('2025-04-00', 'partial'), ('2025-00-00', 'partial'), ('2025-02-30', 'invalid'), ('2025-00-12', 'invalid')])
def test_partial_and_invalid_dates_are_preserved_not_guessed(value, precision):
    row = parse_export(xml_export([{'my_start_date': value}]))['entries'][0]
    assert row['start_raw'] == value and row['started_date'] is None
    assert row['start_precision'] == precision


@pytest.mark.parametrize('changes', [{'my_score': '-1'}, {'my_score': '11'}, {'my_score': '4.5'}, {'series_animedb_id': '0'}, {'my_status': 'Fake'}, {'my_watched_episodes': '-1'}, {'series_title': ''}, {'my_rewatching': '2'}])
def test_invalid_required_values_reject_the_entire_import(changes):
    with pytest.raises(AnimeImportError):
        parse_export(xml_export([{}, changes]))


@pytest.mark.parametrize('content', [b'not xml', b'<myanimelist>', b'', b'x' * (MAX_UPLOAD_BYTES + 1), gzip.compress(b'x' * (MAX_XML_BYTES + 1)), gzip.compress(xml_export())[:-4]])
def test_bad_or_unbounded_inputs_rejected(content):
    with pytest.raises(AnimeImportError):
        parse_export(content)


@pytest.mark.parametrize('raw', [
    b'<?xml version="1.0" encoding="unknown-encoding"?>' + xml_export(),
    b'<?xml version="1.0" encoding="utf-32"?>' + xml_export(),
    xml_export().replace(b'<my_score>8', b'<my_score>8<extra/>0'),
    xml_export().replace(b'<user_id>123', b'<user_id>123<extra/>4'),
])
def test_reject_unsupported_encodings_and_non_scalar_fields(raw):
    with pytest.raises(AnimeImportError):
        parse_export(raw)


@pytest.mark.parametrize('encoding', ['utf-8', 'utf-16'])
def test_entities_and_document_types_rejected_at_parser_level(encoding):
    text = '<!DOCTYPE myanimelist [<!ENTITY x SYSTEM "file:///etc/passwd">]>' + xml_export().decode().replace('Fixture Anime 1', '&x;')
    with pytest.raises(AnimeImportError, match='document types'):
        parse_export(text.encode(encoding))


def test_duplicates_header_mismatches_and_manga_are_rejected():
    for raw in [xml_export([{}, {'series_animedb_id': '1'}]), xml_export(user_total_anime='2'), xml_export(user_total_completed='9'), xml_export(user_export_type='2'), xml_export().replace(b'</myinfo>', b'<user_id>456</user_id></myinfo>')]:
        with pytest.raises(AnimeImportError):
            parse_export(raw)


def test_summary_preserves_grain_and_uses_honest_denominators():
    entries = parse_export(xml_export([
        {'my_score': '10'},
        {'my_score': '0', 'my_finish_date': '0000-00-00'},
        {'my_status': 'Watching', 'my_score': '6', 'my_watched_episodes': '3', 'my_finish_date': '0000-00-00'},
        {'my_status': 'Plan to Watch', 'my_score': '0', 'my_watched_episodes': '0', 'series_episodes': '0', 'my_start_date': '0000-00-00', 'my_finish_date': '0000-00-00'},
    ]))['entries']
    result = summarize(entries, today=date(2025, 12, 31))
    assert (result['total'], result['completed'], result['rated'], result['unrated']) == (4, 2, 2, 2)
    assert result['mean_score'] == result['median_score'] == 8
    assert result['episodes_watched'] == 27
    assert result['completion_percent'] == 50
    assert result['dated_completions'] == result['undated_completions'] == 1
    assert result['years'] == [{'period': '2025', 'started': 3, 'completed': 1}]
    assert result['median_elapsed_days'] == 2 and result['duration_sample'] == 1
    assert result['known_queue_remaining'] == 9
    assert sum(row['count'] for row in result['scores']) == result['rated']
    assert sum(row['count'] for row in result['statuses']) == result['total']


def test_future_dates_and_reversed_spans_do_not_make_fake_duration_stats():
    rows = parse_export(xml_export([
        {'my_start_date': '2025-01-05', 'my_finish_date': '2025-01-02'},
        {'my_finish_date': '2099-01-01'},
        {'my_start_date': '2025-01-03', 'my_finish_date': '2025-01-03', 'my_watched_episodes': '13'},
    ]))['entries']
    result = summarize(rows, today=date(2026, 1, 1))
    assert result['dated_completions'] == 2
    assert result['duration_sample'] == result['same_day_completions'] == 1
    assert result['median_elapsed_days'] == 0
    assert result['issues']['progress_exceeds_total'] == result['issues']['future_date'] == result['issues']['finish_before_start'] == 1
    assert rows[-1]['episodes_watched'] == 13  # never silently clamp source values


def test_completion_coverage_separates_missing_future_and_usable_finish_dates():
    rows = parse_export(xml_export([
        {'my_start_date': '2025-06-01', 'my_finish_date': '2025-06-03'},
        {'my_finish_date': '2025-06-04'},
        {'my_finish_date': '2025-06-00'},
        {'my_finish_date': '2025-02-30'},
        {'my_status': 'Watching', 'my_finish_date': '2025-06-04'},
    ]))['entries']
    result = summarize(rows, today=date(2025, 6, 3))
    assert result['completed'] == 4
    assert result['dated_completions'] == 1
    assert result['undated_completions'] == 2
    assert result['future_completions'] == 1
    assert result['issues']['future_date'] == 2
    assert sum(period['completed'] for period in result['months']) == 1
    assert summarize(rows, today=date(2025, 6, 4))['future_completions'] == 0


def test_empty_and_unscored_lists_do_not_invent_zero_ratings():
    for raw in [xml_export([]), xml_export([{'my_score': '0'}])]:
        summary = summarize(parse_export(raw)['entries'])
        assert summary['mean_score'] is None and summary['median_score'] is None


@pytest.fixture()
def db():
    engine = create_engine('sqlite:///:memory:', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    AppUser.__table__.create(engine)
    PersonalAnimeImport.__table__.create(engine)
    AnimeMetadataCache.__table__.create(engine)
    AnimeMetadataPublication.__table__.create(engine)
    PersonalAnimeSync.__table__.create(engine)
    with Session(engine, expire_on_commit=False) as session:
        session.add_all([AppUser(id=1, clerk_user_id='owner', primary_profile_required=False), AppUser(id=2, clerk_user_id='other', primary_profile_required=False)])
        session.commit()
        yield session
    engine.dispose()


def test_imports_are_private_idempotent_and_preserve_history(db):
    owner = db.get(AppUser, 1)
    first, created = import_snapshot(db, owner, xml_export(), '../../anime.xml')
    assert created and first.filename == 'anime.xml'
    first.source_hash = '0' * 64  # Simulate a pre-canonical raw XML digest.
    first.payload = {key: value for key, value in first.payload.items() if key != 'source'}
    db.commit()
    same, created = import_snapshot(db, owner, gzip.compress(xml_export()), 'anime.xml.gz')
    assert not created and same.id == first.id
    formatted = xml_export().replace(b'<myanimelist>', b'<myanimelist>\n<!-- formatting only -->\n')
    same, created = import_snapshot(db, owner, formatted, 'formatted.xml')
    assert not created and same.id == first.id
    second, _ = import_snapshot(db, owner, xml_export([{'my_score': '9'}]), 'new.xml')
    assert snapshot_response(db, 1)['entries'][0]['score'] == 9
    assert snapshot_response(db, 1, snapshot_id=first.id)['entries'][0]['score'] == 8
    assert len(snapshot_response(db, 1)['history']) == 2
    assert snapshot_response(db, 2, snapshot_id=second.id) == {'snapshot': None}
    assert snapshot_response(db, 2) == {'snapshot': None}
    import_snapshot(db, owner, xml_export(), 'old.xml')
    assert snapshot_response(db, 1)['snapshot']['id'] == second.id  # old duplicate cannot replace latest
    with pytest.raises(AnimeImportError):
        import_snapshot(db, owner, xml_export(user_id='456'), 'wrong-account.xml')
    db.rollback()
    with pytest.raises(AnimeImportError):
        import_snapshot(db, owner, xml_export(user_total_anime='9'), 'truncated.xml')
    assert db.query(PersonalAnimeImport).count() == 2


@pytest.mark.parametrize("legacy", [False, True])
def test_semantically_identical_entry_order_uses_one_canonical_snapshot(db, legacy):
    owner = db.get(AppUser, 1)
    rows = [
        {'series_animedb_id': '2', 'series_title': 'Second'},
        {'series_animedb_id': '1', 'series_title': 'First'},
    ]
    first, created = import_snapshot(db, owner, xml_export(rows), 'ordered.xml')
    assert created
    if legacy:
        first.source_hash = '0' * 64
        first.payload = {key: value for key, value in first.payload.items() if key != 'source'}
        db.commit()
    same, created = import_snapshot(db, owner, xml_export(list(reversed(rows))), 'reordered.xml')
    assert not created and same.id == first.id
    assert db.query(PersonalAnimeImport).count() == 1


def test_snapshot_count_refuses_only_new_rows_and_never_evicts_history(db, monkeypatch):
    owner = db.get(AppUser, 1)
    monkeypatch.setattr(anime_export, 'MAX_SNAPSHOTS_PER_OWNER', 3)
    saved = [
        import_snapshot(db, owner, xml_export([{'my_score': str(score)}]), f'{score}.xml')[0].id
        for score in range(1, 4)
    ]
    with pytest.raises(anime_export.AnimeStorageLimit):
        import_snapshot(db, owner, xml_export(), 'too-many.xml')
    db.rollback()
    duplicate, created = import_snapshot(db, owner, xml_export([{'my_score': '1'}]), 'again.xml')
    assert not created and duplicate.id == saved[0]
    assert [row["id"] for row in snapshot_response(db, 1)["history"]] == saved[::-1]
    assert import_snapshot(db, db.get(AppUser, 2), xml_export(), 'other.xml')[1]


def test_snapshot_bytes_use_database_encoding_and_allow_exact_budget(db, monkeypatch):
    owner = db.get(AppUser, 1)
    first, _ = import_snapshot(db, owner, xml_export([{'series_title': '日本語'}]), '1.xml')
    size = db.scalar(text("SELECT length(CAST(payload AS BLOB)) FROM personal_anime_imports"))
    monkeypatch.setattr(anime_export, 'MAX_STORED_BYTES_PER_OWNER', 2 * size - 1)
    second = xml_export([{'series_title': '日本語', 'my_score': '7'}])
    with pytest.raises(anime_export.AnimeStorageLimit):
        import_snapshot(db, owner, second, '2.xml')
    db.rollback()
    assert snapshot_response(db, 1)['snapshot']['id'] == first.id
    monkeypatch.setattr(anime_export, 'MAX_STORED_BYTES_PER_OWNER', 2 * size)
    assert import_snapshot(db, owner, second, '2.xml')[1]
    assert db.query(PersonalAnimeImport).count() == 2


def test_postgres_snapshot_budget_serializes_parallel_writers(monkeypatch):
    """Competing imports must see each other's committed quota usage."""
    from backend.tests.test_additive_migrations import _validated_test_database_url

    url = os.getenv("SPYBOXD_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set SPYBOXD_TEST_DATABASE_URL for snapshot concurrency checks.")
    schema = f"spyboxd_anime_test_{uuid.uuid4().hex[:16]}"
    engine = create_engine(_validated_test_database_url(url),
                           connect_args={"options": f"-csearch_path={schema} -cstatement_timeout=10000"})
    with engine.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    try:
        for model in (AppUser, PersonalAnimeImport, AnimeMetadataCache, AnimeMetadataPublication):
            model.__table__.create(engine)
        with Session(engine) as session:
            owner = AppUser(id=1, clerk_user_id="fixture", primary_profile_required=False)
            session.add(owner)
            session.commit()
            first, _ = import_snapshot(session, owner, xml_export([{"series_title": "秋"}]), "1.xml")
            first_id = first.id
            size = session.scalar(text("SELECT octet_length(payload::text) FROM personal_anime_imports"))
            # Simulate the legacy XML digest and payload, then reimport it.
            first.payload = {k: v for k, v in first.payload.items() if k != 'source'}
            first.source_hash = "0" * 64
            session.commit()
            assert not import_snapshot(session, owner, xml_export([{"series_title": "秋"}]), "copy.xml")[1]
            legacy_size = session.scalar(text("SELECT octet_length(payload::text) FROM personal_anime_imports"))

        # Two distinct same-sized snapshots compete for exactly one free slot.
        monkeypatch.setattr(anime_export, 'MAX_STORED_BYTES_PER_OWNER', legacy_size + size)
        ready = Barrier(2, timeout=10)

        def publish(title):
            with Session(engine) as session:
                owner = session.get(AppUser, 1)
                ready.wait()
                try:
                    return import_snapshot(session, owner, xml_export([{"series_title": title}]), "2.xml")[1]
                except anime_export.AnimeStorageLimit:
                    return False

        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(publish, ["夏", "冬"])) == [False, True]
        with Session(engine) as session:
            total = session.scalar(text("SELECT sum(octet_length(payload::text)) FROM personal_anime_imports"))
            assert total == legacy_size + size
            result = snapshot_response(session, 1)
            assert [row["titles"] for row in result["history"]] == [1, 1]
            assert result["history"][-1]["id"] == first_id
            assert result["snapshot"]["fingerprint_basis"] == "normalized XML list"
            assert snapshot_response(session, 1, snapshot_id=first_id)["snapshot"]["fingerprint_basis"] == "decompressed XML"
    finally:
        with engine.begin() as conn:
            conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        engine.dispose()


def test_history_window_never_removes_older_snapshots(db):
    owner = db.get(AppUser, 1)
    saved = [import_snapshot(db, owner, xml_export([{"series_title": f"Show {n}"}]), "list.xml")[0].id
             for n in range(22)]
    assert [row["id"] for row in snapshot_response(db, 1)["history"]] == saved[::-1][:20]
    assert db.query(PersonalAnimeImport).count() == 22
    assert snapshot_response(db, 1, snapshot_id=saved[0])["entries"][0]["title"] == "Show 0"
    assert snapshot_response(db, 2, snapshot_id=saved[0]) == {"snapshot": None}


def test_new_snapshot_revokes_only_removed_owner_metadata_publications(db, monkeypatch):
    owner = db.get(AppUser, 1)
    import_snapshot(db, owner, xml_export([{}, {}]), 'first.xml')
    now = datetime(2026, 10, 3, tzinfo=timezone.utc)
    db.add_all([
        AnimeMetadataCache(mal_id=1, payload={}, attempted_at=now),
        AnimeMetadataCache(mal_id=2, payload={}, attempted_at=now),
    ])
    db.flush()
    db.add_all([
        AnimeMetadataPublication(user_id=1, mal_id=1),
        AnimeMetadataPublication(user_id=1, mal_id=2),
        AnimeMetadataPublication(user_id=2, mal_id=1),
    ])
    db.commit()

    with monkeypatch.context() as limits:
        limits.setattr(anime_export, 'MAX_SNAPSHOTS_PER_OWNER', 1)
        with pytest.raises(anime_export.AnimeStorageLimit):
            import_snapshot(db, owner, xml_export([]), 'blocked.xml')
        db.rollback()
        assert db.query(AnimeMetadataPublication).count() == 3

    import_snapshot(db, owner, xml_export([{'series_animedb_id': '2'}]), 'second.xml')

    publications = db.query(AnimeMetadataPublication).order_by(
        AnimeMetadataPublication.user_id, AnimeMetadataPublication.mal_id
    ).all()
    assert [(row.user_id, row.mal_id) for row in publications] == [(1, 2), (2, 1)]


def test_stale_enrichment_cannot_restore_a_removed_title_or_block_other_owners(db):
    a, b = db.get(AppUser, 1), db.get(AppUser, 2)
    first, _ = import_snapshot(db, a, xml_export(), 'a.xml')
    second, _ = import_snapshot(db, b, xml_export(), 'b.xml')
    work = {1: first.id, 2: second.id}
    import_snapshot(db, a, xml_export([]), 'empty.xml')
    db.add(AnimeMetadataCache(mal_id=1, payload={}, attempted_at=datetime.now(timezone.utc)))
    db.flush()
    publish_metadata_batch(db, work, {1: {1}, 2: {1}})
    db.commit()
    assert db.get(AnimeMetadataPublication, (1, 1)) is None
    assert db.get(AnimeMetadataPublication, (2, 1)) is not None


def test_backfill_verifies_a_new_owner_before_sharing_cached_facts(db, monkeypatch):
    from unittest.mock import MagicMock
    from scripts import enrich_anime

    for owner_id in (1, 2):
        import_snapshot(db, db.get(AppUser, owner_id), xml_export(), 'list.xml')
    old = datetime.now(timezone.utc)
    db.add(AnimeMetadataCache(mal_id=1, payload={'source': 'older'}, attempted_at=old, fetched_at=old))
    db.flush()
    db.add(AnimeMetadataPublication(user_id=1, mal_id=1))
    db.commit()
    provider = MagicMock()
    provider.get_many.side_effect = [{}, {1: {'source': 'verified'}}]
    monkeypatch.setattr(enrich_anime, 'engine', MagicMock())
    monkeypatch.setattr(enrich_anime, 'SessionLocal', lambda: Session(db.bind, autoflush=False))
    monkeypatch.setattr(enrich_anime, 'AniListClient', lambda: provider)
    monkeypatch.setattr(enrich_anime.sys, 'argv', ['enrich_anime.py', '--missing-only', '--force'])
    assert enrich_anime.main() == 0
    provider.get_many.assert_not_called()
    assert db.get(AnimeMetadataPublication, (2, 1)) is None
    monkeypatch.setattr(enrich_anime.sys, 'argv', ['enrich_anime.py'])
    assert enrich_anime.main() == 1
    assert db.get(AnimeMetadataPublication, (2, 1)) is None
    assert db.get(AnimeMetadataPublication, (1, 1)) is not None
    assert enrich_anime.main() == 0  # observe cooldown, don't retry the same failure
    provider.get_many.assert_called_once_with([1])
    monkeypatch.setattr(enrich_anime.sys, 'argv', ['enrich_anime.py', '--force'])
    assert enrich_anime.main() == 0
    db.expire_all()
    assert db.get(AnimeMetadataPublication, (2, 1)) is not None
    assert db.get(AnimeMetadataCache, 1).payload == {'source': 'verified'}


def test_routes_enforce_auth_owner_scope_even_for_admin_and_disabled_users(db):
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as client:
        assert client.get('/api/anime').status_code == 401
        assert client.post('/api/anime/import', files={'file': ('a.xml', xml_export())}).status_code == 401
        app.dependency_overrides[get_current_user] = lambda: ClerkUser('owner', 'session')
        result = client.post('/api/anime/import', files={'file': ('a.xml.gz', gzip.compress(xml_export()))})
        assert result.status_code == 200, result.text
        assert result.headers['cache-control'] == 'private, no-store'
        assert set(result.json()) == {'created', 'imported_snapshot_id', 'message'}
        snapshot_id = result.json()['imported_snapshot_id']
        assert client.get('/api/anime').json()['summary']['total'] == 1
        app.dependency_overrides[get_current_user] = lambda: ClerkUser('other', 'session', is_admin=True)
        assert client.get('/api/anime').json() == {'snapshot': None}
        assert client.get(f'/api/anime?snapshot_id={snapshot_id}').status_code == 404
        db.get(AppUser, 2).is_active = False
        db.commit()
        assert client.get('/api/anime').status_code == 403
        assert client.post('/api/anime/import', files={'file': ('a.xml', xml_export())}).status_code == 403


def test_future_date_check_respects_the_viewers_calendar_day(monkeypatch):
    from datetime import datetime, timezone
    from fastapi import HTTPException
    from api.routes import anime
    instant = datetime(2026, 10, 2, 23, 30, tzinfo=timezone.utc)
    class Clock:
        @staticmethod
        def now(zone):
            return instant.astimezone(zone)
    monkeypatch.setattr(anime, 'datetime', Clock)
    assert anime._today('Europe/Berlin') == date(2026, 10, 3)
    assert anime._today('America/Los_Angeles') == date(2026, 10, 2)
    with pytest.raises(HTTPException) as error:
        anime._today('../../not-a-zone')
    assert error.value.status_code == 400
