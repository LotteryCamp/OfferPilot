"""Tests for CSRF origin validation."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.config import normalize_origin
from backend.csrf import install_csrf_protection


def _build_app(*allowed_origins: str) -> FastAPI:
    app = FastAPI()
    install_csrf_protection(app, allowed_origins)
    calls: list[str] = []
    app.state.calls = calls

    @app.post("/mutate")
    def mutate() -> dict[str, bool]:
        calls.append("mutate")
        return {"ok": True}

    @app.get("/read")
    def read() -> dict[str, bool]:
        return {"ok": True}

    return app


def test_same_origin_request_allowed() -> None:
    app = _build_app()
    with TestClient(app) as client:
        response = client.post("/mutate", headers={"Origin": "http://testserver"})

    assert response.status_code == 200
    assert app.state.calls == ["mutate"]


def test_missing_origin_rejected() -> None:
    app = _build_app()
    with TestClient(app) as client:
        response = client.post("/mutate")

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "csrf_origin_rejected"
    assert app.state.calls == []


def test_referer_fallback_allowed() -> None:
    app = _build_app()
    with TestClient(app) as client:
        response = client.post(
            "/mutate", headers={"Referer": "http://testserver/matters/42"}
        )

    assert response.status_code == 200
    assert app.state.calls == ["mutate"]


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "http://evil.example.com"},
        {"Origin": "http://testserver:8080"},
        {"Origin": "null"},
        {"Referer": "http://evil.example.com/matters/42"},
        {"Origin": "http://evil.example.com", "Referer": "http://testserver/"},
    ],
)
def test_untrusted_origin_rejected(headers: dict[str, str]) -> None:
    app = _build_app()
    with TestClient(app) as client:
        response = client.post("/mutate", headers=headers)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "csrf_origin_rejected"
    assert app.state.calls == []


def test_same_site_subdomain_rejected() -> None:
    app = _build_app()
    with TestClient(app, base_url="http://app.example.com") as client:
        response = client.post("/mutate", headers={"Origin": "http://evil.example.com"})

    assert response.status_code == 403
    assert app.state.calls == []


def test_configured_origins_allow_exact_match() -> None:
    app = _build_app("https://app.example.com:443")
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        allowed = client.post("/mutate", headers={"Origin": "https://app.example.com"})
        other = client.post("/mutate", headers={"Origin": "https://other.example.com"})
        request_origin = client.post(
            "/mutate", headers={"Origin": "http://127.0.0.1:8000"}
        )

    assert allowed.status_code == 200
    assert other.status_code == 403
    assert request_origin.status_code == 403
    assert app.state.calls == ["mutate"]


def test_read_requests_do_not_require_origin() -> None:
    app = _build_app()
    with TestClient(app) as client:
        response = client.get("/read")

    assert response.status_code == 200


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("https://example.com", "https://example.com"),
        ("https://Example.COM/", "https://example.com"),
        ("https://example.com:443", "https://example.com"),
        ("http://example.com:80", "http://example.com"),
        ("http://example.com:8080", "http://example.com:8080"),
        ("http://[::1]:5173", "http://[::1]:5173"),
    ],
)
def test_normalize_origin_valid(value: str, expected: str) -> None:
    assert normalize_origin(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "",
        "null",
        "example.com",
        "ftp://example.com",
        "https://example.com/path",
        "https://example.com?query=1",
        "https://example.com#fragment",
        "https://user@example.com",
        "https://example.com:bad",
    ],
)
def test_normalize_origin_invalid(value: str) -> None:
    assert normalize_origin(value) is None
