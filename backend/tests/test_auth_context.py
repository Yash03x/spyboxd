from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from backend import auth


def _credentials() -> HTTPAuthorizationCredentials:
    return HTTPAuthorizationCredentials(scheme="Bearer", credentials="session-token")


def _stub_jwks(monkeypatch) -> None:
    client = SimpleNamespace(
        get_signing_key_from_jwt=lambda _token: SimpleNamespace(key="public-key")
    )
    monkeypatch.setattr(auth, "_get_jwks_client", lambda _url: client)


def _signing_key(kid: str) -> SimpleNamespace:
    return SimpleNamespace(key_id=kid, key=f"public-key-{kid}")


def _bounded_client(monkeypatch, get_signing_keys):
    monkeypatch.setattr(auth.PyJWKClient, "get_signing_keys", get_signing_keys)
    return auth._BoundedPyJWKClient(
        "https://clerk.example/.well-known/jwks.json",
        refresh_interval_seconds=30,
    )


def test_unknown_kids_share_one_bounded_refresh_window(monkeypatch):
    now = [0.0]
    calls = []
    current_keys = [_signing_key("current")]

    monkeypatch.setattr(auth, "monotonic", lambda: now[0])

    def get_signing_keys(_client, *, refresh=False):
        calls.append(refresh)
        return current_keys

    client = _bounded_client(monkeypatch, get_signing_keys)

    assert client.get_signing_key("current").key_id == "current"
    for kid in ("unknown-one", "unknown-two", "unknown-one"):
        with pytest.raises(auth.PyJWKClientError):
            client.get_signing_key(kid)
    assert calls == [False]

    now[0] = 31.0
    for kid in ("unknown-one", "unknown-three", "unknown-one"):
        with pytest.raises(auth.PyJWKClientError):
            client.get_signing_key(kid)
    assert calls == [False, True]


@pytest.mark.parametrize("kid", [None, "", 42, {"nested": "value"}])
def test_malformed_kids_are_rejected_without_a_jwks_fetch(monkeypatch, kid):
    calls = []

    def get_signing_keys(_client, *, refresh=False):
        calls.append(refresh)
        return [_signing_key("current")]

    client = _bounded_client(monkeypatch, get_signing_keys)

    with pytest.raises(auth.PyJWKClientError, match="no valid kid"):
        client.get_signing_key(kid)
    assert calls == []


def test_concurrent_unknown_kids_coalesce_to_one_refresh(monkeypatch):
    now = [0.0]
    calls = []
    refresh_started = Event()
    release_refresh = Event()
    current_keys = [_signing_key("current")]

    monkeypatch.setattr(auth, "monotonic", lambda: now[0])

    def get_signing_keys(_client, *, refresh=False):
        calls.append(refresh)
        if refresh:
            refresh_started.set()
            assert release_refresh.wait(timeout=1)
        return current_keys

    client = _bounded_client(monkeypatch, get_signing_keys)
    assert client.get_signing_key("current").key_id == "current"
    now[0] = 31.0

    def lookup(kid):
        try:
            client.get_signing_key(kid)
        except auth.PyJWKClientError:
            return "rejected"
        return "accepted"

    with ThreadPoolExecutor(max_workers=8) as pool:
        lookups = [pool.submit(lookup, f"unknown-{index}") for index in range(8)]
        assert refresh_started.wait(timeout=1)
        assert client.get_signing_key("current").key_id == "current"
        release_refresh.set()
        assert [lookup.result() for lookup in lookups] == ["rejected"] * 8

    assert calls.count(True) == 1


def test_rotated_key_is_accepted_after_refresh_interval(monkeypatch):
    now = [0.0]
    calls = []
    current_key = _signing_key("current")
    rotated_key = _signing_key("rotated")

    monkeypatch.setattr(auth, "monotonic", lambda: now[0])

    def get_signing_keys(_client, *, refresh=False):
        calls.append(refresh)
        return [current_key, rotated_key] if refresh else [current_key]

    client = _bounded_client(monkeypatch, get_signing_keys)
    assert client.get_signing_key("current") is current_key
    with pytest.raises(auth.PyJWKClientError):
        client.get_signing_key("rotated")

    now[0] = 31.0
    assert client.get_signing_key("rotated") is rotated_key
    assert calls == [False, True]


def test_failed_refresh_preserves_current_keys_and_cooldown(monkeypatch):
    now = [0.0]
    calls = []
    current_key = _signing_key("current")

    monkeypatch.setattr(auth, "monotonic", lambda: now[0])

    def get_signing_keys(_client, *, refresh=False):
        calls.append(refresh)
        if refresh:
            raise auth.PyJWKClientError("provider unavailable")
        return [current_key]

    client = _bounded_client(monkeypatch, get_signing_keys)
    assert client.get_signing_key("current") is current_key
    now[0] = 31.0

    with pytest.raises(auth.PyJWKClientError, match="provider unavailable"):
        client.get_signing_key("unknown-one")
    assert client.get_signing_key("current") is current_key
    with pytest.raises(auth.PyJWKClientError):
        client.get_signing_key("unknown-two")
    assert calls == [False, True]


