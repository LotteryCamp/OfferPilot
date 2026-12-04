"""Official site registry administration."""

from __future__ import annotations

from datetime import datetime, timedelta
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
                central_id=None,
                aliases=[],
                source="local",
                local_enabled=None,
                central_missing=False,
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
        site = _require_site(session, site_id)
        central = site["source"] == "central"
        if central and (
            body.school is not None
            or body.domain is not None
            or body.entries is not None
        ):
            raise ApiError(
                409,
                "official_site_managed_centrally",
                "中心索引站点只能修改启停与备注",
                next_step="在中心索引仓库更新学校、域名或入口后重新同步",
            )
        updates: dict[str, Any] = {}
        if body.school is not None:
            updates["school"] = body.school.strip()
        if body.domain is not None:
            updates["domain"] = body.domain
        if body.enabled is not None:
            if central:
                if site["central_missing"] and body.enabled:
                    raise ApiError(
                        409,
                        "official_site_removed_centrally",
                        "该站点已从中心索引移除，无法启用",
                        next_step="等待中心索引恢复该站点，或删除后按本地站点登记",
                    )
                updates["local_enabled"] = body.enabled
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
        site = _require_site(session, site_id)
        if site["source"] == "central" and not site["central_missing"]:
            raise ApiError(
                409,
                "official_site_managed_centrally",
                "中心索引站点不能直接删除",
                next_step="停用该站点，或等待中心索引移除后删除",
            )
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
                purpose=entry.purpose,
                created_at=now + timedelta(microseconds=len(seen) - 1),
                updated_at=now,
            )
        )


def _require_site(session: Session, site_id: UUID) -> Any:
    row = (
        session.execute(
            select(
                official_site.c.id,
                official_site.c.source,
                official_site.c.central_missing,
            ).where(official_site.c.id == site_id)
        )
        .mappings()
        .first()
    )
    if row is None:
        raise ApiError(
            404,
            "source_site_not_found",
            "未找到官方站点",
            next_step="刷新站点列表后重试",
        )
    return row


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
        "central_id": row["central_id"],
        "aliases": list(row["aliases"] or []),
        "source": row["source"],
        "central_missing": row["central_missing"],
        "created_at": iso(row["created_at"]),
        "updated_at": iso(row["updated_at"]),
    }


def _serialize_entry(row: Any) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "url": row["url"],
        "label": row["label"],
        "enabled": row["enabled"],
        "purpose": row["purpose"],
    }
