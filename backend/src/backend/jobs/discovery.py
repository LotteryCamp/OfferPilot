"""RQ jobs for keyword discovery, source refresh, and patrol scheduling."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from uuid import UUID

from redis.exceptions import RedisError
from sqlalchemy import delete, func, select, update

from backend.db import workspace_transaction
from backend.errors import ApiError
from backend.identity import CurrentUser
from backend.jobs import queue as queue_jobs
from backend.jobs.runtime import build_worker_context
from backend.services import auth as auth_service
from backend.services import official_index as official_index_service
from backend.tables import matter, retrieval_item, retrieval_run, workspace

logger = logging.getLogger(__name__)

_PATROL_LOCK = "offerpilot:patrol-tick"


def run_discovery_job(
    run_id: str, user_id: str, workspace_id: str
) -> dict[str, object]:
    context = build_worker_context()
    identity = _identity(context.session_factory, user_id, workspace_id, context)
    if identity is None:
        _fail_run(context, UUID(run_id), UUID(workspace_id), "account_inactive")
        return {"status": "failed"}
    try:
        outcome = context.discovery.execute(UUID(run_id), identity)
    except Exception:
        logger.warning("来源发现任务失败：%s", run_id, exc_info=True)
        _reset_run(context, UUID(run_id), UUID(workspace_id))
        raise
    return {"status": outcome.status}


def run_refresh_job() -> dict[str, object]:
    context = build_worker_context()
    outcome = context.refresh.run_batch(context.config.current().source_discovery)
    return {
        "run_id": str(outcome.run_id),
        "status": outcome.status,
        "stats": outcome.stats,
    }


def run_patrol_tick() -> dict[str, object]:
    context = build_worker_context()
    settings = context.config.current()
    redis = queue_jobs.connection(settings.redis_url)
    lock = redis.lock(
        _PATROL_LOCK, timeout=max(60, settings.source_discovery.patrol_tick_seconds)
    )
    if not lock.acquire(blocking=False):
        return {"skipped": "locked"}
    try:
        try:
            index_status = official_index_service.sync_if_due(
                context.session_factory,
                url=settings.official_index_url,
                now=context.clock.now(),
            )["status"]
        except Exception:
            logger.warning("中心索引同步异常", exc_info=True)
            index_status = "failed"
        try:
            queue_jobs.enqueue_refresh(redis_url=settings.redis_url)
        except RedisError:
            logger.warning("无法投递来源刷新任务", exc_info=True)
        queued = _queue_patrol_discovery(context)
        return {"discovery_runs": queued, "official_index": index_status}
    finally:
        try:
            queue_jobs.schedule_patrol_tick(
                redis_url=settings.redis_url,
                tick_seconds=settings.source_discovery.patrol_tick_seconds,
            )
        except RedisError:
            logger.warning("无法安排下一次巡检", exc_info=True)
        lock.release()


def _identity(
    session_factory, user_id: str, workspace_id: str, context
) -> CurrentUser | None:
    with session_factory() as session:
        return auth_service.load_worker_identity(
            session,
            user_id=UUID(user_id),
            workspace_id=UUID(workspace_id),
            now=context.clock.now(),
        )


def _queue_patrol_discovery(context) -> int:
    settings = context.config.current().source_discovery
    now = context.clock.now()
    cutoff = now - timedelta(seconds=settings.patrol_discovery_interval_seconds)
    with context.session_factory() as session:
        workspace_rows = session.execute(
            select(workspace.c.id, workspace.c.owner_id)
        ).all()
    queued = 0
    for workspace_id, owner_id in workspace_rows:
        with context.session_factory() as session:
            identity = auth_service.load_worker_identity(
                session,
                user_id=owner_id,
                workspace_id=workspace_id,
                now=now,
            )
            if identity is None:
                continue
        run_ids = _workspace_patrol_runs(context, identity, cutoff, now)
        for run_id in run_ids:
            try:
                queue_jobs.enqueue_discovery(
                    run_id,
                    identity.user_id,
                    identity.workspace_id,
                    redis_url=context.config.current().redis_url,
                )
            except ApiError:
                logger.warning("巡检发现任务投递失败：%s", run_id, exc_info=True)
                context.discovery.fail(
                    run_id,
                    identity,
                    code="queue_unavailable",
                    message="来源发现队列暂时不可用",
                )
            else:
                queued += 1
    return queued


def _workspace_patrol_runs(
    context, identity: CurrentUser, cutoff: datetime, now: datetime
) -> list[UUID]:
    run_ids: list[UUID] = []
    with (
        context.session_factory() as session,
        workspace_transaction(session, identity.workspace_id),
    ):
        rows = (
            session.execute(
                select(matter)
                .where(
                    matter.c.patrol_enabled.is_(True),
                    matter.c.status.notin_(("archived", "cancelled")),
                )
                .order_by(matter.c.updated_at.desc())
            )
            .mappings()
            .all()
        )
        for row in rows:
            active = session.execute(
                select(retrieval_run.c.id).where(
                    retrieval_run.c.matter_id == row["id"],
                    retrieval_run.c.status.in_(("queued", "running")),
                )
            ).first()
            if active is not None:
                continue
            last_created = session.execute(
                select(func.max(retrieval_run.c.created_at)).where(
                    retrieval_run.c.matter_id == row["id"],
                    retrieval_run.c.trigger == "patrol",
                )
            ).scalar_one_or_none()
            if last_created is not None and last_created > cutoff:
                continue
            try:
                created = context.discovery.create_queued_run(
                    session,
                    identity,
                    row,
                    trigger="patrol",
                    operation_id=None,
                    keywords=[],
                    now=now,
                )
            except ApiError:
                continue
            run_ids.append(created["id"])
    return run_ids


def _reset_run(context, run_id: UUID, workspace_id: UUID) -> None:
    with (
        context.session_factory() as session,
        workspace_transaction(session, workspace_id),
    ):
        session.execute(delete(retrieval_item).where(retrieval_item.c.run_id == run_id))
        session.execute(
            update(retrieval_run)
            .where(retrieval_run.c.id == run_id)
            .values(status="queued", started_at=None, finished_at=None)
        )


def _fail_run(context, run_id: UUID, workspace_id: UUID, code: str) -> None:
    now = context.clock.now()
    with (
        context.session_factory() as session,
        workspace_transaction(session, workspace_id),
    ):
        session.execute(
            update(retrieval_run)
            .where(retrieval_run.c.id == run_id)
            .values(
                status="failed",
                error={"code": code, "message": "来源发现无法执行"},
                finished_at=now,
            )
        )
