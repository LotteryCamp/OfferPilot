"""Integration tests for personal account avatars."""

from __future__ import annotations

from io import BytesIO

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

MAX_AVATAR_BYTES = 2 * 1024 * 1024


def _image_bytes(image_format: str, size: tuple[int, int] = (800, 600)) -> bytes:
    mode = "RGBA" if image_format == "PNG" else "RGB"
    color = (64, 128, 192, 255) if mode == "RGBA" else (64, 128, 192)
    image = Image.new(mode, size, color)
    buffer = BytesIO()
    image.save(buffer, format=image_format)
    return buffer.getvalue()


def _jpeg_with_exif() -> bytes:
    image = Image.new("RGB", (640, 480), (12, 34, 56))
    exif = Image.Exif()
    exif[271] = "OfferPilotTestCamera"
    buffer = BytesIO()
    image.save(buffer, format="JPEG", exif=exif)
    return buffer.getvalue()


def _animated_webp() -> bytes:
    frames = [
        Image.new("RGB", (120, 120), (10, 20, 30)),
        Image.new("RGB", (120, 120), (30, 20, 10)),
    ]
    buffer = BytesIO()
    frames[0].save(
        buffer,
        format="WEBP",
        save_all=True,
        append_images=frames[1:],
    )
    return buffer.getvalue()


def _upload(
    client: TestClient,
    data: bytes,
    filename: str = "avatar.png",
    content_type: str = "image/png",
):
    return client.put(
        "/api/v1/auth/avatar",
        files={"file": (filename, data, content_type)},
    )


@pytest.mark.parametrize(
    ("image_format", "filename", "content_type"),
    [
        ("PNG", "avatar.png", "image/png"),
        ("JPEG", "avatar.jpg", "image/jpeg"),
        ("WEBP", "avatar.webp", "image/webp"),
    ],
)
def test_upload_accepts_supported_formats(
    client: TestClient,
    image_format: str,
    filename: str,
    content_type: str,
) -> None:
    response = _upload(
        client,
        _image_bytes(image_format),
        filename,
        content_type,
    )

    assert response.status_code == 200, response.text
    user = response.json()["user"]
    assert user["avatar_version"]
    assert user["avatar_version"] != ""
    assert (
        client.get("/api/v1/auth/me").json()["user"]["avatar_version"]
        == user["avatar_version"]
    )

    image_response = client.get(f"/api/v1/auth/avatar?v={user['avatar_version']}")
    assert image_response.status_code == 200
    assert image_response.headers["content-type"] == "image/webp"
    with Image.open(BytesIO(image_response.content)) as image:
        assert image.format == "WEBP"
        assert image.size == (512, 512)


def test_upload_normalizes_image_and_removes_metadata(client: TestClient) -> None:
    response = _upload(client, _jpeg_with_exif(), "photo.jpg", "image/jpeg")
    assert response.status_code == 200, response.text
    version = response.json()["user"]["avatar_version"]

    image_response = client.get(f"/api/v1/auth/avatar?v={version}")
    with Image.open(BytesIO(image_response.content)) as image:
        assert image.size == (512, 512)
        assert len(image.getexif()) == 0


def test_upload_uses_image_content_instead_of_declared_type(
    client: TestClient,
) -> None:
    response = _upload(
        client,
        _image_bytes("PNG"),
        "avatar.gif",
        "image/gif",
    )

    assert response.status_code == 200, response.text
    assert response.json()["user"]["avatar_version"]


def test_upload_rejects_oversized_file(client: TestClient) -> None:
    response = _upload(client, b"x" * (MAX_AVATAR_BYTES + 1), "big.png", "image/png")

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "avatar_too_large"


def test_upload_rejects_empty_and_malformed_content(client: TestClient) -> None:
    empty = _upload(client, b"", "empty.png", "image/png")
    assert empty.status_code == 422
    assert empty.json()["error"]["code"] == "invalid_avatar_image"

    malformed = _upload(client, b"not an image", "broken.png", "image/png")
    assert malformed.status_code == 422
    assert malformed.json()["error"]["code"] == "invalid_avatar_image"


def test_upload_rejects_unsupported_format(client: TestClient) -> None:
    buffer = BytesIO()
    Image.new("RGB", (120, 120), (10, 20, 30)).save(buffer, format="BMP")

    response = _upload(client, buffer.getvalue(), "avatar.bmp", "image/bmp")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "unsupported_avatar_format"


def test_upload_rejects_animated_image(client: TestClient) -> None:
    response = _upload(client, _animated_webp(), "avatar.webp", "image/webp")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "unsupported_avatar_format"


def test_replace_and_remove_avatar(client: TestClient) -> None:
    first = _upload(client, _image_bytes("PNG"), "first.png", "image/png")
    assert first.status_code == 200, first.text
    first_version = first.json()["user"]["avatar_version"]

    second = _upload(client, _image_bytes("JPEG"), "second.jpg", "image/jpeg")
    assert second.status_code == 200, second.text
    second_version = second.json()["user"]["avatar_version"]
    assert second_version != first_version

    removed = client.delete("/api/v1/auth/avatar")
    assert removed.status_code == 204
    assert client.get("/api/v1/auth/me").json()["user"]["avatar_version"] is None

    missing = client.get(f"/api/v1/auth/avatar?v={second_version}")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "avatar_not_found"

    assert client.delete("/api/v1/auth/avatar").status_code == 204


def test_avatar_requires_authentication(app: FastAPI) -> None:
    with TestClient(app, headers={"Origin": "http://testserver"}) as anonymous:
        assert anonymous.get("/api/v1/auth/avatar").status_code == 401
        assert _upload(anonymous, _image_bytes("PNG")).status_code == 401
        assert anonymous.delete("/api/v1/auth/avatar").status_code == 401


def test_avatar_absent_returns_not_found(client: TestClient) -> None:
    response = client.get("/api/v1/auth/avatar")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "avatar_not_found"


def test_account_payloads_include_avatar_version(client: TestClient) -> None:
    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["user"]["avatar_version"] is None
