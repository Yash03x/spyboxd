"""Exercise upload, replay and explicit renames through the normal HTTP and DB paths."""
import io
import os
import secrets
import uuid
import zipfile

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from backend.database.models import Base
from backend.main import app, get_db
from backend.tests.test_additive_migrations import _validated_test_database_url
from backend.tests.test_scraped_tags_flow import _write_bundle


@pytest.fixture
def upload_connection(monkeypatch):
    url = os.getenv("SPYBOXD_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set SPYBOXD_TEST_DATABASE_URL for upload integration.")
    schema = f"spyboxd_upload_test_{uuid.uuid4().hex[:16]}"
    engine = create_engine(
        _validated_test_database_url(url),
        connect_args={"options": f"-csearch_path={schema}"},
    )
    try:
        # Application commits release savepoints. Closing the outer connection
        # rolls back even the schema and every synthetic record inside it.
        with engine.connect() as conn:
            conn.execute(text(f'CREATE SCHEMA "{schema}"'))
            Base.metadata.create_all(conn)

            def session():
                with Session(bind=conn, autoflush=False, expire_on_commit=False,
                             join_transaction_mode="create_savepoint") as db:
                    yield db

            monkeypatch.setitem(app.dependency_overrides, get_db, session)
            yield conn
    finally:
        engine.dispose()


def test_replay_and_rename_keep_the_same_history(upload_connection, tmp_path, monkeypatch, request):
    db = upload_connection
    token = secrets.token_urlsafe(24)
    monkeypatch.setenv("INGESTION_API_TOKEN", token)
    client = TestClient(app, headers={"X-Upload-Token": token})
    request.addfinalizer(client.close)
    root = tmp_path / "source"
    _write_bundle(root, with_tags=True)

    def upload(username):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            for path in sorted(root.rglob("*")):
                if path.is_file():
                    archive.writestr(path.relative_to(root).as_posix(),
                                     path.read_bytes().replace(b"viewer", username.encode()))
        return client.post(
            "/upload/",
            files={"files": (f"{username}.zip", data.getvalue(), "application/zip")},
            data={"require_full_sync": "true"},
        )

    def history():
        return db.execute(text(
            "SELECT profile_id, movie_id, watched_date, rating, is_rewatch "
            "FROM watch_events WHERE superseded_at IS NULL ORDER BY id"
        )).all()

    assert upload("viewer").status_code == 200
    original = history()
    assert len(original) == 1
    assert upload("viewer").status_code == 200
    assert history() == original
    assert db.scalar(text("SELECT count(*) FROM profile_syncs")) == 1
    rejected = upload("fixture_after")
    assert rejected.status_code == 400
    assert "explicitly rename" in rejected.text
    assert db.scalar(text("SELECT count(*) FROM profile_syncs")) == 1
    assert db.execute(text("SELECT username FROM profiles")).scalars().all() == ["viewer"]
    assert history() == original

    renamed = client.post("/profiles/viewer/rename", json={"new_username": "fixture_after"})
    assert renamed.status_code == 200
    assert upload("fixture_after").status_code == 200
    assert db.execute(text("SELECT username FROM profiles")).scalars().all() == ["fixture_after"]
    assert history() == original
