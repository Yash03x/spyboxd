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


@pytest.fixture
def jwks(monkeypatch):
    """Use the installed PyJWT client and its real cache. Stub only provider I/O and clocks."""
    from io import BytesIO
    import json
    from unittest.mock import Mock
    from jwt import api_jwk, jwk_set_cache, jwks_client

    state = SimpleNamespace(now=1.0, keys=["current"], error=None, pending=None)
    clock = SimpleNamespace(monotonic=lambda: state.now)
    monkeypatch.setattr(auth, "monotonic", clock.monotonic)
    for module in (api_jwk, jwk_set_cache, jwks_client):
        monkeypatch.setattr(module, "time", clock)

    def respond(_request, *, timeout):
        assert timeout == 5
        if state.pending:
            state.pending()
        if state.error:
            raise state.error
        # Public synthetic fixture for key selection only; no tokens signed.
        keys = [{"kid": kid, "kty": "oct", "k": "Zml4dHVyZQ", "use": "sig"} for kid in state.keys]
        return BytesIO(json.dumps({"keys": keys}).encode())

    state.open = Mock(side_effect=respond)
    monkeypatch.setattr(jwks_client.urllib.request, "build_opener", lambda *_: state)
    state.lookup = auth._BoundedPyJWKClient("https://clerk.example/.well-known/jwks.json").get_signing_key
    return state


@pytest.mark.parametrize("kid", [None, "", " ", 42, {"nested": "value"}, "x" * 257])
def test_malformed_kids_are_rejected_without_fetch(jwks, kid):
    with pytest.raises(auth.PyJWKClientError):
        jwks.lookup(kid)
    jwks.open.assert_not_called()


def test_cold_concurrent_valid_requests_share_one_fetch(jwks):
    started, release = Event(), Event()

    def hold():
        started.set()
        assert release.wait(timeout=3)

    jwks.pending = hold
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(jwks.lookup, "current")
        assert started.wait(timeout=3)
        second = pool.submit(jwks.lookup, "current")
        release.set()
        assert first.result().key_id == second.result().key_id == "current"
    assert jwks.open.call_count == 1


def test_unknown_kids_share_cooldown_and_known_keys_survive_an_inflight_refresh(jwks):
    current = jwks.lookup("current")
    for kid in ("bad-one", "bad-two", "bad-one"):
        with pytest.raises(auth.PyJWKClientError):
            jwks.lookup(kid)
    assert jwks.open.call_count == 1
    jwks.now += 31
    started, release = Event(), Event()

    def hold():
        started.set()
        assert release.wait(timeout=3)

    jwks.pending = hold
    with ThreadPoolExecutor(max_workers=2) as pool:
        future = pool.submit(jwks.lookup, "unknown")
        assert started.wait(timeout=3)
        assert jwks.lookup("current") is current
        with pytest.raises(auth.PyJWKClientError):
            jwks.lookup("unknown-two")
        release.set()
        with pytest.raises(auth.PyJWKClientError):
            future.result()
    assert jwks.open.call_count == 2


def test_rotation_refreshes_after_cooldown_and_expired_keys_are_not_reused(jwks):
    assert jwks.lookup("current").key_id == "current"
    jwks.keys.append("new")
    with pytest.raises(auth.PyJWKClientError):
        jwks.lookup("new")
    jwks.now += 31
    assert jwks.lookup("new").key_id == "new"
    jwks.keys = ["new"]
    jwks.now += 301
    with pytest.raises(auth.PyJWKClientError):
        jwks.lookup("current")
    assert jwks.open.call_count == 3


@pytest.mark.parametrize("warm", [False, True])
@pytest.mark.parametrize("malformed", [False, True])
def test_failed_fetch_backs_off_until_provider_recovers(jwks, warm, malformed):
    if warm:
        current = jwks.lookup("current")
        jwks.now += 31
    if malformed:
        jwks.keys = []
    else:
        jwks.error = TimeoutError()
    for kid in ("unknown", "another"):
        with pytest.raises(auth.PyJWKClientError):
            jwks.lookup(kid)
    assert jwks.open.call_count == 1 + int(warm)
    if warm:
        assert jwks.lookup("current") is current
    jwks.now += 31
    jwks.error = None
    jwks.keys = ["new"]
    assert jwks.lookup("new").key_id == "new"
    assert jwks.open.call_count == 2 + int(warm)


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
