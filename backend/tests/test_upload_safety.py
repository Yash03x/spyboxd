from __future__ import annotations

import asyncio
from io import BytesIO
import os
from pathlib import Path
import stat
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import zipfile

from fastapi import HTTPException
from fastapi.testclient import TestClient

from main import app, _preflight_upload_batch, extract_zip_file, upload_files


TEST_UPLOAD_LIMITS = {
    "UPLOAD_MAX_ARCHIVES": "20",
    "UPLOAD_MAX_COMPRESSED_BYTES": str(100 * 1024 * 1024),
    "UPLOAD_MAX_ARCHIVE_MEMBERS": "1000",
    "UPLOAD_MAX_UNCOMPRESSED_BYTES": str(512 * 1024 * 1024),
    "UPLOAD_MAX_MEMBER_BYTES": str(100 * 1024 * 1024),
}


def upload_limits(**overrides: str):
    return patch.dict(os.environ, {**TEST_UPLOAD_LIMITS, **overrides})


def archive_with(filename: str, content: str = "ok") -> BytesIO:
    payload = BytesIO()
    with zipfile.ZipFile(payload, "w") as archive:
        archive.writestr(filename, content)
    payload.seek(0)
    return payload


def archive_with_files(files: dict[str, str]) -> BytesIO:
    payload = BytesIO()
    with zipfile.ZipFile(payload, "w") as archive:
        for filename, content in files.items():
            archive.writestr(filename, content)
    payload.seek(0)
    return payload


def archive_with_special_file() -> BytesIO:
    payload = BytesIO()
    member = zipfile.ZipInfo("profile/ratings.csv")
    member.create_system = 3
    member.external_attr = (stat.S_IFIFO | 0o600) << 16
    with zipfile.ZipFile(payload, "w") as archive:
        archive.writestr(member, "")
    payload.seek(0)
    return payload


def uploaded(filename: str, payload: BytesIO) -> SimpleNamespace:
    return SimpleNamespace(filename=filename, file=payload)


