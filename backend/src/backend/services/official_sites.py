"""Official site registry administration."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import delete, insert, select
from sqlalchemy.orm import Session

from backend.errors import ApiError
from backend.identity import CurrentUser
from backend.schemas import OfficialSiteCreate, OfficialSiteUpdate
from backend.services.common import iso, transaction
from backend.tables import official_site, official_site_entry


def list_sites(session: Session, current_user: CurrentUser) -> list[dict[str, Any]]:
    with transaction(session, current_user):
        site_rows = (
            session.execute(
                select(official_site).order_by(
                    official_site.c.school, official_site.c.domain
                )
            )
            .mappings()
            .all()
        )
        entry_rows = (
            session.execute(
                select(official_site_entry).order_by(
                    official_site_entry.c.site_id, official_site_entry.c.created_at
                )
            )
            .mappings()
            .all()
        )
    entries: dict[UUID, list[dict[str, Any]]] = {}
    for row in entry_rows:
        entries.setdefault(row["site_id"], []).append(_serialize_entry(row))
    return [
        {**_serialize_site(row), "entries": entries.get(row["id"], [])}
        for row in site_rows
    ]


def create_site(
    session: Session,
    current_user: CurrentUser,
    body: OfficialSiteCreate,
    *,
    now: datetime,
) -> dict[str, Any]:
    with transaction(session, current_user):
        site_id = uuid4()
        session.execute(
            insert(official_site).values(
                id=site_id,
                school=body.school.strip(),
                domain=body.domain,
                enabled=body.enabled,
                notes=body.notes,
                created_at=now,
                updated_at=now,
            )
        )
        _insert_entries(session, site_id, body.entries, now)
    return _read_site(session, current_user, site_id)


def update_site(
    session: Session,
    current_user: CurrentUser,
    site_id: UUID,
    body: OfficialSiteUpdate,
    *,
    now: datetime,
) -> dict[str, Any]:
    with transaction(session, current_user):
        _require_site(session, site_id)
        updates: dict[str, Any] = {}
        if body.school is not None:
            updates["school"] = body.school.strip()
        if body.domain is not None:
            updates["domain"] = body.domain
        if body.enabled is not None:
            updates["enabled"] = body.enabled
        if body.notes is not None:
            updates["notes"] = body.notes
        if updates:
            session.execute(
                official_site.update()
                .where(official_site.c.id == site_id)
                .values(**updates)
            )
        if body.entries is not None:
            session.execute(
                delete(official_site_entry).where(
                    official_site_entry.c.site_id == site_id
                )
            )
            _insert_entries(session, site_id, body.entries, now)
    return _read_site(session, current_user, site_id)


def delete_site(session: Session, current_user: CurrentUser, site_id: UUID) -> None:
    with transaction(session, current_user):
        _require_site(session, site_id)
        session.execute(delete(official_site).where(official_site.c.id == site_id))


def _insert_entries(
    session: Session, site_id: UUID, entries: list[Any], now: datetime
) -> None:
    seen: set[str] = set()
    for entry in entries:
        url = str(entry.url)
        if url in seen:
            continue
        seen.add(url)
        session.execute(
            insert(official_site_entry).values(
                id=uuid4(),
                site_id=site_id,
                url=url,
                label=entry.label,
                enabled=entry.enabled,
                created_at=now,
                updated_at=now,
            )
        )


def _require_site(session: Session, site_id: UUID) -> None:
    row = session.execute(
        select(official_site.c.id).where(official_site.c.id == site_id)
    ).first()
    if row is None:
        raise ApiError(
            404,
            "source_site_not_found",
            "未找到官方站点",
            next_step="刷新站点列表后重试",
        )


def _read_site(
    session: Session, current_user: CurrentUser, site_id: UUID
) -> dict[str, Any]:
    with transaction(session, current_user):
        site_row = (
            session.execute(select(official_site).where(official_site.c.id == site_id))
            .mappings()
            .one()
        )
        entry_rows = (
            session.execute(
                select(official_site_entry)
                .where(official_site_entry.c.site_id == site_id)
                .order_by(official_site_entry.c.created_at)
            )
            .mappings()
            .all()
        )
    return {
        **_serialize_site(site_row),
        "entries": [_serialize_entry(row) for row in entry_rows],
    }


def _serialize_site(row: Any) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "school": row["school"],
        "domain": row["domain"],
        "enabled": row["enabled"],
        "notes": row["notes"],
        "created_at": iso(row["created_at"]),
        "updated_at": iso(row["updated_at"]),
    }


def _serialize_entry(row: Any) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "url": row["url"],
        "label": row["label"],
        "enabled": row["enabled"],
    }
