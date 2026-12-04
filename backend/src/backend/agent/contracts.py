"""REST API contract mappers and HTTP candidate persistence client."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from collections.abc import Iterable
from datetime import date, datetime, tzinfo
from typing import Any, Literal
from uuid import UUID

from backend.agent.model_bridge import collect_referenced_fact_keys
from backend.agent.schemas import (
    BOOLEAN_TEXT_VALUES,
    CandidatePlan,
    CandidateTask,
    EvaluationStatus,
    ExtractedRequirement,
    LocatorKind,
    ObligationType,
    RequirementEvaluation,
    SourceCitation,
    SourceDocument,
    SourceGap,
)

ApiObligationNature = Literal["required", "advised", "optional", "to_verify"]
ApiExtractStatus = Literal["extracted", "checked", "to_review", "rejected"]
ApiLocatorKind = Literal["section", "page", "text_span", "table_row"]

FIELD_KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_.]{1,63}$")

_OBLIGATION_TO_API: dict[ObligationType, ApiObligationNature] = {
    ObligationType.OFFICIAL_REQUIRED: "required",
    ObligationType.OFFICIAL_RECOMMENDED: "advised",
    ObligationType.OPTIONAL: "optional",
    ObligationType.PENDING_VERIFICATION: "to_verify",
}

ApiSelfCheckConclusion = Literal[
    "matched", "not_matched", "missing_info", "needs_user_review"
]

_CONCLUSION_TO_API: dict[EvaluationStatus, ApiSelfCheckConclusion] = {
    EvaluationStatus.MATCHED: "matched",
    EvaluationStatus.NOT_MATCHED: "not_matched",
    EvaluationStatus.MISSING_INFO: "missing_info",
    EvaluationStatus.NEEDS_USER_REVIEW: "needs_user_review",
}


def to_api_obligation(obligation: ObligationType) -> ApiObligationNature:
    """Convert internal ObligationType to PR #41 API obligation_nature enum."""
    return _OBLIGATION_TO_API[obligation]


def to_api_self_check_conclusion(status: EvaluationStatus) -> ApiSelfCheckConclusion:
    """Convert the four-state self-check conclusion to its stored API code."""
    return _CONCLUSION_TO_API[status]


def to_api_extract_status(
    req: ExtractedRequirement,
    evaluation: RequirementEvaluation | None,
) -> ApiExtractStatus:
    """Derive the extraction state of a requirement record.

    extract_status describes how far the extracted record has been verified, and is kept
    apart from the self-check conclusion: ``to_review`` marks an ambiguous clause or an
    unresolved review doubt, ``checked`` means the agreed self-check ran without such a doubt,
    and ``extracted`` means no self-check ran.
    """
    if evaluation is None:
        return "to_review" if req.is_ambiguous else "extracted"
    if req.is_ambiguous or evaluation.status == EvaluationStatus.NEEDS_USER_REVIEW:
        return "to_review"
    return "checked"


def normalize_api_locator_kind(kind: LocatorKind) -> ApiLocatorKind:
    """Normalize LocatorKind for PR #41 EvidenceInput / PlanItemSourceInput."""
    if kind == "list_item":
        return "section"
    return kind


def normalize_field_key(raw_key: str | None, fallback_id: str) -> str:
    """Produce a valid field_key matching ^[a-z][a-z0-9_.]{1,63}$."""
    candidate = (raw_key or fallback_id).strip().lower().replace("-", "_")
    candidate = re.sub(r"[^a-z0-9_.]", "_", candidate)
    if not candidate or not candidate[0].isalpha():
        candidate = f"req_{candidate}"
    if len(candidate) < 2:
        candidate = f"{candidate}_item"
    candidate = candidate[:64]
    if not FIELD_KEY_PATTERN.fullmatch(candidate):
        return "req.item"
    return candidate


