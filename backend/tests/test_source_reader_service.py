"""Verify the internal reader service contract and client error mapping."""

from __future__ import annotations

import json
from email.message import Message
from io import BytesIO
from urllib.error import HTTPError

import pytest

from backend.sources import SourceReadError
from backend.sources.client import _error_from_response
from backend.sources.reader import PublicSourceRequest
from backend.sources.service import _status_for, read

REQUEST = PublicSourceRequest.model_validate(
    {
        "url": "https://example.org/notice",
        "publisher": "测试学院",
        "scope_year": 2027,
    }
)


def test_reader_service_rejects_a_wrong_token():
    from backend.sources import service

    original = service._TOKEN
    service._TOKEN = "secret"
    try:
        response = read(REQUEST, x_offerpilot_reader_token="wrong")
    finally:
        service._TOKEN = original
    assert response.status_code == 401
    assert json.loads(bytes(response.body))["code"] == "reader_unauthorized"


@pytest.mark.parametrize(
    ("code", "retryable", "status"),
    [
        ("network_error", True, 502),
        ("incomplete_response", True, 502),
        ("reader_unavailable", True, 502),
        ("reader_busy", True, 502),
        ("http_error", True, 502),
        ("http_error", False, 422),
        ("unsafe_url", False, 422),
        ("pdf_no_text", False, 422),
    ],
)
def test_reader_service_maps_failures_to_http_status(code, retryable, status):
    error = SourceReadError(code, "failure", retryable=retryable)
    assert _status_for(error) == status


@pytest.mark.parametrize(
    ("payload", "code", "retryable"),
    [
        (
            b'{"code": "reader_busy", "message": "busy", "retryable": true}',
            "reader_busy",
            True,
        ),
        (b"not-json", "reader_error", True),
        (
            b'{"code": "reader_unauthorized", "message": "denied", "retryable": false}',
            "reader_unauthorized",
            False,
        ),
    ],
)
def test_client_maps_service_errors(payload, code, retryable):
    error = HTTPError(
        "http://reader/read",
        502,
        "Bad Gateway",
        Message(),
        BytesIO(payload),
    )
    mapped = _error_from_response(error)
    assert mapped.code == code
    assert mapped.retryable is retryable
