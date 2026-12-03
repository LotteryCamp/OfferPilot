"""Matter material routes."""

from __future__ import annotations

from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Response, status

from backend.routers.deps import (
    ClockDep,
    CurrentUserDep,
    IdempotencyKeyDep,
    LockEngineDep,
    MaterialDrafterDep,
    MaterialExportStorageDep,
    SessionDep,
)
from backend.schemas import (
    ManualMaterialVersionCreate,
    MaterialBlockUpdate,
    MaterialCreate,
    MaterialFinalizeRequest,
    MaterialVersionCreate,
)
from backend.services import materials as material_service

router = APIRouter(tags=["materials"])


@router.get("/matters/{matter_id}/materials")
def list_materials(
    matter_id: UUID,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> dict:
    return {
        "materials": material_service.list_materials(session, current_user, matter_id)
    }


@router.post(
    "/matters/{matter_id}/materials",
    status_code=status.HTTP_201_CREATED,
)
def create_material(
    matter_id: UUID,
    body: MaterialCreate,
    session: SessionDep,
    current_user: CurrentUserDep,
    clock: ClockDep,
) -> dict:
    return {
        "material": material_service.create_material(
            session, current_user, matter_id, body, now=clock.now()
        )
    }


@router.get("/materials/{material_id}")
def get_material(
    material_id: UUID,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> dict:
    return {
        "material": material_service.get_material(session, current_user, material_id)
    }


@router.post(
    "/materials/{material_id}/versions",
    status_code=status.HTTP_201_CREATED,
)
def create_model_version(
    material_id: UUID,
    body: MaterialVersionCreate,
    operation_id: IdempotencyKeyDep,
    session: SessionDep,
    current_user: CurrentUserDep,
    drafter: MaterialDrafterDep,
    lock_engine: LockEngineDep,
    clock: ClockDep,
) -> dict:
    return material_service.create_model_version(
        session,
        current_user,
        material_id,
        body,
        operation_id,
        drafter,
        lock_engine,
        now=clock.now(),
    )


@router.post("/materials/{material_id}/operations/{operation_id}/cancel")
def cancel_draft(
    material_id: UUID,
    operation_id: UUID,
    session: SessionDep,
    current_user: CurrentUserDep,
    clock: ClockDep,
) -> dict:
    return material_service.cancel_draft(
        session,
        current_user,
        material_id,
        operation_id,
        now=clock.now(),
    )


@router.post(
    "/materials/{material_id}/versions/manual",
    status_code=status.HTTP_201_CREATED,
)
def create_manual_version(
    material_id: UUID,
    body: ManualMaterialVersionCreate,
    operation_id: IdempotencyKeyDep,
    session: SessionDep,
    current_user: CurrentUserDep,
    lock_engine: LockEngineDep,
    clock: ClockDep,
) -> dict:
    return material_service.create_manual_version(
        session,
        current_user,
        material_id,
        body,
        operation_id,
        lock_engine,
        now=clock.now(),
    )


@router.get("/material-versions/{version_id}")
def get_version(
    version_id: UUID,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> dict:
    return {"version": material_service.get_version(session, current_user, version_id)}


@router.patch("/material-versions/{version_id}/blocks/{block_id}")
def update_block(
    version_id: UUID,
    block_id: UUID,
    body: MaterialBlockUpdate,
    session: SessionDep,
    current_user: CurrentUserDep,
    clock: ClockDep,
) -> dict:
    return material_service.update_block(
        session,
        current_user,
        version_id,
        block_id,
        body,
        now=clock.now(),
    )


@router.post("/material-versions/{version_id}/finalize")
def finalize_version(
    version_id: UUID,
    body: MaterialFinalizeRequest,
    operation_id: IdempotencyKeyDep,
    session: SessionDep,
    current_user: CurrentUserDep,
    lock_engine: LockEngineDep,
    clock: ClockDep,
) -> dict:
    return material_service.finalize_version(
        session,
        current_user,
        version_id,
        body,
        operation_id,
        lock_engine,
        now=clock.now(),
    )


@router.post(
    "/material-versions/{version_id}/exports",
    status_code=status.HTTP_201_CREATED,
)
def create_export(
    version_id: UUID,
    operation_id: IdempotencyKeyDep,
    session: SessionDep,
    current_user: CurrentUserDep,
    storage: MaterialExportStorageDep,
    lock_engine: LockEngineDep,
    clock: ClockDep,
) -> dict:
    return material_service.create_export(
        session,
        current_user,
        version_id,
        operation_id,
        storage,
        lock_engine,
        now=clock.now(),
    )


@router.get("/material-exports/{export_id}")
def download_export(
    export_id: UUID,
    session: SessionDep,
    current_user: CurrentUserDep,
    storage: MaterialExportStorageDep,
) -> Response:
    download = material_service.download_export(
        session, current_user, export_id, storage
    )
    return Response(
        content=download.data,
        media_type=(
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        ),
        headers={
            "Content-Disposition": (
                "attachment; filename*=UTF-8''" + quote(download.filename, safe="")
            ),
            "ETag": download.content_hash,
            "Cache-Control": "private, no-store",
        },
    )
