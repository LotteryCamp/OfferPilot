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
                    {
                        "url": "https://yjsy.fzu.edu.cn/tzgg.htm",
                        "purpose": "recommendation",
                    },
                    {"url": "https://yjsy.fzu.edu.cn/tzgg.htm"},
                    {
                        "url": "https://math.fzu.edu.cn/tzgg.htm",
                        "label": "数统学院",
                        "purpose": "admission",
                    },
                ],
            },
        )
        assert created.status_code == 201, created.text
        site = created.json()["site"]
        assert site["school"] == "福州大学"
        assert site["domain"] == "fzu.edu.cn"
        assert site["enabled"] is True
        assert site["source"] == "local"
        assert site["central_id"] is None
        assert site["central_missing"] is False
        assert [entry["purpose"] for entry in site["entries"]] == [
            "recommendation",
            "admission",
        ]
        site_id = site["id"]

        listed = client.get("/api/v1/admin/source-sites")
        assert listed.status_code == 200, listed.text
        assert [item["id"] for item in listed.json()["sites"]] == [site_id]
        assert listed.json()["sync"] == {
            "configured": False,
            "source_url": None,
            "revision": None,
            "synced_at": None,
            "attempted_at": None,
            "site_count": 0,
            "error": None,
        }
        not_configured = client.post("/api/v1/admin/source-sites/sync")
        assert not_configured.status_code == 409, not_configured.text
        assert not_configured.json()["error"]["code"] == "official_index_not_configured"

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

        central_site_id = uuid4()
        admin.execute(
            """
            INSERT INTO ops.official_site
                (id, school, domain, enabled, notes, central_id, aliases,
                 source, local_enabled, central_missing, created_at, updated_at)
            VALUES (%s, '厦门大学', 'xmu.edu.cn', true, '中心记录', 'xmu',
                    ARRAY['厦大'], 'central', NULL, false, now(), now())
            """,
            (central_site_id,),
        )
        central_sites = client.get("/api/v1/admin/source-sites").json()["sites"]
        assert [(item["central_id"], item["source"]) for item in central_sites] == [
            ("xmu", "central")
        ]

        managed = client.patch(
            f"/api/v1/admin/source-sites/{central_site_id}",
            json={"school": "厦门大学（改）"},
        )
        assert managed.status_code == 409, managed.text
        assert managed.json()["error"]["code"] == "official_site_managed_centrally"

        overridden = client.patch(
            f"/api/v1/admin/source-sites/{central_site_id}",
            json={"enabled": False, "notes": "本地停用"},
        )
        assert overridden.status_code == 200, overridden.text
        assert overridden.json()["site"]["enabled"] is False
        assert overridden.json()["site"]["notes"] == "本地停用"
        local_state = admin.execute(
            "SELECT local_enabled FROM ops.official_site WHERE id = %s",
            (central_site_id,),
        ).fetchone()
        assert local_state == (False,)

        still_managed = client.delete(f"/api/v1/admin/source-sites/{central_site_id}")
        assert still_managed.status_code == 409, still_managed.text

        admin.execute(
            "UPDATE ops.official_site SET central_missing = true WHERE id = %s",
            (central_site_id,),
        )
        removed = client.delete(f"/api/v1/admin/source-sites/{central_site_id}")
        assert removed.status_code == 204, removed.text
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
