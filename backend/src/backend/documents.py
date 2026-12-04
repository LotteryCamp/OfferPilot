"""Private storage and content validation for personal fact documents."""

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass

from backend.errors import ApiError
from backend.materials.storage import LocalMaterialExportStorage, MaterialExportStorage

MAX_FACT_DOCUMENT_BYTES = 20 * 1024 * 1024
DOCX_CONTENT_TYPE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
)
ALLOWED_FACT_DOCUMENT_TYPES = (
    "application/pdf",
    DOCX_CONTENT_TYPE,
    "image/png",
    "image/jpeg",
    "image/webp",
)


class LocalFactDocumentStorage(LocalMaterialExportStorage):
    """Store personal fact documents under a private directory."""


FactDocumentStorage = MaterialExportStorage


@dataclass(frozen=True)
class DetectedDocument:
    content_type: str
    extension: str


def detect_document(data: bytes) -> DetectedDocument:
    if not data:
        raise _invalid_document("电子文档内容为空")

    if b"%PDF-" in data[:1024]:
        return DetectedDocument("application/pdf", ".pdf")
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return DetectedDocument("image/png", ".png")
    if data.startswith(b"\xff\xd8\xff"):
        return DetectedDocument("image/jpeg", ".jpg")
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return DetectedDocument("image/webp", ".webp")
    if data[:4] == b"PK\x03\x04":
        return _detect_docx(data)

    raise ApiError(
        422,
        "unsupported_fact_document_format",
        "仅支持 PDF、DOCX、PNG、JPEG 与 WebP 电子文档",
        next_step="更换为支持的电子文档后重试",
        details={"allowed_types": list(ALLOWED_FACT_DOCUMENT_TYPES)},
    )


def normalize_filename(raw: str | None, extension: str) -> str:
    name = (raw or "").replace("\\", "/").split("/")[-1]
    name = "".join(
        character for character in name if character >= " " and character != "\x7f"
    ).strip()
    if not name:
        name = f"document{extension}"
    if len(name) > 200:
        suffix = extension if name.lower().endswith(extension) else ""
        stem = name[: 200 - len(suffix)] if suffix else name[:200]
        name = f"{stem}{suffix}"
    return name


def _detect_docx(data: bytes) -> DetectedDocument:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = archive.namelist()
    except (zipfile.BadZipFile, OSError, ValueError):
        raise _invalid_document("DOCX 文件结构无法识别") from None
    lowered = {name.casefold() for name in names}
    if "[content_types].xml" not in lowered or "word/document.xml" not in lowered:
        raise ApiError(
            422,
            "unsupported_fact_document_format",
            "仅支持 PDF、DOCX、PNG、JPEG 与 WebP 电子文档",
            next_step="更换为支持的电子文档后重试",
            details={"allowed_types": list(ALLOWED_FACT_DOCUMENT_TYPES)},
        )
    if any(name.startswith("word/vba") for name in lowered):
        raise ApiError(
            422,
            "unsupported_fact_document_format",
            "不支持带宏的 Word 文档",
            next_step="另存为不包含宏的 DOCX 后重试",
            details={"allowed_types": list(ALLOWED_FACT_DOCUMENT_TYPES)},
        )
    return DetectedDocument(DOCX_CONTENT_TYPE, ".docx")


def _invalid_document(message: str) -> ApiError:
    return ApiError(
        422,
        "invalid_fact_document",
        message,
        next_step="更换为有效的电子文档后重试",
    )
