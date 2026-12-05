"""Candidate plan confirmation and rejection with idempotent writes."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import insert, select, update
from sqlalchemy.orm import Session

from backend.basis import compute_basis_version
from backend.config import Settings
from backend.errors import ApiError
from backend.identity import CurrentUser
from backend.services import facts as fact_service
from backend.services.checklist import follow_up_actions
from backend.services.common import (
    iso,
    lock_workspace_basis,
    serialize_task_row,
    transaction,
    uuid_text,
)
from backend.services.plans import (
    collect_basis_input,
    current_basis_gap_issues,
    current_basis_source_issues,
    lock_basis_sources,
)
from backend.tables import (
    agent_run,
    candidate_plan,
    candidate_plan_decision,
    candidate_plan_item,
    matter,
    requirement,
    requirement_self_check,
    task,
    task_status_event,
)

DecisionValue = Literal["confirmed", "rejected"]


@dataclass(slots=True)
class DecisionResult:
    plan_id: UUID
    status: str
    decision: dict[str, Any] | None
    tasks: list[dict[str, Any]] = field(default_factory=list)
    replayed: bool = False
    expired: bool = False
    current_basis_version: str | None = None
    stale_facts: list[dict[str, Any]] = field(default_factory=list)


def decide_plan(
    session: Session,
    current_user: CurrentUser,
    settings: Settings,
    plan_id: UUID,
    *,
    decision: DecisionValue,
    operation_id: UUID,
    now: datetime,
    reviewed_with_followups: bool = False,
) -> DecisionResult:
    with transaction(session, current_user):
        lock_workspace_basis(session, current_user)
        plan_row = (
            session.execute(
                select(candidate_plan)
                .join(matter, matter.c.id == candidate_plan.c.matter_id)
                .where(
                    candidate_plan.c.id == plan_id,
                    matter.c.workspace_id == current_user.workspace_id,
                )
                .with_for_update(of=candidate_plan)
            )
            .mappings()
            .first()
        )
        if plan_row is None:
            raise ApiError(
                404,
                "plan_not_found",
                "未找到当前工作区中的候选计划",
                next_step="刷新候选计划列表后重试",
            )

        existing_operation = (
            session.execute(
                select(candidate_plan_decision).where(
                    candidate_plan_decision.c.operation_id == operation_id
                )
            )
            .mappings()
            .first()
        )
        if existing_operation is not None:
            if (
                existing_operation["plan_id"] != plan_id
                or existing_operation["decision"] != decision
            ):
                raise ApiError(
                    409,
                    "operation_conflict",
                    "该 Idempotency-Key 已用于其他计划或决定",
                    next_step="为新操作生成新的 Idempotency-Key",
                )
            return _replay_result(session, plan_id, existing_operation)

        existing_decision = (
            session.execute(
                select(candidate_plan_decision).where(
                    candidate_plan_decision.c.plan_id == plan_id
                )
            )
            .mappings()
            .first()
        )
        if existing_decision is not None:
            raise ApiError(
                409,
                "plan_already_decided",
                "候选计划已有终态决定",
                next_step="重新读取候选计划状态",
                details={
                    "status": plan_row["status"],
                    "decision": existing_decision["decision"],
                },
            )

        if plan_row["status"] == "expired":
            raise ApiError(
                409,
                "plan_expired",
                "候选计划依据已失效",
                next_step="重新生成候选计划后再确认或拒绝",
            )
        if plan_row["status"] != "pending":
            raise ApiError(
                409,
                "plan_not_pending",
                "只有待确认的候选计划可以作出决定",
                next_step="刷新候选计划状态",
                details={"status": plan_row["status"]},
            )

        if decision == "confirmed":
            return _confirm(
                session,
                current_user,
                settings,
                plan_row,
                operation_id=operation_id,
                now=now,
                reviewed_with_followups=reviewed_with_followups,
            )
        return _reject(
            session,
            current_user,
            plan_row,
            operation_id=operation_id,
            now=now,
        )


def _confirm(
    session: Session,
    current_user: CurrentUser,
    settings: Settings,
    plan_row: Any,
    *,
    operation_id: UUID,
    now: datetime,
    reviewed_with_followups: bool,
) -> DecisionResult:
    plan_id = plan_row["id"]
    matter_id = plan_row["matter_id"]
    item_rows = (
        session.execute(
            select(candidate_plan_item)
            .where(candidate_plan_item.c.plan_id == plan_id)
            .order_by(candidate_plan_item.c.seq)
        )
        .mappings()
        .all()
    )

    lock_basis_sources(session, matter_id, plan_id)
    blocked = _first_expired_deadline(item_rows, now, ZoneInfo(settings.timezone))
    if blocked is not None and not reviewed_with_followups:
        raise ApiError(
            409,
            "official_deadline_passed",
            "候选计划包含已过的官方期限",
            next_step="重新核对来源与计划；该批次不再生成正式任务",
            details={
                "plan_item_id": str(blocked["id"]),
                "title": blocked["title"],
                "official_deadline_date": iso(blocked["official_deadline_date"]),
                "official_deadline_at": iso(blocked["official_deadline_at"]),
            },
        )

    current_basis = collect_basis_input(
        session, current_user.user_id, matter_id, plan_id
    )
    current_hash = compute_basis_version(current_basis)
    basis_changed = current_hash != plan_row["basis_version"]
    if basis_changed and not reviewed_with_followups:
        session.execute(
            update(candidate_plan)
            .where(candidate_plan.c.id == plan_id)
            .values(
                status="expired",
                expired_at=now,
                confirmed_at=None,
                confirmed_by=None,
                op_id=None,
            )
        )
        return DecisionResult(
            plan_id=plan_id,
            status="expired",
            decision=None,
            expired=True,
            current_basis_version=current_hash,
            stale_facts=fact_service.stale_facts_for_plan(
                session, current_user.user_id, plan_row
            ),
        )
    gap_issues = current_basis_gap_issues(session, matter_id, plan_id)
    if gap_issues and not reviewed_with_followups:
        raise ApiError(
            409,
            "basis_unresolved",
            "候选计划存在未解决的关键依据疑点",
            next_step="核对来源与要求中的缺口后重新生成候选计划",
            details={"gaps": gap_issues},
        )
    unavailable_source_ids = current_basis_source_issues(
        session,
        matter_id,
        plan_id,
        today=now.astimezone(ZoneInfo(settings.timezone)).date(),
    )
    if unavailable_source_ids and not reviewed_with_followups:
        raise ApiError(
            409,
            "source_unavailable",
            "候选计划引用的来源当前不可用",
            next_step="重新检索并登记当前快照后生成新候选",
            details={"source_ids": unavailable_source_ids},
        )

    followups: list[tuple[str, str]] = []
    uncertain_scope = False
    review_requirements: set[UUID] = set()
    if reviewed_with_followups:
        gaps = list(plan_row["gaps"] or [])
        uncertain_scope = (
            basis_changed
            or bool(unavailable_source_ids)
            or any(
                gap.get("gap_type") in {"scope_unclear", "repost_only", "read_failed"}
                for gap in gaps
            )
        )
        linked_ids = {
            row["requirement_id"] for row in item_rows if row["requirement_id"]
        }
        run_requirement_ids = session.execute(
            select(agent_run.c.checkpoint["persisted_requirement_ids"])
            .where(
                agent_run.c.matter_id == matter_id,
                agent_run.c.checkpoint["persisted_plan_id"].astext == str(plan_id),
            )
            .order_by(agent_run.c.updated_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        linked_ids.update(UUID(value) for value in run_requirement_ids or [])
        checks = (
            session.execute(
                select(
                    requirement.c.id,
                    requirement.c.label,
                    requirement_self_check.c.conclusion,
                    requirement_self_check.c.missing_fields,
                    requirement_self_check.c.gaps,
                )
                .join(
                    requirement_self_check,
                    requirement_self_check.c.requirement_id == requirement.c.id,
                )
                .where(
                    requirement.c.id.in_(linked_ids),
                    requirement.c.matter_id == matter_id,
                    requirement.c.extract_status != "rejected",
                )
                .order_by(requirement.c.created_at, requirement.c.id)
            )
            .mappings()
            .all()
        )
        review_requirements = {
            check["id"] for check in checks if check["conclusion"] != "matched"
        }
        followups = follow_up_actions(checks, gaps)
        if basis_changed:
            followups.append(
                (
                    "核对更新的公告或个人资料",
                    "本计划生成后，公告、条件或个人资料已有变化。请回到来源与条件查看最新内容，核对后再按相关安排办理。",
                )
            )
        if blocked is not None or unavailable_source_ids:
            followups.append(
                ("查找最新公告和截止时间", "请核对最新官方来源中的时间与申请安排。")
            )

    session.execute(
        update(candidate_plan)
        .where(candidate_plan.c.id == plan_id)
        .values(
            status="confirmed",
            confirmed_at=now,
            expired_at=None,
            confirmed_by=current_user.user_id,
            op_id=operation_id,
        )
    )
    _insert_decision(
        session,
        plan_id=plan_id,
        decision="confirmed",
        decided_by=current_user.user_id,
        decided_at=now,
        operation_id=operation_id,
    )
    task_ids = {row["id"]: uuid4() for row in item_rows}
    review_only_items = {
        row["id"]
        for row in item_rows
        if reviewed_with_followups
        and (
            uncertain_scope
            or row["requirement_id"] in review_requirements
            or _first_expired_deadline([row], now, ZoneInfo(settings.timezone))
            is not None
        )
    }
    for row in item_rows:
        task_id = task_ids[row["id"]]
        depends_on = [task_ids[value] for value in row["depends_on_item_ids"]] or None
        initial_status = "blocked" if depends_on else "ready"
        review_only = row["id"] in review_only_items
        session.execute(
            insert(task).values(
                id=task_id,
                matter_id=matter_id,
                plan_id=plan_id,
                plan_item_id=row["id"],
                executor_id=current_user.user_id,
                title=f"核对后办理：{row['title']}"[:160]
                if review_only
                else row["title"],
                due_at=None if review_only else row["official_deadline_at"],
                official_deadline_date=None
                if review_only
                else row["official_deadline_date"],
                official_deadline_at=None
                if review_only
                else row["official_deadline_at"],
                suggested_date=None if review_only else row["suggested_date"],
                follow_up="先核对本条任务的适用条件与时间，确认适用后再办理。"
                if review_only
                else None,
                status=initial_status,
                completion_evidence=None,
                depends_on=depends_on,
                created_at=now,
                updated_at=now,
            )
        )
        session.execute(
            insert(task_status_event).values(
                id=uuid4(),
                task_id=task_id,
                matter_id=matter_id,
                to_status=initial_status,
                actor_id=current_user.user_id,
                created_at=now,
            )
        )
    if followups:
        existing_titles = set(
            session.scalars(
                select(task.c.title).where(
                    task.c.matter_id == matter_id,
                    task.c.plan_item_id.is_(None),
                    task.c.status != "cancelled",
                )
            )
        )
        for title, detail in followups:
            if title in existing_titles:
                continue
            followup_id = uuid4()
            session.execute(
                insert(task).values(
                    id=followup_id,
                    matter_id=matter_id,
                    plan_id=plan_id,
                    executor_id=current_user.user_id,
                    title=title,
                    follow_up=detail,
                    status="ready",
                    created_at=now,
                    updated_at=now,
                )
            )
            session.execute(
                insert(task_status_event).values(
                    id=uuid4(),
                    task_id=followup_id,
                    matter_id=matter_id,
                    to_status="ready",
                    actor_id=current_user.user_id,
                    created_at=now,
                )
            )
    session.flush()
    decision_row = _load_decision(session, plan_id)
    return DecisionResult(
        plan_id=plan_id,
        status="confirmed",
        decision=_serialize_decision(decision_row),
        tasks=_load_tasks(session, plan_id),
    )


def _reject(
    session: Session,
    current_user: CurrentUser,
    plan_row: Any,
    *,
    operation_id: UUID,
    now: datetime,
) -> DecisionResult:
    plan_id = plan_row["id"]
    session.execute(
        update(candidate_plan)
        .where(candidate_plan.c.id == plan_id)
        .values(
            status="rejected",
            confirmed_at=None,
            expired_at=None,
            confirmed_by=None,
            op_id=None,
        )
    )
    _insert_decision(
        session,
        plan_id=plan_id,
        decision="rejected",
        decided_by=current_user.user_id,
        decided_at=now,
        operation_id=operation_id,
    )
    session.flush()
    decision_row = _load_decision(session, plan_id)
    return DecisionResult(
        plan_id=plan_id,
        status="rejected",
        decision=_serialize_decision(decision_row),
    )


def _replay_result(
    session: Session, plan_id: UUID, decision_row: Any
) -> DecisionResult:
    tasks = (
        _load_tasks(session, plan_id) if decision_row["decision"] == "confirmed" else []
    )
    return DecisionResult(
        plan_id=plan_id,
        status=decision_row["decision"],
        decision=_serialize_decision(decision_row),
        tasks=tasks,
        replayed=True,
    )


def _insert_decision(
    session: Session,
    *,
    plan_id: UUID,
    decision: str,
    decided_by: UUID,
    decided_at: datetime,
    operation_id: UUID,
) -> None:
    session.execute(
        insert(candidate_plan_decision).values(
            id=uuid4(),
            plan_id=plan_id,
            decision=decision,
            decided_by=decided_by,
            decided_at=decided_at,
            operation_id=operation_id,
        )
    )


def _load_decision(session: Session, plan_id: UUID) -> Any:
    return (
        session.execute(
            select(candidate_plan_decision).where(
                candidate_plan_decision.c.plan_id == plan_id
            )
        )
        .mappings()
        .one()
    )


def _load_tasks(session: Session, plan_id: UUID) -> list[dict[str, Any]]:
    rows = (
        session.execute(
            select(task)
            .outerjoin(
                candidate_plan_item,
                candidate_plan_item.c.id == task.c.plan_item_id,
            )
            .where(task.c.plan_id == plan_id)
            .order_by(
                task.c.created_at,
                candidate_plan_item.c.seq.asc().nulls_last(),
                task.c.id,
            )
        )
        .mappings()
        .all()
    )
    return [serialize_task_row(row) for row in rows]


def _serialize_decision(row: Any) -> dict[str, Any]:
    return {
        "id": uuid_text(row["id"]),
        "plan_id": uuid_text(row["plan_id"]),
        "decision": row["decision"],
        "decided_by": uuid_text(row["decided_by"]),
        "decided_at": iso(row["decided_at"]),
        "operation_id": uuid_text(row["operation_id"]),
    }


def _first_expired_deadline(
    items: Sequence[Any], now: datetime, timezone: ZoneInfo
) -> Any | None:
    local_today = now.astimezone(timezone).date()
    for item in items:
        if (
            item["official_deadline_at"] is not None
            and now > item["official_deadline_at"]
        ):
            return item
        if (
            item["official_deadline_date"] is not None
            and local_today > item["official_deadline_date"]
        ):
            return item
    return None
