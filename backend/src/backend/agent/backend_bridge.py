"""In-process adapters binding Agent ports to backend services."""

from __future__ import annotations

import logging
from collections.abc import Generator
from contextlib import contextmanager
from typing import Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from backend.agent.contracts import PersistenceApiError
from backend.agent.ports import WorkspaceBackendPort
from backend.agent.schemas import (
    AuthLevel,
    CandidatePlan,
    ExecutionRecord,
    SourceDocument,
    WrittenTask,
)
from backend.agent.source_bridge import SourceReadUnavailableError
from backend.clock import Clock
from backend.config import Settings
from backend.db import workspace_transaction
from backend.errors import ApiError
from backend.identity import CurrentUser
from backend.schemas import (
    CandidatePlanCreate,
    RequirementBatchCreate,
    SourceReadRequest,
)
from backend.services import decisions as decision_service
from backend.services import fact_access as fact_access_service
from backend.services import facts as fact_service
from backend.services import plans as plan_service
from backend.services import requirements as requirement_service
from backend.services import sources as source_service
from backend.services.common import lock_outbound_workspace_basis, transaction
from backend.services.sources import SourceReader, read_public_source
from backend.sources import source_document_from_registration
from backend.tables import matter, workspace

logger = logging.getLogger(__name__)


class BackendSourceReader:
    """Read public HTML sources and register them for one matter."""

    def __init__(
        self,
        current_user: CurrentUser,
        session_factory: sessionmaker[Session],
        clock: Clock,
        *,
        matter_id: UUID,
        publisher: str,
        scope: str | None,
        scope_year: int,
        reader: SourceReader = read_public_source,
    ) -> None:
        self._current_user = current_user
        self._session_factory = session_factory
        self._clock = clock
        self._matter_id = matter_id
        self._publisher = publisher
        self._scope = scope
        self._scope_year = scope_year
        self._reader = reader

    def fetch_sources(
        self,
        urls: list[str],
        goal: str,
        *,
        scope_year: int | None = None,
    ) -> list[SourceDocument]:
        """Fetch and register each public source, returning citation-ready documents."""
        documents: list[SourceDocument] = []
        for url in urls:
            request = SourceReadRequest(
                url=url,
                publisher=self._publisher,
                scope=self._scope,
                scope_year=scope_year or self._scope_year,
            )
            with self._session_factory() as session:
                try:
                    registration = source_service.read_and_register_source(
                        session,
                        self._current_user,
                        self._matter_id,
                        request,
                        now=self._clock.now(),
                        reader=self._reader,
                    )
                except ApiError as exc:
                    code = str(exc.details.get("code") or exc.code)
                    raise SourceReadUnavailableError(code, exc.message) from exc
            documents.append(
                SourceDocument.model_validate(
                    source_document_from_registration(registration)
                )
            )
        return documents


