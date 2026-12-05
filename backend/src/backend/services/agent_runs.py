"""Agent run lifecycle owned by the backend business service."""

from __future__ import annotations

import logging
import threading
from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import insert, select, text, update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from backend.agent import (
    AgentErrorCode,
    AgentOrchestrator,
    AgentRunResult,
    ModelInvocationError,
    PersistenceApiError,
    RunContext,
)
from backend.agent.backend_bridge import (
    BackendSourceReader,
    SqlCandidatePersistence,
    SqlWorkspaceBackend,
)
from backend.agent.discovering_source_reader import DiscoveringSourceReader
from backend.agent.orchestrator import _parse_written_tasks
from backend.agent.ports import ModelAdapterPort
from backend.agent.schemas import (
    AgentError,
    CandidatePlan,
    ExtractedRequirement,
    FactAccessContext,
    FactAccessMode,
    RequirementEvaluation,
    RunCheckpoint,
    RunStatus,
    SourceDocument,
)
from backend.clock import Clock
from backend.errors import ApiError
from backend.fact_types import OTHER, registered_fact_keys
from backend.identity import CurrentUser
from backend.runtime_config import RuntimeConfig
from backend.schemas import AgentRunCreate
from backend.services import decisions as decision_service
from backend.services import fact_access as fact_access_service
from backend.services import facts as fact_service
from backend.services.common import lock_workspace_basis, require_matter, transaction
from backend.services.sources import SourceReader, read_public_source
from backend.sources.discovery.service import DiscoveryService
from backend.tables import agent_run

logger = logging.getLogger(__name__)

_RUN_STATUS_KEYS: dict[RunStatus, str] = {
    RunStatus.RUNNING: "running",
    RunStatus.WAITING_USER: "waiting_user",
    RunStatus.WAITING_CONFIRMATION: "waiting_confirmation",
    RunStatus.COMPLETED: "completed",
    RunStatus.FAILED: "failed",
    RunStatus.CANCELLED: "cancelled",
    RunStatus.INTERRUPTED: "interrupted",
}
_RUN_STATUS_BY_KEY = {value: key for key, value in _RUN_STATUS_KEYS.items()}
_REPLAYABLE_STATUSES = ("waiting_user", "waiting_confirmation", "completed")
_PERSISTED_DETAIL_FIELDS = (
    "extracted_requirements",
    "evaluations",
    "gaps",
    "scope_summary",
    "candidate_plan",
    "persisted_requirement_ids",
    "persisted_plan_id",
)
_TERMINAL_STATUS_KEYS = frozenset({"completed", "failed", "cancelled", "interrupted"})
_ARTIFACT_CLEANUP_ATTEMPTS = 3
_ALREADY_FINAL_STATUSES = frozenset({404, 409})


class _UnavailableModelAdapter:
    """Fail runs explicitly when the model adapter is not available."""

    def extract_requirements(
        self,
        goal: str,
        sources: list[SourceDocument],
        *,
        fact_catalog: list[dict[str, Any]] | None = None,
    ) -> list[ExtractedRequirement]:
        raise ModelInvocationError(AgentErrorCode.MODEL_ERROR, "模型适配器不可用")

    def generate_candidate_plan(
        self,
        context: RunContext,
        sources: list[SourceDocument],
        evaluations: list[RequirementEvaluation],
    ) -> CandidatePlan:
        raise ModelInvocationError(AgentErrorCode.MODEL_ERROR, "模型适配器不可用")


class _UnavailableSourceReader:
    """Recovery-only source reader; decisions never fetch new sources."""

    def fetch_sources(
        self,
        urls: list[str],
        goal: str,
        *,
        scope_year: int | None = None,
    ) -> list[SourceDocument]:
        raise RuntimeError("恢复运行不重新读取来源")


