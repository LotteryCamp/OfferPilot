"""Bridge adapting PR #38 structured LLM adapter to ModelAdapterPort."""

from __future__ import annotations

import importlib
import json
import re
from collections.abc import Callable, Iterable, Mapping
from datetime import date, datetime
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field, ValidationError

from backend.agent.schemas import (
    BOOLEAN_TEXT_VALUES,
    AgentErrorCode,
    CandidatePlan,
    CandidateTask,
    ExtractedRequirement,
    FactAccessMode,
    ObligationType,
    RequirementEvaluation,
    RuleKind,
    RunContext,
    SourceCitation,
    SourceDocument,
    SourceGap,
)
from backend.agent.source_filter import (
    deduplicate_sources,
    filter_and_deduplicate_fragments,
)
from backend.config import Settings
from backend.fact_types import (
    EXPERIENCE_KINDS,
    OTHER,
    is_valid_fact_key,
    registered_fact_keys,
)


class CallModelFn(Protocol):
    """Callable matching PR #38 backend.model_adapter.call_model signature."""

    def __call__[T: BaseModel](
        self,
        instruction: str,
        text: str,
        response_model: type[T],
    ) -> T: ...


MATTER_GOAL_MAX_LEN = 200

PUBLIC_SCOPE_ALLOWLIST = frozenset(
    {
        "school",
        "home_school",
        "target_school",
        "purpose",
        "college",
        "department",
        "program",
        "major",
        "track",
        "category",
        "competition",
        "edition",
        "stage",
        "organizer",
        "degree",
        "intake_year",
        "region",
        "keywords",
    }
)
_PUBLIC_SCOPE_ALLOWLIST = PUBLIC_SCOPE_ALLOWLIST


def sanitize_matter_goal(goal: str) -> str:
    """Trim matter goal and cap outbound text at 200 characters."""
    return goal.strip()[:MATTER_GOAL_MAX_LEN].strip()


def sanitize_public_scope_attrs(scope_attrs: Mapping[str, Any]) -> dict[str, Any]:
    """Keep only allowlisted public academic scope fields for external model payloads."""
    sanitized: dict[str, Any] = {}
    for key, value in scope_attrs.items():
        if key not in PUBLIC_SCOPE_ALLOWLIST:
            continue
        if isinstance(value, str):
            trimmed = value.strip()[:100]
            if trimmed:
                sanitized[key] = trimmed
        elif isinstance(value, (int, bool)):
            sanitized[key] = value
        elif key == "keywords" and isinstance(value, (list, tuple)):
            terms = [
                str(item).strip()[:40]
                for item in value[:8]
                if isinstance(item, str) and str(item).strip()
            ]
            if terms:
                sanitized[key] = terms
    return sanitized


