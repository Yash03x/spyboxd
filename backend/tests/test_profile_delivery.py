"""Synthetic Mac -> forced command -> isolated PostgreSQL rehearsal."""
from __future__ import annotations

import io
import json
import os
import shutil
import socket
from concurrent.futures import ThreadPoolExecutor
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from backend.tests.test_additive_migrations import _validated_test_database_url
from backend.tests.test_scraped_tags_flow import _write_bundle
from database.models import Base, Profile, ProfileFeedState, ProfileSync, WatchEvent
from scripts.hetzner_transport import ssh_command
from scripts.profile_delivery import (
    MAX_FILE, MAX_HEADER, DeliveryError, changed_files, inventory, line, read_line, validate_index,
)
from scripts.push_profiles import selection, transfer
from scripts.receive_profiles import receive
from services.ingestion import unified_data_loader
from services.profile_loader import load_profile_data


def stamp(root, **fields):
    file = root / "manifest.json"
    manifest = json.loads(file.read_text())
    manifest.update(completed_at=datetime.now(timezone.utc).isoformat())
    manifest.update(fields)
    file.write_text(json.dumps(manifest))
    return manifest


def example(root):
    _write_bundle(root, with_tags=True)
    extra = ["following", "followers", "liked_lists", "liked_reviews"]
    previous = stamp(root)
    stamp(root, schema_version=3, requested_datasets=previous["requested_datasets"] + extra,
          unavailable_datasets=dict.fromkeys(extra, "private"))


@pytest.fixture
def prepared(tmp_path):
    url = os.getenv("SPYBOXD_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set SPYBOXD_TEST_DATABASE_URL for delivery integration.")
    schema = f"spyboxd_delivery_test_{uuid.uuid4().hex[:16]}"
    engine = create_engine(_validated_test_database_url(url),
                           connect_args={"options": f"-csearch_path={schema}"})
    try:
        # Even successful commits in the receiver only release savepoints here.
        with engine.connect() as conn:
            conn.execute(text(f'CREATE SCHEMA "{schema}"'))
            Base.metadata.create_all(conn)
            factory = sessionmaker(bind=conn, autoflush=False, expire_on_commit=False,
                                   join_transaction_mode="create_savepoint")
            root = tmp_path / "source"
            cache = tmp_path.resolve() / "cache"
            cache.mkdir(mode=0o700)
            example(root)
            with factory() as db:
                row = Profile(username="viewer")
                db.add(row)
                db.commit()
                unified_data_loader(load_profile_data(str(root), "viewer"), row.id, db)
                current = cache / str(row.id)
            stamp(root)
            yield SimpleNamespace(root=root, cache=cache, current=current, factory=factory)
    finally:
        engine.dispose()


def state(p):
    with p.factory() as db:
        return (db.query(ProfileSync).count(), db.query(Profile).one().last_profile_sync_id,
                [(event.id, event.rating, event.watched_date, event.is_rewatch, event.superseded_at)
                 for event in db.query(WatchEvent).order_by(WatchEvent.id)])


def wire(p, apply=True, *, name="viewer"):
    index = inventory(p.root)
    old = inventory(p.current) if p.current.exists() else {}
    names = changed_files(index, old)
    header = line({"protocol": "spyboxd-v1", "apply": apply, "profile": name, "due": False})
    return header + line(index) + b"".join((p.root / n).read_bytes() for n in names)


def run(p, apply=True, *, raw=None):
    output = io.BytesIO()
    receive(io.BytesIO(raw if raw is not None else wire(p, apply)), output, p.factory, p.cache)
    output.seek(0)
    assert read_line(output)["ready"]
    return read_line(output)


def edit(p, filename="diary.csv", before="4.0", after="4.5"):
    file = p.root / filename
    content = file.read_text()
    assert before in content
    file.write_text(content.replace(before, after))
    stamp(p.root)


def test_preview_initial_seed_incremental_and_retry(prepared):
    p = prepared
    original = state(p)
    assert run(p, False)["status"] == "unchanged"
    assert not p.current.exists()
    assert run(p)["status"] == "unchanged"
    assert state(p) == original
    assert run(p)["files_sent"] == 0
    edit(p)
    preview = run(p, False)
    assert (preview["status"], preview["files_sent"]) == ("would-update", 2)
    assert state(p) == original
    result = run(p)
    assert (result["status"], result["files_sent"]) == ("updated", 2)
    updated = state(p)
    assert updated[0] == 2 and updated[1] != original[1]
    assert updated[2][0][0] == original[2][0][0] and updated[2][0][1] == 4.5
    assert updated[2][0][2:] == original[2][0][2:]
    assert run(p)["status"] == "unchanged"
    stamp(p.root)
    assert run(p)["files_sent"] == 1
    assert state(p) == updated


