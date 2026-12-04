"""Scheduled version refresh for registered shared sources."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import insert, select, update
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session, sessionmaker

from backend.clock import Clock
from backend.config import SourceDiscoverySettings
from backend.db import workspace_transaction
from backend.errors import ApiError
from backend.schemas import SourceCreate
from backend.services import auth as auth_service
from backend.services.sources import register_source
from backend.sources import (
    PublicSourceResult,
    read_public_source,
    source_registration_payload,
)
from backend.sources.reader import SourceReadError
from backend.tables import (
    matter,
    matter_source,
    snapshot,
    source,
    source_refresh_item,
    source_refresh_run,
    workspace,
)

logger = logging.getLogger(__name__)

_MAX_ERROR_CODE = 64

SourceReader = Callable[[dict[str, Any]], PublicSourceResult]


@dataclass(frozen=True, slots=True)
class RefreshOutcome:
    run_id: UUID
    status: str
    stats: dict[str, int]


class SourceRefreshService:
    """Refresh due sources and record each outcome without changing source state."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        clock: Clock,
        *,
        reader: SourceReader = read_public_source,
    ) -> None:
        self._session_factory = session_factory
        self._clock = clock
        self._reader = reader

    def run_batch(self, settings: SourceDiscoverySettings) -> RefreshOutcome:
        now = self._clock.now()
        run_id = uuid4()
        with self._session_factory() as session, session.begin():
            session.execute(
                insert(source_refresh_run).values(
                    id=run_id,
                    status="running",
                    stats={},
                    started_at=now,
                )
            )
        rows = self._due_sources(now, settings)
        stats = {"checked": 0, "updated": 0, "failed": 0, "unchanged": 0}
        for row in rows:
            stats["checked"] += 1
            outcome, error_code, previous_id, new_id = self._refresh_one(row)
            stats[outcome] += 1
            with self._session_factory() as session, session.begin():
                session.execute(
                    insert(source_refresh_item).values(
                        id=uuid4(),
                        run_id=run_id,
                        source_id=row["id"],
                        previous_snapshot_id=previous_id,
                        new_snapshot_id=new_id,
                        outcome=outcome,
                        error_code=error_code,
                        created_at=self._clock.now(),
                    )
                )
        if stats["checked"] == 0 or stats["failed"] == 0:
            status = "succeeded"
        elif stats["failed"] < stats["checked"]:
            status = "partial"
        else:
            status = "failed"
        with self._session_factory() as session, session.begin():
            session.execute(
                update(source_refresh_run)
                .where(source_refresh_run.c.id == run_id)
                .values(
                    status=status,
                    stats=stats,
                    finished_at=self._clock.now(),
                )
            )
        return RefreshOutcome(run_id, status, stats)

    def _due_sources(
        self, now: datetime, settings: SourceDiscoverySettings
    ) -> list[dict[str, Any]]:
        cutoff = now - timedelta(seconds=settings.patrol_refresh_interval_seconds)
        with self._session_factory() as session:
            workspace_ids = session.execute(select(workspace.c.id)).scalars().all()
        due: dict[UUID, dict[str, Any]] = {}
        for workspace_id in workspace_ids:
            for row in self._workspace_due_sources(workspace_id, cutoff):
                due.setdefault(row["id"], row)
                if len(due) >= settings.patrol_batch_size:
                    return list(due.values())
        return list(due.values())

    def _workspace_due_sources(
        self, workspace_id: UUID, cutoff: datetime
    ) -> list[dict[str, Any]]:
        with (
            self._session_factory() as session,
            workspace_transaction(session, workspace_id),
        ):
            rows = (
                session.execute(
                    select(
                        source.c.id,
                        source.c.url,
                        source.c.publisher,
                        source.c.scope,
                        source.c.scope_year,
                        source.c.status,
                        source.c.auto_check_status,
                        source.c.roi_status,
                        source.c.origin,
                        source.c.last_fetched_at,
                        matter.c.id.label("matter_id"),
                        matter.c.workspace_id,
                        workspace.c.owner_id,
                    )
                    .join(snapshot, snapshot.c.source_id == source.c.id)
                    .join(matter_source, matter_source.c.snapshot_id == snapshot.c.id)
                    .join(matter, matter.c.id == matter_source.c.matter_id)
                    .join(workspace, workspace.c.id == matter.c.workspace_id)
                    .where(
                        matter.c.status.notin_(("archived", "cancelled")),
                        source.c.status == "active",
                        (source.c.last_fetched_at.is_(None))
                        | (source.c.last_fetched_at <= cutoff),
                    )
                    .ext(distinct_on(source.c.id))
                    .order_by(source.c.id, source.c.last_fetched_at)
                )
                .mappings()
                .all()
            )
        return [dict(row) for row in rows]

    def _refresh_one(
        self, row: dict[str, Any]
    ) -> tuple[str, str | None, UUID | None, UUID | None]:
        current_hash, current_id = self._current_snapshot(row["id"])
        try:
            result = self._reader(
                {
                    "url": row["url"],
                    "publisher": row["publisher"],
                    "scope_year": row["scope_year"],
                    "scope": row["scope"],
                    "title": None,
                }
            )
        except SourceReadError as error:
            return "failed", error.code[:_MAX_ERROR_CODE], current_id, None
        except Exception:
            logger.warning("来源刷新读取异常：%s", row["url"], exc_info=True)
            return "failed", "reader_error", current_id, None

        if current_hash is not None and result.content_hash == current_hash:
            with self._session_factory() as session, session.begin():
                session.execute(
                    update(source)
                    .where(source.c.id == row["id"])
                    .values(last_fetched_at=self._clock.now())
                )
            return "unchanged", None, current_id, None

        with self._session_factory() as session:
            owner = auth_service.load_worker_identity(
                session,
                user_id=row["owner_id"],
                workspace_id=row["workspace_id"],
                now=self._clock.now(),
            )
        if owner is None:
            return "failed", "owner_missing", current_id, None
        payload = {
            **source_registration_payload(result),
            "origin": row["origin"],
            "status": row["status"],
            "auto_check_status": row["auto_check_status"],
            "roi_status": row["roi_status"],
        }
        try:
            with self._session_factory() as session:
                registration = register_source(
                    session,
                    owner,
                    row["matter_id"],
                    SourceCreate.model_validate(payload),
                    now=self._clock.now(),
                )
        except ApiError as error:
            return "failed", error.code[:_MAX_ERROR_CODE], current_id, None
        except Exception:
            logger.warning("来源刷新登记异常：%s", row["url"], exc_info=True)
            return "failed", "register_error", current_id, None
        return (
            "updated",
            None,
            current_id,
            UUID(registration["snapshot"]["id"]),
        )

    def _current_snapshot(self, source_id: UUID) -> tuple[str | None, UUID | None]:
        with self._session_factory() as session:
            row = session.execute(
                select(snapshot.c.id, snapshot.c.content_hash)
                .where(
                    snapshot.c.source_id == source_id,
                    snapshot.c.is_current.is_(True),
                )
                .limit(1)
            ).first()
        if row is None:
            return None, None
        return row[1], row[0]
