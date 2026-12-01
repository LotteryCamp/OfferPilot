"""Model access to personal facts: standing switch and temporary grants."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter

from backend.errors import ApiError
from backend.routers.deps import ClockDep, CurrentUserDep, SessionDep, SettingsDep
from backend.schemas import FactAccessGrantCreate, FactAccessToggle
from backend.services import fact_access as fact_access_service

router = APIRouter(
    prefix="/model-fact-access",
    tags=["model fact access"],
)

grants_router = APIRouter(
    prefix="/model-fact-access-grants",
    tags=["model fact access"],
)


@router.get("")
def get_fact_access(
    session: SessionDep,
    current_user: CurrentUserDep,
    settings: SettingsDep,
) -> dict:
    return fact_access_service.get_state(session, current_user, settings)


@router.put("")
def set_fact_access(
    body: FactAccessToggle,
    session: SessionDep,
    current_user: CurrentUserDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> dict:
    return fact_access_service.set_enabled(
        session,
        current_user,
        settings,
        enabled=body.enabled,
        now=clock.now(),
    )


@grants_router.post("")
def create_fact_access_grant(
    body: FactAccessGrantCreate,
    session: SessionDep,
    current_user: CurrentUserDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> dict:
    if body.operation_type == "agent_run" and "fact_ids" in body.model_fields_set:
        raise ApiError(
            422,
            "fact_access_grant_invalid",
            "单次运行不接受 fact_ids",
            next_step="按事项相关范围申请临时同意",
        )
    return fact_access_service.create_grant(
        session,
        current_user,
        settings,
        operation_type=body.operation_type,
        operation_ref=body.operation_ref,
        fact_ids=body.fact_ids,
        now=clock.now(),
    )


@grants_router.delete("/{grant_id}")
def cancel_fact_access_grant(
    grant_id: UUID,
    session: SessionDep,
    current_user: CurrentUserDep,
    clock: ClockDep,
) -> dict:
    return fact_access_service.cancel_grant(
        session,
        current_user,
        grant_id,
        now=clock.now(),
    )
