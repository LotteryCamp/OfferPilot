"""Integration tests for CSRF origin validation on business endpoints."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient


def test_cross_origin_consent_grant_rejected(client: TestClient) -> None:
    response = client.put(
        "/api/v1/model-fact-access",
        json={"enabled": True},
        headers={"Origin": "https://evil.example.com"},
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "csrf_origin_rejected"
    current = client.get("/api/v1/model-fact-access")
    assert current.status_code == 200
    assert current.json()["consent"] is None


def test_cross_origin_logout_rejected(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/logout",
        headers={"Origin": "https://evil.example.com"},
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "csrf_origin_rejected"
    assert client.get("/api/v1/auth/me").status_code == 200


def test_missing_origin_rejected(app: FastAPI, client: TestClient) -> None:
    with TestClient(app) as bare:
        bare.cookies.update(client.cookies)
        response = bare.put("/api/v1/model-fact-access", json={"enabled": True})

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "csrf_origin_rejected"


def test_same_origin_consent_grant_allowed(client: TestClient) -> None:
    response = client.put(
        "/api/v1/model-fact-access",
        json={"enabled": True},
        headers={"Origin": "http://testserver"},
    )

    assert response.status_code == 200
    assert response.json()["consent"]["status"] == "active"
