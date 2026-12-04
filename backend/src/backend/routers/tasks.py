"""Task routes."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter

from backend.routers.deps import ClockDep, CurrentUserDep, SessionDep
from backend.schemas import TaskStatusUpdate
from backend.services import tasks as task_service

router = APIRouter(prefix="/matters/{matter_id}", tags=["tasks"])


@router.get("/tasks")
def list_tasks(
    matter_id: UUID, session: SessionDep, current_user: CurrentUserDep
) -> dict:
    return task_service.list_tasks(session, current_user, matter_id)


@router.patch("/tasks/{task_id}")
def update_task_status(
    matter_id: UUID,
    task_id: UUID,
    payload: TaskStatusUpdate,
    session: SessionDep,
    current_user: CurrentUserDep,
    clock: ClockDep,
) -> dict:
    task_service.update_status(
        session,
        current_user,
        matter_id,
        task_id,
        status=payload.status,
        completion_evidence=payload.completion_evidence,
        now=clock.now(),
    )
    return task_service.list_tasks(session, current_user, matter_id)


@router.post("/tasks/{task_id}/restore")
def restore_task(
    matter_id: UUID,
    task_id: UUID,
    session: SessionDep,
    current_user: CurrentUserDep,
    clock: ClockDep,
) -> dict:
    task_service.restore_task(
        session, current_user, matter_id, task_id, now=clock.now()
    )
    return task_service.list_tasks(session, current_user, matter_id)
