"""Shared service helpers for serialization, identity, and transactions."""

from __future__ import annotations

from collections.abc import Generator, Mapping
from contextlib import contextmanager
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from backend.db import workspace_transaction
from backend.errors import ApiError
from backend.identity import CurrentUser
from backend.tables import matter, workspace


@contextmanager
def transaction(session: Session, current_user: CurrentUser) -> Generator[None]:
    with workspace_transaction(session, current_user.workspace_id):
        _ensure_workspace(session, current_user)
        yield


def lock_workspace_basis(
    session: Session, current_user: CurrentUser, *, shared: bool = False
) -> None:
    lock = func.pg_advisory_xact_lock_shared if shared else func.pg_advisory_xact_lock
    session.execute(select(lock(_workspace_basis_key(current_user))))


def lock_outbound_workspace_basis(
    connection: Connection, current_user: CurrentUser
) -> None:
    connection.execute(
        select(func.pg_advisory_lock_shared(_workspace_basis_key(current_user)))
    )


def _workspace_basis_key(current_user: CurrentUser):
    return func.hashtext(f"offerpilot:workspace:{current_user.workspace_id}")


def _ensure_workspace(session: Session, current_user: CurrentUser) -> None:
    row = session.execute(
        select(workspace.c.id).where(
            workspace.c.id == current_user.workspace_id,
            workspace.c.owner_id == current_user.user_id,
        )
    ).first()
    if row is None:
        raise ApiError(
            500,
            "account_workspace_missing",
            "当前账户的个人工作区不存在",
            next_step="联系管理员修复账户工作区关联",
        )


def require_matter(
    session: Session,
    current_user: CurrentUser,
    matter_id: UUID,
    *,
    for_update: bool = False,
) -> Mapping[str, Any]:
    statement = select(matter).where(
        matter.c.id == matter_id,
        matter.c.workspace_id == current_user.workspace_id,
    )
    if for_update:
        statement = statement.with_for_update()
    row = session.execute(statement).mappings().first()
    if row is None:
        raise ApiError(
            404,
            "matter_not_found",
            "未找到当前工作区中的事项",
            next_step="刷新事项列表后重试",
        )
    return row


def iso(value: datetime | date | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat()
    return value.isoformat()


def uuid_text(value: UUID | None) -> str | None:
    return str(value) if value is not None else None


def decimal_float(value: Decimal | None) -> float | None:
    return float(value) if value is not None else None


def json_object(value: Any) -> dict[str, Any] | None:
    if isinstance(value, dict):
        return value
    return None


def serialize_matter_overview(
    row: Mapping[str, Any],
    *,
    basis_status: str = "not_applicable",
    stale_facts: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "id": uuid_text(row["id"]),
        "workspace_id": uuid_text(row["workspace_id"]),
        "type_code": row["type_code"],
        "type_name": row["type_name"],
        "goal": row["goal"],
        "status": row["status"],
        "scope_year": row["scope_year"],
        "scope_attrs": row["scope_attrs"],
        "patrol_enabled": bool(row["patrol_enabled"]),
        "archived_at": iso(row["archived_at"]),
        "created_at": iso(row["created_at"]),
        "updated_at": iso(row["updated_at"]),
        "tasks": {
            "total": row["task_total"],
            "done": row["task_done"],
            "open": row["task_open"],
        },
        "latest_plan": (
            {
                "id": uuid_text(row["latest_plan_id"]),
                "status": row["latest_plan_status"],
                "version_no": row["latest_plan_version"],
                "basis_status": basis_status,
                "stale_facts": stale_facts or [],
            }
            if row["latest_plan_id"] is not None
            else None
        ),
    }


def serialize_task_row(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "id": uuid_text(row["id"]),
        "matter_id": uuid_text(row["matter_id"]),
        "plan_id": uuid_text(row["plan_id"]),
        "plan_item_id": uuid_text(row["plan_item_id"]),
        "title": row["title"],
        "status": row["status"],
        "due_at": iso(row["due_at"]),
        "official_deadline_date": iso(row["official_deadline_date"]),
        "official_deadline_at": iso(row["official_deadline_at"]),
        "suggested_date": iso(row["suggested_date"]),
        "depends_on": [str(value) for value in (row["depends_on"] or [])],
        "completion_evidence": row["completion_evidence"],
        "follow_up": row.get("follow_up"),
        "created_at": iso(row["created_at"]),
        "updated_at": iso(row["updated_at"]),
    }
