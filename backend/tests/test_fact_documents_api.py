"""Integration tests for recommendation letter facts and electronic documents."""

from __future__ import annotations

import io
import secrets
import zipfile
from hashlib import sha256
from uuid import uuid4

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.routers import fact_documents as fact_document_router
from backend.security import hash_password
from backend.services.auth import SESSION_COOKIE_NAME, authenticate_session
from backend.services.common import transaction
from backend.services.facts import agent_fact_values, fact_catalog

PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPEG_BYTES = b"\xff\xd8\xff\xe0" + b"\x00" * 32 + b"\xff\xd9"
WEBP_BYTES = b"RIFF" + (24).to_bytes(4, "little") + b"WEBP" + b"VP8 " + b"\x00" * 16
FOREIGN_USER_ID = uuid4()
FOREIGN_WORKSPACE_ID = uuid4()
FOREIGN_EMAIL = "foreign-documents@example.com"


def _docx_bytes() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", "<w:document/>")
    return buffer.getvalue()


def _upload(
    client: TestClient,
    filename: str,
    data: bytes,
    content_type: str = "application/octet-stream",
):
    return client.post(
        "/api/v1/fact-documents",
        files={"file": (filename, data, content_type)},
    )


def _create_recommendation(
    client: TestClient,
    *,
    document_id: str,
    recommender: str = "张教授",
    rank: str | None = "教授",
    organization: str | None = "示例大学",
    signed_date: str | None = "2026-09-01",
):
    value: dict[str, object] = {
        "recommender": recommender,
        "document": {"document_id": document_id},
    }
    if rank is not None:
        value["rank"] = rank
    if organization is not None:
        value["organization"] = organization
    if signed_date is not None:
        value["signed_date"] = signed_date
    return client.post(
        "/api/v1/facts",
        json={
            "category": "recommendation",
            "fact_key": "letters",
            "value": value,
        },
    )


@pytest.mark.parametrize(
    ("filename", "data", "content_type"),
    [
        ("letter.pdf", PDF_BYTES, "application/pdf"),
        (
            "letter.docx",
            _docx_bytes(),
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ),
        ("letter.png", PNG_BYTES, "image/png"),
        ("letter.jpg", JPEG_BYTES, "image/jpeg"),
        ("letter.webp", WEBP_BYTES, "image/webp"),
    ],
)
def test_upload_detects_supported_document_types(
    client: TestClient,
    filename: str,
    data: bytes,
    content_type: str,
) -> None:
    response = _upload(client, filename, data)
    assert response.status_code == 201, response.text
    document = response.json()["document"]
    assert document["content_type"] == content_type
    assert document["filename"] == filename
    assert document["byte_size"] == len(data)
    assert document["content_hash"] == sha256(data).hexdigest()


def test_download_and_delete_document(client: TestClient) -> None:
    uploaded = _upload(client, "推荐信.pdf", PDF_BYTES)
    assert uploaded.status_code == 201, uploaded.text
    document_id = uploaded.json()["document"]["document_id"]

    downloaded = client.get(f"/api/v1/fact-documents/{document_id}")
    assert downloaded.status_code == 200, downloaded.text
    assert downloaded.content == PDF_BYTES
    assert downloaded.headers["content-type"] == "application/pdf"
    assert "inline" in downloaded.headers["content-disposition"]
    assert downloaded.headers["x-content-type-options"] == "nosniff"

    attachment = client.get(
        f"/api/v1/fact-documents/{document_id}", params={"download": True}
    )
    assert attachment.status_code == 200
    assert "attachment" in attachment.headers["content-disposition"]

    deleted = client.delete(f"/api/v1/fact-documents/{document_id}")
    assert deleted.status_code == 204, deleted.text
    assert client.get(f"/api/v1/fact-documents/{document_id}").status_code == 404
    assert client.delete(f"/api/v1/fact-documents/{document_id}").status_code == 404


