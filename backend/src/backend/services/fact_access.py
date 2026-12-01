"""Model access to personal facts: standing consent, temporary grants, and gateway checks."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import func, insert, select, update
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from backend.config import Settings
from backend.errors import ApiError
from backend.fact_access import (
    FACT_ACCESS_CONSENT_SCOPE,
    FACT_ACCESS_DATA_HANDLING,
    FACT_ACCESS_FACT_CATEGORIES,
    FACT_ACCESS_GRANT_TTL_SECONDS,
    FACT_ACCESS_OPERATION_TYPES,
    FACT_ACCESS_PURPOSES,
    FACT_ACCESS_SCOPE_VERSION,
)
from backend.identity import CurrentUser
from backend.services.common import iso, require_matter, transaction, uuid_text
from backend.tables import (
    fact as fact_table,
)
from backend.tables import (
    model_fact_access_consent,
    model_fact_access_grant,
)


def get_state(
    session: Session,
    current_user: CurrentUser,
    settings: Settings,
) -> dict[str, Any]:
    with transaction(session, current_user):
        active = active_consent(session, current_user)
        return {
            "enabled": active is not None,
            "disclosure": _disclosure(settings),
            "consent": _serialize_consent(active) if active is not None else None,
        }


def lock_fact_access(
    session: Session, current_user: CurrentUser, *, shared: bool = False
) -> None:
    lock = func.pg_advisory_xact_lock_shared if shared else func.pg_advisory_xact_lock
    session.execute(select(lock(*_fact_access_keys(current_user))))


def lock_outbound_fact_access(
    connection: Connection, current_user: CurrentUser
) -> None:
    connection.execute(
        select(func.pg_advisory_lock_shared(*_fact_access_keys(current_user)))
    )


def _fact_access_keys(current_user: CurrentUser):
    # Use the two-key namespace, separate from workspace basis locks.
    return func.hashtext("offerpilot:fact_access"), func.hashtext(
        str(current_user.user_id)
    )


def set_enabled(
    session: Session,
    current_user: CurrentUser,
    settings: Settings,
    *,
    enabled: bool,
    now: datetime,
) -> dict[str, Any]:
    with transaction(session, current_user):
        lock_fact_access(session, current_user)
        active = _load_active(session, current_user, for_update=True)
        if enabled:
            if (
                active is not None
                and active["scope_version"] == FACT_ACCESS_SCOPE_VERSION
            ):
                return {
                    "enabled": True,
                    "disclosure": _disclosure(settings),
                    "consent": _serialize_consent(active),
                    "changed": False,
                }
            if active is not None:
                session.execute(
                    update(model_fact_access_consent)
                    .where(model_fact_access_consent.c.id == active["id"])
                    .values(consent_status="revoked", revoked_at=now)
                )
            consent_id = uuid4()
            session.execute(
                insert(model_fact_access_consent).values(
                    id=consent_id,
                    workspace_id=current_user.workspace_id,
                    owner_id=current_user.user_id,
                    fact_categories=list(FACT_ACCESS_FACT_CATEGORIES),
                    scope_version=FACT_ACCESS_SCOPE_VERSION,
                    disclosure=_disclosure(settings),
                    consent_status="active",
                    version_no=_next_version(session, current_user),
                    created_at=now,
                    revoked_at=None,
                )
            )
            session.flush()
            created = _load_consent_by_id(session, current_user, consent_id)
            assert created is not None
            return {
                "enabled": True,
                "disclosure": _disclosure(settings),
                "consent": _serialize_consent(created),
                "changed": True,
            }

        revoked_consent = False
        if active is not None:
            session.execute(
                update(model_fact_access_consent)
                .where(model_fact_access_consent.c.id == active["id"])
                .values(consent_status="revoked", revoked_at=now)
            )
            revoked_consent = True
        revoked_grants = list(
            session.execute(
                update(model_fact_access_grant)
                .where(
                    model_fact_access_grant.c.owner_id == current_user.user_id,
                    model_fact_access_grant.c.workspace_id == current_user.workspace_id,
                    model_fact_access_grant.c.status == "active",
                    model_fact_access_grant.c.expires_at > now,
                )
                .values(status="revoked")
                .returning(model_fact_access_grant.c.id)
            ).scalars()
        )
        return {
            "enabled": False,
            "disclosure": _disclosure(settings),
            "consent": None,
            "changed": revoked_consent or bool(revoked_grants),
            "revoked_grants": len(revoked_grants),
        }


def create_grant(
    session: Session,
    current_user: CurrentUser,
    settings: Settings,
    *,
    operation_type: str,
    operation_ref: UUID,
    fact_ids: list[UUID] | None,
    now: datetime,
) -> dict[str, Any]:
    if operation_type not in FACT_ACCESS_OPERATION_TYPES:
        raise ApiError(
            422,
            "fact_access_grant_invalid",
            "临时同意只支持单次运行或单次材料草拟",
            next_step="核对操作类型后重试",
        )
    with transaction(session, current_user):
        lock_fact_access(session, current_user, shared=True)
        if active_consent(session, current_user) is not None:
            raise ApiError(
                409,
                "fact_access_standing_active",
                "常驻授权已开启，无需申请临时同意",
                next_step="关闭常驻授权后再申请，或直接发起操作",
            )
        require_matter(session, current_user, operation_ref)
        categories, fact_scope = _grant_scope(
            session,
            current_user,
            operation_type=operation_type,
            fact_ids=fact_ids,
        )
        grant_id = uuid4()
        session.execute(
            insert(model_fact_access_grant).values(
                id=grant_id,
                workspace_id=current_user.workspace_id,
                owner_id=current_user.user_id,
                operation_type=operation_type,
                operation_ref=operation_ref,
                fact_categories=categories,
                fact_scope=fact_scope,
                scope_version=FACT_ACCESS_SCOPE_VERSION,
                disclosure=_disclosure(settings),
                status="active",
                expires_at=now + timedelta(seconds=FACT_ACCESS_GRANT_TTL_SECONDS),
                bound_operation_id=None,
                created_at=now,
                used_at=None,
            )
        )
        session.flush()
        grant = _load_grant_by_id(session, current_user, grant_id)
        assert grant is not None
        return {"grant": _serialize_grant(grant)}


def cancel_grant(
    session: Session,
    current_user: CurrentUser,
    grant_id: UUID,
    *,
    now: datetime,
) -> dict[str, Any]:
    with transaction(session, current_user):
        grant = _load_grant_by_id(session, current_user, grant_id, for_update=True)
        if grant is None:
            raise ApiError(
                404,
                "fact_access_grant_not_found",
                "未找到临时同意",
                next_step="刷新授权状态后重试",
            )
        if grant["status"] == "used":
            raise ApiError(
                409,
                "fact_access_grant_used",
                "临时同意已被本次操作使用，不能撤回",
                next_step="关闭常驻授权或结束当前操作",
            )
        if grant["status"] != "active":
            return {"grant": _serialize_grant(grant), "revoked": False}
        if grant["expires_at"] <= now:
            return {
                "grant": _serialize_grant({**grant, "status": "expired"}),
                "revoked": False,
            }
        session.execute(
            update(model_fact_access_grant)
            .where(model_fact_access_grant.c.id == grant_id)
            .values(status="revoked")
        )
        revoked = _load_grant_by_id(session, current_user, grant_id)
        assert revoked is not None
        return {"grant": _serialize_grant(revoked), "revoked": True}


def consume_grant(
    session: Session,
    current_user: CurrentUser,
    grant_id: UUID,
    *,
    operation_type: str,
    operation_ref: UUID,
    run_id: str,
    now: datetime,
) -> Mapping[str, Any]:
    grant = _load_grant_by_id(session, current_user, grant_id, for_update=True)
    if grant is None:
        raise ApiError(
            404,
            "fact_access_grant_not_found",
            "未找到本次操作的临时同意",
            next_step="重新申请临时同意后再发起操作",
        )
    if (
        grant["status"] != "active"
        or grant["expires_at"] <= now
        or grant["scope_version"] != FACT_ACCESS_SCOPE_VERSION
        or grant["operation_type"] != operation_type
        or grant["operation_ref"] != operation_ref
    ):
        raise ApiError(
            422,
            "fact_access_grant_invalid",
            "临时同意已失效、已使用或与本次操作不匹配",
            next_step="关闭常驻授权时重新申请一份临时同意",
        )
    session.execute(
        update(model_fact_access_grant)
        .where(model_fact_access_grant.c.id == grant_id)
        .values(status="used", bound_operation_id=run_id, used_at=now)
    )
    return grant


def active_consent(
    session: Session,
    current_user: CurrentUser,
) -> Mapping[str, Any] | None:
    row = _load_active(session, current_user)
    if row is None or row["scope_version"] != FACT_ACCESS_SCOPE_VERSION:
        return None
    return row


def has_valid_fact_access(
    session: Session,
    current_user: CurrentUser,
    *,
    run_id: str | None,
    standing_consent_id: UUID | None,
    fact_categories: tuple[str, ...],
) -> bool:
    """Check the standing consent or temporary grant bound at run creation."""
    requested = set(fact_categories)
    if standing_consent_id is not None:
        active = active_consent(session, current_user)
        return (
            active is not None
            and active["id"] == standing_consent_id
            and requested.issubset(set(active["fact_categories"]))
        )
    if not run_id:
        return False
    grant = (
        session.execute(
            select(model_fact_access_grant).where(
                model_fact_access_grant.c.owner_id == current_user.user_id,
                model_fact_access_grant.c.workspace_id == current_user.workspace_id,
                model_fact_access_grant.c.status == "used",
                model_fact_access_grant.c.bound_operation_id == run_id,
                model_fact_access_grant.c.scope_version == FACT_ACCESS_SCOPE_VERSION,
            )
        )
        .mappings()
        .first()
    )
    return grant is not None and requested.issubset(set(grant["fact_categories"]))


def _grant_scope(
    session: Session,
    current_user: CurrentUser,
    *,
    operation_type: str,
    fact_ids: list[UUID] | None,
) -> tuple[list[str], dict[str, Any]]:
    if operation_type == "agent_run":
        if fact_ids is not None:
            raise ApiError(
                422,
                "fact_access_grant_invalid",
                "单次运行覆盖事项相关事实，不接受指定事实标识",
                next_step="按事项相关范围申请临时同意",
            )
        return list(FACT_ACCESS_FACT_CATEGORIES), {"mode": "matter_relevant"}

    selected = list(dict.fromkeys(fact_ids or []))
    if not selected:
        raise ApiError(
            422,
            "fact_access_grant_invalid",
            "材料草拟的临时同意必须指定事实",
            next_step="选择本次草拟使用的事实后重试",
        )
    rows = (
        session.execute(
            select(fact_table.c.fact_id, fact_table.c.category).where(
                fact_table.c.owner_id == current_user.user_id,
                fact_table.c.fact_id.in_(selected),
                fact_table.c.status == "active",
            )
        )
        .mappings()
        .all()
    )
    if len(rows) != len(selected):
        raise ApiError(
            422,
            "fact_access_grant_invalid",
            "所选事实不存在或已停用",
            next_step="刷新个人事实库后重新选择",
        )
    categories = sorted({row["category"] for row in rows})
    return categories, {
        "mode": "fact_ids",
        "fact_ids": [str(row["fact_id"]) for row in rows],
    }


def _load_active(
    session: Session,
    current_user: CurrentUser,
    *,
    for_update: bool = False,
) -> Mapping[str, Any] | None:
    statement = (
        select(model_fact_access_consent)
        .where(
            model_fact_access_consent.c.owner_id == current_user.user_id,
            model_fact_access_consent.c.workspace_id == current_user.workspace_id,
            model_fact_access_consent.c.consent_status == "active",
        )
        .order_by(model_fact_access_consent.c.version_no.desc())
        .limit(1)
    )
    if for_update:
        statement = statement.with_for_update()
    return session.execute(statement).mappings().first()


def _load_consent_by_id(
    session: Session,
    current_user: CurrentUser,
    consent_id: UUID,
) -> Mapping[str, Any] | None:
    return (
        session.execute(
            select(model_fact_access_consent).where(
                model_fact_access_consent.c.id == consent_id,
                model_fact_access_consent.c.owner_id == current_user.user_id,
                model_fact_access_consent.c.workspace_id == current_user.workspace_id,
            )
        )
        .mappings()
        .first()
    )


def _load_grant_by_id(
    session: Session,
    current_user: CurrentUser,
    grant_id: UUID,
    *,
    for_update: bool = False,
) -> Mapping[str, Any] | None:
    statement = select(model_fact_access_grant).where(
        model_fact_access_grant.c.id == grant_id,
        model_fact_access_grant.c.owner_id == current_user.user_id,
        model_fact_access_grant.c.workspace_id == current_user.workspace_id,
    )
    if for_update:
        statement = statement.with_for_update()
    return session.execute(statement).mappings().first()


def _next_version(session: Session, current_user: CurrentUser) -> int:
    current = session.execute(
        select(
            func.coalesce(func.max(model_fact_access_consent.c.version_no), 0)
        ).where(
            model_fact_access_consent.c.owner_id == current_user.user_id,
            model_fact_access_consent.c.workspace_id == current_user.workspace_id,
        )
    ).scalar_one()
    return int(current) + 1


def _disclosure(settings: Settings) -> dict[str, Any]:
    return {
        "provider": settings.model_provider,
        "model": settings.model_name or None,
        "purposes": list(FACT_ACCESS_PURPOSES),
        "fact_categories": list(FACT_ACCESS_FACT_CATEGORIES),
        "consent_scope": FACT_ACCESS_CONSENT_SCOPE,
        "data_handling": FACT_ACCESS_DATA_HANDLING,
        "scope_version": FACT_ACCESS_SCOPE_VERSION,
    }


def _serialize_consent(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "consent_id": uuid_text(row["id"]),
        "fact_categories": list(row["fact_categories"]),
        "scope_version": row["scope_version"],
        "status": row["consent_status"],
        "version_no": row["version_no"],
        "created_at": iso(row["created_at"]),
        "revoked_at": iso(row["revoked_at"]),
    }


def _serialize_grant(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "grant_id": uuid_text(row["id"]),
        "operation_type": row["operation_type"],
        "operation_ref": uuid_text(row["operation_ref"]),
        "fact_categories": list(row["fact_categories"]),
        "fact_scope": dict(row["fact_scope"]),
        "scope_version": row["scope_version"],
        "status": row["status"],
        "expires_at": iso(row["expires_at"]),
        "bound_operation_id": row["bound_operation_id"],
        "created_at": iso(row["created_at"]),
        "used_at": iso(row["used_at"]),
    }