def test_rejected_removal_rolls_back_even_after_internal_commit(prepared):
    p = prepared
    run(p)
    before, cache = state(p), inventory(p.current)
    file = p.root / "diary.csv"
    file.write_text(file.read_text().splitlines()[0] + "\n")
    stamp(p.root, counts={**stamp(p.root)["counts"], "diary": 0})
    with pytest.raises(DeliveryError, match="Removal"):
        run(p)
    assert state(p) == before and inventory(p.current) == cache


def test_due_skips_entire_capture_unless_rss_gap(prepared):
    p = prepared
    header = line({"protocol": "spyboxd-v1", "apply": True, "profile": "viewer", "due": True})
    reply = io.BytesIO()
    receive(io.BytesIO(header), reply, p.factory, p.cache)
    assert reply.getvalue() == line({"protocol": "spyboxd-v1", "status": "not-due"})
    assert not p.current.exists()
    with p.factory() as db:
        profile = db.query(Profile).one()
        db.add(ProfileFeedState(profile_id=profile.id, feed_url="https://example.invalid/rss",
                                requires_full_sync=True))
        db.commit()
    result = run(p, raw=header + wire(p).split(b"\n", 1)[1])
    assert result["status"] == "updated"
    with p.factory() as db:
        assert not db.query(ProfileFeedState).one().requires_full_sync


def test_older_than_server_and_unavailable_files(prepared):
    p = prepared
    edit(p)
    before = state(p)
    stamp(p.root, completed_at=(datetime.now(timezone.utc) - timedelta(seconds=30)).isoformat())
    with pytest.raises(DeliveryError, match="predates"):
        run(p)
    stamp(p.root)
    (p.root / "ratings.csv").rename(p.cache / "withheld.csv")
    with pytest.raises(DeliveryError, match="Incomplete"):
        run(p)
    assert state(p) == before and not p.current.exists()


def test_missing_reviews_are_never_committed(prepared):
    p = prepared
    before = state(p)
    file = p.root / "reviews.csv"
    file.write_text(file.read_text().splitlines()[0] + "\n")
    stamp(p.root, counts={**stamp(p.root)["counts"], "reviews": 0})
    with pytest.raises(DeliveryError, match="reviews"):
        run(p)
    assert state(p) == before and not p.current.exists()


def test_hold_diary_edit_that_conflicts_with_server_rss(prepared):
    p = prepared
    with p.factory() as db:
        row = db.query(Profile).one()
        sync = ProfileSync(profile_id=row.id, source_kind="rss_incremental",
                           source_fingerprint="other", importer_version="rss",
                           status="completed", completed_at=datetime.now(timezone.utc))
        db.add(sync)
        db.flush()
        row.last_profile_sync_id = sync.id
        db.query(WatchEvent).one().rating = 5
        db.commit()
    before = state(p)
    edit(p)
    with pytest.raises(DeliveryError, match="RSS"):
        run(p)
    assert state(p) == before and not p.current.exists()


