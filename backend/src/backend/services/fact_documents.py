"""Personal fact document upload, download, and cleanup."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import delete, insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.documents import (
    FactDocumentStorage,
    detect_document,
    normalize_filename,
)
from backend.errors import ApiError
from backend.identity import CurrentUser
from backend.services.common import iso, transaction, uuid_text
from backend.tables import fact_document as document_table
from backend.tables import fact_version as version_table


@dataclass(frozen=True)
class DocumentDownload:
    data: bytes
    filename: str
    content_type: str
    content_hash: str


def create_document(
    session: Session,
    current_user: CurrentUser,
    *,
    data: bytes,
    filename: str | None,
    storage: FactDocumentStorage,
    now: datetime,
) -> dict[str, Any]:
    detected = detect_document(data)
    stored_filename = normalize_filename(filename, detected.extension)
    document_id = uuid4()
    object_key = f"{current_user.user_id}/{document_id}{detected.extension}"
    content_hash = sha256(data).hexdigest()

    try:
        storage.write(object_key, data)
    except OSError as exc:
        raise ApiError(
            500,
            "fact_document_storage_failed",
            "电子文档保存失败",
            next_step="稍后重试",
            details={"retryable": True},
        ) from exc

    try:
        with transaction(session, current_user):
            session.execute(
                insert(document_table).values(
                    document_id=document_id,
                    owner_id=current_user.user_id,
                    object_key=object_key,
                    filename=stored_filename,
                    content_type=detected.content_type,
                    byte_size=len(data),
                    content_hash=content_hash,
                    created_at=now,
                )
            )
            session.flush()
            row = _load_document(session, current_user.user_id, document_id)
            assert row is not None
    except Exception:
        _delete_file(storage, object_key)
        raise
    return _serialize_document(row)


def read_document(
    session: Session,
    current_user: CurrentUser,
    document_id: UUID,
    storage: FactDocumentStorage,
) -> DocumentDownload:
    with transaction(session, current_user):
        row = _load_document(session, current_user.user_id, document_id)
    if row is None:
        raise _not_found()
    try:
        data = storage.read(row["object_key"])
    except FileNotFoundError as exc:
        raise ApiError(
            500,
            "fact_document_storage_failed",
            "电子文档文件缺失",
            next_step="重新上传电子文档",
        ) from exc
    return DocumentDownload(
        data=data,
        filename=row["filename"],
        content_type=row["content_type"],
        content_hash=row["content_hash"],
    )


def delete_document(
    session: Session,
    current_user: CurrentUser,
    document_id: UUID,
    storage: FactDocumentStorage,
) -> None:
    with transaction(session, current_user):
        row = _load_document(
            session, current_user.user_id, document_id, for_update=True
        )
        if row is None:
            raise _not_found()
        referenced = session.execute(
            select(version_table.c.id)
            .where(version_table.c.document_id == document_id)
            .limit(1)
        ).first()
        if referenced is not None:
            raise _in_use()
        try:
            session.execute(
                delete(document_table).where(
                    document_table.c.owner_id == current_user.user_id,
                    document_table.c.document_id == document_id,
                )
            )
            session.flush()
        except IntegrityError as exc:
            raise _in_use() from exc
    _delete_file(storage, row["object_key"])


def _load_document(
    session: Session,
    owner_id: UUID,
    document_id: UUID,
    *,
    for_update: bool = False,
):
    statement = select(
        document_table.c.document_id,
        document_table.c.owner_id,
        document_table.c.object_key,
        document_table.c.filename,
        document_table.c.content_type,
        document_table.c.byte_size,
        document_table.c.content_hash,
        document_table.c.created_at,
    ).where(
        document_table.c.owner_id == owner_id,
        document_table.c.document_id == document_id,
    )
    if for_update:
        statement = statement.with_for_update()
    return session.execute(statement).mappings().first()


def _serialize_document(row) -> dict[str, Any]:
    return {
        "document_id": uuid_text(row["document_id"]),
        "filename": row["filename"],
        "content_type": row["content_type"],
        "byte_size": row["byte_size"],
        "content_hash": row["content_hash"],
        "created_at": iso(row["created_at"]),
    }


def _delete_file(storage: FactDocumentStorage, object_key: str) -> None:
    try:
        storage.delete(object_key)
    except OSError:
        return


def _not_found() -> ApiError:
    return ApiError(
        404,
        "fact_document_not_found",
        "未找到该电子文档",
        next_step="刷新页面后重试",
    )


def _in_use() -> ApiError:
    return ApiError(
        409,
        "fact_document_in_use",
        "该电子文档已被推荐信版本引用",
        next_step="保留该文档，或先停用并重新创建推荐信",
    )
