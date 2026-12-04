"""Formal task reads with the candidate item source chain."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import insert, select, update
from sqlalchemy.orm import Session

from backend.errors import ApiError
from backend.identity import CurrentUser
from backend.services.common import (
    iso,
    require_matter,
    serialize_task_row,
    transaction,
    uuid_text,
)
from backend.tables import (
    candidate_plan_item,
    candidate_plan_item_source,
    snapshot,
    source,
    task,
    task_status_event,
)

TASK_TRANSITIONS: dict[str, set[str]] = {
    "ready": {"in_progress", "cancelled"},
    "blocked": {"cancelled"},
    "in_progress": {"done", "cancelled"},
}


def list_tasks(
    session: Session, current_user: CurrentUser, matter_id: UUID
) -> dict[str, Any]:
    with transaction(session, current_user):
        require_matter(session, current_user, matter_id)
        task_rows = (
            session.execute(
                select(task)
                .outerjoin(
                    candidate_plan_item,
                    candidate_plan_item.c.id == task.c.plan_item_id,
                )
                .where(task.c.matter_id == matter_id)
                .order_by(
                    task.c.created_at,
                    candidate_plan_item.c.seq.asc().nulls_last(),
                    task.c.id,
                )
            )
            .mappings()
            .all()
        )
        plan_item_ids = [
            row["plan_item_id"] for row in task_rows if row["plan_item_id"] is not None
        ]
        sources_by_item: dict[UUID, list[dict[str, Any]]] = defaultdict(list)
        if plan_item_ids:
            source_rows = session.execute(
                select(
                    candidate_plan_item_source.c.plan_item_id,
                    source.c.id.label("source_id"),
                    source.c.publisher,
                    source.c.url,
                    source.c.status.label("source_status"),
                    snapshot.c.id.label("snapshot_id"),
                    snapshot.c.version_no,
                    snapshot.c.content_hash,
                    snapshot.c.fetched_at,
                    snapshot.c.is_current,
                    candidate_plan_item_source.c.locator_kind,
                    candidate_plan_item_source.c.locator,
                    candidate_plan_item_source.c.quote,
                )
                .join(
                    source,
                    source.c.id == candidate_plan_item_source.c.source_id,
                )
                .join(
                    snapshot,
                    snapshot.c.id == candidate_plan_item_source.c.snapshot_id,
                )
                .where(candidate_plan_item_source.c.plan_item_id.in_(plan_item_ids))
                .order_by(
                    candidate_plan_item_source.c.plan_item_id,
                    source.c.id,
                    snapshot.c.id,
                )
            ).mappings()
            for row in source_rows:
                sources_by_item[row["plan_item_id"]].append(
                    {
                        "source_id": uuid_text(row["source_id"]),
                        "publisher": row["publisher"],
                        "url": row["url"],
                        "source_status": row["source_status"],
                        "snapshot_id": uuid_text(row["snapshot_id"]),
                        "version_no": row["version_no"],
                        "content_hash": row["content_hash"],
                        "fetched_at": iso(row["fetched_at"]),
                        "is_current": row["is_current"],
                        "locator_kind": row["locator_kind"],
                        "locator": row["locator"],
                        "quote": row["quote"],
                    }
                )
        return {
            "tasks": [
                {
                    **serialize_task_row(row),
                    "sources": sources_by_item.get(row["plan_item_id"], []),
                }
                for row in task_rows
            ]
        }


def update_status(
    session: Session,
    current_user: CurrentUser,
    matter_id: UUID,
    task_id: UUID,
    *,
    status: str,
    completion_evidence: str | None,
    now: datetime,
) -> None:
    with transaction(session, current_user):
        require_matter(session, current_user, matter_id)
        row = (
            session.execute(
                select(task)
                .where(task.c.id == task_id, task.c.matter_id == matter_id)
                .with_for_update()
            )
            .mappings()
            .first()
        )
        if row is None:
            raise ApiError(
                404,
                "task_not_found",
                "当前事项中找不到该任务",
                next_step="重新读取任务列表",
            )
        current = row["status"]
        if current == status:
            return
        if status not in TASK_TRANSITIONS.get(current, set()):
            raise ApiError(
                409,
                "task_status_conflict",
                "任务当前状态不允许该操作",
                next_step=_next_step(status),
                details={"status": current, "target": status},
            )
        evidence = (completion_evidence or "").strip() if status == "done" else None
        if status == "done" and not evidence:
            raise ApiError(
                422,
                "validation_error",
                "完成任务须填写完成证据",
                next_step="补充实际完成结果或回执后再提交",
            )
        session.execute(
            update(task)
            .where(task.c.id == task_id)
            .values(status=status, completion_evidence=evidence, updated_at=now)
        )
        session.execute(
            insert(task_status_event).values(
                id=uuid4(),
                task_id=task_id,
                matter_id=matter_id,
                from_status=current,
                to_status=status,
                completion_evidence=evidence,
                actor_id=current_user.user_id,
                created_at=now,
            )
        )
        if status == "done":
            _promote_dependents(session, current_user, matter_id, task_id, now)


def restore_task(
    session: Session,
    current_user: CurrentUser,
    matter_id: UUID,
    task_id: UUID,
    *,
    now: datetime,
) -> None:
    with transaction(session, current_user):
        require_matter(session, current_user, matter_id)
        row = (
            session.execute(
                select(task)
                .where(task.c.id == task_id, task.c.matter_id == matter_id)
                .with_for_update()
            )
            .mappings()
            .first()
        )
        if row is None:
            raise ApiError(
                404,
                "task_not_found",
                "当前事项中找不到该任务",
                next_step="重新读取任务列表",
            )
        current = row["status"]
        if current in {"ready", "blocked"}:
            return
        if current != "cancelled":
            raise ApiError(
                409,
                "task_status_conflict",
                "只有已取消的任务可以恢复",
                next_step="重新读取任务列表后核对当前状态",
                details={"status": current, "target": "restored"},
            )
        restored = (
            "ready" if _dependencies_done(session, row["depends_on"]) else "blocked"
        )
        session.execute(
            update(task)
            .where(task.c.id == task_id)
            .values(status=restored, updated_at=now)
        )
        session.execute(
            insert(task_status_event).values(
                id=uuid4(),
                task_id=task_id,
                matter_id=matter_id,
                from_status="cancelled",
                to_status=restored,
                completion_evidence=None,
                actor_id=current_user.user_id,
                created_at=now,
            )
        )


def _next_step(status: str) -> str:
    if status == "in_progress":
        return "先完成前置任务后再开始"
    if status == "done":
        return "先开始任务，再记录完成证据"
    if status == "cancelled":
        return "已完成任务不可取消"
    return "重新读取任务列表后核对当前状态"


def _promote_dependents(
    session: Session,
    current_user: CurrentUser,
    matter_id: UUID,
    task_id: UUID,
    now: datetime,
) -> None:
    dependents = (
        session.execute(
            select(task)
            .where(
                task.c.matter_id == matter_id,
                task.c.status == "blocked",
                task.c.depends_on.contains([task_id]),
            )
            .with_for_update()
        )
        .mappings()
        .all()
    )
    for dependent in dependents:
        if not _dependencies_done(session, dependent["depends_on"]):
            continue
        session.execute(
            update(task)
            .where(task.c.id == dependent["id"])
            .values(status="ready", updated_at=now)
        )
        session.execute(
            insert(task_status_event).values(
                id=uuid4(),
                task_id=dependent["id"],
                matter_id=matter_id,
                from_status="blocked",
                to_status="ready",
                completion_evidence=None,
                actor_id=current_user.user_id,
                created_at=now,
            )
        )


def _dependencies_done(session: Session, depends_on: list[UUID] | None) -> bool:
    if not depends_on:
        return True
    rows = session.execute(
        select(task.c.id, task.c.status).where(task.c.id.in_(depends_on))
    ).all()
    return len(rows) == len(depends_on) and all(status == "done" for _, status in rows)
