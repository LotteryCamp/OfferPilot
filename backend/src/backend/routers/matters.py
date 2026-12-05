"""Matter routes."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Response, status

from backend.errors import ApiError
from backend.jobs.queue import enqueue_discovery
from backend.routers.deps import (
    ClockDep,
    CurrentUserDep,
    DiscoveryDep,
    MaterialExportStorageDep,
    SessionDep,
    SettingsDep,
)
from backend.schemas import MatterCreate
from backend.services import matters as matter_service

router = APIRouter(prefix="/matters", tags=["matters"])


@router.post("", status_code=status.HTTP_201_CREATED)
def create_matter(
    body: MatterCreate,
    current_user: CurrentUserDep,
    session: SessionDep,
    clock: ClockDep,
    settings: SettingsDep,
    discovery: DiscoveryDep,
) -> dict:
    matter, run_id = matter_service.create_matter(
        session,
        current_user,
        body,
        now=clock.now(),
        discovery=discovery,
    )
    if run_id is not None:
        try:
            enqueue_discovery(
                run_id,
                current_user.user_id,
                current_user.workspace_id,
                redis_url=settings.redis_url,
            )
        except ApiError:
            discovery.fail(
                run_id,
                current_user,
                code="queue_unavailable",
                message="来源发现队列暂时不可用",
            )
    return {"matter": matter}


@router.get("")
def list_matters(session: SessionDep, current_user: CurrentUserDep) -> dict:
    return {"matters": matter_service.list_matters(session, current_user)}


@router.get("/{matter_id}")
def get_matter(
    matter_id: UUID, session: SessionDep, current_user: CurrentUserDep
) -> dict:
    return {"matter": matter_service.get_matter(session, current_user, matter_id)}


@router.delete("/{matter_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_matter(
    matter_id: UUID,
    session: SessionDep,
    current_user: CurrentUserDep,
    storage: MaterialExportStorageDep,
) -> Response:
    matter_service.delete_matter(session, current_user, matter_id, storage)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
