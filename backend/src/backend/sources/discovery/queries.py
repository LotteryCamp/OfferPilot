"""Deterministic and model-assisted query planning for source discovery."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from typing import Any

from pydantic import BaseModel, Field

from backend.agent.model_bridge import (
    PUBLIC_SCOPE_ALLOWLIST,
    sanitize_public_scope_attrs,
)
from backend.sources.discovery.ports import (
    DiscoveryContext,
    DiscoveryQuery,
    QuerySource,
)

MAX_QUERIES = 8
MAX_QUERY_LENGTH = 80
MAX_KEYWORDS = 8
MAX_KEYWORD_LENGTH = 40

TYPE_TERMS: dict[str, tuple[str, ...]] = {
    "pre_recommend": (
        "推免",
        "免试",
        "推荐免试",
        "保研",
        "夏令营",
        "预推免",
        "复试",
    ),
    "competition": ("竞赛", "大赛", "赛道", "报名", "获奖"),
}
DEFAULT_TYPE_TERMS = ("通知", "公告")

DOMAIN_TERMS = (
    "推免",
    "免试",
    "保研",
    "夏令营",
    "预推免",
    "复试",
    "招生",
    "遴选",
    "推荐",
    "接收",
    "公示",
    "竞赛",
    "挑战杯",
    "创新大赛",
    "报名",
    "赛道",
    "选拔",
    "获奖",
    "资格",
    "材料",
    "截止",
    "附件",
    "导师",
    "论文",
    "学分",
)
GENERIC_SCOPE_TOKENS = frozenset(
    {"学院", "大学", "通知", "公告", "工作", "方案", "办法"}
)

_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_PRIVATE_RE = re.compile(r"\d{15,}|@|1[3-9]\d{9}")
_GOAL_SPLIT_RE = re.compile(r"[\s,，、；;：:/()（）《》【】\[\]]+")

QUERY_INSTRUCTION = (
    "你是公开信息检索助手。根据事项的公开描述生成 2 到 5 条中文检索式，"
    "用于查找学校或主办方的官方通知原文。检索式必须包含事项类型、学校或年度，"
    "每条不超过 80 字，不要包含姓名、证件号、成绩、联系方式或私人沟通内容。"
)


class QueryExpansionPayload(BaseModel):
    queries: list[str] = Field(default_factory=list)


def build_context(
    *,
    type_code: str,
    scope_year: int,
    goal: str,
    scope_attrs: Mapping[str, Any],
    extra_keywords: list[str] | tuple[str, ...] = (),
) -> DiscoveryContext:
    clean_attrs = sanitize_public_scope_attrs(scope_attrs)
    primary_school = _primary_school(clean_attrs)
    if primary_school:
        clean_attrs["school"] = primary_school
    keywords = _merge_keywords(clean_attrs.get("keywords"), extra_keywords)
    return DiscoveryContext(
        type_code=type_code,
        scope_year=scope_year,
        goal=goal,
        scope_attrs=clean_attrs,
        keywords=keywords,
    )


def _merge_keywords(
    stored: object, extra: list[str] | tuple[str, ...]
) -> tuple[str, ...]:
    values: list[str] = []
    if isinstance(stored, (list, tuple)):
        values.extend(str(item) for item in stored)
    values.extend(extra)
    cleaned: list[str] = []
    for value in values:
        text = " ".join(str(value).split())
        if not text or len(text) > MAX_KEYWORD_LENGTH:
            continue
        if _CONTROL_RE.search(text):
            continue
        if text not in cleaned:
            cleaned.append(text)
        if len(cleaned) >= MAX_KEYWORDS:
            break
    return tuple(cleaned)


def type_terms(context: DiscoveryContext) -> tuple[str, ...]:
    return TYPE_TERMS.get(context.type_code, DEFAULT_TYPE_TERMS)


def year_terms(context: DiscoveryContext) -> tuple[str, ...]:
    return tuple(
        str(year)
        for year in dict.fromkeys((context.scope_year, context.scope_year - 1))
    )


def public_description(context: DiscoveryContext) -> dict[str, object]:
    description: dict[str, object] = {
        "type_code": context.type_code,
        "scope_year": context.scope_year,
    }
    for key in sorted(PUBLIC_SCOPE_ALLOWLIST):
        if key == "keywords":
            continue
        value = context.scope_attrs.get(key)
        if value not in (None, ""):
            description[key] = value
    if context.keywords:
        description["keywords"] = list(context.keywords)
    return description


def build_queries(context: DiscoveryContext) -> list[DiscoveryQuery]:
    attrs = context.scope_attrs
    school = _text(attrs.get("school"))
    college = _text(attrs.get("college") or attrs.get("department"))
    program = _text(attrs.get("program") or attrs.get("major"))
    competition = _text(attrs.get("competition"))
    purpose = _text(attrs.get("purpose"))
    terms = type_terms(context)

    queries: list[tuple[str, QuerySource]] = []
    for index, year in enumerate(year_terms(context)):
        if context.type_code == "competition":
            queries.extend(
                [
                    (_join(school, competition, year, "通知"), "structured"),
                    (_join(competition, year, "竞赛", "规则"), "structured"),
                    (_join(school, competition, "报名", year), "structured"),
                ]
            )
        elif purpose == "admission":
            queries.extend(
                [
                    (_join(school, "接收推免生", year, "通知"), "structured"),
                    (_join(school, "推免", "接收", "办法", year), "structured"),
                    (_join(school, "预推免", year, program), "structured"),
                    (_join(school, "夏令营", year, program), "structured"),
                    (_join(school, program, "推免", year), "structured"),
                ]
            )
        else:
            queries.extend(
                [
                    (_join(school, college, year, "推免", "通知"), "structured"),
                    (_join(school, "推荐免试研究生", year, "实施办法"), "structured"),
                    (_join(school, college, "推免", "名额", "公示"), "structured"),
                    (_join(school, program, "推免", year), "structured"),
                    (_join(school, "夏令营", year, program), "structured"),
                ]
            )
        if index:
            continue
        for keyword in context.keywords:
            queries.append((_join(school, keyword, year), "keyword"))
        for term in _goal_terms(context):
            queries.append((_join(school, term, year), "extracted"))

    if not queries:
        queries.append(
            (_join(school, str(context.scope_year), *terms[:2]), "structured")
        )

    result: list[DiscoveryQuery] = []
    seen: set[str] = set()
    for text, source in queries:
        normalized = _normalize_query(text)
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        result.append(DiscoveryQuery(text=normalized, source=source))
        if len(result) >= MAX_QUERIES:
            break
    return result


def expand_queries_with_model(
    context: DiscoveryContext,
    base_queries: list[DiscoveryQuery],
    call_model_fn: Callable[[str, str, type[BaseModel]], BaseModel],
) -> list[DiscoveryQuery]:
    """Ask the configured model for additional public queries."""
    payload = {
        "description": public_description(context),
        "existing_queries": [query.text for query in base_queries],
    }
    response = call_model_fn(
        QUERY_INSTRUCTION,
        json.dumps(payload, ensure_ascii=False),
        QueryExpansionPayload,
    )
    if not isinstance(response, QueryExpansionPayload):
        return []
    result: list[DiscoveryQuery] = []
    for raw in response.queries:
        if len(" ".join(raw.split())) > MAX_QUERY_LENGTH:
            continue
        text = _normalize_query(raw)
        if not _valid_model_query(text, context):
            continue
        result.append(DiscoveryQuery(text=text, source="model"))
        if len(result) >= 5:
            break
    return result


def _valid_model_query(text: str, context: DiscoveryContext) -> bool:
    if len(text) < 4 or len(text) > MAX_QUERY_LENGTH:
        return False
    if _CONTROL_RE.search(text) or _PRIVATE_RE.search(text):
        return False
    signals = (*type_terms(context), *year_terms(context))
    school = _text(context.scope_attrs.get("school"))
    if school:
        signals = (*signals, school)
    return any(signal.lower() in text.lower() for signal in signals if signal)


def _primary_school(attrs: Mapping[str, Any]) -> str:
    purpose = attrs.get("purpose")
    if purpose == "admission":
        return _text(
            attrs.get("target_school")
            or attrs.get("school")
            or attrs.get("home_school")
        )
    if purpose == "recommendation":
        return _text(attrs.get("home_school") or attrs.get("school"))
    return _text(attrs.get("school") or attrs.get("home_school"))


def _goal_terms(context: DiscoveryContext) -> tuple[str, ...]:
    goal = context.goal.lower()
    terms: list[str] = []
    for term in DOMAIN_TERMS:
        if term in goal and term not in terms:
            terms.append(term)
    for value in context.scope_attrs.values():
        if isinstance(value, str):
            lowered = value.strip().lower()
            if (
                len(lowered) >= 2
                and lowered not in GENERIC_SCOPE_TOKENS
                and lowered in goal
                and lowered not in (item.lower() for item in terms)
            ):
                terms.append(value.strip())
    return tuple(terms[:4])


def _text(value: object) -> str:
    if isinstance(value, str):
        return " ".join(value.split())
    if isinstance(value, (int, float)):
        return str(value)
    return ""


def _join(*parts: str) -> str:
    return " ".join(part for part in parts if part)


def _normalize_query(value: str) -> str:
    return " ".join(value.split())[:MAX_QUERY_LENGTH].strip()
