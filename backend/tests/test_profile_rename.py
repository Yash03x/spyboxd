"""Rename semantics: profile identity, feed repointing, and app-user mirroring."""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest import TestCase

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.auth import ClerkUser
from backend.database.models import (
    AppUser,
    Profile,
    ProfileAccessRequest,
    ProfileFeedState,
    UserTrackedProfile,
)
from backend.database.repository import ProfileRepository
from backend.services.ingestion import validate_profile_identity_binding
from backend.services.profile_access import provision_app_user_identity


def _bundle(username: str, person_id: int):
    return SimpleNamespace(
        username=username,
        profile_info={"Person_ID": person_id},
    )


class ProfileRenameTests(TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        for table in (
            Profile.__table__,
            ProfileFeedState.__table__,
            AppUser.__table__,
            UserTrackedProfile.__table__,
            ProfileAccessRequest.__table__,
        ):
            table.create(self.engine, checkfirst=True)
        self.db = sessionmaker(bind=self.engine)()

        self.profile = Profile(username="viewer_before", scraping_status="completed")
        self.db.add(self.profile)
        self.db.flush()
        self.db.add(
            ProfileFeedState(
                profile_id=self.profile.id,
                feed_url="https://letterboxd.com/viewer_before/rss/",
                activity_guids=[],
                consecutive_failures=7,
                last_error="HTTP 404",
                last_http_status=404,
            )
        )
        self.db.add(
            AppUser(
                clerk_user_id="user_1",
                letterboxd_username="viewer_before",
            )
        )
        self.db.add(
            AppUser(
                clerk_user_id="user_2",
                letterboxd_username="someone_else",
            )
        )
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_rename_carries_profile_feed_and_app_user(self):
        repo = ProfileRepository(self.db)

        feed_repointed = repo.rename_profile(self.profile, "viewer_after")

        self.assertTrue(feed_repointed)
        self.assertEqual(self.profile.username, "viewer_after")

        feed = self.db.get(ProfileFeedState, self.profile.id)
        self.assertEqual(feed.feed_url, "https://letterboxd.com/viewer_after/rss/")
        self.assertEqual(feed.consecutive_failures, 0)
        self.assertIsNone(feed.last_error)
        self.assertIsNone(feed.last_http_status)
        self.assertIsNotNone(feed.next_poll_at)

        mirrored = (
            self.db.query(AppUser).filter(AppUser.clerk_user_id == "user_1").one()
        )
        untouched = (
            self.db.query(AppUser).filter(AppUser.clerk_user_id == "user_2").one()
        )
        self.assertEqual(mirrored.letterboxd_username, "viewer_after")
        self.assertEqual(untouched.letterboxd_username, "someone_else")

        # Old username no longer resolves; the new one does, case-insensitively.
        self.assertIsNone(repo.get_profile_by_username("viewer_before"))
        self.assertEqual(repo.get_profile_by_username("VIEWER_AFTER").id, self.profile.id)

    def test_rename_without_feed_state_reports_no_repoint(self):
        repo = ProfileRepository(self.db)
        bare = Profile(username="lonely", scraping_status="completed")
        self.db.add(bare)
        self.db.commit()

        self.assertFalse(repo.rename_profile(bare, "still_lonely"))
        self.assertEqual(bare.username, "still_lonely")

    def test_accepted_rename_keeps_the_mirrored_app_user_provisionable(self):
        repo = ProfileRepository(self.db)

        repo.rename_profile(self.profile, "filmfan_7")
        identity = provision_app_user_identity(
            self.db,
            ClerkUser(
                user_id="user_1",
                session_id="session_1",
                letterboxd_username="filmfan_7",
            ),
        )

        self.assertEqual(
            identity,
            {
                "letterboxd_username": "filmfan_7",
                "primary_profile_status": "tracked",
            },
        )

    def test_rename_rejects_a_username_that_auth_cannot_provision(self):
        repo = ProfileRepository(self.db)

        with self.assertRaisesRegex(ValueError, "2-15 characters"):
            repo.rename_profile(self.profile, "film-fan")

        self.assertEqual(self.profile.username, "viewer_before")

    def test_unbound_bundle_cannot_claim_another_profiles_person_id(self):
        self.profile.letterboxd_person_id = 500001
        self.db.commit()

        with self.assertRaisesRegex(ValueError, "already bound to another profile"):
            validate_profile_identity_binding(
                _bundle("attacker", 500001),
                None,
                self.db,
            )

        self.db.refresh(self.profile)
        mirrored = self.db.query(AppUser).filter_by(clerk_user_id="user_1").one()
        self.assertEqual(self.profile.username, "viewer_before")
        self.assertEqual(mirrored.letterboxd_username, "viewer_before")

    def test_existing_profile_rejects_a_different_person_id(self):
        self.profile.letterboxd_person_id = 500001
        self.db.commit()

        with self.assertRaisesRegex(ValueError, "does not match the target profile"):
            validate_profile_identity_binding(
                _bundle("viewer_before", 998877),
                self.profile,
                self.db,
            )

        self.db.refresh(self.profile)
        self.assertEqual(self.profile.letterboxd_person_id, 500001)

    def test_large_member_ids_are_not_rounded_during_binding(self):
        self.profile.letterboxd_person_id = 9007199254740993
        self.db.commit()
        validate_profile_identity_binding(
            _bundle("viewer_before", 9007199254740993), self.profile, self.db,
        )
        with self.assertRaisesRegex(ValueError, "does not match"):
            validate_profile_identity_binding(
                _bundle("viewer_before", 9007199254740992), self.profile, self.db,
            )

    def test_malformed_or_conflicting_member_ids_do_not_become_unknown(self):
        for value in ("0", "1e2", "1.5", "001", "9" * 19, "null", True):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "Invalid profile member ID"):
                validate_profile_identity_binding(_bundle("viewer_before", value), self.profile, self.db)
        bundle = _bundle("viewer_before", 12345)
        bundle.profile_info["Person ID"] = 54321
        with self.assertRaisesRegex(ValueError, "Conflicting profile member IDs"):
            validate_profile_identity_binding(bundle, self.profile, self.db)

    def test_unclaimed_person_id_remains_valid_for_a_new_profile(self):
        validate_profile_identity_binding(
            _bundle("new_viewer", 998877),
            None,
            self.db,
        )

    def test_valid_literal_usernames_do_not_become_null_values(self):
        for username in ("none", "null", "nan"):
            validate_profile_identity_binding(_bundle(username, 500003), None, self.db)

    def test_explicit_rename_accepts_the_matching_identity(self):
        self.profile.letterboxd_person_id = 500001
        self.db.commit()
        repo = ProfileRepository(self.db)

        repo.rename_profile(self.profile, "viewer_after")
        validate_profile_identity_binding(
            _bundle("viewer_after", 500001),
            self.profile,
            self.db,
        )

        self.assertEqual(self.profile.username, "viewer_after")
        self.assertEqual(self.profile.letterboxd_person_id, 500001)