class SqlCandidatePersistence:
    """Persist and decide candidate artifacts through the services."""

    def __init__(
        self,
        current_user: CurrentUser,
        settings: Settings,
        session_factory: sessionmaker[Session],
        clock: Clock,
        *,
        expected_fact_entries: list[dict[str, Any]] | None = None,
    ) -> None:
        self._current_user = current_user
        self._settings = settings
        self._timezone = ZoneInfo(settings.timezone)
        self._session_factory = session_factory
        self._clock = clock
        self._expected_fact_entries = expected_fact_entries

    def persist_requirements(
        self, matter_id: str, payload: dict[str, Any]
    ) -> list[dict[str, Any]]:
        try:
            body = RequirementBatchCreate.model_validate(payload)
        except ValueError as exc:
            raise PersistenceApiError(
                422, f"候选要求不符合接口契约: {exc}", error_code="validation_error"
            ) from exc
        try:
            with self._session_factory() as session:
                result = requirement_service.create_requirements(
                    session,
                    self._current_user,
                    UUID(matter_id),
                    body,
                    now=self._clock.now(),
                )
        except ApiError as exc:
            raise _to_persistence_error(exc) from exc
        except SQLAlchemyError as exc:
            logger.exception("无法保存分析提取的要求")
            raise PersistenceApiError(
                500, "分析要求保存失败，请稍后重试", error_code="persistence_failed"
            ) from exc
        return list(result["requirements"])

    def persist_candidate_plan(
        self, matter_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        try:
            body = CandidatePlanCreate.model_validate(payload)
        except ValueError as exc:
            raise PersistenceApiError(
                422, f"候选计划不符合接口契约: {exc}", error_code="validation_error"
            ) from exc
        try:
            with self._session_factory() as session:
                result = plan_service.create_plan(
                    session,
                    self._current_user,
                    UUID(matter_id),
                    body,
                    now=self._clock.now(),
                    timezone=self._timezone,
                    expected_fact_entries=self._expected_fact_entries,
                )
        except ApiError as exc:
            raise _to_persistence_error(exc) from exc
        except SQLAlchemyError as exc:
            logger.exception("无法保存候选计划")
            raise PersistenceApiError(
                500, "候选计划保存失败，请稍后重试", error_code="persistence_failed"
            ) from exc
        return result

    def reject_requirements(self, matter_id: str, requirement_ids: list[str]) -> None:
        if not requirement_ids:
            return
        try:
            with self._session_factory() as session:
                requirement_service.reject_requirements(
                    session,
                    self._current_user,
                    UUID(matter_id),
                    [UUID(requirement_id) for requirement_id in requirement_ids],
                    now=self._clock.now(),
                )
        except ApiError as exc:
            raise _to_persistence_error(exc) from exc

    def get_candidate_plan(self, plan_id: str) -> dict[str, Any]:
        try:
            with self._session_factory() as session:
                return plan_service.get_plan(session, self._current_user, UUID(plan_id))
        except ApiError as exc:
            raise _to_persistence_error(exc) from exc

    def confirm_candidate_plan(
        self, plan_id: str, *, operation_id: str
    ) -> dict[str, Any]:
        return self._decide(plan_id, decision="confirmed", operation_id=operation_id)

    def reject_candidate_plan(
        self, plan_id: str, *, operation_id: str
    ) -> dict[str, Any]:
        return self._decide(plan_id, decision="rejected", operation_id=operation_id)

    def _decide(
        self,
        plan_id: str,
        *,
        decision: Literal["confirmed", "rejected"],
        operation_id: str,
    ) -> dict[str, Any]:
        try:
            with self._session_factory() as session:
                result = decision_service.decide_plan(
                    session,
                    self._current_user,
                    self._settings,
                    UUID(plan_id),
                    decision=decision,
                    operation_id=UUID(operation_id),
                    now=self._clock.now(),
                )
        except ApiError as exc:
            raise _to_persistence_error(exc) from exc
        if result.expired:
            raise PersistenceApiError(
                409,
                "候选计划依据已变化，候选已过期",
                error_code="basis_changed",
            )
        return {
            "plan_id": str(result.plan_id),
            "status": result.status,
            "decision": result.decision,
            "tasks": result.tasks,
            "replayed": result.replayed,
        }


class SqlWorkspaceBackend(WorkspaceBackendPort):
    """Provide matter ownership, workspace version, and audit hooks."""

    def __init__(
        self,
        current_user: CurrentUser,
        session_factory: sessionmaker[Session],
        *,
        lock_engine: Engine | None = None,
        expected_fact_entries: list[dict[str, Any]] | None = None,
        standing_consent_id: UUID | None = None,
    ) -> None:
        self._current_user = current_user
        self._session_factory = session_factory
        self._lock_engine = lock_engine
        self._expected_fact_entries = expected_fact_entries
        self._standing_consent_id = standing_consent_id

    def check_permission(
        self, user_id: str, matter_id: str, auth_level: AuthLevel
    ) -> bool:
        if user_id != str(self._current_user.user_id):
            return False
        try:
            matter_uuid = UUID(matter_id)
        except ValueError:
            return False
        with (
            self._session_factory() as session,
            workspace_transaction(session, self._current_user.workspace_id),
        ):
            row = session.execute(
                select(matter.c.id)
                .join(workspace, workspace.c.id == matter.c.workspace_id)
                .where(
                    matter.c.id == matter_uuid,
                    matter.c.workspace_id == self._current_user.workspace_id,
                    workspace.c.owner_id == self._current_user.user_id,
                )
            ).first()
        return row is not None

    @contextmanager
    def guard_fact_access(
        self,
        user_id: str,
        *,
        run_id: str | None,
        fact_categories: tuple[str, ...],
        outbound: bool,
    ) -> Generator[bool]:
        if user_id != str(self._current_user.user_id):
            yield False
            return
        if self._lock_engine is None:
            raise RuntimeError("事实访问校验需要专用锁连接")
        if not outbound:
            # Candidate persistence checks versions inside its own basis write lock.
            with (
                Session(self._lock_engine) as session,
                transaction(session, self._current_user),
            ):
                fact_access_service.lock_fact_access(
                    session, self._current_user, shared=True
                )
                yield self._has_fact_access(session, run_id, fact_categories)
            return

        # Closing this unpooled connection releases both session locks.
        with self._lock_engine.connect() as connection:
            fact_access_service.lock_outbound_fact_access(
                connection, self._current_user
            )
            lock_outbound_workspace_basis(connection, self._current_user)
            connection.commit()
            with (
                Session(connection) as session,
                transaction(session, self._current_user),
            ):
                authorized = self._has_fact_access(session, run_id, fact_categories)
                if authorized:
                    try:
                        fact_service.assert_fact_versions(
                            session,
                            self._current_user.user_id,
                            self._expected_fact_entries,
                        )
                    except ApiError as exc:
                        raise _to_persistence_error(exc) from exc
            yield authorized

    def _has_fact_access(
        self, session: Session, run_id: str | None, fact_categories: tuple[str, ...]
    ) -> bool:
        return fact_access_service.has_valid_fact_access(
            session,
            self._current_user,
            run_id=run_id,
            standing_consent_id=self._standing_consent_id,
            fact_categories=fact_categories,
        )

    def get_workspace_version(self, matter_id: str) -> int:
        try:
            matter_uuid = UUID(matter_id)
        except ValueError:
            return 0
        with (
            self._session_factory() as session,
            workspace_transaction(session, self._current_user.workspace_id),
        ):
            updated_at = session.execute(
                select(matter.c.updated_at).where(
                    matter.c.id == matter_uuid,
                    matter.c.workspace_id == self._current_user.workspace_id,
                )
            ).scalar_one_or_none()
        if updated_at is None:
            return 0
        return int(updated_at.timestamp() * 1_000_000)

    def consume_candidate_and_write_tasks(
        self,
        user_id: str,
        matter_id: str,
        candidate_plan: CandidatePlan,
        expected_workspace_version: int,
        operation_id: str,
    ) -> list[WrittenTask]:
        raise RuntimeError("确认写入通过候选持久化端口完成")

    def record_execution(self, matter_id: str, record: ExecutionRecord) -> None:
        logger.info(
            "agent tool execution matter=%s tool=%s succeeded=%s",
            matter_id,
            record.tool_name,
            record.succeeded,
            extra={"agent_execution_record": record.model_dump(mode="json")},
        )


def _to_persistence_error(exc: ApiError) -> PersistenceApiError:
    return PersistenceApiError(
        exc.status_code,
        exc.message,
        error_code=exc.code,
        retryable=exc.status_code >= 500,
        details=exc.details,
    )