def _resolve_citation_uuids(
    cite: SourceCitation,
    sources_by_id: dict[str, SourceDocument],
) -> tuple[str, str]:
    doc = sources_by_id.get(cite.source_version_id)
    if doc is None:
        raise ValueError(f"引用 {cite.source_version_id} 不在当前已加载来源中")
    if (
        cite.source_id is not None
        and doc.source_id is not None
        and cite.source_id != doc.source_id
    ):
        raise ValueError(
            f"引用 {cite.source_version_id} 的 source_id 与真实来源记录不一致"
        )
    if (
        cite.snapshot_id is not None
        and doc.snapshot_id is not None
        and cite.snapshot_id != doc.snapshot_id
    ):
        raise ValueError(
            f"引用 {cite.source_version_id} 的 snapshot_id 与真实来源记录不一致"
        )
    source_id = doc.source_id or cite.source_id
    snapshot_id = doc.snapshot_id or cite.snapshot_id
    if not source_id or not snapshot_id:
        raise ValueError(
            f"引用 {cite.source_version_id} 缺少 UUID 格式的 source_id 或 snapshot_id"
        )
    UUID(source_id)
    UUID(snapshot_id)
    return source_id, snapshot_id


def _format_value_text(
    value_text: str | None,
    value_type: Literal["text", "date", "number", "boolean", "enum"],
) -> str | None:
    if value_text is None:
        return None
    stripped = value_text.strip()
    if value_type == "date":
        if len(stripped) != 10:
            raise ValueError(f"date 类型 value_text 须为 YYYY-MM-DD：{stripped}")
        date.fromisoformat(stripped)
        return stripped
    if value_type == "number":
        if not re.fullmatch(r"-?\d+(?:\.\d+)?", stripped):
            raise ValueError(f"number 类型 value_text 须为无千位分隔符数字：{stripped}")
        return stripped
    if value_type == "boolean":
        if stripped not in BOOLEAN_TEXT_VALUES:
            raise ValueError(f"boolean 类型 value_text 须为 true 或 false：{stripped}")
        return stripped
    return stripped


_SOURCE_WIDE_GAP_TYPES = frozenset(
    {
        "repost_only",
        "expired_source",
        "read_failed",
        "missing_attachment",
    }
)


