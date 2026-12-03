"""Deterministic domain-constraint validators for Agent outputs."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta, tzinfo
from typing import Any, Literal

from backend.agent.contracts import build_client_item_id_map, gap_matches_requirement
from backend.agent.schemas import (
    AgentError,
    AgentErrorCode,
    CandidatePlan,
    EvaluationStatus,
    ExtractedRequirement,
    RequirementEvaluation,
    SourceDocument,
    SourceGap,
)
from backend.basis import CRITICAL_BASIS_GAP_TYPES
from backend.fact_types import EXPERIENCE_KINDS, expand_fact_keys, experience_months


def normalize_candidate_deadlines(plan: CandidatePlan, timezone: tzinfo) -> list[str]:
    """Derive deadline dates from timestamps in the configured business timezone."""
    violations: list[str] = []
    for task in plan.tasks:
        if task.official_deadline_at is None:
            continue
        local_date = task.official_deadline_at.astimezone(timezone).date()
        if task.official_deadline_date is None:
            task.official_deadline_date = local_date
        elif task.official_deadline_date != local_date:
            violations.append(
                f"任务 {task.task_id} 的 official_deadline_date 与 "
                f"official_deadline_at 在 {timezone} 下的日期不一致"
            )
    return violations


def validate_candidate_plan(
    plan: CandidatePlan,
    expected_workspace_version: int,
    sources_by_id: dict[str, SourceDocument] | None = None,
    *,
    timezone: tzinfo,
) -> list[str]:
    """Validate domain constraints on a candidate plan (DYH-R03, R11, R15).

    Returns a list of human-readable violation messages; empty means valid.
    """
    violations: list[str] = []

    if plan.workspace_version != expected_workspace_version:
        violations.append(
            f"工作区版本不匹配：期望 {expected_workspace_version}，实际 {plan.workspace_version}"
        )

    task_ids = [t.task_id for t in plan.tasks]
    if len(task_ids) != len(set(task_ids)):
        violations.append("候选任务存在重复的 task_id")
    try:
        build_client_item_id_map(plan.tasks)
    except ValueError as exc:
        violations.append(str(exc))

    known_ids = set(task_ids)
    adjacency: dict[str, list[str]] = {}

    for task in plan.tasks:
        if not task.basis:
            violations.append(f"任务 {task.task_id} 缺少来源依据 (basis)")
        elif sources_by_id is not None:
            for cite in task.basis:
                if cite.source_version_id not in sources_by_id:
                    violations.append(
                        f"任务 {task.task_id} 引用了不存在的来源版本 {cite.source_version_id}"
                    )

        for dep_id in task.depends_on:
            if dep_id == task.task_id:
                violations.append(f"任务 {task.task_id} 不能依赖自身")
            elif dep_id not in known_ids:
                violations.append(
                    f"任务 {task.task_id} 依赖了不存在的前置任务 {dep_id}"
                )

        effective_deadline_date = _task_deadline_date(
            task.official_deadline_date,
            task.official_deadline_at or task.official_deadline,
            timezone=timezone,
        )
        if (
            effective_deadline_date is not None
            and task.suggested_date is not None
            and task.suggested_date > effective_deadline_date
        ):
            violations.append(
                f"任务 {task.task_id} 的建议准备日 ({task.suggested_date}) "
                f"晚于官方期限 ({effective_deadline_date})"
            )

        adjacency[task.task_id] = list(task.depends_on)

    if _has_cycle(adjacency):
        violations.append("候选任务依赖关系存在环路")

    return violations


def _task_deadline_date(
    deadline_date: date | None,
    deadline_at: datetime | None,
    *,
    timezone: tzinfo,
) -> date | None:
    if deadline_at is not None:
        return deadline_at.astimezone(timezone).date()
    return deadline_date


def _has_cycle(adjacency: dict[str, list[str]]) -> bool:
    """Detect cycles in task dependency graph via three-color DFS."""
    unvisited, visiting, visited = 0, 1, 2
    state: dict[str, int] = {node: unvisited for node in adjacency}

    def dfs(node: str) -> bool:
        state[node] = visiting
        for dep in adjacency.get(node, []):
            if dep not in state:
                continue
            dep_state = state[dep]
            if dep_state == visiting:
                return True
            if dep_state == unvisited and dfs(dep):
                return True
        state[node] = visited
        return False

    return any(state[node] == unvisited and dfs(node) for node in adjacency)


def evaluate_requirements(
    requirements: list[ExtractedRequirement],
    sources_by_id: dict[str, SourceDocument],
    confirmed_facts: Mapping[str, object],
    *,
    adapter_gaps: list[SourceGap] | None = None,
    as_of: date | None = None,
) -> tuple[list[RequirementEvaluation], AgentError | None]:
    """Deterministically evaluate extracted requirements into the four-state contract."""
    evaluations: list[RequirementEvaluation] = []
    missing_fields: list[str] = []
    has_review_gap = False
    all_requirement_ids = [req.requirement_id for req in requirements]

    for req in requirements:
        source_issues = _collect_source_issues(req, sources_by_id)
        if req.is_ambiguous or source_issues:
            has_review_gap = True
            reason = (
                "；".join(source_issues) if source_issues else "条款含义需结合原文确认"
            )
            evaluations.append(
                RequirementEvaluation(
                    requirement_id=req.requirement_id,
                    title=req.title,
                    status=EvaluationStatus.NEEDS_USER_REVIEW,
                    reason=reason,
                    basis=req.basis,
                    scope=req.scope,
                )
            )
            continue

        ev = _evaluate_single_requirement(req, confirmed_facts, as_of)
        if adapter_gaps:
            matched_gaps = [
                gap
                for gap in adapter_gaps
                if gap.gap_type != "missing_personal_fact"
                and gap_matches_requirement(
                    req, gap, all_requirement_ids=all_requirement_ids
                )
            ]
            if matched_gaps:
                ev = _reconcile_with_adapter_gaps(
                    req, ev, matched_gaps, confirmed_facts
                )
        evaluations.append(ev)
        if ev.status == EvaluationStatus.MISSING_INFO:
            for f in ev.missing_fields:
                if f not in missing_fields:
                    missing_fields.append(f)
        elif ev.status == EvaluationStatus.NEEDS_USER_REVIEW:
            has_review_gap = True

    if missing_fields:
        return evaluations, AgentError(
            code=AgentErrorCode.MISSING_PERSONAL_FACT,
            message="部分要求缺少已确认个人事实，需用户补充后复查",
            missing_fields=missing_fields,
        )

    if has_review_gap:
        return evaluations, AgentError(
            code=AgentErrorCode.RULE_CONFLICT_OR_AMBIGUOUS,
            message="部分来源或条款存在缺项或歧义，待用户核对",
        )

    return evaluations, None


def _reconcile_with_adapter_gaps(
    req: ExtractedRequirement,
    ev: RequirementEvaluation,
    matched_gaps: list[SourceGap],
    confirmed_facts: Mapping[str, object],
) -> RequirementEvaluation:
    rank_excludes_paths = (
        ev.status == EvaluationStatus.NOT_MATCHED
        and _rank_excludes_all_paths(req, confirmed_facts)
    )
    blocking_gaps = [
        gap
        for gap in matched_gaps
        if _gap_affects_conclusion(req, gap, rank_excludes_paths=rank_excludes_paths)
    ]
    if not blocking_gaps:
        return ev
    if ev.status == EvaluationStatus.NOT_MATCHED:
        blocking_gaps = [
            gap
            for gap in blocking_gaps
            if gap.gap_type in CRITICAL_BASIS_GAP_TYPES
            or gap.gap_type == "missing_attachment"
        ]
        if blocking_gaps and rank_excludes_paths:
            blocking_gaps = [
                gap
                for gap in blocking_gaps
                if gap.gap_type not in {"missing_basis", "ambiguous_clause"}
                or gap.affects_applicability is True
                or "gpa.rank" in (gap.affected_fact_keys or [])
            ]
        if not blocking_gaps:
            return ev
    elif ev.status != EvaluationStatus.MATCHED:
        return ev

    gap_notes = "；".join(
        dict.fromkeys(
            gap.description.strip() for gap in blocking_gaps if gap.description.strip()
        )
    )
    reason = (
        "条款或来源存在关键缺口，待用户核对"
        if ev.status == EvaluationStatus.NOT_MATCHED
        else "存在未核验缺口，待用户核对"
    )
    if gap_notes:
        reason = f"{reason}：{gap_notes}"
    return ev.model_copy(
        update={"status": EvaluationStatus.NEEDS_USER_REVIEW, "reason": reason}
    )


def _gap_affects_conclusion(
    req: ExtractedRequirement, gap: SourceGap, *, rank_excludes_paths: bool
) -> bool:
    """Scope explicit clause gaps without bypassing source or applicability checks."""
    if not rank_excludes_paths:
        return True
    if gap.gap_type in {"repost_only", "expired_source", "read_failed"}:
        return True
    if gap.affects_applicability is not False or gap.affected_fact_keys is None:
        return True
    if not gap.affected_fact_keys:
        return gap.gap_type not in {"missing_basis", "missing_attachment"}
    known_fact_keys = set(req.required_fact_keys)
    if req.field_key is not None:
        known_fact_keys.add(req.field_key)
    if not set(gap.affected_fact_keys).issubset(known_fact_keys):
        return True
    return not (rank_excludes_paths and "gpa.rank" not in gap.affected_fact_keys)


def _rank_excludes_all_paths(
    req: ExtractedRequirement, confirmed_facts: Mapping[str, object]
) -> bool:
    if req.rule_kind != "any_of" or req.field_key != "gpa.rank":
        return False
    parsed, _ = _parse_any_of_params(req.rule_parameters)
    if parsed is None:
        return False
    all_required, paths = parsed

    def rank_failed(check: _ConditionCheck) -> bool:
        return (
            check.fact == "gpa.rank"
            and check.title is None
            and check.operator in {"<", "<="}
            and _evaluate_condition_check(check, confirmed_facts)[0] == "failed"
        )

    return any(rank_failed(check) for check in all_required) or all(
        any(rank_failed(check) for check in checks) for _, checks in paths
    )


def _evaluate_single_requirement(
    req: ExtractedRequirement,
    confirmed_facts: Mapping[str, object],
    as_of: date | None,
) -> RequirementEvaluation:
    kind = req.rule_kind
    params = req.rule_parameters

    if kind == "coverage_gap":
        docs = [str(d) for d in params.get("missing_documents", [])]
        return RequirementEvaluation(
            requirement_id=req.requirement_id,
            title=req.title,
            status=EvaluationStatus.NEEDS_USER_REVIEW,
            reason="缺少上位依据文件" + (f"：{', '.join(docs)}" if docs else ""),
            missing_fields=docs,
            basis=req.basis,
            scope=req.scope,
        )

    if kind == "fixed_deadline":
        return _eval_fixed_deadline(req, params, confirmed_facts)

    if kind == "relative_deadline":
        return _eval_relative_deadline(req, params, confirmed_facts)

    if kind == "notice_deadline":
        return _eval_notice_deadline(req, params, confirmed_facts)

    if kind == "any_minimum":
        return _eval_any_minimum(req, params, confirmed_facts)

    if kind == "any_of":
        return _eval_any_of(req, params, confirmed_facts)

    if kind == "materials":
        return _eval_materials(req, params, confirmed_facts)

    if kind == "letters":
        return _eval_letters(req, params, confirmed_facts)

    if kind == "experience":
        return _eval_experience(req, params, confirmed_facts, as_of)

    if kind == "catalog_row":
        return RequirementEvaluation(
            requirement_id=req.requirement_id,
            title=req.title,
            status=EvaluationStatus.MATCHED,
            reason="目录条目与来源依据已确认",
            basis=req.basis,
            scope=req.scope,
        )

    return _eval_legacy(req, confirmed_facts)


def _eval_fixed_deadline(
    req: ExtractedRequirement,
    params: dict[str, Any],
    confirmed_facts: Mapping[str, object],
) -> RequirementEvaluation:
    raw_before = params.get("before", req.official_deadline)
    due = _parse_aware_datetime(raw_before)
    if due is None:
        return RequirementEvaluation(
            requirement_id=req.requirement_id,
            title=req.title,
            status=EvaluationStatus.NEEDS_USER_REVIEW,
            reason="固定期限缺少带时区的有效时间",
            basis=req.basis,
            scope=req.scope,
        )

    fact_key = str(
        params.get("fact")
        or (req.required_fact_keys[0] if req.required_fact_keys else "submitted_at")
    )
    raw_action = confirmed_facts.get(fact_key)
    if _fact_is_missing(raw_action):
        return RequirementEvaluation(
            requirement_id=req.requirement_id,
            title=req.title,
            status=EvaluationStatus.MISSING_INFO,
            reason=f"缺少已确认时间字段：{fact_key}",
            missing_fields=[fact_key],
            basis=req.basis,
            computed_deadline=due,
            scope=req.scope,
        )

    actions = [
        _parse_aware_datetime(candidate["value"])
        for candidate in _fact_candidates(raw_action)
    ]
    op = str(params.get("operator", "<"))
    passed_values = [
        action
        for action in actions
        if action is not None and (action < due if op == "<" else action <= due)
    ]
    if not passed_values and any(action is None for action in actions):
        return RequirementEvaluation(
            requirement_id=req.requirement_id,
            title=req.title,
            status=EvaluationStatus.NEEDS_USER_REVIEW,
            reason=f"时间字段 {fact_key} 格式无法识别或缺少时区",
            basis=req.basis,
            computed_deadline=due,
            scope=req.scope,
        )
    passed = bool(passed_values)
    return RequirementEvaluation(
        requirement_id=req.requirement_id,
        title=req.title,
        status=EvaluationStatus.MATCHED if passed else EvaluationStatus.NOT_MATCHED,
        reason="操作时间在官方期限内"
        if passed
        else f"操作时间晚于或超出官方期限 ({due.isoformat()})",
        basis=req.basis,
        computed_deadline=due,
        scope=req.scope,
    )


def _eval_relative_deadline(
    req: ExtractedRequirement,
    params: dict[str, Any],
    confirmed_facts: Mapping[str, object],
) -> RequirementEvaluation:
    received_key = params.get("received_fact")
    action_key = params.get("action_fact")
    raw_hours = params.get("duration_hours")
    if (
        not isinstance(received_key, str)
        or not received_key.strip()
        or not isinstance(action_key, str)
        or not action_key.strip()
        or not isinstance(raw_hours, (int, float))
        or isinstance(raw_hours, bool)
        or raw_hours <= 0
    ):
        return RequirementEvaluation(
            requirement_id=req.requirement_id,
            title=req.title,
            status=EvaluationStatus.NEEDS_USER_REVIEW,
            reason="相对时限规则缺少有效的 received_fact、action_fact 或 duration_hours 参数",
            basis=req.basis,
            scope=req.scope,
        )
    duration_hours = float(raw_hours)

    raw_start = _scalar_value(confirmed_facts.get(received_key))
    if _is_missing(raw_start):
        return RequirementEvaluation(
            requirement_id=req.requirement_id,
            title=req.title,
            status=EvaluationStatus.MISSING_INFO,
            reason=f"缺少触发时点：{received_key}",
            missing_fields=[received_key],
            basis=req.basis,
            computed_deadline=None,
            scope=req.scope,
        )

    start = _parse_aware_datetime(raw_start)
    if start is None:
        return RequirementEvaluation(
            requirement_id=req.requirement_id,
            title=req.title,
            status=EvaluationStatus.NEEDS_USER_REVIEW,
            reason=f"触发时点 {received_key} 缺少时区或格式无效",
            basis=req.basis,
            scope=req.scope,
        )

    due = start + timedelta(hours=duration_hours)
    raw_action = _scalar_value(confirmed_facts.get(action_key))
    if _is_missing(raw_action):
        return RequirementEvaluation(
            requirement_id=req.requirement_id,
            title=req.title,
            status=EvaluationStatus.MISSING_INFO,
            reason=f"缺少确认操作时点：{action_key}",
            missing_fields=[action_key],
            basis=req.basis,
            computed_deadline=due,
            scope=req.scope,
        )

    action = _parse_aware_datetime(raw_action)
    if action is None:
        return RequirementEvaluation(
            requirement_id=req.requirement_id,
            title=req.title,
            status=EvaluationStatus.NEEDS_USER_REVIEW,
            reason=f"操作时点 {action_key} 缺少时区或格式无效",
            basis=req.basis,
            computed_deadline=due,
            scope=req.scope,
        )

    passed = start <= action <= due
    return RequirementEvaluation(
        requirement_id=req.requirement_id,
        title=req.title,
        status=EvaluationStatus.MATCHED if passed else EvaluationStatus.NOT_MATCHED,
        reason="在相对时限内完成确认"
        if passed
        else f"已超出 {int(duration_hours)} 小时时限 ({due.isoformat()})",
        basis=req.basis,
        computed_deadline=due,
        scope=req.scope,
    )


def _eval_notice_deadline(
    req: ExtractedRequirement,
    params: dict[str, Any],
    confirmed_facts: Mapping[str, object],
) -> RequirementEvaluation:
    deadline_key = params.get("deadline_fact")
    action_key = params.get("action_fact")
    if (
        not isinstance(deadline_key, str)
        or not deadline_key.strip()
        or not isinstance(action_key, str)
        or not action_key.strip()
    ):
        return RequirementEvaluation(
            requirement_id=req.requirement_id,
            title=req.title,
            status=EvaluationStatus.NEEDS_USER_REVIEW,
            reason="通知时限规则缺少有效的 deadline_fact 或 action_fact 参数",
            basis=req.basis,
            scope=req.scope,
        )

    raw_due = _scalar_value(confirmed_facts.get(deadline_key))
    if _is_missing(raw_due):
        return RequirementEvaluation(
            requirement_id=req.requirement_id,
            title=req.title,
            status=EvaluationStatus.MISSING_INFO,
            reason=f"缺少通知截止时间：{deadline_key}",
            missing_fields=[deadline_key],
            basis=req.basis,
            computed_deadline=None,
            scope=req.scope,
        )

    due = _parse_aware_datetime(raw_due)
    if due is None:
        return RequirementEvaluation(
            requirement_id=req.requirement_id,
            title=req.title,
            status=EvaluationStatus.NEEDS_USER_REVIEW,
            reason=f"通知截止时间 {deadline_key} 格式无效或缺少时区",
            basis=req.basis,
            scope=req.scope,
        )

    raw_action = _scalar_value(confirmed_facts.get(action_key))
    if _is_missing(raw_action):
        return RequirementEvaluation(
            requirement_id=req.requirement_id,
            title=req.title,
            status=EvaluationStatus.MISSING_INFO,
            reason=f"缺少操作完成时间：{action_key}",
            missing_fields=[action_key],
            basis=req.basis,
            computed_deadline=due,
            scope=req.scope,
        )

    action = _parse_aware_datetime(raw_action)
    if action is None:
        return RequirementEvaluation(
            requirement_id=req.requirement_id,
            title=req.title,
            status=EvaluationStatus.NEEDS_USER_REVIEW,
            reason=f"操作完成时间 {action_key} 格式无效或缺少时区",
            basis=req.basis,
            computed_deadline=due,
            scope=req.scope,
        )

    passed = action <= due
    return RequirementEvaluation(
        requirement_id=req.requirement_id,
        title=req.title,
        status=EvaluationStatus.MATCHED if passed else EvaluationStatus.NOT_MATCHED,
        reason="在通知期限内完成确认"
        if passed
        else f"晚于通知截止时间 ({due.isoformat()})",
        basis=req.basis,
        computed_deadline=due,
        scope=req.scope,
    )


def _eval_any_minimum(
    req: ExtractedRequirement,
    params: dict[str, Any],
    confirmed_facts: Mapping[str, object],
) -> RequirementEvaluation:
    raw_minimum = params.get("minimum")
    if not isinstance(raw_minimum, dict) or not raw_minimum:
        return RequirementEvaluation(
            requirement_id=req.requirement_id,
            title=req.title,
            status=EvaluationStatus.NEEDS_USER_REVIEW,
            reason="任一最低标准规则缺少有效的 minimum 参数映射",
            basis=req.basis,
            scope=req.scope,
        )
    minimum: dict[str, float] = {}
    for key, threshold in raw_minimum.items():
        if (
            not isinstance(key, str)
            or not isinstance(threshold, (int, float))
            or isinstance(threshold, bool)
        ):
            return RequirementEvaluation(
                requirement_id=req.requirement_id,
                title=req.title,
                status=EvaluationStatus.NEEDS_USER_REVIEW,
                reason="任一最低标准规则包含非数值阈值",
                basis=req.basis,
                scope=req.scope,
            )
        minimum[key] = float(threshold)
    operator = str(params.get("operator", ">="))
    qualifier = str(params.get("qualifier", "")).strip()
    qualifier_note = f"（规则限定：{qualifier}）" if qualifier else ""

    invalid_fields: list[str] = []
    missing: list[str] = []
    for key, threshold in minimum.items():
        candidates = _fact_candidates(confirmed_facts.get(key))
        if not candidates:
            missing.append(key)
            continue
        parsed_values = [
            _parse_finite_float(candidate["value"]) for candidate in candidates
        ]
        for parsed, candidate in zip(parsed_values, candidates, strict=True):
            if parsed is None:
                continue
            met = (
                parsed >= float(threshold)
                if operator == ">="
                else parsed > float(threshold)
            )
            if met:
                return RequirementEvaluation(
                    requirement_id=req.requirement_id,
                    title=req.title,
                    status=EvaluationStatus.MATCHED,
                    reason=(
                        f"{key}={_format_scalar(candidate['value'])} "
                        f"满足任一最低要求{qualifier_note}"
                    ),
                    basis=req.basis,
                    scope=req.scope,
                )
        if any(parsed is None for parsed in parsed_values):
            invalid_fields.append(key)
    if missing:
        return RequirementEvaluation(
            requirement_id=req.requirement_id,
            title=req.title,
            status=EvaluationStatus.MISSING_INFO,
            reason=f"尚无达标项，待补充其他可替代项：{', '.join(missing)}{qualifier_note}",
            missing_fields=missing,
            basis=req.basis,
            scope=req.scope,
        )

    if invalid_fields:
        return RequirementEvaluation(
            requirement_id=req.requirement_id,
            title=req.title,
            status=EvaluationStatus.NEEDS_USER_REVIEW,
            reason=f"以下字段格式非有效数值，待核对：{', '.join(invalid_fields)}{qualifier_note}",
            missing_fields=invalid_fields,
            basis=req.basis,
            scope=req.scope,
        )

    return RequirementEvaluation(
        requirement_id=req.requirement_id,
        title=req.title,
        status=EvaluationStatus.NOT_MATCHED,
        reason=f"所有替代项均未达到最低标准{qualifier_note}",
        basis=req.basis,
        scope=req.scope,
    )


_ORDER_OPS = {"<=", "<", ">=", ">"}
_CONDITION_OPS = frozenset({*_ORDER_OPS, "=="})


@dataclass(frozen=True)
class _ConditionCheck:
    fact: str
    operator: str
    value: float | bool | str
    title: str | None = None


def _format_num(value: float) -> str:
    return str(int(value)) if value.is_integer() else f"{value:g}"


def _format_scalar(value: float | bool | str) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return _format_num(float(value))
    return value


def _parse_condition_checks(
    raw_checks: object, *, label: str
) -> tuple[list[_ConditionCheck], str | None]:
    if not isinstance(raw_checks, list):
        return [], f"{label} 须为条件列表"
    checks: list[_ConditionCheck] = []
    for item in raw_checks:
        if not isinstance(item, dict):
            return [], f"{label} 包含非对象条件项"
        raw_fact = item.get("fact")
        if not isinstance(raw_fact, str) or not raw_fact.strip():
            return [], f"{label} 缺少有效的 fact 键名"
        fact = raw_fact.strip()

        operator = item.get("operator")
        if not isinstance(operator, str) or operator not in _CONDITION_OPS:
            return [], f"{label} 的条件 {fact} 使用了不支持的操作符"

        raw_val = item.get("value")
        parsed_val: float | bool | str
        if operator in _ORDER_OPS:
            num_val = _coerce_finite_float(raw_val)
            if num_val is None:
                return [], f"{label} 的比较条件 {fact} 缺少有限数值阈值"
            parsed_val = num_val
        elif isinstance(raw_val, bool):
            parsed_val = raw_val
        elif isinstance(raw_val, (int, float)):
            num_val = _coerce_finite_float(raw_val)
            if num_val is None:
                return [], f"{label} 的等值条件 {fact} 数值阈值超出范围或非有限数值"
            parsed_val = num_val
        elif isinstance(raw_val, str) and raw_val.strip():
            parsed_val = raw_val.strip()
        else:
            return [], f"{label} 的等值条件 {fact} 缺少有效的目标值"

        raw_title = item.get("title")
        if raw_title is not None and (
            not isinstance(raw_title, str) or not raw_title.strip()
        ):
            return [], f"{label} 的条件 {fact} 标题须为非空字符串"
        title = raw_title.strip() if isinstance(raw_title, str) else None

        checks.append(
            _ConditionCheck(
                fact=fact,
                operator=operator,
                value=parsed_val,
                title=title,
            )
        )
    return checks, None


def _parse_any_of_params(
    params: dict[str, Any],
) -> tuple[
    tuple[list[_ConditionCheck], list[tuple[str, list[_ConditionCheck]]]] | None,
    str | None,
]:
    raw_all = params.get("all_required")
    all_required: list[_ConditionCheck] = []
    if raw_all is not None:
        all_required, err = _parse_condition_checks(
            raw_all, label="any_of 规则 all_required"
        )
        if err is not None:
            return None, err

    raw_paths = params.get("paths")
    if not isinstance(raw_paths, list) or not raw_paths:
        return None, "any_of 规则缺少有效的 paths 路径列表"

    paths: list[tuple[str, list[_ConditionCheck]]] = []
    for idx, raw_path in enumerate(raw_paths, start=1):
        if not isinstance(raw_path, dict):
            return None, f"any_of 路径 {idx} 须为对象"
        raw_checks = raw_path.get("checks")
        if not isinstance(raw_checks, list) or not raw_checks:
            return None, f"any_of 路径 {idx} 缺少有效条件列表 checks"
        checks, err = _parse_condition_checks(raw_checks, label=f"any_of 路径 {idx}")
        if err is not None:
            return None, err
        raw_label = raw_path.get("label")
        label = (
            raw_label.strip()
            if isinstance(raw_label, str) and raw_label.strip()
            else f"路径 {idx}"
        )
        paths.append((label, checks))

    return (all_required, paths), None


def _evaluate_condition_check(
    check: _ConditionCheck,
    confirmed_facts: Mapping[str, object],
) -> tuple[Literal["passed", "failed", "missing", "invalid"], str]:
    candidates = _fact_candidates(confirmed_facts.get(check.fact))
    if not candidates:
        return "missing", check.fact

    title_unknown = False
    if check.title is not None:
        title_unknown = any(
            candidate.get("title") is None
            and _evaluate_scalar_condition(check, candidate)[0] is not False
            for candidate in candidates
        )
        candidates = [
            candidate
            for candidate in candidates
            if _title_matches(candidate.get("title"), check.title)
        ]
        if not candidates:
            if title_unknown:
                return "invalid", check.fact
            return "failed", f"{check.fact} 无标题匹配「{check.title}」的记录"

    outcomes: list[tuple[bool | None, str]] = [
        _evaluate_scalar_condition(check, candidate) for candidate in candidates
    ]
    for ok, detail in outcomes:
        if ok is True:
            return "passed", detail
    if title_unknown or any(ok is None for ok, _ in outcomes):
        return "invalid", check.fact
    _, detail = outcomes[0]
    return "failed", detail


def _evaluate_scalar_condition(
    check: _ConditionCheck,
    candidate: dict[str, Any],
) -> tuple[bool | None, str]:
    raw_val = candidate["value"]
    label = _fact_label(check.fact, candidate.get("title"))
    expr = f"{label} {check.operator} {_format_scalar(check.value)}"

    if check.operator in _ORDER_OPS:
        actual = _parse_finite_float(raw_val)
        if actual is None:
            return None, check.fact
        target = float(check.value)
        if check.operator == "<=":
            ok = actual <= target
        elif check.operator == "<":
            ok = actual < target
        elif check.operator == ">=":
            ok = actual >= target
        else:
            ok = actual > target
        actual_text = _format_num(actual)
        return (
            ok,
            f"{label}={actual_text} {check.operator} {_format_num(target)}"
            if ok
            else f"{label}={actual_text} 未满足 {expr}",
        )

    if isinstance(check.value, bool):
        if isinstance(raw_val, bool):
            actual_bool = raw_val
        elif isinstance(raw_val, str) and raw_val.strip().lower() in {"true", "false"}:
            actual_bool = raw_val.strip().lower() == "true"
        else:
            return None, check.fact
        actual_text = "true" if actual_bool else "false"
        ok = actual_bool is check.value
    elif isinstance(check.value, (int, float)):
        actual = _parse_finite_float(raw_val)
        if actual is None:
            return None, check.fact
        actual_text = _format_num(actual)
        ok = actual == float(check.value)
    else:
        if not isinstance(raw_val, str) or not raw_val.strip():
            return None, check.fact
        actual_text = raw_val.strip()
        ok = actual_text.lower() == check.value.lower()

    return (
        ok,
        f"{label}={actual_text} == {_format_scalar(check.value)}"
        if ok
        else f"{label}={actual_text} 未满足 {expr}",
    )


def _evaluate_check_group(
    checks: list[_ConditionCheck],
    confirmed_facts: Mapping[str, object],
) -> tuple[list[str], list[str], list[str], list[str]]:
    passed: list[str] = []
    failed: list[str] = []
    missing: list[str] = []
    invalid: list[str] = []
    for check in checks:
        outcome, detail = _evaluate_condition_check(check, confirmed_facts)
        if outcome == "passed":
            passed.append(detail)
        elif outcome == "failed":
            failed.append(detail)
        elif outcome == "missing":
            missing.append(detail)
        else:
            invalid.append(detail)
    return passed, failed, missing, invalid


def _condition_implies(stronger: _ConditionCheck, weaker: _ConditionCheck) -> bool:
    if stronger.fact != weaker.fact:
        return False
    if stronger.title != weaker.title:
        return False
    if stronger == weaker:
        return True

    s_val = stronger.value
    w_val = weaker.value
    s_op = stronger.operator
    w_op = weaker.operator

    if s_op in {"<=", "<"} and w_op in {"<=", "<"}:
        if (
            isinstance(s_val, bool)
            or isinstance(w_val, bool)
            or not isinstance(s_val, (int, float))
            or not isinstance(w_val, (int, float))
        ):
            return False
        s_num = float(s_val)
        w_num = float(w_val)
        return s_num < w_num or (s_num == w_num and (s_op == "<" or w_op == "<="))

    if s_op in {">=", ">"} and w_op in {">=", ">"}:
        if (
            isinstance(s_val, bool)
            or isinstance(w_val, bool)
            or not isinstance(s_val, (int, float))
            or not isinstance(w_val, (int, float))
        ):
            return False
        s_num = float(s_val)
        w_num = float(w_val)
        return s_num > w_num or (s_num == w_num and (s_op == ">" or w_op == ">="))

    if (
        s_op == "=="
        and w_op in _ORDER_OPS
        and not isinstance(s_val, bool)
        and isinstance(s_val, (int, float))
        and not isinstance(w_val, bool)
        and isinstance(w_val, (int, float))
    ):
        s_num = float(s_val)
        w_num = float(w_val)
        if w_op == "<=":
            return s_num <= w_num
        if w_op == "<":
            return s_num < w_num
        if w_op == ">=":
            return s_num >= w_num
        return s_num > w_num

    if s_op == "==" and w_op == "==":
        if isinstance(s_val, bool) or isinstance(w_val, bool):
            return (
                isinstance(s_val, bool) and isinstance(w_val, bool) and s_val is w_val
            )
        if isinstance(s_val, (int, float)) and isinstance(w_val, (int, float)):
            return float(s_val) == float(w_val)
        if isinstance(s_val, str) and isinstance(w_val, str):
            return s_val.lower() == w_val.lower()
        return False

    return False


def _path_subsumes(
    weaker_checks: list[_ConditionCheck], stronger_checks: list[_ConditionCheck]
) -> bool:
    return all(
        any(_condition_implies(sb, wa) for sb in stronger_checks)
        for wa in weaker_checks
    )


def _has_subsumed_any_of_paths(
    paths: list[tuple[str, list[_ConditionCheck]]],
) -> bool:
    if len(paths) < 2:
        return False
    return any(
        _path_subsumes(paths[i][1], paths[j][1])
        for i in range(len(paths))
        for j in range(len(paths))
        if i != j
    )


def _eval_any_of(
    req: ExtractedRequirement,
    params: dict[str, Any],
    confirmed_facts: Mapping[str, object],
) -> RequirementEvaluation:
    parsed, parse_error = _parse_any_of_params(params)
    if parsed is None:
        return RequirementEvaluation(
            requirement_id=req.requirement_id,
            title=req.title,
            status=EvaluationStatus.NEEDS_USER_REVIEW,
            reason=parse_error or "any_of 规则参数无效",
            basis=req.basis,
            scope=req.scope,
        )

    all_required, paths = parsed
    if _has_subsumed_any_of_paths(paths):
        return RequirementEvaluation(
            requirement_id=req.requirement_id,
            title=req.title,
            status=EvaluationStatus.NEEDS_USER_REVIEW,
            reason="any_of 规则多条路径存在条件包含或缺少区分项，无法自动判定，待用户核对原条款",
            basis=req.basis,
            scope=req.scope,
        )

    modeled_keys = set(
        expand_fact_keys(
            {c.fact for c in all_required}
            | {c.fact for _, checks in paths for c in checks}
        )
    )
    extra_required_keys = list(
        dict.fromkeys(
            k.strip()
            for k in req.required_fact_keys
            if isinstance(k, str) and k.strip() and k.strip() not in modeled_keys
        )
    )
    extra_missing = [
        k for k in extra_required_keys if _fact_is_missing(confirmed_facts.get(k))
    ]

    req_passed, req_failed, req_missing, req_invalid = _evaluate_check_group(
        all_required, confirmed_facts
    )
    if req_failed:
        return RequirementEvaluation(
            requirement_id=req.requirement_id,
            title=req.title,
            status=EvaluationStatus.NOT_MATCHED,
            reason=f"未满足前置条件：{'；'.join(req_failed)}",
            basis=req.basis,
            scope=req.scope,
        )

    passed_paths: list[tuple[str, list[str]]] = []
    pending_paths: list[tuple[str, list[str], list[str]]] = []
    failed_paths: list[tuple[str, list[str]]] = []
    invalid_paths: list[tuple[str, list[str]]] = []

    for label, checks in paths:
        p_passed, p_failed, p_missing, p_invalid = _evaluate_check_group(
            checks, confirmed_facts
        )
        if p_failed:
            failed_paths.append((label, p_failed))
        elif p_invalid:
            invalid_paths.append((label, p_invalid))
        elif p_missing:
            pending_paths.append((label, p_passed, p_missing))
        else:
            passed_paths.append((label, p_passed))

    if passed_paths:
        label, p_passed = passed_paths[0]
        if req_invalid:
            dedup_invalid = list(dict.fromkeys(req_invalid))
            return RequirementEvaluation(
                requirement_id=req.requirement_id,
                title=req.title,
                status=EvaluationStatus.NEEDS_USER_REVIEW,
                reason=f"以下前置字段格式无效，待核对：{', '.join(dedup_invalid)}",
                missing_fields=dedup_invalid,
                basis=req.basis,
                scope=req.scope,
            )
        if req_missing:
            dedup_missing = list(dict.fromkeys([*req_missing, *extra_missing]))
            return RequirementEvaluation(
                requirement_id=req.requirement_id,
                title=req.title,
                status=EvaluationStatus.MISSING_INFO,
                reason=(
                    f"已核验 {label}（{'；'.join(p_passed)}）；"
                    f"待补充前置条件：{', '.join(dedup_missing)}"
                ),
                missing_fields=dedup_missing,
                basis=req.basis,
                scope=req.scope,
            )
        verified = [*req_passed, *p_passed]
        if extra_missing:
            return RequirementEvaluation(
                requirement_id=req.requirement_id,
                title=req.title,
                status=EvaluationStatus.MISSING_INFO,
                reason=(
                    f"已核验 {label}（{'；'.join(verified)}）；"
                    f"待补充其余必需条件：{', '.join(extra_missing)}"
                ),
                missing_fields=extra_missing,
                basis=req.basis,
                scope=req.scope,
            )
        if extra_required_keys:
            return RequirementEvaluation(
                requirement_id=req.requirement_id,
                title=req.title,
                status=EvaluationStatus.NEEDS_USER_REVIEW,
                reason=(
                    f"已核验 {label}（{'；'.join(verified)}）；"
                    f"存在未纳入可执行规则核验的必需个人事实：{', '.join(extra_required_keys)}，待用户核对"
                ),
                basis=req.basis,
                scope=req.scope,
            )
        return RequirementEvaluation(
            requirement_id=req.requirement_id,
            title=req.title,
            status=EvaluationStatus.MATCHED,
            reason=f"满足条件（{label}）：{'；'.join(verified)}",
            basis=req.basis,
            scope=req.scope,
        )

    if len(failed_paths) == len(paths):
        failed_summary = "；".join(
            f"{label}（{'；'.join(msgs)}）" for label, msgs in failed_paths
        )
        return RequirementEvaluation(
            requirement_id=req.requirement_id,
            title=req.title,
            status=EvaluationStatus.NOT_MATCHED,
            reason=f"未满足任一路径条件：{failed_summary}",
            basis=req.basis,
            scope=req.scope,
        )

    if req_invalid:
        dedup_invalid = list(
            dict.fromkeys([*req_invalid, *(f for _, inv in invalid_paths for f in inv)])
        )
        return RequirementEvaluation(
            requirement_id=req.requirement_id,
            title=req.title,
            status=EvaluationStatus.NEEDS_USER_REVIEW,
            reason=f"以下字段格式无效，待核对：{', '.join(dedup_invalid)}",
            missing_fields=dedup_invalid,
            basis=req.basis,
            scope=req.scope,
        )

    if pending_paths:
        dedup_missing = list(
            dict.fromkeys(
                [
                    *req_missing,
                    *(f for _, _, pm in pending_paths for f in pm),
                    *extra_missing,
                ]
            )
        )
        verified = list(
            dict.fromkeys(
                [*req_passed, *(chk for _, pp, _ in pending_paths for chk in pp)]
            )
        )
        reason = (
            f"已核验 {'；'.join(verified)}；待补充：{', '.join(dedup_missing)}"
            if verified
            else f"缺少已确认条件信息：{', '.join(dedup_missing)}"
        )
        return RequirementEvaluation(
            requirement_id=req.requirement_id,
            title=req.title,
            status=EvaluationStatus.MISSING_INFO,
            reason=reason,
            missing_fields=dedup_missing,
            basis=req.basis,
            scope=req.scope,
        )

    dedup_invalid = list(dict.fromkeys(f for _, inv in invalid_paths for f in inv))
    return RequirementEvaluation(
        requirement_id=req.requirement_id,
        title=req.title,
        status=EvaluationStatus.NEEDS_USER_REVIEW,
        reason=f"以下字段格式无效，待核对：{', '.join(dedup_invalid)}",
        missing_fields=dedup_invalid,
        basis=req.basis,
        scope=req.scope,
    )


def _eval_materials(
    req: ExtractedRequirement,
    params: dict[str, Any],
    confirmed_facts: Mapping[str, object],
) -> RequirementEvaluation:
    raw_required = params.get("required_facts")
    param_keys: list[str] = []
    if raw_required is not None:
        if not isinstance(raw_required, list):
            return RequirementEvaluation(
                requirement_id=req.requirement_id,
                title=req.title,
                status=EvaluationStatus.NEEDS_USER_REVIEW,
                reason="材料规则缺少有效的 required_facts 列表，待用户结合原文核对",
                basis=req.basis,
                scope=req.scope,
            )
        for item in raw_required:
            if not isinstance(item, str) or not item.strip():
                return RequirementEvaluation(
                    requirement_id=req.requirement_id,
                    title=req.title,
                    status=EvaluationStatus.NEEDS_USER_REVIEW,
                    reason="材料规则 required_facts 须全部为非空字符串键，待用户结合原文核对",
                    basis=req.basis,
                    scope=req.scope,
                )
            param_keys.append(item.strip())
    merged = [
        *param_keys,
        *[
            k.strip()
            for k in req.required_fact_keys
            if isinstance(k, str) and k.strip()
        ],
    ]
    required = list(dict.fromkeys(merged))
    if not required:
        return RequirementEvaluation(
            requirement_id=req.requirement_id,
            title=req.title,
            status=EvaluationStatus.NEEDS_USER_REVIEW,
            reason="材料规则缺少必需核验项定义，待用户结合原文核对",
            basis=req.basis,
            scope=req.scope,
        )
    gaps = [
        k
        for k in required
        if not any(
            candidate["value"] is True
            for candidate in _fact_candidates(confirmed_facts.get(k))
        )
    ]
    if gaps:
        return RequirementEvaluation(
            requirement_id=req.requirement_id,
            title=req.title,
            status=EvaluationStatus.MISSING_INFO,
            reason=f"缺少已确认材料或条件：{', '.join(gaps)}",
            missing_fields=gaps,
            basis=req.basis,
            scope=req.scope,
        )
    return RequirementEvaluation(
        requirement_id=req.requirement_id,
        title=req.title,
        status=EvaluationStatus.MATCHED,
        reason="所需材料与已确认事实齐全",
        basis=req.basis,
        scope=req.scope,
    )


def _eval_letters(
    req: ExtractedRequirement,
    params: dict[str, Any],
    confirmed_facts: Mapping[str, object],
) -> RequirementEvaluation:
    accepted_ranks = set(params.get("accepted_ranks", []))
    checks: dict[str, object] = params.get("checks", {})
    min_distinct = int(params.get("min_distinct", 1))
    doc_name = str(params.get("document_name", "推荐信"))

    raw_letters = _scalar_value(confirmed_facts.get("letters"))
    eligible: set[str] = set()
    if isinstance(raw_letters, list):
        for letter in raw_letters:
            if not isinstance(letter, dict):
                continue
            alias = letter.get("alias")
            if not isinstance(alias, str) or not alias:
                continue
            if accepted_ranks and letter.get("rank") not in accepted_ranks:
                continue
            if all(letter.get(k) is expected for k, expected in checks.items()):
                eligible.add(alias)

    shortfall = min_distinct - len(eligible)
    if shortfall > 0:
        gap_text = f"合规{doc_name}还缺{shortfall}份"
        return RequirementEvaluation(
            requirement_id=req.requirement_id,
            title=req.title,
            status=EvaluationStatus.MISSING_INFO,
            reason=gap_text,
            missing_fields=[gap_text],
            basis=req.basis,
            scope=req.scope,
        )

    return RequirementEvaluation(
        requirement_id=req.requirement_id,
        title=req.title,
        status=EvaluationStatus.MATCHED,
        reason=f"合规{doc_name}数量已达到 {min_distinct} 份",
        basis=req.basis,
        scope=req.scope,
    )


def _eval_experience(
    req: ExtractedRequirement,
    params: dict[str, Any],
    confirmed_facts: Mapping[str, object],
    as_of: date | None,
) -> RequirementEvaluation:
    raw_kind = params.get("kind")
    if not isinstance(raw_kind, str) or raw_kind not in EXPERIENCE_KINDS:
        return RequirementEvaluation(
            requirement_id=req.requirement_id,
            title=req.title,
            status=EvaluationStatus.NEEDS_USER_REVIEW,
            reason="个人经历规则缺少有效的 kind 参数",
            basis=req.basis,
            scope=req.scope,
        )
    thresholds: dict[str, float] = {}
    for name, default in (("min_count", 1), ("min_months", 0), ("min_hours", 0)):
        raw = params.get(name, default)
        if (
            isinstance(raw, bool)
            or not isinstance(raw, (int, float))
            or not math.isfinite(float(raw))
            or raw < 0
        ):
            return RequirementEvaluation(
                requirement_id=req.requirement_id,
                title=req.title,
                status=EvaluationStatus.NEEDS_USER_REVIEW,
                reason=f"个人经历规则参数 {name} 须为非负数值",
                basis=req.basis,
                scope=req.scope,
            )
        thresholds[name] = float(raw)
    if not any(thresholds.values()):
        thresholds["min_count"] = 1.0

    experiences = _fact_candidates(confirmed_facts.get("experience"))
    label = EXPERIENCE_KINDS[raw_kind]
    matched_values = [
        candidate["value"]
        for candidate in experiences
        if isinstance(candidate["value"], dict)
        and candidate["value"].get("kind") == raw_kind
    ]
    if not matched_values:
        return RequirementEvaluation(
            requirement_id=req.requirement_id,
            title=req.title,
            status=EvaluationStatus.MISSING_INFO,
            reason=f"缺少已确认的{label}经历",
            missing_fields=[f"experience.{raw_kind}"],
            basis=req.basis,
            scope=req.scope,
        )

    count = len(matched_values)
    total_months = 0.0
    total_hours = 0.0
    hours_unknown = False
    for value in matched_values:
        try:
            total_months += experience_months(value, as_of or date.today())
        except (KeyError, ValueError):
            return RequirementEvaluation(
                requirement_id=req.requirement_id,
                title=req.title,
                status=EvaluationStatus.NEEDS_USER_REVIEW,
                reason=f"部分{label}经历的起止日期无效，待用户核对",
                basis=req.basis,
                scope=req.scope,
            )
        hours = value.get("hours")
        if isinstance(hours, (int, float)) and not isinstance(hours, bool):
            total_hours += float(hours)
        elif hours is None:
            hours_unknown = True

    met_count = count >= thresholds["min_count"]
    met_months = total_months >= thresholds["min_months"]
    met_hours = total_hours >= thresholds["min_hours"]
    summary = f"{label} {count} 段，累计 {total_months:.1f} 个月" + (
        f"，累计 {total_hours:g} 小时" if thresholds["min_hours"] else ""
    )

    if met_count and met_months and met_hours:
        return RequirementEvaluation(
            requirement_id=req.requirement_id,
            title=req.title,
            status=EvaluationStatus.MATCHED,
            reason=f"{summary}，满足经历要求",
            basis=req.basis,
            scope=req.scope,
        )
    if not met_count:
        reason = f"{summary}，未达到所需 {thresholds['min_count']:g} 段"
    elif not met_months:
        reason = f"{summary}，未达到所需 {thresholds['min_months']:g} 个月"
    elif hours_unknown:
        return RequirementEvaluation(
            requirement_id=req.requirement_id,
            title=req.title,
            status=EvaluationStatus.NEEDS_USER_REVIEW,
            reason=f"{summary}；部分经历未填写时数，无法核对 {thresholds['min_hours']:g} 小时要求",
            basis=req.basis,
            scope=req.scope,
        )
    else:
        reason = f"{summary}，未达到所需 {thresholds['min_hours']:g} 小时"
    return RequirementEvaluation(
        requirement_id=req.requirement_id,
        title=req.title,
        status=EvaluationStatus.NOT_MATCHED,
        reason=reason,
        basis=req.basis,
        scope=req.scope,
    )


def _eval_legacy(
    req: ExtractedRequirement,
    confirmed_facts: Mapping[str, object],
) -> RequirementEvaluation:
    required_keys = list(
        dict.fromkeys(
            k.strip()
            for k in req.required_fact_keys
            if isinstance(k, str) and k.strip()
        )
    )
    if req.official_deadline is not None:
        if not required_keys:
            if req.official_deadline.tzinfo is None:
                return RequirementEvaluation(
                    requirement_id=req.requirement_id,
                    title=req.title,
                    status=EvaluationStatus.NEEDS_USER_REVIEW,
                    reason="官方截止时间缺少时区信息，待用户核对",
                    basis=req.basis,
                    scope=req.scope,
                )
            return RequirementEvaluation(
                requirement_id=req.requirement_id,
                title=req.title,
                status=EvaluationStatus.MATCHED,
                reason="官方截止时间依据已确认",
                basis=req.basis,
                computed_deadline=req.official_deadline,
                scope=req.scope,
            )
        if len(required_keys) == 1:
            fact_key = required_keys[0]
            raw_val = _scalar_value(confirmed_facts.get(fact_key))
            if _is_missing(raw_val):
                return RequirementEvaluation(
                    requirement_id=req.requirement_id,
                    title=req.title,
                    status=EvaluationStatus.MISSING_INFO,
                    reason=f"缺少已确认个人字段：{fact_key}",
                    missing_fields=[fact_key],
                    basis=req.basis,
                    computed_deadline=req.official_deadline,
                    scope=req.scope,
                )
            parsed = _parse_aware_datetime(raw_val)
            if parsed is not None and req.official_deadline.tzinfo is not None:
                passed = parsed < req.official_deadline
                return RequirementEvaluation(
                    requirement_id=req.requirement_id,
                    title=req.title,
                    status=EvaluationStatus.MATCHED
                    if passed
                    else EvaluationStatus.NOT_MATCHED,
                    reason="操作时间在官方期限内" if passed else "操作时间超出官方期限",
                    basis=req.basis,
                    computed_deadline=req.official_deadline,
                    scope=req.scope,
                )
            return RequirementEvaluation(
                requirement_id=req.requirement_id,
                title=req.title,
                status=EvaluationStatus.NEEDS_USER_REVIEW,
                reason=f"时间字段 {fact_key} 格式无法识别或缺少时区",
                basis=req.basis,
                computed_deadline=req.official_deadline,
                scope=req.scope,
            )

        req_missing = [
            k for k in required_keys if _fact_is_missing(confirmed_facts.get(k))
        ]
        if req_missing:
            return RequirementEvaluation(
                requirement_id=req.requirement_id,
                title=req.title,
                status=EvaluationStatus.MISSING_INFO,
                reason=f"缺少已确认个人字段：{', '.join(req_missing)}",
                missing_fields=req_missing,
                basis=req.basis,
                computed_deadline=req.official_deadline,
                scope=req.scope,
            )
        return RequirementEvaluation(
            requirement_id=req.requirement_id,
            title=req.title,
            status=EvaluationStatus.NEEDS_USER_REVIEW,
            reason="期限规则包含多个个人字段且缺少可执行比对规则，待用户核对",
            basis=req.basis,
            computed_deadline=req.official_deadline,
            scope=req.scope,
        )

    if not required_keys:
        return RequirementEvaluation(
            requirement_id=req.requirement_id,
            title=req.title,
            status=EvaluationStatus.NEEDS_USER_REVIEW,
            reason="该要求未定义可执行核验规则与所需个人事实，待用户结合原文核对",
            basis=req.basis,
            scope=req.scope,
        )

    req_missing = [k for k in required_keys if _fact_is_missing(confirmed_facts.get(k))]
    if req_missing:
        return RequirementEvaluation(
            requirement_id=req.requirement_id,
            title=req.title,
            status=EvaluationStatus.MISSING_INFO,
            reason=f"缺少已确认个人字段：{', '.join(req_missing)}",
            missing_fields=req_missing,
            basis=req.basis,
            scope=req.scope,
        )

    false_keys: list[str] = []
    for key in required_keys:
        candidates = _fact_candidates(confirmed_facts.get(key))
        if candidates and all(candidate["value"] is False for candidate in candidates):
            false_keys.append(key)
    if false_keys:
        return RequirementEvaluation(
            requirement_id=req.requirement_id,
            title=req.title,
            status=EvaluationStatus.NOT_MATCHED,
            reason=f"已确认个人条件未满足：{', '.join(false_keys)}",
            basis=req.basis,
            scope=req.scope,
        )

    return RequirementEvaluation(
        requirement_id=req.requirement_id,
        title=req.title,
        status=EvaluationStatus.NEEDS_USER_REVIEW,
        reason=(
            f"已提供个人字段（{', '.join(required_keys)}），"
            "缺少可执行判定规则，待用户结合原文核对"
        ),
        basis=req.basis,
        scope=req.scope,
    )


def _collect_source_issues(
    req: ExtractedRequirement,
    sources_by_id: dict[str, SourceDocument],
) -> list[str]:
    issues: list[str] = []
    required_attachments = set(req.required_attachments)
    for cite in req.basis:
        doc = sources_by_id.get(cite.source_version_id)
        if doc is None:
            issues.append(f"引用来源 {cite.source_version_id} 不存在")
            continue
        if doc.source_status != "active":
            issues.append(f"来源 {doc.title} 当前状态为 {doc.source_status}")
        if doc.auto_check_status in ("failed", "conflict"):
            issues.append(f"来源 {doc.title} 自动检查状态为 {doc.auto_check_status}")
        if doc.is_repost or doc.roi_status == "reposted":
            issues.append(f"来源 {doc.title} 为转载，未经官方原文核验")
        if doc.is_expired or doc.roi_status == "expired":
            issues.append(f"来源 {doc.title} 已过期")
        if doc.roi_status == "ambiguous":
            issues.append(f"来源 {doc.title} 适用范围或表述不明确")
        if required_attachments and doc.missing_attachments:
            relevant_missing = [
                a for a in doc.missing_attachments if a in required_attachments
            ]
            if relevant_missing:
                issues.append(
                    f"来源 {doc.title} 缺失关联附件：{', '.join(relevant_missing)}"
                )
    return issues


def collect_source_gaps(
    sources: list[SourceDocument],
    evaluations: list[RequirementEvaluation],
) -> list[SourceGap]:
    """Collect explicit source and evaluation gaps for UI review."""
    gaps: list[SourceGap] = []
    for doc in sources:
        if doc.is_repost or doc.roi_status == "reposted":
            gaps.append(
                SourceGap(
                    gap_type="repost_only",
                    description=f"来源《{doc.title}》为转载内容，需核对官方原文",
                    source_version_id=doc.source_version_id,
                )
            )
        if doc.is_expired or doc.roi_status == "expired":
            gaps.append(
                SourceGap(
                    gap_type="expired_source",
                    description=f"来源《{doc.title}》已超过适用窗口或标记过期",
                    source_version_id=doc.source_version_id,
                )
            )
        if (
            doc.auto_check_status in ("failed", "conflict")
            or doc.roi_status == "ambiguous"
        ):
            gaps.append(
                SourceGap(
                    gap_type="scope_unclear",
                    description=(
                        f"来源《{doc.title}》状态异常"
                        f"（auto_check={doc.auto_check_status}, roi={doc.roi_status}）"
                    ),
                    source_version_id=doc.source_version_id,
                )
            )
        for att in doc.missing_attachments:
            gaps.append(
                SourceGap(
                    gap_type="missing_attachment",
                    description=f"来源《{doc.title}》缺少附件：{att}",
                    source_version_id=doc.source_version_id,
                )
            )
        for rng in doc.unread_ranges:
            gaps.append(
                SourceGap(
                    gap_type="read_failed",
                    description=f"来源《{doc.title}》存在未读取范围：{rng}",
                    source_version_id=doc.source_version_id,
                )
            )

    for ev in evaluations:
        if ev.status == EvaluationStatus.NEEDS_USER_REVIEW:
            gaps.append(
                SourceGap(
                    gap_type="ambiguous_clause",
                    description=f"{ev.title}：{ev.reason}",
                    source_version_id=ev.basis[0].source_version_id
                    if ev.basis
                    else None,
                    locator=ev.basis[0].locator if ev.basis else None,
                    related_requirement_ids=[ev.requirement_id],
                )
            )
        elif ev.status == EvaluationStatus.MISSING_INFO:
            gap_type = "missing_personal_fact" if ev.missing_fields else "missing_basis"
            gaps.append(
                SourceGap(
                    gap_type=gap_type,
                    description=f"{ev.title}：{ev.reason}",
                    source_version_id=ev.basis[0].source_version_id
                    if ev.basis
                    else None,
                    locator=ev.basis[0].locator if ev.basis else None,
                    related_requirement_ids=[ev.requirement_id],
                )
            )
    return gaps


def merge_model_source_gaps(
    gaps: list[SourceGap], model_gaps: list[SourceGap]
) -> list[SourceGap]:
    """Keep model source findings; evaluation supplies personal fact gaps."""
    merged = list(gaps)
    for gap in model_gaps:
        if gap.gap_type != "missing_personal_fact" and gap not in merged:
            merged.append(gap)
    return merged


def find_expired_plan_tasks(
    plan: CandidatePlan, now: datetime, *, timezone: tzinfo
) -> list[str]:
    """Return task_ids in plan whose official deadline has already passed relative to now."""
    local_now = (
        now.astimezone(timezone)
        if now.tzinfo is not None
        else now.replace(tzinfo=timezone)
    )
    expired_ids: list[str] = []
    for task in plan.tasks:
        deadline_at = task.official_deadline_at or task.official_deadline
        if deadline_at is not None:
            if deadline_at < local_now:
                expired_ids.append(task.task_id)
        elif (
            task.official_deadline_date is not None
            and task.official_deadline_date < local_now.date()
        ):
            expired_ids.append(task.task_id)
    return expired_ids


def _fact_candidates(raw: object) -> list[dict[str, Any]]:
    if isinstance(raw, list):
        if all(
            isinstance(item, dict) and "value" in item and "fact_id" in item
            for item in raw
        ):
            return list(raw)
        return [{"value": raw, "title": None, "fact_id": None}]
    if raw is None:
        return []
    return [{"value": raw, "title": None, "fact_id": None}]


def _scalar_value(raw: object) -> object:
    candidates = _fact_candidates(raw)
    if not candidates:
        return None
    return candidates[0]["value"]


def _fact_is_missing(raw: object) -> bool:
    candidates = _fact_candidates(raw)
    if not candidates:
        return True
    return all(_is_missing(candidate["value"]) for candidate in candidates)


def _title_matches(fact_title: object, required_title: str) -> bool:
    if not isinstance(fact_title, str) or not fact_title.strip():
        return False
    return required_title.strip().casefold() in fact_title.casefold()


def _fact_label(fact_key: str, title: object) -> str:
    if isinstance(title, str) and title.strip():
        return f"{fact_key}「{title.strip()}」"
    return fact_key


def _coerce_finite_float(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        num = float(value)
    except OverflowError:
        return None
    return num if math.isfinite(num) else None


def _parse_finite_float(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return _coerce_finite_float(value)
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return None
        try:
            num = float(stripped)
        except (ValueError, OverflowError):
            return None
        return num if math.isfinite(num) else None
    return None


def _parse_aware_datetime(value: object) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else None
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.strip())
        except ValueError:
            return None
        return parsed if parsed.tzinfo is not None else None
    return None


def _is_missing(value: object) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())