def test_failed_initial_load_is_retried_only_after_cooldown(monkeypatch):
    now = [0.0]
    calls = []

    monkeypatch.setattr(auth, "monotonic", lambda: now[0])

    def get_signing_keys(_client, *, refresh=False):
        calls.append(refresh)
        raise auth.PyJWKClientError("provider unavailable")

    client = _bounded_client(monkeypatch, get_signing_keys)

    with pytest.raises(auth.PyJWKClientError, match="provider unavailable"):
        client.get_signing_key("unknown-one")
    with pytest.raises(auth.PyJWKClientError, match="signing key"):
        client.get_signing_key("unknown-two")
    assert calls == [False]

    now[0] = 31.0
    with pytest.raises(auth.PyJWKClientError, match="provider unavailable"):
        client.get_signing_key("unknown-three")
    assert calls == [False, False]


def test_current_user_validates_exact_issuer_and_authorized_party(monkeypatch):
    monkeypatch.setenv("CLERK_JWKS_URL", "https://clerk.example/.well-known/jwks.json")
    monkeypatch.setenv("CLERK_ISSUER", "https://clerk.example")
    monkeypatch.setenv("CLERK_AUTHORIZED_PARTIES", "https://spyboxd.com")
    _stub_jwks(monkeypatch)
    captured = {}

    def decode(_token, _key, **kwargs):
        captured.update(kwargs)
        return {
            "sub": "user_one",
            "sid": "session_one",
            "iss": "https://clerk.example",
            "azp": "https://spyboxd.com",
            "letterboxd_username": "  FilmFan_7  ",
        }

    monkeypatch.setattr(auth.jwt, "decode", decode)

    user = auth.get_current_user(_credentials())

    assert user.user_id == "user_one"
    assert user.letterboxd_username == "FilmFan_7"
    assert captured["issuer"] == "https://clerk.example"
    assert captured["options"]["verify_iss"] is True
    assert captured["options"]["verify_nbf"] is True


def test_current_user_rejects_invalid_issuer(monkeypatch):
    monkeypatch.setenv("CLERK_JWKS_URL", "https://clerk.example/.well-known/jwks.json")
    monkeypatch.setenv("CLERK_ISSUER", "https://clerk.example")
    _stub_jwks(monkeypatch)
    monkeypatch.setattr(
        auth.jwt,
        "decode",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            auth.jwt.InvalidIssuerError("Invalid issuer")
        ),
    )

    with pytest.raises(HTTPException) as raised:
        auth.get_current_user(_credentials())

    assert raised.value.status_code == 401
    assert "Invalid issuer" in raised.value.detail


def test_current_user_rejects_unapproved_authorized_party(monkeypatch):
    monkeypatch.setenv("CLERK_JWKS_URL", "https://clerk.example/.well-known/jwks.json")
    monkeypatch.setenv("CLERK_ISSUER", "https://clerk.example")
    monkeypatch.setenv("CLERK_AUTHORIZED_PARTIES", "https://spyboxd.com")
    _stub_jwks(monkeypatch)
    monkeypatch.setattr(
        auth.jwt,
        "decode",
        lambda *_args, **_kwargs: {
            "sub": "user_one",
            "sid": "session_one",
            "azp": "https://attacker.example",
        },
    )

    with pytest.raises(HTTPException) as raised:
        auth.get_current_user(_credentials())

    assert raised.value.status_code == 401
    assert raised.value.detail == "Token authorized party is not allowed"


def test_local_development_defaults_accept_localhost_azp(monkeypatch):
    monkeypatch.setenv("CLERK_JWKS_URL", "https://clerk.example/.well-known/jwks.json")
    monkeypatch.delenv("CLERK_ISSUER", raising=False)
    monkeypatch.delenv("CLERK_FRONTEND_API", raising=False)
    monkeypatch.delenv("CLERK_AUTHORIZED_PARTIES", raising=False)
    monkeypatch.delenv("FRONTEND_URL", raising=False)
    _stub_jwks(monkeypatch)
    monkeypatch.setattr(
        auth.jwt,
        "decode",
        lambda *_args, **_kwargs: {
            "sub": "local_user",
            "sid": "local_session",
            "azp": "http://localhost:3000",
        },
    )

    user = auth.get_current_user(_credentials())
    assert user.user_id == "local_user"
    assert user.letterboxd_username is None


def test_non_string_letterboxd_username_claim_is_ignored(monkeypatch):
    monkeypatch.setenv("CLERK_JWKS_URL", "https://clerk.example/.well-known/jwks.json")
    monkeypatch.setenv("CLERK_ISSUER", "https://clerk.example")
    _stub_jwks(monkeypatch)
    monkeypatch.setattr(
        auth.jwt,
        "decode",
        lambda *_args, **_kwargs: {
            "sub": "user_one",
            "sid": "session_one",
            "letterboxd_username": {"not": "a string"},
        },
    )

    assert auth.get_current_user(_credentials()).letterboxd_username is None