class UploadExtractionTests(unittest.TestCase):
    def test_receipt_limits_declared_and_chunked_bodies_before_import(self):
        client = TestClient(app)
        with (
            upload_limits(UPLOAD_MAX_COMPRESSED_BYTES="16"),
            patch("main._MULTIPART_ALLOWANCE_BYTES", 96),
            patch("main._preflight_upload_batch") as preflight,
            patch("main.ProfileRepository") as repository,
        ):
            oversized = client.post("/upload/", files={"files": ("bundle.zip", b"x" * 113)})
            self.assertEqual(oversized.status_code, 413)
            parts = iter([
                b'--part\r\nContent-Disposition: form-data; name="files"; filename="a.zip"\r\n\r\n',
                b"x" * 100, b"\r\n--part--\r\n",
            ])
            response = client.post("/upload/", content=parts,
                                   headers={"Content-Type": "multipart/form-data; boundary=part"})
            self.assertEqual(response.status_code, 400)
            self.assertIn("Upload body exceeds", response.json()["detail"])
            preflight.assert_not_called()
            repository.assert_not_called()

    def test_ordinary_zip_reaches_authentication(self):
        payload = archive_with("ratings.csv").getvalue()
        response = TestClient(app).post("/upload/", files={"files": ("viewer.zip", payload)})
        self.assertEqual(response.status_code, 401)

    def test_extracts_a_normal_letterboxd_archive(self) -> None:
        upload = SimpleNamespace(
            filename="profile.zip",
            file=archive_with("profile/ratings.csv", "Name,Year,Rating\nFilm,2026,4"),
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            extracted = extract_zip_file(upload, temp_dir)

            self.assertTrue(extracted.endswith("profile"))

    def test_rejects_zip_slip_paths(self) -> None:
        upload = SimpleNamespace(
            filename="profile.zip",
            file=archive_with("../../outside.csv"),
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaises(HTTPException) as raised:
                extract_zip_file(upload, temp_dir)

        self.assertEqual(raised.exception.status_code, 400)

    def test_identical_upload_basenames_get_isolated_extraction_trees(self) -> None:
        first = SimpleNamespace(
            filename="letterboxd-export.zip",
            file=archive_with_files(
                {
                    "bundle/profile.csv": "Username\nfirst\n",
                    "bundle/ratings.csv": "Name\nPrivate First Film\n",
                }
            ),
        )
        second = SimpleNamespace(
            filename="letterboxd-export.zip",
            file=archive_with_files(
                {"bundle/watched.csv": "Name\nSecond Film\n"}
            ),
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            first_path = Path(extract_zip_file(first, temp_dir))
            second_path = Path(extract_zip_file(second, temp_dir))

            self.assertNotEqual(first_path, second_path)
            self.assertTrue((first_path / "ratings.csv").is_file())
            self.assertTrue((second_path / "watched.csv").is_file())
            self.assertFalse((second_path / "ratings.csv").exists())
            self.assertFalse((second_path / "profile.csv").exists())

    def test_preflight_accepts_a_bounded_multi_archive_upload(self) -> None:
        files = [
            uploaded("first.zip", archive_with("first/ratings.csv")),
            uploaded("second.zip", archive_with("second/watched.csv")),
        ]

        with upload_limits():
            _preflight_upload_batch(files)

        self.assertEqual([item.file.tell() for item in files], [0, 0])

    def test_preflight_rejects_too_many_archives(self) -> None:
        files = [
            uploaded("first.zip", archive_with("first/ratings.csv")),
            uploaded("second.zip", archive_with("second/watched.csv")),
        ]

        with upload_limits(UPLOAD_MAX_ARCHIVES="1"):
            with self.assertRaises(HTTPException):
                _preflight_upload_batch(files)

    def test_preflight_rejects_combined_compressed_bytes(self) -> None:
        files = [
            uploaded("first.zip", archive_with("first/ratings.csv", "first")),
            uploaded("second.zip", archive_with("second/watched.csv", "second")),
        ]
        largest_archive = max(len(item.file.getbuffer()) for item in files)

        with upload_limits(UPLOAD_MAX_COMPRESSED_BYTES=str(largest_archive)):
            with self.assertRaises(HTTPException):
                _preflight_upload_batch(files)

    def test_preflight_rejects_combined_member_count(self) -> None:
        files = [
            uploaded("first.zip", archive_with("first/ratings.csv")),
            uploaded("second.zip", archive_with("second/watched.csv")),
        ]

        with upload_limits(UPLOAD_MAX_ARCHIVE_MEMBERS="1"):
            with self.assertRaises(HTTPException):
                _preflight_upload_batch(files)

    def test_preflight_rejects_combined_expanded_bytes(self) -> None:
        files = [
            uploaded("first.zip", archive_with("first/ratings.csv", "123456")),
            uploaded("second.zip", archive_with("second/watched.csv", "123456")),
        ]

        with upload_limits(UPLOAD_MAX_UNCOMPRESSED_BYTES="10"):
            with self.assertRaises(HTTPException):
                _preflight_upload_batch(files)

    def test_preflight_rejects_an_oversized_csv_member(self) -> None:
        files = [
            uploaded("profile.zip", archive_with("profile/ratings.csv", "123456"))
        ]

        with upload_limits(UPLOAD_MAX_MEMBER_BYTES="5"):
            with self.assertRaises(HTTPException):
                _preflight_upload_batch(files)

    def test_preflight_rejects_special_archive_members(self) -> None:
        files = [uploaded("profile.zip", archive_with_special_file())]

        with upload_limits():
            with self.assertRaises(HTTPException):
                _preflight_upload_batch(files)

    def test_budget_failure_precedes_extraction_and_database_access(self) -> None:
        failure = HTTPException(status_code=400, detail="Upload exceeds limits")
        file = uploaded("profile.zip", archive_with("profile/ratings.csv"))

        with (
            patch("main._preflight_upload_batch", side_effect=failure),
            patch("main.extract_zip_file") as extract,
            patch("main.ProfileRepository") as repository,
            self.assertRaises(HTTPException),
        ):
            asyncio.run(
                upload_files(
                    files=[file],
                    db=MagicMock(),
                    _user=SimpleNamespace(user_id="ingestion-token"),
                )
            )

        extract.assert_not_called()
        repository.assert_not_called()


if __name__ == "__main__":
    unittest.main()