def _normalize_locator(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _description_mentions_requirement_id(description: str, requirement_id: str) -> bool:
    if not description or not requirement_id:
        return False
    pattern = re.compile(
        rf"(?<![A-Za-z0-9_-]){re.escape(requirement_id)}(?![A-Za-z0-9_-])"
    )
    return pattern.search(description) is not None


def gap_matches_requirement(
    req: ExtractedRequirement,
    gap: SourceGap,
    *,
    all_requirement_ids: Iterable[str] | None = None,
) -> bool:
    """Return whether a SourceGap applies to a specific ExtractedRequirement."""
    if gap.related_requirement_ids:
        return req.requirement_id in gap.related_requirement_ids

    if gap.locator and gap.locator.strip():
        if gap.source_version_id is None:
            return _description_mentions_requirement_id(
                gap.description, req.requirement_id
            )
        norm_locator = _normalize_locator(gap.locator)
        return any(
            cite.source_version_id == gap.source_version_id
            and _normalize_locator(cite.locator) == norm_locator
            for cite in req.basis
        )

    if _description_mentions_requirement_id(gap.description, req.requirement_id):
        return True

    if gap.source_version_id is not None and gap.gap_type in _SOURCE_WIDE_GAP_TYPES:
        if all_requirement_ids is not None and any(
            other_id != req.requirement_id
            and _description_mentions_requirement_id(gap.description, other_id)
            for other_id in all_requirement_ids
        ):
            return False
        cited_versions = {cite.source_version_id for cite in req.basis}
        return gap.source_version_id in cited_versions

    return False


def _gap_payload(
    gap: SourceGap, sources_by_id: dict[str, SourceDocument]
) -> dict[str, Any]:
    doc = sources_by_id.get(gap.source_version_id) if gap.source_version_id else None
    return {
        "gap_type": gap.gap_type,
        "description": gap.description,
        "locator": gap.locator[:300] if gap.locator else None,
        "source_id": doc.source_id if doc is not None else None,
        "snapshot_id": doc.snapshot_id if doc is not None else None,
    }


def _build_self_check_payload(
    req: ExtractedRequirement,
    evaluation: RequirementEvaluation,
    gaps: list[SourceGap],
    sources_by_id: dict[str, SourceDocument],
    *,
    all_requirement_ids: Iterable[str] | None = None,
) -> dict[str, Any]:
    gap_items: list[dict[str, Any]] = []
    for gap in gaps:
        if not gap_matches_requirement(
            req, gap, all_requirement_ids=all_requirement_ids
        ):
            continue
        if (
            gap.gap_type == "ambiguous_clause"
            and not req.is_ambiguous
            and evaluation.status != EvaluationStatus.NEEDS_USER_REVIEW
        ):
            continue
        gap_items.append(_gap_payload(gap, sources_by_id))
    return {
        "conclusion": to_api_self_check_conclusion(evaluation.status),
        "reason": evaluation.reason,
        "missing_fields": list(evaluation.missing_fields),
        "computed_deadline_at": _format_iso_dt(evaluation.computed_deadline),
        "gaps": gap_items,
    }


def build_requirements_batch_payload(
    requirements: list[ExtractedRequirement],
    evaluations: list[RequirementEvaluation],
    sources_by_id: dict[str, SourceDocument],
    gaps: list[SourceGap] | None = None,
) -> dict[str, Any]:
    """Build exact POST /api/v1/matters/{matter_id}/requirements request body.

    Each item carries ``extract_status`` for the extraction state and a separate
    ``self_check`` object for the four-state conclusion, reason, missing facts and gaps.
    """
    eval_by_req = {ev.requirement_id: ev for ev in evaluations}
    all_req_ids = [req.requirement_id for req in requirements]
    payload_items: list[dict[str, Any]] = []

    for req in requirements:
        evidence_list: list[dict[str, Any]] = []
        primary_snapshot_id: str | None = None
        for cite in req.basis:
            source_id, snapshot_id = _resolve_citation_uuids(cite, sources_by_id)
            if primary_snapshot_id is None:
                primary_snapshot_id = snapshot_id
            evidence_list.append(
                {
                    "source_id": source_id,
                    "snapshot_id": snapshot_id,
                    "locator_kind": normalize_api_locator_kind(cite.locator_kind),
                    "locator": cite.locator[:300],
                    "quote": cite.excerpt,
                }
            )

        if primary_snapshot_id is None or not evidence_list:
            raise ValueError(f"要求 {req.requirement_id} 缺少有效的快照证据")

        ev = eval_by_req.get(req.requirement_id)
        extract_status = to_api_extract_status(req, ev)
        self_check = (
            _build_self_check_payload(
                req,
                ev,
                gaps or [],
                sources_by_id,
                all_requirement_ids=all_req_ids,
            )
            if ev is not None
            else None
        )
        value_text = req.value_text
        if (
            value_text is None
            and req.official_deadline is not None
            and req.value_type != "boolean"
        ):
            value_text = req.official_deadline.isoformat()
        formatted_value = _format_value_text(value_text, req.value_type)

        payload_items.append(
            {
                "field_key": normalize_field_key(req.field_key, req.requirement_id),
                "label": req.title[:120],
                "obligation_nature": to_api_obligation(req.obligation),
                "extract_status": extract_status,
                "scope": req.scope[:200] if req.scope else None,
                "value_text": formatted_value,
                "value_type": req.value_type,
                "confidence": req.confidence,
                "snapshot_id": primary_snapshot_id,
                "evidence": evidence_list,
                "self_check": self_check,
            }
        )

    return {"requirements": payload_items}


def build_client_item_id_map(tasks: list[CandidateTask]) -> dict[str, str]:
    """Normalize task IDs to 80-char API client_item_id values and reject blanks or collisions."""
    client_id_map: dict[str, str] = {}
    reverse_client_ids: dict[str, str] = {}
    for task in tasks:
        client_id = task.task_id.strip()[:80].strip()
        if not client_id:
            raise ValueError("任务编号不能为空")
        prev_task_id = reverse_client_ids.get(client_id)
        if prev_task_id is not None and prev_task_id != task.task_id:
            raise ValueError(
                f"任务编号截断至 80 字符后发生冲突：{prev_task_id} 与 {task.task_id}"
            )
        reverse_client_ids[client_id] = task.task_id
        client_id_map[task.task_id] = client_id
    return client_id_map


def build_candidate_plan_create_payload(
    plan: CandidatePlan,
    sources_by_id: dict[str, SourceDocument],
    requirement_id_map: dict[str, str] | None = None,
    *,
    timezone: tzinfo,
    requirements: list[ExtractedRequirement] | None = None,
    known_fact_keys: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Build exact POST /api/v1/matters/{matter_id}/candidate-plans request body."""
    items_payload: list[dict[str, Any]] = []
    req_map = requirement_id_map or {}
    client_id_map = build_client_item_id_map(plan.tasks)

    for task in plan.tasks:
        sources_payload: list[dict[str, Any]] = []
        seen_sources: set[tuple[str, str]] = set()
        for cite in task.basis:
            locator = cite.locator.strip()[:300].strip()
            if not locator:
                continue
            source_id, snapshot_id = _resolve_citation_uuids(cite, sources_by_id)
            source_key = (snapshot_id, locator)
            if source_key in seen_sources:
                continue
            seen_sources.add(source_key)
            sources_payload.append(
                {
                    "source_id": source_id,
                    "snapshot_id": snapshot_id,
                    "locator_kind": normalize_api_locator_kind(cite.locator_kind),
                    "locator": locator,
                    "quote": cite.excerpt,
                }
            )

        deadline_at = task.official_deadline_at or task.official_deadline
        deadline_date = task.official_deadline_date
        if deadline_at is not None:
            local_date = deadline_at.astimezone(timezone).date()
            if deadline_date is None:
                deadline_date = local_date
            elif deadline_date != local_date:
                raise ValueError(
                    f"任务 {task.task_id} 的 official_deadline_date 与 "
                    f"{timezone} 下的时刻日期不一致"
                )

        mapped_req_id: str | None = None
        if task.requirement_id:
            candidate_uuid = req_map.get(task.requirement_id, task.requirement_id)
            UUID(candidate_uuid)
            mapped_req_id = candidate_uuid

        evidence_note = f"所需证据：{task.evidence_required}"
        detail_text = (
            f"{task.detail}\n{evidence_note}" if task.detail else evidence_note
        )

        items_payload.append(
            {
                "client_item_id": client_id_map[task.task_id],
                "title": task.title[:160],
                "detail": detail_text,
                "obligation_nature": to_api_obligation(task.obligation),
                "official_deadline_date": deadline_date.isoformat()
                if deadline_date
                else None,
                "official_deadline_at": _format_iso_dt(deadline_at),
                "suggested_date": task.suggested_date.isoformat()
                if task.suggested_date
                else None,
                "depends_on": [
                    client_id_map[dep]
                    if dep in client_id_map
                    else dep.strip()[:80].strip()
                    for dep in task.depends_on
                ],
                "evidence_required": bool(task.evidence_required),
                "requirement_id": mapped_req_id,
                "sources": sources_payload,
            }
        )

    payload: dict[str, Any] = {
        "items": items_payload,
        "gaps": [_gap_payload(gap, sources_by_id) for gap in plan.gaps],
    }
    if requirements is not None:
        referenced_fact_keys = collect_referenced_fact_keys(
            requirements,
            known_keys=known_fact_keys,
            include_unregistered_dependencies=True,
        )
        if referenced_fact_keys:
            payload["referenced_fact_keys"] = referenced_fact_keys
    return payload


def _format_iso_dt(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


class PersistenceApiError(RuntimeError):
    """Raised when persisting or deciding candidate plans via the backend API fails."""

    def __init__(
        self,
        status_code: int,
        message: str,
        *,
        error_code: str | None = None,
        retryable: bool = False,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code
        self.retryable = retryable
        self.details = details or {}


class HttpCandidatePersistenceClient:
    """HTTP client targeting business API candidate and decision endpoints."""

    def __init__(self, base_url: str, *, timeout_seconds: float = 10.0) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds

    def persist_requirements(
        self, matter_id: str, payload: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """Persist extracted requirements via POST /api/v1/matters/{matter_id}/requirements."""
        data = self._request_json(
            "POST",
            f"{self._base_url}/api/v1/matters/{matter_id}/requirements",
            payload=payload,
        )
        return list(data.get("requirements", []))

    def persist_candidate_plan(
        self, matter_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        """Persist pending candidate plan via POST /api/v1/matters/{matter_id}/candidate-plans."""
        data = self._request_json(
            "POST",
            f"{self._base_url}/api/v1/matters/{matter_id}/candidate-plans",
            payload=payload,
        )
        return dict(data.get("plan", data))

    def get_candidate_plan(self, plan_id: str) -> dict[str, Any]:
        """Read persisted candidate plan via GET /api/v1/candidate-plans/{plan_id}."""
        data = self._request_json(
            "GET", f"{self._base_url}/api/v1/candidate-plans/{plan_id}"
        )
        return dict(data.get("plan", data))

    def confirm_candidate_plan(
        self, plan_id: str, *, operation_id: str
    ) -> dict[str, Any]:
        """Confirm a persisted candidate plan via POST /api/v1/candidate-plans/{plan_id}/confirm."""
        return self._request_json(
            "POST",
            f"{self._base_url}/api/v1/candidate-plans/{plan_id}/confirm",
            headers={"Idempotency-Key": operation_id},
        )

    def reject_candidate_plan(
        self, plan_id: str, *, operation_id: str
    ) -> dict[str, Any]:
        """Reject a persisted candidate plan via POST /api/v1/candidate-plans/{plan_id}/reject."""
        return self._request_json(
            "POST",
            f"{self._base_url}/api/v1/candidate-plans/{plan_id}/reject",
            headers={"Idempotency-Key": operation_id},
        )

    def _request_json(
        self,
        method: str,
        url: str,
        *,
        payload: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        req_headers = dict(headers or {})
        body: bytes | None = None
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            req_headers["Content-Type"] = "application/json"

        request = urllib.request.Request(
            url,
            data=body,
            headers=req_headers,
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                raw = response.read().decode("utf-8")
                return json.loads(raw)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            error_code: str | None = None
            details: dict[str, Any] | None = None
            message = f"后端接口返回 HTTP {exc.code}: {detail}"
            try:
                parsed = json.loads(detail)
                err_obj = parsed.get("error") if isinstance(parsed, dict) else None
                if isinstance(err_obj, dict):
                    error_code = err_obj.get("code")
                    if isinstance(err_obj.get("message"), str):
                        message = err_obj["message"]
                    if isinstance(err_obj.get("details"), dict):
                        details = err_obj["details"]
            except ValueError:
                pass
            raise PersistenceApiError(
                exc.code,
                message,
                error_code=error_code,
                retryable=exc.code >= 500,
                details=details,
            ) from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise PersistenceApiError(
                503,
                f"后端接口请求超时或连接中断: {exc}",
                error_code="connection_uncertain",
                retryable=True,
            ) from exc
