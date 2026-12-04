"""Explicit tool catalog for the Pilot assistant.

Every tool is declared here with its argument schema, read/write mode, and the
service function it delegates to. The model can only select these names; user
identity and workspace boundaries are supplied by the server, never by the model.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from backend.clock import Clock
from backend.config import Settings
from backend.errors import ApiError
from backend.identity import CurrentUser
from backend.jobs.queue import enqueue_discovery
from backend.materials import MaterialDrafterPort, MaterialExportStorage
from backend.runtime_config import RuntimeConfig
from backend.schemas import (
    AgentRunCreate,
    FactWriteRequest,
    ManualMaterialBlock,
    ManualMaterialVersionCreate,
    MaterialBlockUpdate,
    MaterialCreate,
    MaterialFinalizeRequest,
    MaterialVersionCreate,
    MatterCreate,
    SourceDiscoveryCreate,
    SourceReadRequest,
    TaskStatusUpdate,
)
from backend.services import decisions as decision_service
from backend.services import fact_access as fact_access_service
from backend.services import facts as fact_service
from backend.services import materials as material_service
from backend.services import matters as matter_service
from backend.services import plans as plan_service
from backend.services import sources as source_service
from backend.services import tasks as task_service
from backend.services.agent_runs import AgentRunService
from backend.services.common import transaction
from backend.services.sources import SourceReader
from backend.sources.discovery.service import DiscoveryService


class ToolArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


@dataclass(frozen=True)
class ToolContext:
    session_factory: sessionmaker[Session]
    lock_engine: Engine
    user: CurrentUser
    clock: Clock
    runtime_config: RuntimeConfig
    agent_runs: AgentRunService
    material_drafter: MaterialDrafterPort
    material_export_storage: MaterialExportStorage
    source_reader: SourceReader
    discovery: DiscoveryService

    @property
    def settings(self) -> Settings:
        return self.runtime_config.current()

    @property
    def now(self):
        return self.clock.now()

    @property
    def timezone(self) -> ZoneInfo:
        return ZoneInfo(self.settings.timezone)


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    args_model: type[BaseModel]
    mode: Literal["read", "write"]
    handler: Callable[[ToolContext, Any, UUID | None], Any]
    summarize: Callable[[Any], str]
    fact_access: bool = False


_TOOLS: dict[str, ToolSpec] = {}


def register(spec: ToolSpec) -> None:
    _TOOLS[spec.name] = spec


def get_tool(name: str) -> ToolSpec | None:
    return _TOOLS.get(name)


def tool_specs() -> tuple[ToolSpec, ...]:
    return tuple(_TOOLS.values())


def tool_schemas() -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": spec.name,
                "description": spec.description,
                "parameters": spec.args_model.model_json_schema(),
            },
        }
        for spec in _TOOLS.values()
    ]


def require_fact_access(ctx: ToolContext) -> None:
    with ctx.session_factory() as session, transaction(session, ctx.user):
        if fact_access_service.active_consent(session, ctx.user) is None:
            raise ApiError(
                403,
                "fact_access_required",
                "尚未开启个人事实访问授权，助手不能读取个人事实",
                next_step="在设置中开启个人事实访问后重新提问",
            )


# ---------------------------------------------------------------------------
# Read tools
# ---------------------------------------------------------------------------


class ListMattersArgs(ToolArgs):
    pass


def _list_matters(ctx: ToolContext, _args: BaseModel, _op: UUID | None) -> Any:
    with ctx.session_factory() as session:
        return {"matters": matter_service.list_matters(session, ctx.user)}


class GetMatterArgs(ToolArgs):
    matter_id: UUID


def _get_matter(ctx: ToolContext, args: BaseModel, _op: UUID | None) -> Any:
    typed = GetMatterArgs.model_validate(args)
    with ctx.session_factory() as session:
        return {"matter": matter_service.get_matter(session, ctx.user, typed.matter_id)}


class ListTasksArgs(ToolArgs):
    matter_id: UUID


def _list_tasks(ctx: ToolContext, args: BaseModel, _op: UUID | None) -> Any:
    typed = ListTasksArgs.model_validate(args)
    with ctx.session_factory() as session:
        return task_service.list_tasks(session, ctx.user, typed.matter_id)


class ListSourcesArgs(ToolArgs):
    matter_id: UUID


def _list_sources(ctx: ToolContext, args: BaseModel, _op: UUID | None) -> Any:
    typed = ListSourcesArgs.model_validate(args)
    with ctx.session_factory() as session:
        return source_service.list_matter_sources(session, ctx.user, typed.matter_id)


class ListPlansArgs(ToolArgs):
    matter_id: UUID


def _list_plans(ctx: ToolContext, args: BaseModel, _op: UUID | None) -> Any:
    typed = ListPlansArgs.model_validate(args)
    with ctx.session_factory() as session:
        return plan_service.list_plans(session, ctx.user, typed.matter_id)


class GetPlanArgs(ToolArgs):
    plan_id: UUID


def _get_plan(ctx: ToolContext, args: BaseModel, _op: UUID | None) -> Any:
    typed = GetPlanArgs.model_validate(args)
    with ctx.session_factory() as session:
        return {"plan": plan_service.get_plan(session, ctx.user, typed.plan_id)}


class ListMaterialsArgs(ToolArgs):
    matter_id: UUID


def _list_materials(ctx: ToolContext, args: BaseModel, _op: UUID | None) -> Any:
    typed = ListMaterialsArgs.model_validate(args)
    with ctx.session_factory() as session:
        return {
            "materials": material_service.list_materials(
                session, ctx.user, typed.matter_id
            )
        }


class GetMaterialArgs(ToolArgs):
    material_id: UUID


def _get_material(ctx: ToolContext, args: BaseModel, _op: UUID | None) -> Any:
    typed = GetMaterialArgs.model_validate(args)
    with ctx.session_factory() as session:
        return {
            "material": material_service.get_material(
                session, ctx.user, typed.material_id
            )
        }


class GetMaterialVersionArgs(ToolArgs):
    version_id: UUID
    block_id: UUID | None = None


def _get_material_version(ctx: ToolContext, args: BaseModel, _op: UUID | None) -> Any:
    typed = GetMaterialVersionArgs.model_validate(args)
    require_fact_access(ctx)
    with ctx.session_factory() as session:
        result = material_service.get_version(session, ctx.user, typed.version_id)
    if typed.block_id is None:
        return result
    content = result.get("content")
    if isinstance(content, dict) and isinstance(content.get("blocks"), list):
        filtered = [
            block
            for block in content["blocks"]
            if isinstance(block, dict)
            and str(block.get("block_id") or block.get("id")) == str(typed.block_id)
        ]
        return {**result, "content": {**content, "blocks": filtered}}
    return result


class ListFactsArgs(ToolArgs):
    category: str | None = None


def _list_facts(ctx: ToolContext, args: BaseModel, _op: UUID | None) -> Any:
    typed = ListFactsArgs.model_validate(args)
    require_fact_access(ctx)
    with ctx.session_factory() as session:
        return fact_service.list_facts(session, ctx.user, typed.category)


class GetFactArgs(ToolArgs):
    fact_id: UUID


def _get_fact(ctx: ToolContext, args: BaseModel, _op: UUID | None) -> Any:
    typed = GetFactArgs.model_validate(args)
    require_fact_access(ctx)
    with ctx.session_factory() as session:
        return fact_service.get_fact(session, ctx.user, typed.fact_id)


class GetAgentRunArgs(ToolArgs):
    run_id: str = Field(min_length=1, max_length=200)


def _get_agent_run(ctx: ToolContext, args: BaseModel, _op: UUID | None) -> Any:
    typed = GetAgentRunArgs.model_validate(args)
    return {"run": ctx.agent_runs.get(typed.run_id, ctx.user).model_dump(mode="json")}


class ListSourceDiscoveriesArgs(ToolArgs):
    matter_id: UUID


def _list_source_discoveries(
    ctx: ToolContext, args: BaseModel, _op: UUID | None
) -> Any:
    typed = ListSourceDiscoveriesArgs.model_validate(args)
    return {"runs": ctx.discovery.list_runs(typed.matter_id, ctx.user)}


class GetSourceDiscoveryArgs(ToolArgs):
    matter_id: UUID
    run_id: UUID


def _get_source_discovery(ctx: ToolContext, args: BaseModel, _op: UUID | None) -> Any:
    typed = GetSourceDiscoveryArgs.model_validate(args)
    run, items = ctx.discovery.detail(typed.run_id, ctx.user, matter_id=typed.matter_id)
    return {"run": {**run, "items": items}}


class GetFactAccessArgs(ToolArgs):
    pass


def _get_fact_access(ctx: ToolContext, _args: BaseModel, _op: UUID | None) -> Any:
    with ctx.session_factory() as session:
        return fact_access_service.get_state(session, ctx.user, ctx.settings)


# ---------------------------------------------------------------------------
# Write tools
# ---------------------------------------------------------------------------


class CreateMatterArgs(ToolArgs):
    goal: str = Field(min_length=1, max_length=200)
    type_code: str = Field(default="pre_recommend", min_length=2, max_length=32)
    scope_year: int = Field(ge=2020, le=2100)
    scope_attrs: dict[str, Any] = Field(default_factory=dict)


def _create_matter(ctx: ToolContext, args: BaseModel, _op: UUID | None) -> Any:
    typed = CreateMatterArgs.model_validate(args)
    body = MatterCreate(
        goal=typed.goal,
        type_code=typed.type_code,
        scope_year=typed.scope_year,
        scope_attrs=typed.scope_attrs,
    )
    with ctx.session_factory() as session:
        matter, run_id = matter_service.create_matter(
            session, ctx.user, body, now=ctx.now, discovery=ctx.discovery
        )
    if run_id is not None:
        try:
            enqueue_discovery(
                run_id,
                ctx.user.user_id,
                ctx.user.workspace_id,
                redis_url=ctx.settings.redis_url,
            )
        except ApiError:
            ctx.discovery.fail(
                run_id,
                ctx.user,
                code="queue_unavailable",
                message="来源发现队列暂时不可用",
            )
            run_id = None
    return {
        "matter": matter,
        "discovery_run_id": str(run_id) if run_id is not None else None,
    }


class UpdateTaskStatusArgs(ToolArgs):
    matter_id: UUID
    task_id: UUID
    status: Literal["in_progress", "done", "cancelled"]
    completion_evidence: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def validate_evidence(self) -> UpdateTaskStatusArgs:
        TaskStatusUpdate(
            status=self.status, completion_evidence=self.completion_evidence
        )
        return self


def _update_task_status(ctx: ToolContext, args: BaseModel, _op: UUID | None) -> Any:
    typed = UpdateTaskStatusArgs.model_validate(args)
    with ctx.session_factory() as session:
        task_service.update_status(
            session,
            ctx.user,
            typed.matter_id,
            typed.task_id,
            status=typed.status,
            completion_evidence=typed.completion_evidence,
            now=ctx.now,
        )
    return {"task_id": str(typed.task_id), "status": typed.status}


class RestoreTaskArgs(ToolArgs):
    matter_id: UUID
    task_id: UUID


def _restore_task(ctx: ToolContext, args: BaseModel, _op: UUID | None) -> Any:
    typed = RestoreTaskArgs.model_validate(args)
    with ctx.session_factory() as session:
        task_service.restore_task(
            session, ctx.user, typed.matter_id, typed.task_id, now=ctx.now
        )
    return {"task_id": str(typed.task_id), "restored": True}


class ReadSourceUrlArgs(ToolArgs):
    matter_id: UUID
    url: HttpUrl
    publisher: str = Field(min_length=1, max_length=160)
    scope_year: int = Field(ge=2020, le=2100)
    scope: str | None = Field(default=None, max_length=200)
    title: str | None = Field(default=None, min_length=1, max_length=500)


def _read_source_url(ctx: ToolContext, args: BaseModel, _op: UUID | None) -> Any:
    typed = ReadSourceUrlArgs.model_validate(args)
    body = SourceReadRequest(
        url=typed.url,
        publisher=typed.publisher,
        scope_year=typed.scope_year,
        scope=typed.scope,
        title=typed.title,
    )
    with ctx.session_factory() as session:
        return source_service.read_and_register_source(
            session,
            ctx.user,
            typed.matter_id,
            body,
            now=ctx.now,
            reader=ctx.source_reader,
        )


class StartAgentRunArgs(ToolArgs):
    matter_id: UUID
    source_urls: list[HttpUrl] = Field(default_factory=list, max_length=10)
    auto_discover: bool = False
    discovery_keywords: list[str] = Field(default_factory=list, max_length=8)
    goal: str | None = Field(default=None, min_length=1, max_length=200)
    scope_year: int | None = Field(default=None, ge=2020, le=2100)

    @model_validator(mode="after")
    def check_source_or_discovery(self) -> StartAgentRunArgs:
        if not self.source_urls and not self.auto_discover:
            raise ValueError(
                "source_urls must not be empty unless auto_discover is true"
            )
        return self


def _start_agent_run(ctx: ToolContext, args: BaseModel, op: UUID | None) -> Any:
    typed = StartAgentRunArgs.model_validate(args)
    body = AgentRunCreate(
        source_urls=typed.source_urls,
        auto_discover=typed.auto_discover,
        discovery_keywords=typed.discovery_keywords,
        goal=typed.goal,
        scope_year=typed.scope_year,
        operation_id=str(op) if op is not None else None,
    )
    return {
        "run": ctx.agent_runs.start(typed.matter_id, body, ctx.user).model_dump(
            mode="json"
        )
    }


class ConfirmAgentRunArgs(ToolArgs):
    run_id: str = Field(min_length=1, max_length=200)
    candidate_version: int = Field(ge=1)
    plan_id: UUID | None = None


def _confirm_agent_run(ctx: ToolContext, args: BaseModel, op: UUID | None) -> Any:
    typed = ConfirmAgentRunArgs.model_validate(args)
    result = ctx.agent_runs.confirm(
        typed.run_id,
        ctx.user,
        candidate_version=typed.candidate_version,
        operation_id=str(op) if op is not None else "",
        plan_id=str(typed.plan_id) if typed.plan_id is not None else None,
    )
    return {"run": result.model_dump(mode="json")}


class RejectAgentRunArgs(ToolArgs):
    run_id: str = Field(min_length=1, max_length=200)


def _reject_agent_run(ctx: ToolContext, args: BaseModel, op: UUID | None) -> Any:
    typed = RejectAgentRunArgs.model_validate(args)
    result = ctx.agent_runs.reject(
        typed.run_id,
        ctx.user,
        operation_id=str(op) if op is not None else "",
    )
    return {"run": result.model_dump(mode="json")}


class CancelAgentRunArgs(ToolArgs):
    run_id: str = Field(min_length=1, max_length=200)


def _cancel_agent_run(ctx: ToolContext, args: BaseModel, _op: UUID | None) -> Any:
    typed = CancelAgentRunArgs.model_validate(args)
    return {
        "run": ctx.agent_runs.cancel(typed.run_id, ctx.user).model_dump(mode="json")
    }


class ConfirmPlanArgs(ToolArgs):
    plan_id: UUID


def _confirm_plan(ctx: ToolContext, args: BaseModel, op: UUID | None) -> Any:
    typed = ConfirmPlanArgs.model_validate(args)
    assert op is not None
    result = ctx.agent_runs.confirm_candidate_plan(
        typed.plan_id, ctx.user, operation_id=op, now=ctx.now
    )
    return _decision_payload(result)


class RejectPlanArgs(ToolArgs):
    plan_id: UUID


def _reject_plan(ctx: ToolContext, args: BaseModel, op: UUID | None) -> Any:
    typed = RejectPlanArgs.model_validate(args)
    assert op is not None
    with ctx.session_factory() as session:
        result = decision_service.decide_plan(
            session,
            ctx.user,
            ctx.settings,
            typed.plan_id,
            decision="rejected",
            operation_id=op,
            now=ctx.now,
        )
    return _decision_payload(result)


def _decision_payload(result: decision_service.DecisionResult) -> dict[str, Any]:
    if result.expired:
        raise ApiError(
            409,
            "basis_changed",
            "候选计划依据已变化，候选已过期",
            next_step="重新生成候选计划后再确认",
            details={
                "plan_id": str(result.plan_id),
                "current_basis_version": result.current_basis_version,
                "stale_facts": result.stale_facts,
            },
        )
    return {
        "plan_id": str(result.plan_id),
        "status": result.status,
        "decision": result.decision,
        "tasks": result.tasks,
        "replayed": result.replayed,
    }


class CreateFactArgs(ToolArgs):
    category: str = Field(min_length=1, max_length=32)
    fact_key: str = Field(min_length=1, max_length=64)
    title: str | None = Field(default=None, max_length=120)
    value: dict[str, Any]


def _create_fact(ctx: ToolContext, args: BaseModel, _op: UUID | None) -> Any:
    typed = CreateFactArgs.model_validate(args)
    require_fact_access(ctx)
    body = FactWriteRequest(
        category=typed.category,
        fact_key=typed.fact_key,
        title=typed.title,
        value=typed.value,
    )
    with ctx.session_factory() as session:
        return fact_service.create_fact(
            session, ctx.user, body, now=ctx.now, timezone=ctx.timezone
        )


class UpdateFactArgs(ToolArgs):
    fact_id: UUID
    category: str = Field(min_length=1, max_length=32)
    fact_key: str = Field(min_length=1, max_length=64)
    title: str | None = Field(default=None, max_length=120)
    value: dict[str, Any]


def _update_fact(ctx: ToolContext, args: BaseModel, _op: UUID | None) -> Any:
    typed = UpdateFactArgs.model_validate(args)
    require_fact_access(ctx)
    body = FactWriteRequest(
        category=typed.category,
        fact_key=typed.fact_key,
        title=typed.title,
        value=typed.value,
    )
    with ctx.session_factory() as session:
        return fact_service.update_fact(
            session, ctx.user, typed.fact_id, body, now=ctx.now, timezone=ctx.timezone
        )


class RevokeFactArgs(ToolArgs):
    fact_id: UUID


def _revoke_fact(ctx: ToolContext, args: BaseModel, _op: UUID | None) -> Any:
    typed = RevokeFactArgs.model_validate(args)
    require_fact_access(ctx)
    with ctx.session_factory() as session:
        return fact_service.revoke_fact(session, ctx.user, typed.fact_id, now=ctx.now)


class CreateMaterialArgs(ToolArgs):
    matter_id: UUID
    material_type: str = Field(min_length=1, max_length=48)
    requirement_id: UUID | None = None


def _create_material(ctx: ToolContext, args: BaseModel, _op: UUID | None) -> Any:
    typed = CreateMaterialArgs.model_validate(args)
    body = MaterialCreate(
        material_type=typed.material_type, requirement_id=typed.requirement_id
    )
    with ctx.session_factory() as session:
        return {
            "material": material_service.create_material(
                session, ctx.user, typed.matter_id, body, now=ctx.now
            )
        }


class DraftMaterialArgs(ToolArgs):
    material_id: UUID
    instruction: str | None = Field(default=None, min_length=1, max_length=500)
    base_version_id: UUID | None = None
    block_ids: list[UUID] | None = Field(default=None, min_length=1, max_length=100)
    fact_ids: list[UUID] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def check_revision_fields(self) -> DraftMaterialArgs:
        MaterialVersionCreate(
            base_version_id=self.base_version_id,
            block_ids=self.block_ids,
            instruction=self.instruction,
            fact_ids=self.fact_ids,
        )
        return self


def _draft_material(ctx: ToolContext, args: BaseModel, op: UUID | None) -> Any:
    typed = DraftMaterialArgs.model_validate(args)
    require_fact_access(ctx)
    assert op is not None
    body = MaterialVersionCreate(
        base_version_id=typed.base_version_id,
        block_ids=typed.block_ids,
        instruction=typed.instruction,
        fact_ids=typed.fact_ids,
    )
    with ctx.session_factory() as session:
        return material_service.create_model_version(
            session,
            ctx.user,
            typed.material_id,
            body,
            op,
            ctx.material_drafter,
            ctx.lock_engine,
            now=ctx.now,
        )


class CreateManualMaterialVersionArgs(ToolArgs):
    material_id: UUID
    blocks: list[ManualMaterialBlock] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def check_non_empty(self) -> CreateManualMaterialVersionArgs:
        if not any(block.text.strip() for block in self.blocks):
            raise ValueError("at least one block must have text")
        return self


def _create_manual_material_version(
    ctx: ToolContext, args: BaseModel, op: UUID | None
) -> Any:
    typed = CreateManualMaterialVersionArgs.model_validate(args)
    assert op is not None
    body = ManualMaterialVersionCreate(blocks=typed.blocks)
    with ctx.session_factory() as session:
        return material_service.create_manual_version(
            session,
            ctx.user,
            typed.material_id,
            body,
            op,
            ctx.lock_engine,
            now=ctx.now,
        )


class UpdateMaterialBlockArgs(ToolArgs):
    version_id: UUID
    block_id: UUID
    text: str | None = Field(default=None, max_length=20_000)
    decision: Literal["accepted", "rejected", "pending"] | None = None

    @model_validator(mode="after")
    def check_single_change(self) -> UpdateMaterialBlockArgs:
        MaterialBlockUpdate(text=self.text, decision=self.decision)
        return self


def _update_material_block(ctx: ToolContext, args: BaseModel, _op: UUID | None) -> Any:
    typed = UpdateMaterialBlockArgs.model_validate(args)
    body = MaterialBlockUpdate(text=typed.text, decision=typed.decision)
    with ctx.session_factory() as session:
        return material_service.update_block(
            session, ctx.user, typed.version_id, typed.block_id, body, now=ctx.now
        )


class FinalizeMaterialArgs(ToolArgs):
    version_id: UUID
    authors: str | None = Field(default=None, max_length=200)
    contributors: str | None = Field(default=None, max_length=500)
    contribution_confirmed: bool


def _finalize_material(ctx: ToolContext, args: BaseModel, op: UUID | None) -> Any:
    typed = FinalizeMaterialArgs.model_validate(args)
    assert op is not None
    body = MaterialFinalizeRequest(
        authors=typed.authors,
        contributors=typed.contributors,
        contribution_confirmed=typed.contribution_confirmed,
    )
    with ctx.session_factory() as session:
        return material_service.finalize_version(
            session, ctx.user, typed.version_id, body, op, ctx.lock_engine, now=ctx.now
        )


class CreateMaterialExportArgs(ToolArgs):
    version_id: UUID


def _create_material_export(ctx: ToolContext, args: BaseModel, op: UUID | None) -> Any:
    typed = CreateMaterialExportArgs.model_validate(args)
    assert op is not None
    with ctx.session_factory() as session:
        return material_service.create_export(
            session,
            ctx.user,
            typed.version_id,
            op,
            ctx.material_export_storage,
            ctx.lock_engine,
            now=ctx.now,
        )


class CancelMaterialDraftArgs(ToolArgs):
    material_id: UUID
    draft_operation_id: UUID


def _cancel_material_draft(ctx: ToolContext, args: BaseModel, _op: UUID | None) -> Any:
    typed = CancelMaterialDraftArgs.model_validate(args)
    with ctx.session_factory() as session:
        return material_service.cancel_draft(
            session,
            ctx.user,
            typed.material_id,
            typed.draft_operation_id,
            now=ctx.now,
        )


class StartSourceDiscoveryArgs(ToolArgs):
    matter_id: UUID
    keywords: list[str] = Field(default_factory=list, max_length=8)


def _start_source_discovery(ctx: ToolContext, args: BaseModel, _op: UUID | None) -> Any:
    typed = StartSourceDiscoveryArgs.model_validate(args)
    body = SourceDiscoveryCreate(keywords=typed.keywords)
    with ctx.session_factory() as session:
        run = ctx.discovery.request(session, ctx.user, typed.matter_id, body)
    try:
        enqueue_discovery(
            UUID(run["id"]),
            ctx.user.user_id,
            ctx.user.workspace_id,
            redis_url=ctx.settings.redis_url,
        )
    except ApiError:
        ctx.discovery.fail(
            UUID(run["id"]),
            ctx.user,
            code="queue_unavailable",
            message="来源发现队列暂时不可用",
        )
        raise
    return {"run": {**run, "items": []}}


class SetSourcePatrolArgs(ToolArgs):
    matter_id: UUID
    enabled: bool


def _set_source_patrol(ctx: ToolContext, args: BaseModel, _op: UUID | None) -> Any:
    typed = SetSourcePatrolArgs.model_validate(args)
    with ctx.session_factory() as session:
        return ctx.discovery.set_patrol(
            session, ctx.user, typed.matter_id, typed.enabled
        )


# ---------------------------------------------------------------------------
# Catalog
# ---------------------------------------------------------------------------

register(
    ToolSpec(
        name="list_matters",
        description="列出当前用户的全部事项，返回事项编号、目标、状态与年度。",
        args_model=ListMattersArgs,
        mode="read",
        handler=_list_matters,
        summarize=lambda _args: "读取事项列表",
    )
)
register(
    ToolSpec(
        name="get_matter",
        description="读取指定事项的概览，包括目标、状态、任务统计与最新候选计划。",
        args_model=GetMatterArgs,
        mode="read",
        handler=_get_matter,
        summarize=lambda args: f"读取事项 {args.matter_id}",
    )
)
register(
    ToolSpec(
        name="list_tasks",
        description="读取指定事项的正式任务清单，包括状态、期限与任务出处。",
        args_model=ListTasksArgs,
        mode="read",
        handler=_list_tasks,
        summarize=lambda args: f"读取事项 {args.matter_id} 的任务",
    )
)
register(
    ToolSpec(
        name="list_sources",
        description="读取指定事项的来源链、快照、已提取要求与自查结果。",
        args_model=ListSourcesArgs,
        mode="read",
        handler=_list_sources,
        summarize=lambda args: f"读取事项 {args.matter_id} 的来源与要求",
    )
)
register(
    ToolSpec(
        name="list_plans",
        description="读取指定事项的候选计划列表，包括版本、状态与依据状态。",
        args_model=ListPlansArgs,
        mode="read",
        handler=_list_plans,
        summarize=lambda args: f"读取事项 {args.matter_id} 的候选计划",
    )
)
register(
    ToolSpec(
        name="get_plan",
        description="读取候选计划详情，包括计划项、期限、依赖与来源。",
        args_model=GetPlanArgs,
        mode="read",
        handler=_get_plan,
        summarize=lambda args: f"读取候选计划 {args.plan_id}",
    )
)
register(
    ToolSpec(
        name="list_materials",
        description="读取指定事项的材料列表与版本摘要。",
        args_model=ListMaterialsArgs,
        mode="read",
        handler=_list_materials,
        summarize=lambda args: f"读取事项 {args.matter_id} 的材料",
    )
)
register(
    ToolSpec(
        name="get_material",
        description="读取材料详情与全部版本摘要。",
        args_model=GetMaterialArgs,
        mode="read",
        handler=_get_material,
        summarize=lambda args: f"读取材料 {args.material_id}",
    )
)
register(
    ToolSpec(
        name="get_material_version",
        description=(
            "读取材料版本内容；可只读取其中一个区块。"
            "材料正文可能含个人信息，需要开启个人事实访问授权。"
        ),
        args_model=GetMaterialVersionArgs,
        mode="read",
        handler=_get_material_version,
        summarize=lambda args: f"读取材料版本 {args.version_id}",
        fact_access=True,
    )
)
register(
    ToolSpec(
        name="list_facts",
        description=(
            "读取当前用户的个人事实库。需要开启个人事实访问授权；"
            "未开启时返回 fact_access_required。"
        ),
        args_model=ListFactsArgs,
        mode="read",
        handler=_list_facts,
        summarize=lambda args: (
            "读取个人事实" + (f"（{args.category}）" if args.category else "")
        ),
        fact_access=True,
    )
)
register(
    ToolSpec(
        name="get_fact",
        description="读取单条个人事实及其历史版本。需要开启个人事实访问授权。",
        args_model=GetFactArgs,
        mode="read",
        handler=_get_fact,
        summarize=lambda args: f"读取个人事实 {args.fact_id}",
        fact_access=True,
    )
)
register(
    ToolSpec(
        name="get_agent_run",
        description="读取一次 Agent 运行的保存结果、候选计划与错误状态。",
        args_model=GetAgentRunArgs,
        mode="read",
        handler=_get_agent_run,
        summarize=lambda args: f"读取运行 {args.run_id}",
    )
)
register(
    ToolSpec(
        name="list_source_discoveries",
        description="读取指定事项的来源发现运行列表。",
        args_model=ListSourceDiscoveriesArgs,
        mode="read",
        handler=_list_source_discoveries,
        summarize=lambda args: f"读取事项 {args.matter_id} 的来源发现记录",
    )
)
register(
    ToolSpec(
        name="get_source_discovery",
        description="读取一次来源发现运行的详情与候选项。",
        args_model=GetSourceDiscoveryArgs,
        mode="read",
        handler=_get_source_discovery,
        summarize=lambda args: f"读取来源发现运行 {args.run_id}",
    )
)
register(
    ToolSpec(
        name="get_fact_access",
        description="读取个人事实访问授权的当前状态。",
        args_model=GetFactAccessArgs,
        mode="read",
        handler=_get_fact_access,
        summarize=lambda _args: "读取个人事实访问授权状态",
    )
)

register(
    ToolSpec(
        name="create_matter",
        description="创建新的事项工作区。需要用户确认后执行。",
        args_model=CreateMatterArgs,
        mode="write",
        handler=_create_matter,
        summarize=lambda args: f"创建事项「{args.goal}」",
    )
)
register(
    ToolSpec(
        name="update_task_status",
        description=(
            "更新个人任务状态。完成任务必须提供完成证据；"
            "只有进行中的任务可以完成或取消。需要用户确认后执行。"
        ),
        args_model=UpdateTaskStatusArgs,
        mode="write",
        handler=_update_task_status,
        summarize=lambda args: f"将任务 {args.task_id} 更新为 {args.status}",
    )
)
register(
    ToolSpec(
        name="restore_task",
        description="恢复已取消的任务。需要用户确认后执行。",
        args_model=RestoreTaskArgs,
        mode="write",
        handler=_restore_task,
        summarize=lambda args: f"恢复任务 {args.task_id}",
    )
)
register(
    ToolSpec(
        name="read_source_url",
        description="读取一个公开官方链接并登记为事项来源。需要用户确认后执行。",
        args_model=ReadSourceUrlArgs,
        mode="write",
        handler=_read_source_url,
        summarize=lambda args: f"读取并登记来源 {args.url}",
    )
)
register(
    ToolSpec(
        name="start_agent_run",
        description=(
            "为指定事项发起 Agent 分析，读取公开来源并生成待确认候选计划。"
            "需要用户确认后执行，执行可能需要数分钟。"
        ),
        args_model=StartAgentRunArgs,
        mode="write",
        handler=_start_agent_run,
        summarize=lambda args: "发起事项分析" + (f"：{args.goal}" if args.goal else ""),
    )
)
register(
    ToolSpec(
        name="confirm_agent_run",
        description="确认一次 Agent 运行的候选计划并创建正式任务。需要用户确认后执行。",
        args_model=ConfirmAgentRunArgs,
        mode="write",
        handler=_confirm_agent_run,
        summarize=lambda args: f"确认运行 {args.run_id} 的候选计划",
    )
)
register(
    ToolSpec(
        name="reject_agent_run",
        description="拒绝一次 Agent 运行的候选计划。需要用户确认后执行。",
        args_model=RejectAgentRunArgs,
        mode="write",
        handler=_reject_agent_run,
        summarize=lambda args: f"拒绝运行 {args.run_id} 的候选计划",
    )
)
register(
    ToolSpec(
        name="cancel_agent_run",
        description="取消一次 Agent 运行。需要用户确认后执行。",
        args_model=CancelAgentRunArgs,
        mode="write",
        handler=_cancel_agent_run,
        summarize=lambda args: f"取消运行 {args.run_id}",
    )
)
register(
    ToolSpec(
        name="confirm_candidate_plan",
        description="确认候选计划并创建正式任务。需要用户确认后执行。",
        args_model=ConfirmPlanArgs,
        mode="write",
        handler=_confirm_plan,
        summarize=lambda args: f"确认候选计划 {args.plan_id}",
    )
)
register(
    ToolSpec(
        name="reject_candidate_plan",
        description="拒绝候选计划。需要用户确认后执行。",
        args_model=RejectPlanArgs,
        mode="write",
        handler=_reject_plan,
        summarize=lambda args: f"拒绝候选计划 {args.plan_id}",
    )
)
register(
    ToolSpec(
        name="create_fact",
        description=(
            "新增个人事实。需要个人事实访问授权，并需要用户确认后执行；"
            "写入前系统会校验事实类别与取值。"
        ),
        args_model=CreateFactArgs,
        mode="write",
        handler=_create_fact,
        summarize=lambda args: f"新增个人事实 {args.category}/{args.fact_key}",
        fact_access=True,
    )
)
register(
    ToolSpec(
        name="update_fact",
        description="更新个人事实的当前版本。需要个人事实访问授权，并需要用户确认后执行。",
        args_model=UpdateFactArgs,
        mode="write",
        handler=_update_fact,
        summarize=lambda args: f"更新个人事实 {args.fact_id}",
        fact_access=True,
    )
)
register(
    ToolSpec(
        name="revoke_fact",
        description="停用一条个人事实。需要个人事实访问授权，并需要用户确认后执行。",
        args_model=RevokeFactArgs,
        mode="write",
        handler=_revoke_fact,
        summarize=lambda args: f"停用个人事实 {args.fact_id}",
        fact_access=True,
    )
)
register(
    ToolSpec(
        name="create_material",
        description="在事项中创建材料。需要用户确认后执行。",
        args_model=CreateMaterialArgs,
        mode="write",
        handler=_create_material,
        summarize=lambda args: f"创建材料「{args.material_type}」",
    )
)
register(
    ToolSpec(
        name="draft_material",
        description=(
            "基于已确认个人事实为材料生成新版本。需要个人事实访问授权，"
            "并需要用户确认后执行。"
        ),
        args_model=DraftMaterialArgs,
        mode="write",
        handler=_draft_material,
        summarize=lambda args: f"为材料 {args.material_id} 生成草稿",
        fact_access=True,
    )
)
register(
    ToolSpec(
        name="create_manual_material_version",
        description="以手工区块为材料保存新版本。需要用户确认后执行。",
        args_model=CreateManualMaterialVersionArgs,
        mode="write",
        handler=_create_manual_material_version,
        summarize=lambda args: f"为材料 {args.material_id} 保存手工版本",
    )
)
register(
    ToolSpec(
        name="update_material_block",
        description="修改材料版本中的区块文本或接受/拒绝建议。需要用户确认后执行。",
        args_model=UpdateMaterialBlockArgs,
        mode="write",
        handler=_update_material_block,
        summarize=lambda args: f"修改材料版本 {args.version_id} 的区块",
    )
)
register(
    ToolSpec(
        name="finalize_material",
        description="定稿材料版本。需要作者确认贡献并需要用户确认后执行。",
        args_model=FinalizeMaterialArgs,
        mode="write",
        handler=_finalize_material,
        summarize=lambda args: f"定稿材料版本 {args.version_id}",
    )
)
register(
    ToolSpec(
        name="export_material",
        description="将材料版本导出为 DOCX 副本。需要用户确认后执行。",
        args_model=CreateMaterialExportArgs,
        mode="write",
        handler=_create_material_export,
        summarize=lambda args: f"导出材料版本 {args.version_id}",
    )
)
register(
    ToolSpec(
        name="cancel_material_draft",
        description=(
            "取消一次材料草拟操作；需提供草拟时返回的 operation_id。"
            "需要用户确认后执行。"
        ),
        args_model=CancelMaterialDraftArgs,
        mode="write",
        handler=_cancel_material_draft,
        summarize=lambda args: f"取消材料 {args.material_id} 的草拟操作",
    )
)
register(
    ToolSpec(
        name="start_source_discovery",
        description="为事项检索公开来源，运行在后台队列中。需要用户确认后执行。",
        args_model=StartSourceDiscoveryArgs,
        mode="write",
        handler=_start_source_discovery,
        summarize=lambda args: f"为事项 {args.matter_id} 检索公开来源",
    )
)
register(
    ToolSpec(
        name="set_source_patrol",
        description="开启或关闭事项的来源定时巡检。需要用户确认后执行。",
        args_model=SetSourcePatrolArgs,
        mode="write",
        handler=_set_source_patrol,
        summarize=lambda args: (
            f"{'开启' if args.enabled else '关闭'}事项 {args.matter_id} 的来源巡检"
        ),
    )
)