def test_upload_rejects_unsupported_empty_and_oversized_documents(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    unsupported = _upload(client, "letter.exe", b"MZ" + b"\x00" * 32)
    assert unsupported.status_code == 422, unsupported.text
    assert unsupported.json()["error"]["code"] == "unsupported_fact_document_format"

    empty = _upload(client, "empty.pdf", b"")
    assert empty.status_code == 422
    assert empty.json()["error"]["code"] == "invalid_fact_document"

    corrupt_docx = _upload(client, "broken.docx", b"PK\x03\x04broken")
    assert corrupt_docx.status_code == 422
    assert corrupt_docx.json()["error"]["code"] == "invalid_fact_document"

    monkeypatch.setattr(fact_document_router, "MAX_FACT_DOCUMENT_BYTES", 8)
    oversized = _upload(client, "letter.pdf", PDF_BYTES)
    assert oversized.status_code == 413
    assert oversized.json()["error"]["code"] == "fact_document_too_large"


def test_recommendation_fact_requires_owned_document(client: TestClient) -> None:
    uploaded = _upload(client, "letter.pdf", PDF_BYTES)
    document = uploaded.json()["document"]

    created = _create_recommendation(client, document_id=document["document_id"])
    assert created.status_code == 201, created.text
    fact = created.json()["fact"]
    assert fact["category"] == "recommendation"
    assert fact["fact_key"] == "letters"
    assert fact["title"] is None
    assert fact["value"]["recommender"] == "张教授"
    assert fact["value"]["rank"] == "教授"
    assert fact["value"]["organization"] == "示例大学"
    assert fact["value"]["signed_date"] == "2026-09-01"
    assert fact["value"]["document"] == {
        "document_id": document["document_id"],
        "filename": "letter.pdf",
        "content_type": "application/pdf",
        "byte_size": len(PDF_BYTES),
        "content_hash": sha256(PDF_BYTES).hexdigest(),
    }
    assert fact["value_text"] == "推荐人：张教授（教授，示例大学，2026-09-01）"

    missing = _create_recommendation(
        client, document_id=str(uuid4()), recommender="李教授"
    )
    assert missing.status_code == 422
    assert missing.json()["error"]["code"] == "invalid_fact_value"
    assert (
        missing.json()["error"]["details"]["issues"][0]["code"] == "document_not_found"
    )


def test_recommendation_update_keeps_old_document(
    client: TestClient,
) -> None:
    first_document = _upload(client, "first.pdf", PDF_BYTES).json()["document"]
    created = _create_recommendation(client, document_id=first_document["document_id"])
    assert created.status_code == 201, created.text
    fact_id = created.json()["fact"]["fact_id"]

    second_bytes = PDF_BYTES + b"second"
    second_document = _upload(client, "second.pdf", second_bytes).json()["document"]
    updated = client.put(
        f"/api/v1/facts/{fact_id}",
        json={
            "category": "recommendation",
            "fact_key": "letters",
            "value": {
                "recommender": "张教授",
                "rank": "教授",
                "organization": "示例大学",
                "signed_date": "2026-09-01",
                "document": {"document_id": second_document["document_id"]},
            },
        },
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["fact"]["version_no"] == 2
    assert (
        updated.json()["fact"]["value"]["document"]["document_id"]
        == second_document["document_id"]
    )

    detail = client.get(f"/api/v1/facts/{fact_id}")
    assert detail.status_code == 200, detail.text
    versions = detail.json()["versions"]
    assert [version["version_no"] for version in versions] == [2, 1]
    assert (
        versions[1]["value"]["document"]["document_id"] == first_document["document_id"]
    )

    assert (
        client.get(
            f"/api/v1/fact-documents/{first_document['document_id']}"
        ).status_code
        == 200
    )
    assert (
        client.delete(
            f"/api/v1/fact-documents/{first_document['document_id']}"
        ).status_code
        == 409
    )


def test_documents_are_scoped_to_the_owner(
    client: TestClient,
    admin: psycopg.Connection,
    login,
) -> None:
    uploaded = _upload(client, "letter.pdf", PDF_BYTES)
    document_id = uploaded.json()["document"]["document_id"]

    foreign_password = secrets.token_urlsafe(16)
    admin.execute(
        "INSERT INTO core.app_user"
        " (id, email, display_name, password_hash, account_type, status)"
        " VALUES (%s, %s, '外部用户', %s, 'applicant', 'active')",
        (FOREIGN_USER_ID, FOREIGN_EMAIL, hash_password(foreign_password)),
    )
    admin.execute(
        "INSERT INTO core.workspace (id, owner_id) VALUES (%s, %s)",
        (FOREIGN_WORKSPACE_ID, FOREIGN_USER_ID),
    )
    login(client, email=FOREIGN_EMAIL, password=foreign_password)

    assert client.get(f"/api/v1/fact-documents/{document_id}").status_code == 404
    assert client.delete(f"/api/v1/fact-documents/{document_id}").status_code == 404
    foreign_fact = _create_recommendation(client, document_id=document_id)
    assert foreign_fact.status_code == 422
    assert foreign_fact.json()["error"]["code"] == "invalid_fact_value"


def test_recommendation_values_are_validated(client: TestClient) -> None:
    document = _upload(client, "letter.pdf", PDF_BYTES).json()["document"]

    missing_recommender = client.post(
        "/api/v1/facts",
        json={
            "category": "recommendation",
            "fact_key": "letters",
            "value": {"document": {"document_id": document["document_id"]}},
        },
    )
    assert missing_recommender.status_code == 422
    assert missing_recommender.json()["error"]["code"] == "invalid_fact_value"

    missing_document = client.post(
        "/api/v1/facts",
        json={
            "category": "recommendation",
            "fact_key": "letters",
            "value": {"recommender": "张教授"},
        },
    )
    assert missing_document.status_code == 422

    bad_date = _create_recommendation(
        client, document_id=document["document_id"], signed_date="2026-13-01"
    )
    assert bad_date.status_code == 422

    unexpected = client.post(
        "/api/v1/facts",
        json={
            "category": "recommendation",
            "fact_key": "letters",
            "value": {
                "recommender": "张教授",
                "document": {"document_id": document["document_id"]},
                "extra": "x",
            },
        },
    )
    assert unexpected.status_code == 422


def test_recommendation_fact_catalog_and_agent_values(
    client: TestClient,
) -> None:
    document = _upload(client, "letter.pdf", PDF_BYTES).json()["document"]
    created = _create_recommendation(client, document_id=document["document_id"])
    assert created.status_code == 201, created.text

    app = client.app
    assert isinstance(app, FastAPI)
    with app.state.session_factory() as session:
        user = authenticate_session(
            session,
            client.cookies[SESSION_COOKIE_NAME],
            now=app.state.clock.now(),
        )
    assert user is not None
    with app.state.session_factory() as session, transaction(session, user):
        catalog = fact_catalog(session, user.user_id)
        values = agent_fact_values(session, user.user_id, ["letters"])

    assert {"fact_key": "letters", "value_type": "object", "title": None} in [
        {
            "fact_key": item["fact_key"],
            "value_type": item["value_type"],
            "title": item["title"],
        }
        for item in catalog
    ]
    letter = values["letters"][0]
    assert letter["value"] == {
        "alias": "张教授",
        "rank": "教授",
        "organization": "示例大学",
        "signed_date": "2026-09-01",
        "letter_present": True,
    }
    assert letter["value_text"] == "推荐人：张教授（教授，示例大学，2026-09-01）"
