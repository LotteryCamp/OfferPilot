"""Avatar image normalization and local file storage."""

from __future__ import annotations

import os
import tempfile
from io import BytesIO
from pathlib import Path
from uuid import UUID

from PIL import Image, ImageOps, UnidentifiedImageError

from backend.errors import ApiError

MAX_AVATAR_BYTES = 2 * 1024 * 1024
AVATAR_EDGE = 512
MAX_AVATAR_PIXELS = 40_000_000
ALLOWED_AVATAR_FORMATS = frozenset({"PNG", "JPEG", "WEBP"})


class AvatarStore:
    """Store one normalized avatar per account under a private directory."""

    def __init__(self, root: Path) -> None:
        self._root = root

    def read(self, user_id: UUID) -> bytes | None:
        try:
            return self._path(user_id).read_bytes()
        except FileNotFoundError:
            return None

    def write(self, user_id: UUID, data: bytes) -> None:
        path = self._path(user_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            dir=path.parent,
            prefix=f".{user_id}-",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temporary = Path(handle.name)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.replace(temporary, path)
        finally:
            if temporary.exists():
                temporary.unlink()

    def delete(self, user_id: UUID) -> None:
        try:
            self._path(user_id).unlink()
        except FileNotFoundError:
            return

    def _path(self, user_id: UUID) -> Path:
        return self._root / f"{user_id}.webp"


def normalize_avatar(data: bytes) -> bytes:
    """Return a square WebP avatar with metadata removed."""
    try:
        with Image.open(BytesIO(data)) as probe:
            image_format = probe.format
            width, height = probe.size
            animated = bool(getattr(probe, "is_animated", False))
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise _invalid_image() from None

    if image_format not in ALLOWED_AVATAR_FORMATS:
        raise ApiError(
            422,
            "unsupported_avatar_format",
            "仅支持 PNG、JPEG 与 WebP 图片",
            next_step="更换为 PNG、JPEG 或 WebP 图片后重试",
        )
    if animated:
        raise ApiError(
            422,
            "unsupported_avatar_format",
            "不支持动图",
            next_step="更换为静态图片后重试",
        )
    if width < 1 or height < 1 or width * height > MAX_AVATAR_PIXELS:
        raise _invalid_image()

    try:
        with Image.open(BytesIO(data)) as opened:
            oriented = ImageOps.exif_transpose(opened)
            has_alpha = "A" in oriented.getbands() or (
                oriented.mode == "P" and "transparency" in oriented.info
            )
            converted = oriented.convert("RGBA" if has_alpha else "RGB")
            normalized = ImageOps.fit(
                converted,
                (AVATAR_EDGE, AVATAR_EDGE),
                method=Image.Resampling.LANCZOS,
                centering=(0.5, 0.5),
            )
            output = BytesIO()
            normalized.save(output, format="WEBP", quality=85, method=6)
    except (OSError, ValueError, Image.DecompressionBombError):
        raise _invalid_image() from None
    return output.getvalue()


def _invalid_image() -> ApiError:
    return ApiError(
        422,
        "invalid_avatar_image",
        "图片内容无法识别",
        next_step="更换为有效的图片后重试",
    )
