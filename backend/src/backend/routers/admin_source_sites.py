"""Administrator routes for the official site registry."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, status

from backend.routers.deps import AdminUserDep, ClockDep, SessionDep, SettingsDep
from backend.schemas import OfficialSiteCreate, OfficialSiteUpdate
from backend.services import official_index as official_index_service
from backend.services import official_sites as official_site_service

router = APIRouter(prefix="/admin/source-sites", tags=["admin source sites"])


@router.get("")
def list_source_sites(
    session: SessionDep, settings: SettingsDep, admin: AdminUserDep
) -> dict:
    return {
        "sites": official_site_service.list_sites(session, admin),
        "sync": official_index_service.sync_status(
            session, url=settings.official_index_url
        ),
    }


@router.post("/sync")
def sync_source_sites(
    session: SessionDep,
    clock: ClockDep,
    settings: SettingsDep,
    admin: AdminUserDep,
) -> dict:
    result = official_index_service.sync_official_index(
        session,
        url=settings.official_index_url,
        now=clock.now(),
    )
    return {
        "result": result,
        "sync": official_index_service.sync_status(
            session, url=settings.official_index_url
        ),
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_source_site(
    body: OfficialSiteCreate,
    session: SessionDep,
    clock: ClockDep,
    admin: AdminUserDep,
) -> dict:
    return {
        "site": official_site_service.create_site(session, admin, body, now=clock.now())
    }


@router.patch("/{site_id}")
def update_source_site(
    site_id: UUID,
    body: OfficialSiteUpdate,
    session: SessionDep,
    clock: ClockDep,
    admin: AdminUserDep,
) -> dict:
    return {
        "site": official_site_service.update_site(
            session, admin, site_id, body, now=clock.now()
        )
    }


@router.delete("/{site_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_source_site(site_id: UUID, session: SessionDep, admin: AdminUserDep) -> None:
    official_site_service.delete_site(session, admin, site_id)
