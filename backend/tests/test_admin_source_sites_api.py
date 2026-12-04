"""Integration tests for the administrator official site registry."""

from __future__ import annotations

from uuid import uuid4

import psycopg
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.security import hash_password

ADMIN_EMAIL = "site-admin@example.com"
ADMIN_PASSWORD = "site-admin" + str(2026) + "!"


def test_applicant_cannot_manage_source_sites(client: TestClient) -> None:
    read = client.get("/api/v1/admin/source-sites")
    assert read.status_code == 403, read.text
    assert read.json()["error"]["code"] == "admin_required"

    create = client.post(
        "/api/v1/admin/source-sites",
        json={"school": "福州大学", "domain": "fzu.edu.cn"},
    )
    assert create.status_code == 403, create.text


def test_admin_manages_official_sites(
    app: FastAPI,
    admin: psycopg.Connection,
) -> None:
    _create_admin(admin)

    with TestClient(app, headers={"Origin": "http://testserver"}) as client:
        _login(client)

        created = client.post(
            "/api/v1/admin/source-sites",
            json={
                "school": "福州大学",
                "domain": "fzu.edu.cn",
                "notes": "研究生院通知",
                "entries": [
                    {"url": "https://yjsy.fzu.edu.cn/tzgg.htm"},
                    {"url": "https://yjsy.fzu.edu.cn/tzgg.htm"},
                    {"url": "https://math.fzu.edu.cn/tzgg.htm", "label": "数统学院"},
                ],
            },
        )
        assert created.status_code == 201, created.text
        site = created.json()["site"]
        assert site["school"] == "福州大学"
        assert site["domain"] == "fzu.edu.cn"
        assert site["enabled"] is True
        assert len(site["entries"]) == 2
        site_id = site["id"]

        listed = client.get("/api/v1/admin/source-sites")
        assert listed.status_code == 200, listed.text
        assert [item["id"] for item in listed.json()["sites"]] == [site_id]

        updated = client.patch(
            f"/api/v1/admin/source-sites/{site_id}",
            json={
                "enabled": False,
                "entries": [
                    {"url": "https://yjsy.fzu.edu.cn/tzgg.htm", "enabled": False}
                ],
            },
        )
        assert updated.status_code == 200, updated.text
        site = updated.json()["site"]
        assert site["enabled"] is False
        assert [entry["url"] for entry in site["entries"]] == [
            "https://yjsy.fzu.edu.cn/tzgg.htm"
        ]
        assert site["entries"][0]["enabled"] is False

        deleted = client.delete(f"/api/v1/admin/source-sites/{site_id}")
        assert deleted.status_code == 204, deleted.text
        assert client.get("/api/v1/admin/source-sites").json()["sites"] == []


def test_invalid_site_input_is_rejected(
    app: FastAPI,
    admin: psycopg.Connection,
) -> None:
    _create_admin(admin)

    with TestClient(app, headers={"Origin": "http://testserver"}) as client:
        _login(client)

        invalid_domain = client.post(
            "/api/v1/admin/source-sites",
            json={"school": "福州大学", "domain": "https://fzu.edu.cn/path"},
        )
        assert invalid_domain.status_code == 422, invalid_domain.text
        assert invalid_domain.json()["error"]["code"] == "validation_error"

        invalid_entry = client.post(
            "/api/v1/admin/source-sites",
            json={
                "school": "福州大学",
                "domain": "fzu.edu.cn",
                "entries": [
                    {"url": "https://user:" + "hidden" + "@fzu.edu.cn/tzgg.htm"}
                ],
            },
        )
        assert invalid_entry.status_code == 422, invalid_entry.text

        missing = client.patch(
            f"/api/v1/admin/source-sites/{uuid4()}",
            json={"enabled": False},
        )
        assert missing.status_code == 404, missing.text
        assert missing.json()["error"]["code"] == "source_site_not_found"


def _create_admin(admin: psycopg.Connection) -> None:
    user_id = uuid4()
    workspace_id = uuid4()
    admin.execute(
        """
        INSERT INTO core.app_user
            (id, email, display_name, password_hash, account_type, status)
        VALUES (%s, %s, '站点管理员', %s, 'admin', 'active')
        """,
        (user_id, ADMIN_EMAIL, hash_password(ADMIN_PASSWORD)),
    )
    admin.execute(
        "INSERT INTO core.workspace (id, owner_id) VALUES (%s, %s)",
        (workspace_id, user_id),
    )


def _login(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    assert response.status_code == 200, response.text