class AgentRunService:
    """Create, read, decide, and cancel Agent runs with persisted checkpoints."""

    def __init__(
        self,
        config: RuntimeConfig,
        session_factory: sessionmaker[Session],
        lock_engine: Engine,
        clock: Clock,
        model_adapter: ModelAdapterPort | None,
        *,
        source_reader: SourceReader = read_public_source,
        source_discovery: DiscoveryService | None = None,
    ) -> None:
        self._config = config
        self._session_factory = session_factory
        self._lock_engine = lock_engine
        self._clock = clock
        self._model_adapter = model_adapter or _UnavailableModelAdapter()
        self._source_reader = source_reader
        self._source_discovery = source_discovery
        self._operations: dict[tuple[str, str, str], AgentRunResult] = {}
        self._lock = threading.Lock()

    def mark_interrupted_runs(self) -> None:
        """Mark runs left executing by a previous process as interrupted."""
        with self._session_factory() as session, session.begin():
            session.execute(text("SELECT core.mark_interrupted_agent_runs()"))

    def start(
        self,
        matter_id: UUID,
        body: AgentRunCreate,
        current_user: CurrentUser,
    ) -> AgentRunResult:
        operation_key = (
            (
                str(current_user.user_id),
                str(matter_id),
                body.operation_id,
            )
            if body.operation_id is not None
            else None
        )
        if operation_key is None:
            return self._start(matter_id, body, current_user, None)
        with self._operation_lock(operation_key):
            return self._start(matter_id, body, current_user, operation_key)

    def _start(
        self,
        matter_id: UUID,
        body: AgentRunCreate,
        current_user: CurrentUser,
        operation_key: tuple[str, str, str] | None,
    ) -> AgentRunResult:
        if operation_key is not None:
            with self._lock:
                cached = self._operations.get(operation_key)
            if cached is not None:
                row = self._load_run(cached.run_id, current_user)
                if row is not None and row["status"] in _REPLAYABLE_STATUSES:
                    return self._result_from_row(row)
                with self._lock:
                    self._operations.pop(operation_key, None)

        with (
            self._session_factory() as session,
            transaction(session, current_user),
        ):
            matter_row = require_matter(session, current_user, matter_id)
            replay_row = (
                session.execute(
                    select(agent_run)
                    .where(
                        agent_run.c.matter_id == matter_id,
                        agent_run.c.operation_id == body.operation_id,
                        agent_run.c.status.in_(_REPLAYABLE_STATUSES),
                    )
                    .order_by(agent_run.c.created_at.desc())
                    .limit(1)
                )
                .mappings()
                .first()
                if body.operation_id is not None
                else None
            )
        if replay_row is not None:
            result = self._result_from_row(replay_row)
            if operation_key is not None:
                with self._lock:
                    self._operations[operation_key] = result
            return result

        scope_year = (
            body.scope_year if body.scope_year is not None else matter_row["scope_year"]
        )
        if scope_year != matter_row["scope_year"]:
            raise ApiError(
                422,
                "scope_year_mismatch",
                "运行的适用年度与事项年度不一致",
                next_step="核对运行与事项的适用年度",
            )

        managed_fact_keys = sorted(
            set(body.confirmed_facts) & set(registered_fact_keys())
        )
        if managed_fact_keys:
            raise ApiError(
                422,
                "managed_fact_key",
                "已登记事实由个人事实档案提供",
                next_step="在个人事实档案中保存该事实后重新发起运行",
                details={"fact_keys": managed_fact_keys},
            )

        expected_fact_entries, agent_facts, catalog = self._load_fact_context(
            matter_id, current_user
        )
        run_id = f"run-{uuid4().hex[:12]}"
        fact_access_mode, standing_consent_id = self._create_run(
            run_id=run_id,
            matter_id=matter_id,
            operation_id=body.operation_id,
            fact_access_grant_id=body.fact_access_grant_id,
            expected_fact_access_mode=body.expected_fact_access_mode,
            current_user=current_user,
        )
        fact_access_grant_id = (
            str(body.fact_access_grant_id)
            if fact_access_mode == FactAccessMode.TEMPORARY
            else None
        )

        backend = SqlWorkspaceBackend(
            current_user,
            self._session_factory,
            lock_engine=self._lock_engine,
            expected_fact_entries=expected_fact_entries,
            standing_consent_id=standing_consent_id,
        )
        run_facts = {
            key: value
            for key, value in body.confirmed_facts.items()
            if key not in agent_facts
        }
        confirmed_facts = {**run_facts, **agent_facts}
        fact_access = FactAccessContext(
            mode=fact_access_mode,
            grant_id=fact_access_grant_id,
            catalog=(
                _catalog_with_run_facts(catalog, run_facts)
                if fact_access_mode != FactAccessMode.NONE
                else []
            ),
            values=agent_facts if fact_access_mode != FactAccessMode.NONE else {},
            run_facts=run_facts if fact_access_mode != FactAccessMode.NONE else {},
        )

        backend_source_reader = BackendSourceReader(
            current_user,
            self._session_factory,
            self._clock,
            matter_id=matter_id,
            publisher=body.publisher,
            scope=body.scope,
            scope_year=scope_year,
            reader=self._source_reader,
        )
        discovering_reader: DiscoveringSourceReader | None = None
        if body.auto_discover and self._source_discovery is not None:
            discovering_reader = DiscoveringSourceReader(
                backend_source_reader,
                self._source_discovery,
                current_user,
                matter_row,
                keywords=body.discovery_keywords,
                run_id=run_id,
            )
        source_reader = discovering_reader or backend_source_reader
        settings = self._config.current()
        orchestrator = AgentOrchestrator(
            source_reader=source_reader,
            model_adapter=self._model_adapter,
            backend=backend,
            timezone=ZoneInfo(settings.timezone),
            persistence=SqlCandidatePersistence(
                current_user,
                settings,
                self._session_factory,
                self._clock,
                expected_fact_entries=expected_fact_entries,
            ),
            clock=self._clock.now,
            is_cancelled=lambda: self._run_stopped(run_id, current_user),
        )
        context = RunContext(
            user_id=str(current_user.user_id),
            matter_id=str(matter_id),
            goal=body.goal or str(matter_row["goal"]),
            workspace_version=backend.get_workspace_version(str(matter_id)),
            source_urls=[str(url) for url in body.source_urls],
            confirmed_facts=confirmed_facts,
            fact_access=fact_access,
            scope_year=scope_year,
            scope_attrs=dict(matter_row["scope_attrs"] or {}),
            operation_id=body.operation_id,
        )
        try:
            result = orchestrator.start_run(context, run_id=run_id)
        except Exception:
            self._mark_interrupted(run_id, current_user)
            raise
        if discovering_reader is not None and discovering_reader.gap is not None:
            result = result.model_copy(
                update={"gaps": [*result.gaps, discovering_reader.gap]}
            )
        result = result.model_copy(
            update={
                "fact_access_mode": fact_access_mode,
                "fact_access_grant_id": fact_access_grant_id,
            }
        )
        saved = self._save_result(
            run_id=run_id,
            result=result,
            matter_id=str(matter_id),
            user_id=str(current_user.user_id),
            workspace_version=context.workspace_version,
            current_user=current_user,
            discard_if_terminal=True,
        )
        if saved.status in (RunStatus.CANCELLED, RunStatus.INTERRUPTED):
            self._discard_run_artifacts(
                matter_id=str(matter_id),
                plan_id=result.persisted_plan_id,
                requirement_ids=result.persisted_requirement_ids,
                current_user=current_user,
            )
        if operation_key is not None:
            with self._lock:
                self._operations[operation_key] = saved
        return saved

    def get(self, run_id: str, current_user: CurrentUser) -> AgentRunResult:
        row = self._load_run(run_id, current_user)
        if row is None:
            raise _run_not_found()
        return self._result_from_row(row)

    def confirm(
        self,
        run_id: str,
        current_user: CurrentUser,
        *,
        candidate_version: int,
        operation_id: str,
        plan_id: str | None = None,
    ) -> AgentRunResult:
        with self._run_lock(run_id):
            return self._confirm_locked(
                run_id,
                current_user,
                candidate_version=candidate_version,
                operation_id=operation_id,
                plan_id=plan_id,
            )

    def _confirm_locked(
        self,
        run_id: str,
        current_user: CurrentUser,
        *,
        candidate_version: int,
        operation_id: str,
        plan_id: str | None = None,
    ) -> AgentRunResult:
        row = self._require_run(run_id, current_user)
        checkpoint = self._checkpoint_from_row(row)
        target_plan_id = plan_id or (
            checkpoint.persisted_plan_id if checkpoint is not None else None
        )

        if checkpoint is not None:
            if checkpoint.status == RunStatus.COMPLETED:
                return self._result_from_checkpoint(checkpoint)
            if checkpoint.status != RunStatus.WAITING_CONFIRMATION:
                err = AgentError(
                    code=AgentErrorCode.VALIDATION_FAILED,
                    message=(
                        f"当前运行状态为 {checkpoint.status.value}，无法执行确认写入"
                    ),
                )
                return self._result_from_checkpoint(checkpoint, error=err)
            if (
                checkpoint.candidate_plan is not None
                and checkpoint.candidate_plan.candidate_version != candidate_version
            ):
                err = AgentError(
                    code=AgentErrorCode.VERSION_CONFLICT,
                    message=(
                        "候选版本已失效："
                        f"期望 {checkpoint.candidate_plan.candidate_version}，"
                        f"收到 {candidate_version}"
                    ),
                )
                return self._result_from_checkpoint(checkpoint, error=err)

        if row["status"] == "interrupted" or target_plan_id is None:
            return self._interrupted_result(row)

        orchestrator = self._runtime_orchestrator(current_user)
        matter_id = str(row["matter_id"])
        user_id = str(row["user_id"])
        workspace_version = SqlWorkspaceBackend(
            current_user, self._session_factory
        ).get_workspace_version(matter_id)
        result = orchestrator.confirm_plan(
            run_id,
            candidate_version=candidate_version,
            operation_id=operation_id,
            plan_id=target_plan_id,
            user_id=user_id,
            matter_id=matter_id,
            workspace_version=workspace_version,
        )
        result = _with_checkpoint_fact_access(result, checkpoint)
        return self._save_result(
            run_id=run_id,
            result=result,
            matter_id=matter_id,
            user_id=user_id,
            workspace_version=workspace_version,
            current_user=current_user,
        )

    def confirm_candidate_plan(
        self,
        plan_id: UUID,
        current_user: CurrentUser,
        *,
        operation_id: UUID,
        now: datetime,
        reviewed_with_followups: bool = False,
    ) -> decision_service.DecisionResult:
        """Confirm a candidate plan, serialized with the owning run's cancellation."""
        run_id = self._run_for_plan(plan_id, current_user)
        if run_id is None:
            return self._decide_candidate_plan(
                plan_id,
                current_user,
                operation_id=operation_id,
                now=now,
                reviewed_with_followups=reviewed_with_followups,
            )
        with self._run_lock(run_id):
            row = self._require_run(run_id, current_user)
            checkpoint = self._checkpoint_from_row(row)
            if row["status"] == "cancelled" or (
                checkpoint is not None and checkpoint.status == RunStatus.CANCELLED
            ):
                self._discard_run_artifacts(
                    matter_id=str(row["matter_id"]),
                    plan_id=str(plan_id),
                    requirement_ids=(
                        checkpoint.persisted_requirement_ids
                        if checkpoint is not None
                        else None
                    ),
                    current_user=current_user,
                )
            result = self._decide_candidate_plan(
                plan_id,
                current_user,
                operation_id=operation_id,
                now=now,
                reviewed_with_followups=reviewed_with_followups,
            )
            self._mark_run_completed(
                run_id,
                row,
                checkpoint,
                result,
                current_user,
            )
            return result

    def _run_for_plan(self, plan_id: UUID, current_user: CurrentUser) -> str | None:
        with (
            self._session_factory() as session,
            transaction(session, current_user),
        ):
            return session.execute(
                select(agent_run.c.run_id)
                .where(
                    agent_run.c.user_id == current_user.user_id,
                    agent_run.c.checkpoint.isnot(None),
                    agent_run.c.checkpoint["persisted_plan_id"].astext == str(plan_id),
                )
                .order_by(agent_run.c.updated_at.desc())
                .limit(1)
            ).scalar_one_or_none()

    def _decide_candidate_plan(
        self,
        plan_id: UUID,
        current_user: CurrentUser,
        *,
        operation_id: UUID,
        now: datetime,
        reviewed_with_followups: bool,
    ) -> decision_service.DecisionResult:
        with self._session_factory() as session:
            return decision_service.decide_plan(
                session,
                current_user,
                self._config.current(),
                plan_id,
                decision="confirmed",
                operation_id=operation_id,
                now=now,
                reviewed_with_followups=reviewed_with_followups,
            )

    def _mark_run_completed(
        self,
        run_id: str,
        row: dict[str, Any],
        checkpoint: RunCheckpoint | None,
        decision: decision_service.DecisionResult,
        current_user: CurrentUser,
    ) -> None:
        if checkpoint is None or checkpoint.status == RunStatus.COMPLETED:
            return
        checkpoint.status = RunStatus.COMPLETED
        checkpoint.error = None
        checkpoint.written_tasks = _parse_written_tasks(
            {"tasks": decision.tasks}, checkpoint.matter_id
        )
        self._save_result(
            run_id=run_id,
            result=self._result_from_checkpoint(checkpoint),
            matter_id=str(row["matter_id"]),
            user_id=str(row["user_id"]),
            workspace_version=checkpoint.workspace_version,
            current_user=current_user,
        )

    def reject(
        self,
        run_id: str,
        current_user: CurrentUser,
        *,
        operation_id: str,
    ) -> AgentRunResult:
        with self._run_lock(run_id):
            return self._reject_locked(
                run_id,
                current_user,
                operation_id=operation_id,
            )

    def _reject_locked(
        self,
        run_id: str,
        current_user: CurrentUser,
        *,
        operation_id: str,
    ) -> AgentRunResult:
        row = self._require_run(run_id, current_user)
        checkpoint = self._checkpoint_from_row(row)
        target_plan_id = (
            checkpoint.persisted_plan_id if checkpoint is not None else None
        )

        if checkpoint is not None:
            if checkpoint.status == RunStatus.COMPLETED:
                err = AgentError(
                    code=AgentErrorCode.VALIDATION_FAILED,
                    message="候选计划已确认并生成正式任务，不能拒绝",
                )
                return self._result_from_checkpoint(checkpoint, error=err)
            if checkpoint.status == RunStatus.CANCELLED:
                return self._result_from_checkpoint(checkpoint)
            if checkpoint.status != RunStatus.WAITING_CONFIRMATION:
                err = AgentError(
                    code=AgentErrorCode.VALIDATION_FAILED,
                    message=(
                        f"当前运行状态为 {checkpoint.status.value}，无法执行拒绝操作"
                    ),
                )
                return self._result_from_checkpoint(checkpoint, error=err)

        if row["status"] == "interrupted" or target_plan_id is None:
            return self._interrupted_result(row)

        orchestrator = self._runtime_orchestrator(current_user)
        matter_id = str(row["matter_id"])
        user_id = str(row["user_id"])
        workspace_version = SqlWorkspaceBackend(
            current_user, self._session_factory
        ).get_workspace_version(matter_id)
        result = orchestrator.reject_plan(
            run_id,
            operation_id=operation_id,
            plan_id=target_plan_id,
            user_id=user_id,
            matter_id=matter_id,
            workspace_version=workspace_version,
        )
        result = _with_checkpoint_fact_access(result, checkpoint)
        return self._save_result(
            run_id=run_id,
            result=result,
            matter_id=matter_id,
            user_id=user_id,
            workspace_version=workspace_version,
            current_user=current_user,
        )

    def cancel(self, run_id: str, current_user: CurrentUser) -> AgentRunResult:
        with self._run_lock(run_id):
            return self._cancel_locked(run_id, current_user)

    def _cancel_locked(self, run_id: str, current_user: CurrentUser) -> AgentRunResult:
        with (
            self._session_factory() as session,
            transaction(session, current_user),
        ):
            row = (
                session.execute(
                    select(agent_run)
                    .where(
                        agent_run.c.run_id == run_id,
                        agent_run.c.user_id == current_user.user_id,
                    )
                    .with_for_update()
                )
                .mappings()
                .first()
            )
            if row is None:
                raise _run_not_found()
            row = dict(row)
            checkpoint = self._checkpoint_from_row(row)
            if checkpoint is not None:
                if checkpoint.status == RunStatus.CANCELLED:
                    self._discard_run_artifacts(
                        matter_id=str(row["matter_id"]),
                        plan_id=checkpoint.persisted_plan_id,
                        requirement_ids=checkpoint.persisted_requirement_ids,
                        current_user=current_user,
                    )
                    return self._result_from_checkpoint(checkpoint)
                if checkpoint.status in (
                    RunStatus.COMPLETED,
                    RunStatus.FAILED,
                    RunStatus.INTERRUPTED,
                ):
                    return self._result_from_checkpoint(checkpoint)
                checkpoint.status = RunStatus.CANCELLED
                checkpoint.error = AgentError(
                    code=AgentErrorCode.CANCELLED, message="运行已被用户取消"
                )
                result = self._result_from_checkpoint(checkpoint)
                workspace_version = checkpoint.workspace_version
            elif row["status"] in _TERMINAL_STATUS_KEYS:
                return self._result_from_row(row)
            else:
                result = AgentRunResult(
                    run_id=run_id,
                    status=RunStatus.CANCELLED,
                    error=AgentError(
                        code=AgentErrorCode.CANCELLED, message="运行已被用户取消"
                    ),
                )
                workspace_version = 0
            self._discard_run_artifacts(
                matter_id=str(row["matter_id"]),
                plan_id=result.persisted_plan_id,
                requirement_ids=result.persisted_requirement_ids,
                current_user=current_user,
            )
            session.execute(
                update(agent_run)
                .where(
                    agent_run.c.run_id == run_id,
                    agent_run.c.user_id == current_user.user_id,
                )
                .values(
                    status="cancelled",
                    checkpoint=self._checkpoint_payload(
                        result=result,
                        matter_id=str(row["matter_id"]),
                        user_id=str(row["user_id"]),
                        workspace_version=workspace_version,
                    ),
                    updated_at=self._clock.now(),
                )
            )
            return result

    def _runtime_orchestrator(self, current_user: CurrentUser) -> AgentOrchestrator:
        """Build the orchestrator used to decide a pending run.

        Deadline and source-availability checks use the configuration in effect
        for this request, matching the direct candidate-plan decision endpoint.
        """
        settings = self._config.current()
        backend = SqlWorkspaceBackend(current_user, self._session_factory)
        return AgentOrchestrator(
            source_reader=_UnavailableSourceReader(),
            model_adapter=self._model_adapter,
            backend=backend,
            timezone=ZoneInfo(settings.timezone),
            persistence=SqlCandidatePersistence(
                current_user,
                settings,
                self._session_factory,
                self._clock,
            ),
            clock=self._clock.now,
        )

    def _load_fact_context(
        self, matter_id: UUID, current_user: CurrentUser
    ) -> tuple[list[dict[str, Any]], dict[str, Any], list[dict[str, Any]]]:
        with (
            self._session_factory() as session,
            transaction(session, current_user),
        ):
            lock_workspace_basis(session, current_user, shared=True)
            require_matter(session, current_user, matter_id)
            relevant = fact_service.relevant_fact_keys(session, matter_id)
            catalog = fact_service.fact_catalog(session, current_user.user_id)
            fact_keys = (
                set(relevant)
                | set(registered_fact_keys())
                | {entry["fact_key"] for entry in catalog}
            )
            entries = fact_service.expected_fact_entries(session, current_user.user_id)
            values = fact_service.agent_fact_values(
                session, current_user.user_id, fact_keys
            )
        return entries, values, catalog

    def _create_run(
        self,
        *,
        run_id: str,
        matter_id: UUID,
        operation_id: str | None,
        fact_access_grant_id: UUID | None,
        current_user: CurrentUser,
        expected_fact_access_mode: str | None = None,
    ) -> tuple[FactAccessMode, UUID | None]:
        with (
            self._session_factory() as session,
            transaction(session, current_user),
        ):
            fact_access_service.lock_fact_access(session, current_user, shared=True)
            now = self._clock.now()
            standing = fact_access_service.active_consent(session, current_user)
            if standing is not None:
                mode = FactAccessMode.STANDING
            elif fact_access_grant_id is not None:
                mode = FactAccessMode.TEMPORARY
            else:
                mode = FactAccessMode.NONE
            if (
                expected_fact_access_mode is not None
                and expected_fact_access_mode != mode
            ):
                raise ApiError(
                    409,
                    "fact_access_mode_changed",
                    "事实访问授权状态已变化，未创建新运行",
                    next_step="重新读取授权状态，核对后再试",
                )
            if mode == FactAccessMode.TEMPORARY and fact_access_grant_id is not None:
                fact_access_service.consume_grant(
                    session,
                    current_user,
                    fact_access_grant_id,
                    operation_type="agent_run",
                    operation_ref=matter_id,
                    run_id=run_id,
                    now=now,
                )
            session.execute(
                insert(agent_run).values(
                    run_id=run_id,
                    matter_id=matter_id,
                    user_id=current_user.user_id,
                    status="running",
                    operation_id=operation_id,
                    checkpoint=None,
                    created_at=now,
                    updated_at=now,
                )
            )
            return mode, standing["id"] if standing is not None else None

    def _load_run(
        self, run_id: str, current_user: CurrentUser
    ) -> dict[str, Any] | None:
        with (
            self._session_factory() as session,
            transaction(session, current_user),
        ):
            row = (
                session.execute(
                    select(agent_run).where(
                        agent_run.c.run_id == run_id,
                        agent_run.c.user_id == current_user.user_id,
                    )
                )
                .mappings()
                .first()
            )
        return dict(row) if row is not None else None

    def _require_run(self, run_id: str, current_user: CurrentUser) -> dict[str, Any]:
        row = self._load_run(run_id, current_user)
        if row is None:
            raise _run_not_found()
        return row

    def _checkpoint_from_row(self, row: dict[str, Any]) -> RunCheckpoint | None:
        payload = row.get("checkpoint")
        if not isinstance(payload, dict):
            return None
        return RunCheckpoint.model_validate(payload)

    @contextmanager
    def _operation_lock(self, operation_key: tuple[str, str, str]) -> Generator[None]:
        """Serialize starts sharing one operation key across processes."""
        key = "offerpilot:agent_run_op:" + ":".join(operation_key)
        with self._lock_engine.connect() as connection:
            connection.execute(
                text("SELECT pg_advisory_lock(hashtextextended(:key, 0))"),
                {"key": key},
            )
            connection.commit()
            try:
                yield
            finally:
                connection.execute(
                    text("SELECT pg_advisory_unlock(hashtextextended(:key, 0))"),
                    {"key": key},
                )
                connection.commit()

    @contextmanager
    def _run_lock(self, run_id: str) -> Generator[None]:
        """Serialize decisions and cancellation for one run across processes."""
        key = f"offerpilot:agent_run:{run_id}"
        with self._session_factory() as session:
            session.execute(
                text("SELECT pg_advisory_lock(hashtextextended(:key, 0))"),
                {"key": key},
            )
            try:
                yield
            finally:
                session.execute(
                    text("SELECT pg_advisory_unlock(hashtextextended(:key, 0))"),
                    {"key": key},
                )
                session.commit()

    def _checkpoint_payload(
        self,
        *,
        result: AgentRunResult,
        matter_id: str,
        user_id: str,
        workspace_version: int,
    ) -> dict[str, Any]:
        checkpoint = RunCheckpoint(
            run_id=result.run_id,
            user_id=user_id,
            matter_id=matter_id,
            workspace_version=workspace_version,
            **result.model_dump(exclude={"run_id"}),
        )
        return checkpoint.model_dump(mode="json", exclude={"sources"})

    def _save_result(
        self,
        *,
        run_id: str,
        result: AgentRunResult,
        matter_id: str,
        user_id: str,
        workspace_version: int,
        current_user: CurrentUser,
        discard_if_terminal: bool = False,
    ) -> AgentRunResult:
        payload = self._checkpoint_payload(
            result=result,
            matter_id=matter_id,
            user_id=user_id,
            workspace_version=workspace_version,
        )
        with (
            self._session_factory() as session,
            transaction(session, current_user),
        ):
            existing_row = (
                session.execute(
                    select(agent_run)
                    .where(
                        agent_run.c.run_id == run_id,
                        agent_run.c.user_id == current_user.user_id,
                    )
                    .with_for_update()
                )
                .mappings()
                .first()
            )
            if (
                discard_if_terminal
                and existing_row is not None
                and existing_row["status"] in _TERMINAL_STATUS_KEYS
            ):
                return self._result_from_row(dict(existing_row))
            existing = existing_row["checkpoint"] if existing_row is not None else None
            if isinstance(existing, dict):
                for field in _PERSISTED_DETAIL_FIELDS:
                    if not payload.get(field) and existing.get(field):
                        payload[field] = existing[field]
            merged = RunCheckpoint.model_validate(payload)
            session.execute(
                update(agent_run)
                .where(
                    agent_run.c.run_id == run_id,
                    agent_run.c.user_id == current_user.user_id,
                )
                .values(
                    status=_RUN_STATUS_KEYS[merged.status],
                    checkpoint=payload,
                    updated_at=self._clock.now(),
                )
            )
        return self._result_from_checkpoint(merged)

    def _mark_interrupted(self, run_id: str, current_user: CurrentUser) -> None:
        with (
            self._session_factory() as session,
            transaction(session, current_user),
        ):
            session.execute(
                update(agent_run)
                .where(
                    agent_run.c.run_id == run_id,
                    agent_run.c.user_id == current_user.user_id,
                    agent_run.c.status == "running",
                )
                .values(status="interrupted", updated_at=self._clock.now())
            )

    def _run_stopped(self, run_id: str, current_user: CurrentUser) -> bool:
        with (
            self._session_factory() as session,
            transaction(session, current_user),
        ):
            status = session.execute(
                select(agent_run.c.status).where(
                    agent_run.c.run_id == run_id,
                    agent_run.c.user_id == current_user.user_id,
                )
            ).scalar_one_or_none()
        return status in _TERMINAL_STATUS_KEYS

    def _discard_run_artifacts(
        self,
        *,
        matter_id: str,
        plan_id: str | None,
        requirement_ids: list[str] | None,
        current_user: CurrentUser,
    ) -> None:
        persistence = SqlCandidatePersistence(
            current_user,
            self._config.current(),
            self._session_factory,
            self._clock,
        )
        if plan_id is not None and not self._reject_plan_for_cleanup(
            persistence, plan_id
        ):
            return
        self._reject_requirements_for_cleanup(
            persistence,
            matter_id,
            requirement_ids or [],
        )

    def _reject_plan_for_cleanup(
        self, persistence: SqlCandidatePersistence, plan_id: str
    ) -> bool:
        last_error: PersistenceApiError | None = None
        for _ in range(_ARTIFACT_CLEANUP_ATTEMPTS):
            try:
                persistence.reject_candidate_plan(plan_id, operation_id=str(uuid4()))
                return True
            except PersistenceApiError as exc:
                last_error = exc
                if exc.status_code in _ALREADY_FINAL_STATUSES:
                    return self._requirements_follow_plan(persistence, plan_id)
                if not exc.retryable:
                    raise
                logger.warning("候选计划撤销失败，重试 plan=%s: %s", plan_id, exc)
        assert last_error is not None
        raise last_error

    def _requirements_follow_plan(
        self, persistence: SqlCandidatePersistence, plan_id: str
    ) -> bool:
        try:
            plan = persistence.get_candidate_plan(plan_id)
        except PersistenceApiError as exc:
            if exc.retryable:
                raise
            return False
        return plan.get("status") == "rejected"

    def _reject_requirements_for_cleanup(
        self,
        persistence: SqlCandidatePersistence,
        matter_id: str,
        requirement_ids: list[str],
    ) -> None:
        if not requirement_ids:
            return
        last_error: PersistenceApiError | None = None
        for _ in range(_ARTIFACT_CLEANUP_ATTEMPTS):
            try:
                persistence.reject_requirements(matter_id, requirement_ids)
                return
            except PersistenceApiError as exc:
                last_error = exc
                if exc.status_code == 404:
                    return
                if not exc.retryable:
                    raise
                logger.warning("候选要求撤销失败，重试 matter=%s: %s", matter_id, exc)
        assert last_error is not None
        raise last_error

    def _result_from_row(self, row: dict[str, Any]) -> AgentRunResult:
        checkpoint = self._checkpoint_from_row(row)
        if checkpoint is not None:
            return self._result_from_checkpoint(checkpoint)
        status = _RUN_STATUS_BY_KEY.get(str(row["status"]), RunStatus.FAILED)
        if status == RunStatus.INTERRUPTED:
            return self._interrupted_result(row)
        return AgentRunResult(run_id=str(row["run_id"]), status=status)

    def _interrupted_result(self, row: dict[str, Any]) -> AgentRunResult:
        checkpoint = RunCheckpoint(
            run_id=str(row["run_id"]),
            user_id=str(row["user_id"]),
            matter_id=str(row["matter_id"]),
            workspace_version=0,
            status=RunStatus.INTERRUPTED,
            error=AgentError(
                code=AgentErrorCode.RUN_INTERRUPTED,
                message=(
                    "Agent 运行在服务重启时中断，未完成的步骤不会继续；请重新发起运行。"
                ),
                details={"retryable": True},
            ),
        )
        return self._result_from_checkpoint(checkpoint)

    def _result_from_checkpoint(
        self,
        checkpoint: RunCheckpoint,
        *,
        error: AgentError | None = None,
    ) -> AgentRunResult:
        return AgentRunResult(
            run_id=checkpoint.run_id,
            status=checkpoint.status,
            extracted_requirements=checkpoint.extracted_requirements,
            evaluations=checkpoint.evaluations,
            gaps=checkpoint.gaps,
            scope_summary=checkpoint.scope_summary,
            candidate_plan=checkpoint.candidate_plan,
            persisted_requirement_ids=checkpoint.persisted_requirement_ids,
            persisted_plan_id=checkpoint.persisted_plan_id,
            written_tasks=checkpoint.written_tasks,
            error=error if error is not None else checkpoint.error,
            execution_records=checkpoint.execution_records,
            fact_access_mode=checkpoint.fact_access_mode,
            fact_access_grant_id=checkpoint.fact_access_grant_id,
        )


def _catalog_with_run_facts(
    catalog: list[dict[str, Any]],
    run_facts: dict[str, Any],
) -> list[dict[str, Any]]:
    entries = list(catalog)
    known = {entry["fact_key"] for entry in entries}
    for key, value in run_facts.items():
        if key in known:
            continue
        entries.append(
            {
                "category": OTHER,
                "fact_key": key,
                "title": None,
                "value_type": _fact_value_type(value),
            }
        )
    return entries


def _fact_value_type(value: Any) -> str:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    return "text"


def _with_checkpoint_fact_access(
    result: AgentRunResult, checkpoint: RunCheckpoint | None
) -> AgentRunResult:
    if checkpoint is None:
        return result
    return result.model_copy(
        update={
            "fact_access_mode": checkpoint.fact_access_mode,
            "fact_access_grant_id": checkpoint.fact_access_grant_id,
        }
    )


def _run_not_found() -> ApiError:
    return ApiError(
        404,
        "agent_run_not_found",
        "未找到 Agent 运行",
        next_step="核对运行标识，或通过候选计划接口继续处理已持久化候选",
    )
