"""Keyword discovery and matter patrol routes."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, status

from backend.errors import ApiError
from backend.jobs.queue import enqueue_discovery
from backend.routers.deps import (
    CurrentUserDep,
    DiscoveryDep,
    SessionDep,
    SettingsDep,
)
from backend.schemas import PatrolUpdate, SourceDiscoveryCreate

router = APIRouter(prefix="/matters/{matter_id}", tags=["source discovery"])


@router.post("/source-discoveries", status_code=status.HTTP_202_ACCEPTED)
def create_discovery_run(
    matter_id: UUID,
    body: SourceDiscoveryCreate,
    current_user: CurrentUserDep,
    session: SessionDep,
    settings: SettingsDep,
    discovery: DiscoveryDep,
) -> dict:
    run = discovery.request(session, current_user, matter_id, body)
    try:
        enqueue_discovery(
            UUID(run["id"]),
            current_user.user_id,
            current_user.workspace_id,
            redis_url=settings.redis_url,
        )
    except ApiError:
        discovery.fail(
            UUID(run["id"]),
            current_user,
            code="queue_unavailable",
            message="来源发现队列暂时不可用",
        )
        raise
    return {"run": {**run, "items": []}}


@router.get("/source-discoveries")
def list_discovery_runs(
    matter_id: UUID,
    current_user: CurrentUserDep,
    discovery: DiscoveryDep,
) -> dict:
    return {"runs": discovery.list_runs(matter_id, current_user)}


@router.get("/source-discoveries/{run_id}")
def get_discovery_run(
    matter_id: UUID,
    run_id: UUID,
    current_user: CurrentUserDep,
    discovery: DiscoveryDep,
) -> dict:
    run, items = discovery.detail(run_id, current_user, matter_id=matter_id)
    return {"run": {**run, "items": items}}


@router.put("/patrol")
def update_patrol(
    matter_id: UUID,
    body: PatrolUpdate,
    current_user: CurrentUserDep,
    session: SessionDep,
    discovery: DiscoveryDep,
) -> dict:
    return discovery.set_patrol(session, current_user, matter_id, body.enabled)
