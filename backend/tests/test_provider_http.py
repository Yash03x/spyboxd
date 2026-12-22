from __future__ import annotations

import gzip
import io
from unittest.mock import Mock

import pytest
import requests
from urllib3 import HTTPResponse

from services.provider_http import (
    ProviderResponseDeadlineExceeded,
    ProviderResponseTooLarge,
    get_streamed,
    read_limited_body,
)


def test_real_requests_session_does_not_buffer_redirect_body():
    response = requests.Response()
    response.status_code = 302
    response.headers["Location"] = "/film/new-title/"
    response.raw = Mock()
    response.raw.stream.side_effect = AssertionError("redirect body was read")
    adapter = Mock(spec=requests.adapters.BaseAdapter)
    adapter.send.return_value = response
    with requests.Session() as session:
        session.trust_env = False
        session.mount("https://", adapter)
        result = get_streamed(session, "https://provider.invalid/film/old-title/", timeout=1)
    assert result is response
    assert result.headers["Location"] == "/film/new-title/"
    adapter.send.assert_called_once()
    response.raw.stream.assert_not_called()
    response.raw.close.assert_called_once()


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


@pytest.mark.parametrize("size", [128, 129])
def test_real_decoded_body_limit_is_inclusive(size):
    data = b"x" * size
    compressed = gzip.compress(data)
    assert len(compressed) < 128
    with requests.Response() as response:
        response.headers.update({"Content-Length": str(len(compressed)), "Content-Encoding": "gzip"})
        response.raw = HTTPResponse(
            body=io.BytesIO(compressed), headers=response.headers, preload_content=False,
        )
        options = dict(max_bytes=128, deadline=10, clock=lambda: 0, timer_factory=PassiveTimer)
        if size == 128:
            assert read_limited_body(response, **options) == data
        else:
            with pytest.raises(ProviderResponseTooLarge):
                read_limited_body(response, **options)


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
    response.raw = Mock()

    with pytest.raises(ProviderResponseDeadlineExceeded):
        read_limited_body(
            response,
            max_bytes=100,
            deadline=10,
            clock=lambda: 0,
            timer_factory=ImmediateTimer,
        )

    assert response.closed
    response.raw.shutdown.assert_called_once()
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
