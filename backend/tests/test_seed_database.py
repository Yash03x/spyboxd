"""Rehearse data-only installation into independently migrated, disposable PostgreSQL."""
from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid
from types import SimpleNamespace

import psycopg
from psycopg import sql
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from backend.tests.test_additive_migrations import _validated_test_database_url
from backend.tests.test_profile_delivery import edit, example, run
from database.models import Profile
from services.ingestion import unified_data_loader
from services.profile_loader import load_profile_data
from scripts.import_staged import verify
from scripts.profile_delivery import DeliveryError, line
from scripts.receive_seed import receive
from scripts.seed_database import _load_empty, export_database, load_empty
from scripts.seed_layout import FORMAT, TABLE_FILES, asset, check, inspect_file, verify_catalogue
from scripts.stage_hetzner import prepare, send


@pytest.fixture(scope="module")
def databases():
    raw = os.getenv("SPYBOXD_TEST_DATABASE_URL")
    if not raw:
        pytest.skip("Set SPYBOXD_TEST_DATABASE_URL for staging verification.")
    source = _validated_test_database_url(raw)
    if source.query:
        raise RuntimeError("Unexpected test database options.")
    names = []
    with psycopg.connect(source.set(drivername="postgresql").render_as_string(hide_password=False),
                         autocommit=True) as admin:
        if not admin.execute("SELECT rolcreatedb OR rolsuper FROM pg_roles WHERE rolname=current_user").fetchone()[0]:
            pytest.skip("PostgreSQL CREATEDB is needed for isolated rehearsal.")
        try:
            for _ in range(2):
                name = "spyboxd_seed_test_" + uuid.uuid4().hex[:16]
                admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
                names.append(name)
                url = source.set(database=name).render_as_string(hide_password=False)
                subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"],
                               cwd=Path(__file__).resolve().parents[2], check=True,
                               env={**os.environ, "DATABASE_URL": url, "SPYBOXD_TEST_DATABASE_URL": url},
                               capture_output=True, timeout=90)
            yield tuple(source.set(drivername="postgresql", database=n).render_as_string(hide_password=False)
                        for n in names)
        finally:
            for name in names:
                admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))


def _populate(conn):
    conn.execute("INSERT INTO public.profiles(id,username) VALUES (19,'viewer')")
    conn.execute("""
        INSERT INTO public.profile_syncs(profile_id,source_kind,source_fingerprint,importer_version,status,completed_at)
        VALUES (19, 'full_html_upload','fixture','v5','completed',now())
    """)
    conn.execute("UPDATE public.profiles SET last_profile_sync_id=1 WHERE id=19")
    conn.execute("""
        INSERT INTO public.movies(title, normalized_title, canonical_key)
        VALUES ('A snowflake ❄','a snowflake','fixture')
    """)
    conn.execute("""
        INSERT INTO public.watch_events(profile_id,movie_id,source_kind,watched_date,event_key,rating,is_rewatch)
        VALUES (19,1,'full_html_upload','2026-03-08','test:one',3.5,true)
    """)
    conn.execute("INSERT INTO public.app_users(clerk_user_id) VALUES ('owner_synthetic')")
    conn.execute("""
        INSERT INTO public.personal_anime_imports(user_id,source_hash,filename,mal_username,mal_user_id,payload)
        VALUES (1,repeat('a',64),'demo.xml','fictional',33,%s)
    """, (json.dumps({"rows": [{"text": "quote \" tab\t newline\n backslash \\. ☃"}]}),))
    conn.execute("SELECT nextval('public.movies_id_seq')")


def catalogue(directory):
    from services.catalogue_checkpoint import VERSION, rules_for
    from services.wrapped_pairs import RULES, read_register

    directory.mkdir()
    def pin(name, payload):
        path = directory / name
        path.write_text(json.dumps(payload))
        path.with_suffix(".sha256").write_text(hashlib.sha256(path.read_bytes()).hexdigest())

    pin("reviewed-themes.json", [{"letterboxd_id": "979", "tmdb_id": 979, "synopsis": ["island"]}])
    film = dict(type="movie", letterboxd_id="979", tmdb_id=979, basis="1" * 64,
                pairs=[["Drama", "island"]], sources={})
    pin("reviewed-pairs-2026.json", {"rules": RULES, "year": 2026, "films": [film]})
    active = directory / "wrapped-2026-sample.json"
    active.write_text(json.dumps({"version": VERSION, "year": 2026, "films": {"979": {}},
                                  "rules": rules_for(read_register(directory, 2026))}))
    (directory / "wrapped-2026.active").write_text(json.dumps({
        "edition": "sample", "digest": hashlib.sha256(active.read_bytes()).hexdigest(),
    }))
    verify_catalogue(directory)


