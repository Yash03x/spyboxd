from __future__ import annotations

import pytest

from services.provider_http import (
    ProviderResponseDeadlineExceeded,
    ProviderResponseTooLarge,
    read_limited_body,
)


class FakeStreamResponse:
    def __init__(self, chunks, *, headers=None):
        self.chunks = list(chunks)
        self.headers = dict(headers or {})
        self.closed = False
        self.yielded = 0

    def iter_content(self, chunk_size):
        for chunk in self.chunks:
            self.yielded += 1
            yield chunk

    def close(self):
        self.closed = True


class PassiveTimer:
    def __init__(self, seconds, callback):
        self.seconds = seconds
        self.callback = callback
        self.daemon = False
        self.cancelled = False

    def start(self):
        return None

    def cancel(self):
        self.cancelled = True


class ImmediateTimer(PassiveTimer):
    def start(self):
        self.callback()


def test_declared_oversize_is_rejected_before_reading():
    response = FakeStreamResponse([], headers={"Content-Length": "5"})

    with pytest.raises(ProviderResponseTooLarge):
        read_limited_body(response, max_bytes=4, deadline=10, clock=lambda: 0)

    assert response.yielded == 0


def test_decompressed_chunks_cannot_cross_byte_limit():
    # requests.iter_content yields decoded bytes, so this also covers compressed expansion.
    response = FakeStreamResponse([b"abc", b"de"])

    with pytest.raises(ProviderResponseTooLarge):
        read_limited_body(
            response,
            max_bytes=4,
            deadline=10,
            clock=lambda: 0,
            timer_factory=PassiveTimer,
        )

    assert response.yielded == 2


def test_deadline_timer_closes_progressing_stream():
    response = FakeStreamResponse([b"still arriving"])

    with pytest.raises(ProviderResponseDeadlineExceeded):
        read_limited_body(
            response,
            max_bytes=100,
            deadline=10,
            clock=lambda: 0,
            timer_factory=ImmediateTimer,
        )

    assert response.closed
    assert response.yielded == 0


def test_bounded_stream_returns_complete_body():
    response = FakeStreamResponse([b'{"id":', b" 11}"])

    body = read_limited_body(
        response,
        max_bytes=100,
        deadline=10,
        clock=lambda: 0,
        timer_factory=PassiveTimer,
    )

    assert body == b'{"id": 11}'