class ModelInvocationError(RuntimeError):
    """Error raised when LLM invocation fails, times out, or returns invalid structure."""

    def __init__(self, code: AgentErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class ExtractedRequirementDraft(BaseModel):
    """Structured LLM output schema for a single extracted requirement."""

    requirement_id: str = Field(min_length=1)
    title: str = Field(min_length=1, max_length=120)
    obligation: ObligationType = ObligationType.PENDING_VERIFICATION
    basis: list[SourceCitation] = Field(min_length=1)
    official_deadline: datetime | None = None
    required_fact_keys: list[str] = Field(default_factory=list)
    is_ambiguous: bool = False
    field_key: str | None = None
    scope: str | None = None
    value_text: str | None = None
    value_type: Literal["text", "date", "number", "boolean", "enum"] = "text"
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    rule_kind: RuleKind | None = None
    rule_parameters: dict[str, Any] = Field(default_factory=dict)
    required_attachments: list[str] = Field(default_factory=list)


class RequirementExtractionPayload(BaseModel):
    """Top-level structured LLM output for requirement extraction."""

    requirements: list[ExtractedRequirementDraft] = Field(default_factory=list)
    gaps: list[SourceGap] = Field(default_factory=list)
    scope_summary: dict[str, Any] = Field(default_factory=dict)


class CandidateTaskDraft(BaseModel):
    """Structured LLM output schema for a single candidate task."""

    task_id: str = Field(min_length=1)
    title: str = Field(min_length=1, max_length=160)
    detail: str | None = None
    requirement_id: str | None = None
    basis: list[SourceCitation] = Field(min_length=1)
    obligation: ObligationType = ObligationType.PENDING_VERIFICATION
    official_deadline_date: date | None = None
    official_deadline_at: datetime | None = None
    suggested_date: date | None = None
    depends_on: list[str] = Field(default_factory=list)
    evidence_required: str = Field(min_length=1)


class CandidatePlanDraftPayload(BaseModel):
    """Top-level structured LLM output for candidate plan generation."""

    tasks: list[CandidateTaskDraft] = Field(default_factory=list)
    gaps: list[SourceGap] = Field(default_factory=list)
    scope_summary: dict[str, Any] = Field(default_factory=dict)


_EXTRACTION_INSTRUCTION = (
    "你是 OfferPilot 推免信息抽取助手。严格依据传入的官方来源原文提取要求与适用范围：\n"
    "1. 每条要求必须保留可回溯的 source_version_id 与 locator，禁止编造来源版本或条文。\n"
    "   当来源对象包含非空 fragments 列表时，basis[*].locator 必须原样复制对应片段的 fragments[*].locator，"
    "locator_kind 必须取自该片段的 locator_kind，excerpt 必须是该片段 quote 的连续原文字串，严禁自行改写或简写 locator。"
    "PDF 页码片段的 quote 为整页文字，无法逐字复制时可省略 excerpt，后端将以整页原文作为引文。\n"
    "2. 原文仅给出日期时只填 date 值；给出精确时刻时才填带时区的时间戳，不得虚构时刻。\n"
    "   当 value_type 为 date 时，value_text 必须严格使用 YYYY-MM-DD 格式（如 2026-09-10），严禁填中文日期或带时刻描述；"
    "精确时刻请单独填入 official_deadline（带时区 ISO 8601）。value_type 为 number 时 value_text 须为纯数字，boolean 标量仅允许 true、false 或 null。"
    "布尔资格条件使用 any_of 时，value_text 固定填 null，完整条件写入 rule_parameters，说明写入 title 与 basis；"
    "不得将条件描述或申请人是否符合写入 value_text，个人事实由后端自查。\n"
    "3. 不同条件或适用人群（如申请推荐与放弃推荐）须拆开标注 scope。\n"
    "4. 正文已给出明确阈值、期限或材料清单的条款，必须抽取完整可执行规则并设 is_ambiguous=false，由后端确定性规则引擎直接判定。\n"
    "   已设为 is_ambiguous=false 的确定性条款不得再输出指向该条款的 ambiguous_clause 缺口。\n"
    "   条款明确要求提交附件时，将附件名称原样填入 required_attachments，供后端核对来源缺失附件。\n"
    "   缺少上位文件、附件或来源依据时，在 gaps 中显式记录；仅当缺口直接阻断某条具体要求的规则评估时，才将该要求编号填入 gaps[*].related_requirement_ids。\n"
    "   仅涉及“未尽事宜按校级文件执行”等通用上位文件缺口时，记录为独立的 coverage_gap 要求或 related_requirement_ids 为空的全局 missing_basis，禁止关联到已有清晰门槛的具体条款。\n"
    "   仅当来源本身缺失或矛盾适用年度、适用对象时使用 scope_unclear。"
    "所需个人事实写入 required_fact_keys，由后端使用已确认事实核对，不在 gaps 中推断个人事实缺失。\n"
    "5. field_key、required_fact_keys 与 rule_parameters 中的 fact 键名须遵循以下规范：\n"
    "   - 学业表现：gpa.rank（学业排名百分位，0–100 数值越小越靠前，如 10/100 对应 10，“前 N%”使用 <= N）、"
    "gpa.score（0–4.0 绩点）、makeup_or_repeat_courses（补考与重修门数合计，非负整数，“无补考重修”为 <= 0）、"
    "non_graduation_year_credits_completed（已修完除毕业年级外的应修学分，布尔值 == true）。"
    "仅当原文采用同一学分口径时使用该布尔键；要求单独核对补考或重修且合计无法判定时，标为待核对。"
    '涉及学业排名要求时，field_key 固定填 "gpa.rank"。\n'
    "   - 语言测试：cet4、cet6、toefl、ielts。"
    "多项考试任一达标使用 rule_kind='any_minimum'。\n"
    "   - 证书：键名 cert，值为等级文本；要求指名具体证书时，在条件中增加 title（证书名称关键词）。\n"
    "   - 竞赛：键名 comp，值为获奖等级文本；要求指名具体竞赛时，在条件中增加 title（竞赛名称关键词）。\n"
    "   - 个人经历：使用 rule_kind='experience'，rule_parameters 为 "
    '{"kind": "research|internship|volunteer|club|student_work|other", "min_count": int, "min_months": number, "min_hours": number}，'
    "required_fact_keys 填 experience.<kind>。存在性要求 min_count=1；原文未提到的阈值省略。\n"
    "   - 推荐信：使用 rule_kind='letters'，rule_parameters 为 "
    '{"min_distinct": int, "accepted_ranks": [str], "checks": {str: bool}, "document_name": str}，'
    "required_fact_keys 填 letters。原文只要求份数时填写 min_distinct 与 document_name；"
    "明确职称门槛时把离散职称写入 accepted_ranks；明确资格属性时写入 checks，"
    "键使用 discipline_related、proposed_supervisor、letter_present、hand_signed、unit_seal。\n"
    "   - 其他个人条件（如在读身份、无处分、不同口径的应修学分等）使用简洁英文 snake_case 键名，"
    "修满全部应修学分用 all_required_credits（布尔值 == true）；其他学分口径须使用能区分范围的键，"
    "禁止因未列入上表而省略该条件。\n"
    '   - 条件项格式为 {"fact": 键名, "operator": 操作符, "value": 目标值}；证书与竞赛可增加 "title"，'
    '等级使用 "==" 与等级文本比较。\n'
    "6. 输入可能包含 fact_catalog，列出当前用户已有的事实键。条款涉及个人事实时，"
    "仅在条款口径一致时复用目录中的 fact_key；目录没有的键按第 5 条规则新建。"
    "要求内容只来自来源，不得因用户已有或缺少某项事实增删要求。\n"
    "   - 可执行规则：\n"
    "     * 排名加课程或学分等复合条件必须使用 rule_kind='any_of'：公共前置条件（如已修完除毕业年级外的应修学分）放入 all_required，"
    "每条路径 checks 必须完整写出该路径的全部并列限制（如排名上限与补考/重修门数上限），并在 required_fact_keys 列出全部涉及键名。"
    "示例如下："
    '{"all_required": [{"fact": "non_graduation_year_credits_completed", "operator": "==", "value": true}], '
    '"paths": [{"label": "前35%无补考重修", "checks": [{"fact": "gpa.rank", "operator": "<=", "value": 35}, '
    '{"fact": "makeup_or_repeat_courses", "operator": "<=", "value": 0}]}, '
    '{"label": "前20%至多1门补考重修", "checks": [{"fact": "gpa.rank", "operator": "<=", "value": 20}, '
    '{"fact": "makeup_or_repeat_courses", "operator": "<=", "value": 1}]}]}；'
    "严禁省略补考/重修或学分条件，也不得输出仅按不同阈值比较同一字段的多条 paths；\n"
    '     * 多项英语分数任一达标使用 rule_kind=\'any_minimum\'，rule_parameters 为 {"minimum": {"cet6": 425, "cet4": 480}, "operator": ">="}；\n'
    "     * 独立的学分、在读身份或无处分等布尔资格条件使用单路径 rule_kind='any_of'（如 "
    '{"paths": [{"label": "已修完除毕业年级外的应修学分", "checks": [{"fact": "non_graduation_year_credits_completed", "operator": "==", "value": true}]}]}）并填写 required_fact_keys；'
    "纸质或电子材料准备清单使用 rule_kind='materials'（rule_parameters 为 {\"required_facts\": [str]}）并填写 required_fact_keys；"
    '固定期限与缺位核对分别使用 fixed_deadline（{"before": ISO8601, "fact": str, "operator": "<="}）、'
    'coverage_gap（{"missing_documents": [str]}）。\n'
    "     * 无法表示为可执行规则的要求必须将 is_ambiguous 设为 true（可在 required_fact_keys 列出供核对的键名），严禁仅填 required_fact_keys 且保留 rule_kind=null 与 is_ambiguous=false。"
)


def _collect_rule_parameter_fact_keys(
    rule_kind: RuleKind | None, rule_parameters: Mapping[str, Any]
) -> list[str]:
    keys: list[str] = []
    all_required = rule_parameters.get("all_required")
    if isinstance(all_required, list):
        for check in all_required:
            if isinstance(check, Mapping) and isinstance(check.get("fact"), str):
                fact = check["fact"].strip()
                if fact:
                    keys.append(fact)

    paths = rule_parameters.get("paths")
    if isinstance(paths, list):
        for path in paths:
            if not isinstance(path, Mapping):
                continue
            checks = path.get("checks")
            if isinstance(checks, list):
                for check in checks:
                    if isinstance(check, Mapping) and isinstance(
                        check.get("fact"), str
                    ):
                        fact = check["fact"].strip()
                        if fact:
                            keys.append(fact)

    minimum = rule_parameters.get("minimum")
    if isinstance(minimum, Mapping):
        for key in minimum:
            if isinstance(key, str) and key.strip():
                keys.append(key.strip())

    required_facts = rule_parameters.get("required_facts")
    if isinstance(required_facts, list):
        for key in required_facts:
            if isinstance(key, str) and key.strip():
                keys.append(key.strip())

    if rule_kind == "letters":
        keys.append("letters")

    scalar_fact_parameters = ("fact",)
    if rule_kind == "relative_deadline":
        scalar_fact_parameters += ("received_fact", "action_fact")
    elif rule_kind == "notice_deadline":
        scalar_fact_parameters += ("deadline_fact", "action_fact")
    for parameter in scalar_fact_parameters:
        fact_key = rule_parameters.get(parameter)
        if isinstance(fact_key, str) and fact_key.strip():
            keys.append(fact_key.strip())
    return keys


def _experience_fact_key(
    rule_kind: str | None,
    rule_parameters: Mapping[str, Any],
) -> str | None:
    if rule_kind != "experience":
        return None
    kind = rule_parameters.get("kind")
    if isinstance(kind, str) and kind in EXPERIENCE_KINDS:
        return f"experience.{kind}"
    return None


def normalize_requirement_field_key(
    draft: ExtractedRequirementDraft,
    *,
    known_keys: Iterable[str] | None = None,
) -> str | None:
    """Align extracted field_key to a uniquely referenced personal fact key."""
    known = set(known_keys) if known_keys is not None else set(registered_fact_keys())
    if draft.field_key in known:
        return draft.field_key

    candidates = _collect_rule_parameter_fact_keys(
        draft.rule_kind, draft.rule_parameters
    )
    experience_key = _experience_fact_key(draft.rule_kind, draft.rule_parameters)
    if experience_key is not None:
        candidates.append(experience_key)
    candidates.extend(
        k.strip() for k in draft.required_fact_keys if isinstance(k, str) and k.strip()
    )
    known_refs = list(dict.fromkeys(k for k in candidates if k in known))
    if len(known_refs) == 1:
        return known_refs[0]
    return draft.field_key


def collect_referenced_fact_keys(
    requirements: Iterable[ExtractedRequirement | ExtractedRequirementDraft],
    *,
    known_keys: Iterable[str] | None = None,
    include_unregistered_dependencies: bool = False,
) -> list[str]:
    """Collect fact keys referenced by requirements, including declared dependencies when requested."""
    known = set(known_keys) if known_keys is not None else set(registered_fact_keys())

    def is_dependency(key: str) -> bool:
        return key in known or (
            include_unregistered_dependencies and is_valid_fact_key(key)
        )

    found: set[str] = set()
    for req in requirements:
        if req.field_key and req.field_key in known:
            found.add(req.field_key)
        for key in _collect_rule_parameter_fact_keys(
            req.rule_kind, req.rule_parameters
        ):
            if is_dependency(key):
                found.add(key)
        experience_key = _experience_fact_key(req.rule_kind, req.rule_parameters)
        if experience_key is not None and experience_key in known:
            found.add(experience_key)
        for key in req.required_fact_keys:
            if isinstance(key, str) and is_dependency(key.strip()):
                found.add(key.strip())
    return sorted(found)


_PLANNING_INSTRUCTION = (
    "你是 OfferPilot 候选计划生成助手。仅根据已核实来源和公开要求摘要生成待用户确认的候选任务：\n"
    "1. 每条候选任务必须包含来自输入 sources 的 source_version_id 与 locator。"
    "当来源对象包含非空 fragments 列表时，basis[*].locator 必须原样复制对应片段的 fragments[*].locator（或沿用 evaluations.basis 中的 locator），"
    "locator_kind 必须匹配该片段。可复制 evaluations.basis 中对应的原文摘录；无对应摘录时省略 excerpt。"
    "PDF 页码片段无法逐字复制时同样省略 excerpt。\n"
    "2. 官方日期存入 official_deadline_date，仅原文给出时刻时填写 official_deadline_at（带时区），"
    "个人建议准备日存入 suggested_date，不高于官方期限。\n"
    "3. task_id 优先使用简短编号（如 T-01、T-02）；depends_on 中的每一项必须逐字等于本计划内某条任务的完整 task_id（禁止只写编号前缀），"
    "不得引用不存在的任务，且不得成环。\n"
    "4. 存在未覆盖的来源或附件缺口时在 gaps 中明确说明，不得编造来源未给出的结论；个人事实缺项由后端自查结果提供，不在 gaps 中重复推断。\n"
    "5. 输入获授权时可能包含 fact_catalog 与 fact_values，它们是当前用户授权共享的个人事实。"
    "候选任务只描述需要用户准备或核对的事项，不得把事实值写入来源引文，也不得编造事实。"
    "evaluations 提供 status、reason 与 missing_fields 时，原样遵循后端单条自查结论；状态非待用户核对的条款不得输出 ambiguous_clause 缺口；整体推免资格与最终录取认定仍以官方审核为准。"
)


def _planning_evaluation(
    evaluation: RequirementEvaluation,
    *,
    include_fact_check: bool,
) -> dict[str, Any]:
    payload = {
        "requirement_id": evaluation.requirement_id,
        "title": evaluation.title,
        "basis": [citation.model_dump(mode="json") for citation in evaluation.basis],
        "scope": evaluation.scope,
    }
    if include_fact_check:
        payload.update(
            {
                "status": evaluation.status.value,
                "reason": evaluation.reason,
                "missing_fields": evaluation.missing_fields,
            }
        )
    return payload


def build_extraction_input(
    goal: str,
    sources: list[SourceDocument],
    *,
    strategy_version: str,
    fact_catalog: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build the model input for requirement extraction, carrying filtered source fragments."""
    payload, _ = _prepare_extraction_input(
        goal,
        sources,
        strategy_version=strategy_version,
        fact_catalog=fact_catalog,
    )
    return payload


def _prepare_extraction_input(
    goal: str,
    sources: list[SourceDocument],
    *,
    strategy_version: str,
    fact_catalog: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], dict[str, SourceDocument]]:
    clean_goal = sanitize_matter_goal(goal)
    citation_sources: dict[str, SourceDocument] = {}
    sources_payload: list[dict[str, Any]] = []
    for s in deduplicate_sources(sources):
        filtered = filter_and_deduplicate_fragments(s, goal=clean_goal)
        citation_sources[s.source_version_id] = s.model_copy(
            update={"fragments": filtered.fragments}
        )
        sources_payload.append(
            {
                "source_version_id": s.source_version_id,
                "source_id": s.source_id,
                "snapshot_id": s.snapshot_id,
                "title": s.title,
                "publisher": s.publisher,
                "year": s.year,
                "scope": s.scope,
                "content": "" if filtered.fragments else s.content,
                "missing_attachments": s.missing_attachments,
                "fragments": [
                    {
                        "locator_kind": f.locator_kind,
                        "locator": f.locator,
                        "quote": f.quote,
                    }
                    for f in filtered.fragments
                ],
            }
        )
    payload = {
        "goal": clean_goal,
        "strategy_version": strategy_version,
        "sources": sources_payload,
    }
    if fact_catalog is not None:
        payload["fact_catalog"] = fact_catalog
    return payload, citation_sources


def build_planning_input(
    context: RunContext,
    sources: list[SourceDocument],
    evaluations: list[RequirementEvaluation],
    *,
    strategy_version: str,
) -> dict[str, Any]:
    """Build the model input for candidate planning from public fields only."""
    payload, _ = _prepare_planning_input(
        context, sources, evaluations, strategy_version=strategy_version
    )
    return payload


def _prepare_planning_input(
    context: RunContext,
    sources: list[SourceDocument],
    evaluations: list[RequirementEvaluation],
    *,
    strategy_version: str,
) -> tuple[dict[str, Any], dict[str, SourceDocument]]:
    clean_goal = sanitize_matter_goal(context.goal)
    clean_scope_attrs = sanitize_public_scope_attrs(context.scope_attrs)
    required_by_source: dict[str, set[tuple[str, str]]] = {}
    for ev in evaluations:
        for cite in ev.basis:
            required_by_source.setdefault(cite.source_version_id, set()).add(
                (cite.locator_kind, _normalize_ws(cite.locator))
            )

    citation_sources: dict[str, SourceDocument] = {}
    sources_payload: list[dict[str, Any]] = []
    for s in deduplicate_sources(sources):
        filtered = filter_and_deduplicate_fragments(
            s,
            goal=clean_goal,
            scope_attrs=clean_scope_attrs,
            required_locators=required_by_source.get(s.source_version_id),
        )
        citation_sources[s.source_version_id] = s.model_copy(
            update={"fragments": filtered.fragments}
        )
        sources_payload.append(
            {
                "source_version_id": s.source_version_id,
                "title": s.title,
                "publisher": s.publisher,
                "year": s.year,
                "scope": s.scope,
                "fragments": [
                    {
                        "locator_kind": f.locator_kind,
                        "locator": f.locator,
                    }
                    for f in filtered.fragments
                ],
            }
        )

    payload = {
        "goal": clean_goal,
        "scope_year": context.scope_year,
        "scope_attrs": clean_scope_attrs,
        "strategy_version": strategy_version,
        "sources": sources_payload,
        "evaluations": [
            _planning_evaluation(
                ev,
                include_fact_check=context.fact_access.mode != FactAccessMode.NONE,
            )
            for ev in evaluations
        ],
    }
    if context.fact_access.mode != FactAccessMode.NONE:
        payload["fact_catalog"] = context.fact_access.catalog
        payload["fact_values"] = _model_fact_values(context)
    return payload, citation_sources


def _model_fact_values(context: RunContext) -> dict[str, list[dict[str, Any]]]:
    values = {key: list(items) for key, items in context.fact_access.values.items()}
    for key, value in context.fact_access.run_facts.items():
        values[key] = [
            {
                "fact_id": None,
                "category": OTHER,
                "title": None,
                "value": value,
                "value_text": str(value),
            }
        ]
    return values


class StructuredModelAdapter:
    """ModelAdapterPort implementation backed by PR #38 call_model."""

    def __init__(
        self,
        call_model_fn: CallModelFn,
        *,
        strategy_version: str = "1.0",
    ) -> None:
        self._call_model = call_model_fn
        self._strategy_version = strategy_version
        self.last_gaps: list[SourceGap] = []
        self.last_scope_summary: dict[str, Any] = {}

    @classmethod
    def from_backend_adapter(
        cls,
        settings_provider: Callable[[], Settings] | None = None,
        *,
        strategy_version: str = "1.0",
    ) -> StructuredModelAdapter:
        """Construct adapter using PR #38 backend.model_adapter.call_model."""
        try:
            module = importlib.import_module("backend.model_adapter")
        except ImportError as exc:
            raise ModelInvocationError(
                AgentErrorCode.MODEL_ERROR,
                "未找到 backend.model_adapter，请先安装或合入模型适配模块",
            ) from exc
        if settings_provider is None:
            return cls(module.call_model, strategy_version=strategy_version)

        def bound_call_model[T: BaseModel](
            instruction: str,
            text: str,
            response_model: type[T],
        ) -> T:
            return module.call_model(
                instruction,
                text,
                response_model,
                settings=settings_provider(),
            )

        return cls(bound_call_model, strategy_version=strategy_version)

    def extract_requirements(
        self,
        goal: str,
        sources: list[SourceDocument],
        *,
        fact_catalog: list[dict[str, Any]] | None = None,
    ) -> list[ExtractedRequirement]:
        """Extract structured requirements from official sources via LLM."""
        requirements, gaps, scope_summary = self.extract_requirements_with_metadata(
            goal, sources, fact_catalog=fact_catalog
        )
        self.last_gaps = gaps
        self.last_scope_summary = scope_summary
        return requirements

    def extract_requirements_with_metadata(
        self,
        goal: str,
        sources: list[SourceDocument],
        *,
        fact_catalog: list[dict[str, Any]] | None = None,
    ) -> tuple[list[ExtractedRequirement], list[SourceGap], dict[str, Any]]:
        """Extract structured requirements, gaps, and scope summary per call without shared state."""
        payload_input, sources_by_id = _prepare_extraction_input(
            goal,
            sources,
            strategy_version=self._strategy_version,
            fact_catalog=fact_catalog,
        )
        known_keys = set(registered_fact_keys())
        known_keys.update(
            entry["fact_key"]
            for entry in fact_catalog or []
            if isinstance(entry.get("fact_key"), str) and entry["fact_key"]
        )
        parsed = self._invoke_model(
            _EXTRACTION_INSTRUCTION,
            json.dumps(payload_input, ensure_ascii=False),
            RequirementExtractionPayload,
        )

        valid_source_ids = set(sources_by_id)
        requirements: list[ExtractedRequirement] = []

        for draft in parsed.requirements:
            citations = _validate_and_enrich_citations(
                draft.basis, valid_source_ids, sources_by_id
            )
            value_text = _normalize_model_value_text(
                draft.value_text,
                draft.value_type,
                official_deadline=draft.official_deadline,
                rule_kind=draft.rule_kind,
            )
            requirements.append(
                ExtractedRequirement(
                    requirement_id=draft.requirement_id,
                    title=draft.title,
                    obligation=draft.obligation,
                    basis=citations,
                    official_deadline=draft.official_deadline,
                    required_fact_keys=draft.required_fact_keys,
                    is_ambiguous=draft.is_ambiguous,
                    field_key=normalize_requirement_field_key(
                        draft, known_keys=known_keys
                    ),
                    scope=draft.scope,
                    value_text=value_text,
                    value_type=draft.value_type,
                    confidence=draft.confidence,
                    rule_kind=draft.rule_kind,
                    rule_parameters=draft.rule_parameters,
                    required_attachments=draft.required_attachments,
                )
            )

        return requirements, list(parsed.gaps), dict(parsed.scope_summary)

    def generate_candidate_plan(
        self,
        context: RunContext,
        sources: list[SourceDocument],
        evaluations: list[RequirementEvaluation],
    ) -> CandidatePlan:
        """Generate a structured CandidatePlan without persisting formal tasks."""
        payload_input, sources_by_id = _prepare_planning_input(
            context,
            sources,
            evaluations,
            strategy_version=self._strategy_version,
        )
        parsed = self._invoke_model(
            _PLANNING_INSTRUCTION,
            json.dumps(payload_input, ensure_ascii=False),
            CandidatePlanDraftPayload,
        )

        valid_source_ids = set(sources_by_id)
        tasks: list[CandidateTask] = []

        for item in parsed.tasks:
            citations = _validate_and_enrich_citations(
                item.basis, valid_source_ids, sources_by_id
            )
            tasks.append(
                CandidateTask(
                    task_id=item.task_id,
                    title=item.title,
                    detail=item.detail,
                    requirement_id=item.requirement_id,
                    basis=citations,
                    obligation=item.obligation,
                    official_deadline=item.official_deadline_at,
                    official_deadline_date=item.official_deadline_date,
                    official_deadline_at=item.official_deadline_at,
                    suggested_date=item.suggested_date,
                    depends_on=item.depends_on,
                    evidence_required=item.evidence_required,
                )
            )

        tasks = _resolve_task_dependency_prefixes(tasks)
        snapshot_id = sources[0].snapshot_id or sources[0].source_version_id

        return CandidatePlan(
            candidate_id=f"cand-{context.matter_id}",
            workspace_version=context.workspace_version,
            candidate_version=1,
            input_snapshot_id=snapshot_id,
            tasks=tasks,
            scope_summary=dict(parsed.scope_summary),
            gaps=list(parsed.gaps),
        )

    def _invoke_model[T: BaseModel](
        self,
        instruction: str,
        user_text: str,
        response_model: type[T],
    ) -> T:
        try:
            return self._call_model(instruction, user_text, response_model)
        except ModelInvocationError:
            raise
        except TimeoutError as exc:
            raise ModelInvocationError(
                AgentErrorCode.TIMEOUT, f"模型请求超时: {exc}"
            ) from exc
        except ValidationError as exc:
            raise ModelInvocationError(
                AgentErrorCode.VALIDATION_FAILED, f"模型输出不符合结构契约: {exc}"
            ) from exc
        except Exception as exc:
            raw_code = str(getattr(exc, "code", "")).upper()
            if raw_code == "TIMEOUT":
                raise ModelInvocationError(AgentErrorCode.TIMEOUT, str(exc)) from exc
            if raw_code == "INVALID_RESPONSE":
                raise ModelInvocationError(
                    AgentErrorCode.VALIDATION_FAILED, str(exc)
                ) from exc
            raise ModelInvocationError(AgentErrorCode.MODEL_ERROR, str(exc)) from exc


_CALENDAR_DATE_RE = re.compile(
    r"(?P<year>\d{4})\s*(?:年|[./-])\s*(?P<month>\d{1,2})\s*(?:月|[./-])\s*(?P<day>\d{1,2})\s*日?"
)


def _normalize_model_value_text(
    value_text: str | None,
    value_type: Literal["text", "date", "number", "boolean", "enum"],
    *,
    official_deadline: datetime | None = None,
    rule_kind: RuleKind | None = None,
) -> str | None:
    if value_type == "boolean" and rule_kind == "any_of":
        return None
    if value_text is None:
        if value_type == "date" and official_deadline is not None:
            return official_deadline.date().isoformat()
        return None
    stripped = value_text.strip()
    if not stripped:
        if value_type == "date" and official_deadline is not None:
            return official_deadline.date().isoformat()
        return None
    if value_type == "date":
        if len(stripped) == 10:
            try:
                return date.fromisoformat(stripped).isoformat()
            except ValueError as exc:
                raise ModelInvocationError(
                    AgentErrorCode.VALIDATION_FAILED,
                    f"模型返回的日期 {stripped} 无效",
                ) from exc
        try:
            return datetime.fromisoformat(stripped).date().isoformat()
        except ValueError:
            pass
        match = _CALENDAR_DATE_RE.search(stripped)
        if match is not None:
            try:
                parsed_date = date(
                    int(match.group("year")),
                    int(match.group("month")),
                    int(match.group("day")),
                )
            except ValueError as exc:
                raise ModelInvocationError(
                    AgentErrorCode.VALIDATION_FAILED,
                    f"模型返回的日期 {stripped} 无效",
                ) from exc
            return parsed_date.isoformat()
        if official_deadline is not None:
            return official_deadline.date().isoformat()
        raise ModelInvocationError(
            AgentErrorCode.VALIDATION_FAILED,
            f"date 类型 value_text 无法规范化为 YYYY-MM-DD：{stripped}",
        )
    if value_type == "boolean":
        lowered = stripped.lower()
        if lowered in BOOLEAN_TEXT_VALUES:
            return lowered
        raise ModelInvocationError(
            AgentErrorCode.VALIDATION_FAILED,
            "boolean 类型 value_text 须为 true、false 或 null，条件说明应放入标题与规则",
        )
    return stripped


def _resolve_task_dependency_prefixes(
    tasks: list[CandidateTask],
) -> list[CandidateTask]:
    """Resolve unambiguous task_id prefix shorthands (e.g. 'T01' -> 'T01-xxx') in depends_on."""
    ordered_ids = [t.task_id for t in tasks]
    exact_ids = set(ordered_ids)
    resolved_tasks: list[CandidateTask] = []

    for task in tasks:
        if not task.depends_on:
            resolved_tasks.append(task)
            continue
        new_deps: list[str] = []
        seen: set[str] = set()
        for raw_dep in task.depends_on:
            dep = raw_dep.strip()
            if not dep:
                mapped = raw_dep
            elif dep in exact_ids:
                mapped = dep
            else:
                matches = [
                    tid for tid in ordered_ids if tid.startswith((f"{dep}-", f"{dep}_"))
                ]
                mapped = matches[0] if len(matches) == 1 else raw_dep
            if mapped not in seen:
                seen.add(mapped)
                new_deps.append(mapped)
        if new_deps == task.depends_on:
            resolved_tasks.append(task)
        else:
            resolved_tasks.append(task.model_copy(update={"depends_on": new_deps}))

    return resolved_tasks


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _validate_and_enrich_citations(
    citations: list[SourceCitation],
    valid_source_ids: set[str],
    sources_by_id: dict[str, SourceDocument],
) -> list[SourceCitation]:
    enriched: list[SourceCitation] = []
    for cite in citations:
        if cite.source_version_id not in valid_source_ids:
            raise ModelInvocationError(
                AgentErrorCode.VALIDATION_FAILED,
                f"模型输出引用了未提供的来源版本 {cite.source_version_id}",
            )
        doc = sources_by_id[cite.source_version_id]

        if (
            cite.source_id is not None
            and doc.source_id is not None
            and cite.source_id != doc.source_id
        ):
            raise ModelInvocationError(
                AgentErrorCode.VALIDATION_FAILED,
                f"引用 {cite.source_version_id} 的 source_id 与真实来源记录不一致",
            )
        if (
            cite.snapshot_id is not None
            and doc.snapshot_id is not None
            and cite.snapshot_id != doc.snapshot_id
        ):
            raise ModelInvocationError(
                AgentErrorCode.VALIDATION_FAILED,
                f"引用 {cite.source_version_id} 的 snapshot_id 与真实来源记录不一致",
            )

        norm_locator = _normalize_ws(cite.locator)
        resolved_excerpt = cite.excerpt
        if cite.excerpt is not None and not _normalize_ws(cite.excerpt):
            raise ModelInvocationError(
                AgentErrorCode.VALIDATION_FAILED,
                f"引用定位 '{cite.locator}' 的摘录不能为空",
            )
        if doc.fragments:
            matching_frags = [
                frag
                for frag in doc.fragments
                if _normalize_ws(frag.locator) == norm_locator
            ]
            if not matching_frags:
                raise ModelInvocationError(
                    AgentErrorCode.VALIDATION_FAILED,
                    f"引用定位 '{cite.locator}' 不在来源 {doc.title} 已提取的片段中",
                )
            kind_matched = [
                frag
                for frag in matching_frags
                if frag.locator_kind == cite.locator_kind
            ]
            if not kind_matched:
                raise ModelInvocationError(
                    AgentErrorCode.VALIDATION_FAILED,
                    f"引用定位 '{cite.locator}' 的类型 {cite.locator_kind} 与来源片段类型不一致",
                )
            if cite.excerpt is not None:
                matched = any(cite.excerpt in frag.quote for frag in kind_matched)
                page_fragments = [
                    frag for frag in kind_matched if frag.locator_kind == "page"
                ]
                if not matched and page_fragments:
                    matched = any(
                        _normalize_ws(cite.excerpt) in _normalize_ws(frag.quote)
                        for frag in page_fragments
                    )
                if not matched:
                    if page_fragments:
                        resolved_excerpt = page_fragments[0].quote
                    else:
                        raise ModelInvocationError(
                            AgentErrorCode.VALIDATION_FAILED,
                            f"引用摘录与定位 '{cite.locator}' 对应的原文片段不符",
                        )
            else:
                resolved_excerpt = kind_matched[0].quote
        elif cite.excerpt is not None and cite.excerpt not in doc.content:
            raise ModelInvocationError(
                AgentErrorCode.VALIDATION_FAILED,
                f"引用摘录不在来源 {doc.title} 原文中",
            )

        enriched.append(
            cite.model_copy(
                update={
                    "source_id": doc.source_id or cite.source_id,
                    "snapshot_id": doc.snapshot_id or cite.snapshot_id,
                    "excerpt": resolved_excerpt,
                }
            )
        )
    return enriched