def test_member_mismatch_stale_timestamp_and_unknown_member(prepared):
    p = prepared
    before = state(p)
    with pytest.raises(DeliveryError, match="baseline"):
        run(p, raw=wire(p, name="unknown"))
    edit(p, "profile.csv", "26275117", "26275118")
    with pytest.raises(DeliveryError, match="identity"):
        run(p)
    for minutes in (-5, 5):
        stamp(p.root, completed_at=(datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat())
        with pytest.raises(DeliveryError, match="clock"):
            run(p)
    assert state(p) == before and not p.current.exists()


def test_refuse_updates_with_corrupt_or_unexpected_bytes(prepared):
    p = prepared
    before = state(p)
    data = wire(p)
    for bad in (data[:-1], data + b"x", data[:-1] + b"x"):
        with pytest.raises(DeliveryError):
            run(p, raw=bad)
    assert state(p) == before and not p.current.exists()


def test_profile_changed_while_collecting(prepared):
    p = prepared
    edit(p)

    class RacingCapture(io.BytesIO):
        def flush(self):
            with p.factory() as db:
                row = db.query(Profile).one()
                sync = ProfileSync(profile_id=row.id, source_kind="rss_incremental",
                                   source_fingerprint="other", importer_version="rss",
                                   status="completed", completed_at=datetime.now(timezone.utc))
                db.add(sync)
                db.flush()
                row.last_profile_sync_id = sync.id
                db.commit()

    with pytest.raises(DeliveryError, match="changed during capture"):
        receive(io.BytesIO(wire(p)), RacingCapture(), p.factory, p.cache)
    assert state(p)[0] == 2 and not p.current.exists()


@pytest.mark.parametrize("filename", ["../outside", "/tmp/file", "d.zip", "likes/../../../file", ".env"])
def test_profile_files_are_closed_set(filename, tmp_path):
    example(tmp_path / "in")
    index = inventory(tmp_path / "in")
    index[filename] = index["manifest.json"]
    with pytest.raises(DeliveryError):
        validate_index(index)


def test_size_framing_and_link_boundaries(tmp_path):
    root = tmp_path / "in"
    example(root)
    for n in (False, 0, MAX_FILE + 1, -3):
        with pytest.raises(DeliveryError):
            validate_index({**inventory(root), "ratings.csv": [n, "a" * 64]})
    for raw in (b"{", b'{"a":1,"a":2}\n', b"[" + b" " * MAX_HEADER + b"]\n"):
        with pytest.raises(DeliveryError):
            read_line(io.BytesIO(raw))
    (root / "following.csv").symlink_to(root / "ratings.csv")
    with pytest.raises(DeliveryError):
        inventory(root)


def test_ssh_uses_host_pin_not_roster_or_user_config(tmp_path):
    root = tmp_path.resolve() / "private keys"
    root.mkdir(mode=0o700)
    for name in ("profiles_ed25519", "stage_ed25519", "known_hosts"):
        file = root / name
        file.write_text("1.2.3.4 ssh-ed25519 " + "A" * 68 + "\n")
        file.chmod(0o600)
    config = tmp_path / "manifest.json"
    config.write_text(json.dumps({"usernames": ["one", "two"], "api_base_url": "https://ignored.invalid"}))
    assert selection(config, ["two"]) == ["two"]
    assert selection(config, None) == ["one", "two"]
    with pytest.raises(DeliveryError):
        selection(config, ["other"])
    for stage in (False, True):
        command = ssh_command(root, staging=stage)
        assert "StrictHostKeyChecking=yes" in command
        assert "IdentityAgent=none" in command
        assert command[-2:] == (["spyboxd-stage@1.2.3.4", "spyboxd-stage-v1"] if stage else
                                ["spyboxd-upload@1.2.3.4", "spyboxd-profile-v1"])
    (root / "known_hosts").chmod(0o644)
    with pytest.raises(DeliveryError):
        ssh_command(root)


def test_sender_and_receiver_end_to_end(prepared):
    p = prepared
    edit(p)

    def collect(name, dest):
        assert name == "viewer"
        shutil.copytree(p.root, dest, dirs_exist_ok=True)
        stamp(dest)

    # No ports, network calls, shell, or ssh daemon. Exercise the real two-way
    # protocol (including EOF, checksums and receipts) on a local socket pair.
    def send():
        with client, client.makefile("rb") as reader, client.makefile("wb") as writer:
            class HalfClose:
                write = writer.write
                flush = writer.flush

                def close(self):
                    writer.flush()
                    client.shutdown(socket.SHUT_WR)

            proc = SimpleNamespace(stdin=HalfClose(), stdout=reader, wait=lambda timeout: 0)
            return transfer(proc, "viewer", True, collect)

    with ThreadPoolExecutor(max_workers=1) as pool:
        for expected in ("updated", "unchanged"):
            client, server = socket.socketpair()
            client.settimeout(8)
            server.settimeout(8)
            future = pool.submit(send)
            with server, server.makefile("rb") as reader, server.makefile("wb") as writer:
                receive(reader, writer, p.factory, p.cache)
            status, count, size = future.result()
            assert status == expected and size > 0
            assert count == (1 if expected == "unchanged" else len(inventory(p.root)))
    assert state(p)[0] == 2


def test_release_link_resolves_only_the_expected_parent(tmp_path):
    from services.content_traits import _catalogue_directory

    base = tmp_path.resolve()
    release = base / "releases" / ("a" * 40)
    shared = base / "shared/data"
    release.mkdir(parents=True)
    shared.mkdir(parents=True)
    (release / "data").symlink_to(shared)
    assert _catalogue_directory(release, installation=base) == shared / "catalogue"
    assert _catalogue_directory(base / "local", installation=base) == base / "local/data/catalogue"
    other = base / "releases" / ("b" * 40)
    other.mkdir()
    (other / "data").symlink_to(base)
    with pytest.raises(ValueError):
        _catalogue_directory(other, installation=base)
