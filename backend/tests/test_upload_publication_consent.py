import asyncio
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException

from backend.auth import ClerkUser
from backend.main import _record_owner_export_publication_consent, upload_files
from backend.services.profile_loader import load_profile_data, validate_import_bundle


ADMIN_USER = ClerkUser(user_id="clerk-admin", session_id="session-1", is_admin=True)
INGESTION_USER = ClerkUser(
    user_id="ingestion-token",
    session_id=None,
    is_admin=True,
)


def test_public_bundle_does_not_require_owner_export_consent():
    bundle = SimpleNamespace(source_kind="full_html_upload", manifest={})

    _record_owner_export_publication_consent(
        bundle,
        publish_owner_data=False,
        actor=INGESTION_USER,
    )

    assert bundle.manifest == {}


def test_owner_export_is_rejected_without_explicit_publication_consent():
    export = SimpleNamespace(source_kind="letterboxd_export", manifest={})

    with pytest.raises(PermissionError, match="publication consent is required"):
        _record_owner_export_publication_consent(
            export,
            publish_owner_data=False,
            actor=ADMIN_USER,
        )

    assert export.manifest == {}


def test_residential_import_rejects_a_bundle_without_a_full_sync_manifest():
    bundle = SimpleNamespace(
        username="viewer",
        source_kind="full_html_upload",
        manifest={},
    )
    uploaded = SimpleNamespace(filename="viewer.zip")
    db = MagicMock()
    profile_repo = MagicMock()

    with (
        patch("backend.main.ProfileRepository", return_value=profile_repo),
        patch("backend.main._preflight_upload_batch"),
        patch("backend.main.extract_zip_file", return_value="/tmp/viewer"),
        patch("backend.main.load_profile_data", return_value=bundle),
        pytest.raises(HTTPException) as raised,
    ):
        asyncio.run(
            upload_files(
                files=[uploaded],
                publish_owner_data=False,
                require_full_sync=True,
                db=db,
                _user=ADMIN_USER,
            )
        )

    assert raised.value.status_code == 400
    assert profile_repo.mock_calls == []
    assert db.mock_calls == []


def test_upload_rejects_owner_export_before_any_database_access_without_consent():
    export = SimpleNamespace(
        username="owner",
        source_kind="letterboxd_export",
        manifest={},
    )
    uploaded = SimpleNamespace(filename="letterboxd-owner.zip")
    db = MagicMock()

    with (
        patch("backend.main._preflight_upload_batch"),
        patch("backend.main.extract_zip_file", return_value="/tmp/export"),
        patch("backend.main.load_profile_data", return_value=export),
        pytest.raises(HTTPException) as raised,
    ):
        asyncio.run(
            upload_files(
                files=[uploaded],
                publish_owner_data=False,
                require_full_sync=False,
                db=db,
                _user=ADMIN_USER,
            )
        )

    assert raised.value.status_code == 400
    assert "publication consent is required" in str(raised.value.detail)
    assert db.mock_calls == []


def test_upload_rejects_ingestion_token_owner_export_attestation():
    export = SimpleNamespace(
        username="owner",
        source_kind="letterboxd_export",
        source_fingerprint="archive-sha256",
        manifest={},
    )
    uploaded = SimpleNamespace(filename="letterboxd-owner.zip")
    db = MagicMock()

    with (
        patch("backend.main.extract_zip_file", return_value="/tmp/export"),
        patch("backend.main.load_profile_data", return_value=export),
        pytest.raises(HTTPException) as raised,
    ):
        asyncio.run(
            upload_files(
                files=[uploaded],
                publish_owner_data=True,
                require_full_sync=False,
                db=db,
                _user=INGESTION_USER,
            )
        )

    assert raised.value.status_code == 400
    assert "publication consent is required" in str(raised.value.detail)
    assert export.manifest == {}
    assert db.mock_calls == []


def test_owner_export_consent_is_recorded_in_sync_manifest():
    export = SimpleNamespace(
        username="owner",
        source_kind="letterboxd_export",
        source_fingerprint="archive-sha256",
        manifest={"source": "official"},
    )

    _record_owner_export_publication_consent(
        export,
        publish_owner_data=True,
        actor=ADMIN_USER,
    )

    assert export.manifest["source"] == "official"
    assert export.manifest["publication_consent"]["granted"] is True
    assert export.manifest["publication_consent"]["grantor_id"] == "clerk-admin"
    assert export.manifest["publication_consent"]["profile_username"] == "owner"
    assert export.manifest["publication_consent"]["archive_digest"] == "archive-sha256"
    assert export.manifest["publication_consent"]["scope"] == "public_spyboxd_instance"
    assert export.manifest["publication_consent"]["policy_version"] == 2
    assert export.manifest["publication_consent"]["recorded_at"].endswith("Z")


def test_ingestion_token_cannot_attest_owner_export_publication():
    export = SimpleNamespace(
        username="owner",
        source_kind="letterboxd_export",
        source_fingerprint="archive-sha256",
        manifest={},
    )

    with pytest.raises(PermissionError, match="publication consent is required"):
        _record_owner_export_publication_consent(
            export,
            publish_owner_data=True,
            actor=INGESTION_USER,
        )

    assert export.manifest == {}


def test_manifest_source_kind_cannot_relabel_owner_export(tmp_path):
    (tmp_path / "profile.csv").write_text(
        "Username,Pronoun\nowner,they/them\n",
        encoding="utf-8",
    )
    (tmp_path / "watched.csv").write_text(
        "Date,Name,Year,Letterboxd URI\n2025-01-01,Heat,1995,https://boxd.it/2bg8\n",
        encoding="utf-8",
    )
    (tmp_path / "films_comprehensive.csv").write_text(
        "Title,Year\nHeat,1995\n",
        encoding="utf-8",
    )
    (tmp_path / "manifest.json").write_text(
        json.dumps({"source_kind": "full_html_upload", "publication_consent": {"granted": True}}),
        encoding="utf-8",
    )

    loaded = load_profile_data(str(tmp_path), "owner")

    assert loaded.source_kind == "letterboxd_export"
    assert loaded.manifest["source_kind"] == "letterboxd_export"
    assert "publication_consent" not in loaded.manifest


@pytest.mark.parametrize("filename,contents", [
    ("lists/list.csv", "Letterboxd list export v7\nDate,Name\n2026-01-01,Fixture\n\nPosition,Name,Year\n1,Fixture,2025\n"),
    ("likes/reviews.csv", "Date,Content\n2026-01-01,fixture\n"),
    ("watchlist.csv", "Date,Name\n2026-01-01,Fixture\n"),
])
def test_residential_import_cannot_publish_private_surfaces(tmp_path, filename, contents):
    path = tmp_path / filename
    path.parent.mkdir(exist_ok=True)
    path.write_text(contents, encoding="utf-8")
    (tmp_path / "films_comprehensive.csv").write_text("Title,Year\nFixture,2025\n")
    (tmp_path / "manifest.json").write_text(json.dumps({"schema_version": 3, "username": "viewer"}))
    loaded = load_profile_data(str(tmp_path), "viewer")
    assert loaded.source_kind == "letterboxd_export"
    with pytest.raises(ValueError, match="Residential imports"):
        validate_import_bundle(loaded, require_full_manifest=True)


def test_public_like_without_private_date_stays_public(tmp_path):
    (tmp_path / "likes").mkdir()
    (tmp_path / "likes/reviews.csv").write_text("Date,Content\n,fixture\n")
    (tmp_path / "films_comprehensive.csv").write_text("Title,Year\nFixture,2025\n")
    assert load_profile_data(str(tmp_path), "viewer").source_kind == "full_html_upload"