def test_seed_round_trip_and_refusal_to_replace(databases, tmp_path):
    source, target = databases
    with psycopg.connect(source) as conn:
        _populate(conn)
    with psycopg.connect(source) as conn:
        header = {"format": FORMAT, **export_database(conn, tmp_path)}
        assert conn.execute("SHOW transaction_read_only").fetchone()[0] == "on"
    directory = tmp_path.resolve() / "catalogue"
    catalogue(directory)
    header["files"].update({p.name: inspect_file(p) for p in directory.iterdir()})
    assert check(header)
    with pytest.raises(DeliveryError, match="staging target"), psycopg.connect(target) as conn:
        load_empty(conn, tmp_path, header)
    info = header["files"]["watch_events.copy"]
    expected, info[1] = info[1], "0" * 64
    with pytest.raises(DeliveryError, match="verification failed"), psycopg.connect(target) as conn:
        _load_empty(conn, tmp_path, header)
    info[1] = expected
    with psycopg.connect(target) as conn:
        assert conn.execute("SELECT count(*) FROM profiles").fetchone()[0] == 0
        _load_empty(conn, tmp_path, header)
    with pytest.raises(DeliveryError, match="empty"), psycopg.connect(target) as conn:
        _load_empty(conn, tmp_path, header)
    with psycopg.connect(target) as conn:
        assert conn.execute("SELECT last_profile_sync_id FROM profiles WHERE id=19").fetchone() == (1,)
        assert conn.execute("SELECT rating,is_rewatch FROM watch_events").fetchone() == (3.5, True)
        assert conn.execute("SELECT nextval('profiles_id_seq'), nextval('movies_id_seq')").fetchone() == (20, 3)
        assert conn.execute("SELECT user_id FROM personal_anime_imports").fetchone() == (1,)

    snapshot, inbox = (tmp_path.resolve() / name for name in ("snapshot", "inbox"))
    snapshot.mkdir(mode=0o700)
    inbox.mkdir(mode=0o700)
    copied = prepare(snapshot, directory, lambda: psycopg.connect(source))
    digest = check(copied)
    assert digest == check(header)

    class Capture(io.BytesIO):
        def close(self):
            self.flush()

    receipt = line({"ready": digest}) + line({"sealed": digest})
    proc = SimpleNamespace(stdin=Capture(), stdout=io.BytesIO(receipt), wait=lambda timeout: 0)
    send(proc, snapshot, copied)
    sent = proc.stdin.getvalue()
    for bad in (sent[:-1], sent + b"x", sent[:-1] + b"X"):
        with pytest.raises(DeliveryError):
            receive(io.BytesIO(bad), io.BytesIO(), inbox)
        assert not (inbox / "sealed").exists()
    reply = io.BytesIO()
    receive(io.BytesIO(sent), reply, inbox)
    assert reply.getvalue() == receipt
    with pytest.raises(DeliveryError, match="occupied"):
        receive(io.BytesIO(sent), io.BytesIO(), inbox)
    sealed = inbox / "sealed"
    assert verify(sealed, digest) == header
    with pytest.raises(DeliveryError, match="receipt"):
        verify(sealed, "0" * 64)
    (sealed / "profiles.copy").write_bytes(b"edited")
    with pytest.raises(DeliveryError, match="checksum"):
        verify(sealed, digest)
    for name in ("../file", "dump.sql", ".env", "profile.txt", "/tmp/bad", "notes.log"):
        with pytest.raises(DeliveryError):
            asset(sealed, name)
        with pytest.raises(DeliveryError):
            check({**header, "files": {**header["files"], name: [1, "1" * 64, 0]}})
    assert len(TABLE_FILES) == 33


def test_ssh_upload_grants_only_touch_residential_data(databases, tmp_path):
    # Never commit the synthetic NOLOGIN role. PostgreSQL discards the role,
    # grants and all fixture records with this connection's outer transaction.
    engine = create_engine(_validated_test_database_url(databases[1]))
    try:
        with engine.connect() as conn:
            if not conn.scalar(text("SELECT rolsuper FROM pg_roles WHERE rolname=current_user")):
                pytest.skip("Synthetic role check requires disposable PostgreSQL admin.")
            role = "delivery_test_" + uuid.uuid4().hex[:16]
            grants = (Path(__file__).resolve().parents[2] / "deploy/transfer/upload-grants.sql").read_text()
            conn.exec_driver_sql(f'CREATE ROLE "{role}" NOLOGIN NOINHERIT')
            for statement in grants.split("BEGIN;\n")[1].split("COMMIT;")[0].split(";"):
                if statement.strip():
                    conn.exec_driver_sql(statement.replace('"spyboxd-upload"', f'"{role}"'))
            factory = sessionmaker(bind=conn, autoflush=False, expire_on_commit=False,
                                   join_transaction_mode="create_savepoint")
            root, cache = tmp_path / "source", tmp_path.resolve() / "cache"
            example(root)
            cache.mkdir(mode=0o700)
            with factory() as db:
                db.query(Profile).filter_by(username="viewer").update({"username": "existing"})
                profile = Profile(username="viewer")
                db.add(profile)
                db.commit()
                unified_data_loader(load_profile_data(str(root), "viewer"), profile.id, db)
            conn.exec_driver_sql(f'SET LOCAL ROLE "{role}"')
            for table in ("app_users", "personal_anime_imports", "personal_anime_syncs", "user_tracked_profiles",
                          "member_comments", "lost_entries", "profile_access_requests", "movie_enrichments"):
                assert not conn.scalar(text(
                    "SELECT has_table_privilege(:table, 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE')"), {"table": table})
            assert not conn.scalar(text("SELECT has_table_privilege('watch_events','DELETE,TRUNCATE')"))
            p = SimpleNamespace(root=root, cache=cache, current=cache / str(profile.id), factory=factory)
            edit(p)
            assert run(p)["status"] == "updated"
            assert run(p)["status"] == "unchanged"
    finally:
        engine.dispose()
