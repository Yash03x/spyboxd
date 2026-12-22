"""Bounded reads for untrusted provider responses."""
from __future__ import annotations

import math
import threading
import time
from typing import Any, Callable

import requests


STREAM_CHUNK_BYTES = 64 * 1024


class _Redirect(Exception):
    """Return redirect headers before requests tries to prepare Response.next."""

    def __init__(self, response: requests.Response):
        self.response = response


def _intercept_redirect(response: requests.Response, **_kwargs: Any) -> None:
    # Even with allow_redirects=False, requests normally consumes the redirect
    # body to prepare a possible next request. We only need the headers.
    if response.is_redirect:
        response.close()
        raise _Redirect(response)


def get_streamed(session: requests.Session, url: str, **kwargs: Any) -> requests.Response:
    """Fetch one response without buffering or following any redirect."""
    try:
        return session.get(
            url, allow_redirects=False, stream=True, hooks={"response": _intercept_redirect}, **kwargs
        )
    except _Redirect as redirect:
        return redirect.response


class ProviderResponseError(requests.RequestException):
    """A provider response could not be consumed within the safety limits."""


class ProviderResponseTooLarge(ProviderResponseError):
    """A provider response exceeded its decompressed byte limit."""


class ProviderResponseDeadlineExceeded(ProviderResponseError):
    """A provider response did not finish before its wall-clock deadline."""


def _declared_length(response: Any) -> int | None:
    headers = getattr(response, "headers", {}) or {}
    value = headers.get("Content-Length")
    if value is None:
        return None
    try:
        length = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return length if length >= 0 else None


def read_limited_body(
    response: Any,
    *,
    max_bytes: int,
    deadline: float,
    clock: Callable[[], float] = time.monotonic,
    timer_factory: Callable[[float, Callable[[], None]], Any] = threading.Timer,
) -> bytes:
    """Read a streamed response without exceeding decompressed bytes or time."""
    if max_bytes <= 0:
        raise ValueError("max_bytes must be positive")
    if not math.isfinite(deadline):
        raise ValueError("deadline must be finite")

    content_length = _declared_length(response)
    if content_length is not None and content_length > max_bytes:
        raise ProviderResponseTooLarge("Provider response exceeded the size limit")

    remaining = deadline - clock()
    if remaining <= 0:
        raise ProviderResponseDeadlineExceeded("Provider response exceeded the transfer deadline")

    expired = threading.Event()

    def abort_read() -> None:
        expired.set()
        # A buffered read may hold the file lock that close() needs. Interrupt
        # the pending socket read first, using urllib3's public response API.
        shutdown = getattr(getattr(response, "raw", None), "shutdown", None)
        if callable(shutdown):
            try:
                shutdown()
            except (OSError, ValueError, RuntimeError):
                pass  # No socket, or the connection has already been released.
        close = getattr(response, "close", None)
        if callable(close):
            close()

    timer = timer_factory(remaining, abort_read)
    timer.daemon = True
    timer.start()
    body = bytearray()
    try:
        if expired.is_set():
            raise ProviderResponseDeadlineExceeded(
                "Provider response exceeded the transfer deadline"
            )
        try:
            for chunk in response.iter_content(
                chunk_size=min(STREAM_CHUNK_BYTES, max_bytes + 1)
            ):
                if expired.is_set() or clock() >= deadline:
                    raise ProviderResponseDeadlineExceeded(
                        "Provider response exceeded the transfer deadline"
                    )
                if not chunk:
                    continue
                if len(chunk) > max_bytes - len(body):
                    raise ProviderResponseTooLarge(
                        "Provider response exceeded the size limit"
                    )
                body.extend(chunk)
        except Exception:
            if expired.is_set():
                raise ProviderResponseDeadlineExceeded(
                    "Provider response exceeded the transfer deadline"
                ) from None
            raise
        if expired.is_set() or clock() >= deadline:
            raise ProviderResponseDeadlineExceeded(
                "Provider response exceeded the transfer deadline"
            )
        return bytes(body)
    finally:
        timer.cancel()
