"""User-level personal fact routes."""

from __future__ import annotations

from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Query, status

from backend.routers.deps import ClockDep, CurrentUserDep, SessionDep, SettingsDep
from backend.schemas import FactWriteRequest
from backend.services import facts as fact_service

router = APIRouter(prefix="/facts", tags=["facts"])


@router.post("", status_code=status.HTTP_201_CREATED)
def create_fact(
    body: FactWriteRequest,
    current_user: CurrentUserDep,
    session: SessionDep,
    clock: ClockDep,
    settings: SettingsDep,
) -> dict:
    return fact_service.create_fact(
        session,
        current_user,
        body,
        now=clock.now(),
        timezone=ZoneInfo(settings.timezone),
    )


@router.get("")
def list_facts(
    session: SessionDep,
    current_user: CurrentUserDep,
    category: str | None = Query(default=None),
) -> dict:
    return fact_service.list_facts(session, current_user, category=category)


@router.get("/{fact_id}")
def get_fact(
    fact_id: UUID,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> dict:
    return fact_service.get_fact(session, current_user, fact_id)


@router.put("/{fact_id}")
def update_fact(
    fact_id: UUID,
    body: FactWriteRequest,
    current_user: CurrentUserDep,
    session: SessionDep,
    clock: ClockDep,
    settings: SettingsDep,
) -> dict:
    return fact_service.update_fact(
        session,
        current_user,
        fact_id,
        body,
        now=clock.now(),
        timezone=ZoneInfo(settings.timezone),
    )


@router.delete("/{fact_id}")
def revoke_fact(
    fact_id: UUID,
    current_user: CurrentUserDep,
    session: SessionDep,
    clock: ClockDep,
) -> dict:
    return fact_service.revoke_fact(
        session,
        current_user,
        fact_id,
        now=clock.now(),
    )
