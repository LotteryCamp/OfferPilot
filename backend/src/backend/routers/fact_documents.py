"""Personal fact document routes."""

from __future__ import annotations

from typing import Annotated
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, File, Query, Response, UploadFile, status

from backend.documents import MAX_FACT_DOCUMENT_BYTES
from backend.errors import ApiError
from backend.routers.deps import (
    ClockDep,
    CurrentUserDep,
    FactDocumentStorageDep,
    SessionDep,
)
from backend.services import fact_documents as document_service

router = APIRouter(tags=["fact-documents"])


@router.post("/fact-documents", status_code=status.HTTP_201_CREATED)
def upload_document(
    file: Annotated[UploadFile, File()],
    current_user: CurrentUserDep,
    session: SessionDep,
    clock: ClockDep,
    storage: FactDocumentStorageDep,
) -> dict:
    data = file.file.read(MAX_FACT_DOCUMENT_BYTES + 1)
    if len(data) > MAX_FACT_DOCUMENT_BYTES:
        raise ApiError(
            413,
            "fact_document_too_large",
            "电子文档不能超过 20 MB",
            next_step="压缩或拆分电子文档后重试",
        )
    return {
        "document": document_service.create_document(
            session,
            current_user,
            data=data,
            filename=file.filename,
            storage=storage,
            now=clock.now(),
        )
    }


@router.get("/fact-documents/{document_id}")
def download_document(
    document_id: UUID,
    current_user: CurrentUserDep,
    session: SessionDep,
    storage: FactDocumentStorageDep,
    download: bool = Query(default=False),
) -> Response:
    document = document_service.read_document(
        session, current_user, document_id, storage
    )
    disposition = "attachment" if download else "inline"
    return Response(
        content=document.data,
        media_type=document.content_type,
        headers={
            "Content-Disposition": (
                f"{disposition}; filename*=UTF-8''" + quote(document.filename, safe="")
            ),
            "ETag": f'"{document.content_hash}"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete(
    "/fact-documents/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_document(
    document_id: UUID,
    current_user: CurrentUserDep,
    session: SessionDep,
    storage: FactDocumentStorageDep,
) -> Response:
    document_service.delete_document(session, current_user, document_id, storage)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
