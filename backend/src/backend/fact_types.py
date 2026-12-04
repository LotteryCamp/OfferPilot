"""Registry for user-level personal fact categories, keys, and value shapes."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any
from uuid import UUID

FOUR_PLACES = Decimal("0.0001")
TWO_PLACES = Decimal("0.01")
ONE_PLACE = Decimal("0.1")
GPA_SCALE = Decimal("4.0")

FACT_KEY_RE = re.compile(r"^[a-z][a-z0-9_.]{0,63}$")

BASIC = "basic"
ACADEMIC = "academic"
LANGUAGE = "language"
CERTIFICATE = "certificate"
COMPETITION = "competition"
EXPERIENCE = "experience"
RECOMMENDATION = "recommendation"
OTHER = "other"

CATEGORIES = (
    BASIC,
    ACADEMIC,
    LANGUAGE,
    CERTIFICATE,
    COMPETITION,
    EXPERIENCE,
    RECOMMENDATION,
    OTHER,
)
SINGLE_VALUE_CATEGORIES = frozenset({BASIC, ACADEMIC, OTHER})

EXPERIENCE_KINDS: dict[str, str] = {
    "research": "科研",
    "internship": "实习",
    "volunteer": "志愿服务",
    "club": "社团",
    "student_work": "学生工作",
    "other": "其他经历",
}
EXPERIENCE_KIND_KEYS = frozenset(f"experience.{kind}" for kind in EXPERIENCE_KINDS)

GENDERS: dict[str, str] = {
    "male": "男",
    "female": "女",
}

POLITICAL_STATUSES: dict[str, str] = {
    "01": "中共党员",
    "02": "中共预备党员",
    "03": "共青团员",
    "04": "民革会员",
    "05": "民盟盟员",
    "06": "民建会员",
    "07": "民进会员",
    "08": "农工党党员",
    "09": "致公党党员",
    "10": "九三学社社员",
    "11": "台盟盟员",
    "12": "无党派人士",
    "13": "群众",
}

MAKEUP_OR_REPEAT_KEY = "makeup_or_repeat_courses"
LEGACY_COURSE_COUNT_KEYS = frozenset({"makeup_courses", "repeat_courses"})
NON_GRADUATION_YEAR_CREDITS_KEY = "non_graduation_year_credits_completed"

EXPERIENCE_TITLE_REQUIRED = True


class FactValueError(ValueError):
    """Raised when a fact value does not match its registered shape."""

    def __init__(self, issues: list[dict[str, str]]) -> None:
        super().__init__("事实值不合法")
        self.issues = issues


class FactKeyError(ValueError):
    """Raised when a fact category or key is not registered."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class FactTitleError(ValueError):
    """Raised when a fact title does not match the category rules."""


@dataclass(frozen=True)
class FactRender:
    value_text: str
    agent_value: object | None


@dataclass(frozen=True)
class CategorySpec:
    category: str
    single_value: bool
    title_required: bool
    title_allowed: bool


@dataclass(frozen=True)
class FactTypeSpec:
    category: str
    fact_key: str
    normalize: Callable[[Mapping[str, Any]], dict[str, Any]]
    render: Callable[[Mapping[str, Any]], FactRender]


CATEGORY_SPECS: dict[str, CategorySpec] = {
    BASIC: CategorySpec(BASIC, True, False, False),
    ACADEMIC: CategorySpec(ACADEMIC, True, False, False),
    LANGUAGE: CategorySpec(LANGUAGE, False, False, True),
    CERTIFICATE: CategorySpec(CERTIFICATE, False, True, True),
    COMPETITION: CategorySpec(COMPETITION, False, True, True),
    EXPERIENCE: CategorySpec(EXPERIENCE, False, True, True),
    RECOMMENDATION: CategorySpec(RECOMMENDATION, False, False, False),
    OTHER: CategorySpec(OTHER, True, False, True),
}


def _issue(path: str, code: str, message: str) -> dict[str, str]:
    return {"path": path, "code": code, "message": message}


def _as_number(value: Any) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return parsed if parsed.is_finite() else None


def _as_positive_int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if value > 0 else None


def _as_non_negative_int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if value >= 0 else None


def _quantize_percentile(value: Decimal) -> Decimal:
    return value.quantize(FOUR_PLACES, rounding=ROUND_HALF_UP)


def _format_percentile(value: Any) -> str:
    parsed = Decimal(str(value)).quantize(FOUR_PLACES, rounding=ROUND_HALF_UP)
    return format(parsed, "f").rstrip("0").rstrip(".")


def _as_integer(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _format_decimal(
    value: Any,
    places: Decimal,
    *,
    at_least_one_decimal: bool = False,
) -> str:
    parsed = Decimal(str(value)).quantize(places, rounding=ROUND_HALF_UP)
    text = format(parsed, "f").rstrip("0").rstrip(".")
    if at_least_one_decimal and "." not in text:
        text += ".0"
    return text


def _normalize_gpa_rank(value: Mapping[str, Any]) -> dict[str, Any]:
    keys = set(value)
    rank_keys = {"position", "cohort_size"}
    percentile_keys = {"percentile"}
    issues: list[dict[str, str]] = []

    if keys == rank_keys:
        position = _as_positive_int(value["position"])
        cohort_size = _as_positive_int(value["cohort_size"])
        if position is None:
            issues.append(
                _issue(
                    "value.position",
                    "positive_integer_required",
                    "名次必须是正整数",
                )
            )
        if cohort_size is None:
            issues.append(
                _issue(
                    "value.cohort_size",
                    "positive_integer_required",
                    "总人数必须是正整数",
                )
            )
        if issues:
            raise FactValueError(issues)
        assert position is not None and cohort_size is not None
        if position > cohort_size:
            raise FactValueError(
                [
                    _issue(
                        "value.position",
                        "greater_than_cohort",
                        "名次不得大于总人数",
                    )
                ]
            )
        percentile = _quantize_percentile(
            Decimal(position) / Decimal(cohort_size) * Decimal(100)
        )
        return {
            "position": position,
            "cohort_size": cohort_size,
            "percentile": float(percentile),
        }

    if keys == percentile_keys:
        percentile = _as_number(value["percentile"])
        if percentile is None or percentile <= 0 or percentile > 100:
            raise FactValueError(
                [
                    _issue(
                        "value.percentile",
                        "percentile_out_of_range",
                        "百分位必须大于 0 且不大于 100",
                    )
                ]
            )
        normalized = _quantize_percentile(percentile)
        return {
            "position": None,
            "cohort_size": None,
            "percentile": float(normalized),
        }

    if rank_keys & keys and percentile_keys & keys:
        issues.append(
            _issue(
                "value",
                "mutually_exclusive",
                "名次写法与百分位写法只能选择一种",
            )
        )
    else:
        missing_rank = sorted(rank_keys - keys)
        for key in missing_rank:
            issues.append(
                _issue(
                    f"value.{key}",
                    "required",
                    "名次写法需要同时提供 position 与 cohort_size",
                )
            )
        unknown = sorted(keys - rank_keys - percentile_keys)
        for key in unknown:
            issues.append(
                _issue(
                    f"value.{key}",
                    "unexpected_key",
                    "该字段不属于 gpa.rank 的值",
                )
            )
        if not issues:
            issues.append(
                _issue(
                    "value",
                    "required",
                    "需要提供 position/cohort_size 或 percentile",
                )
            )
    raise FactValueError(issues)


def _render_gpa_rank(value: Mapping[str, Any]) -> FactRender:
    position = value.get("position")
    cohort_size = value.get("cohort_size")
    percentile = value.get("percentile")
    if position is not None and cohort_size is not None:
        return FactRender(
            value_text=f"{position}/{cohort_size}",
            agent_value=percentile,
        )
    return FactRender(
        value_text=f"前 {_format_percentile(percentile)}%",
        agent_value=percentile,
    )


def _normalize_gpa_score(value: Mapping[str, Any]) -> dict[str, Any]:
    keys = set(value)
    issues: list[dict[str, str]] = []
    if "value" not in keys:
        issues.append(_issue("value.value", "required", "GPA 需要提供 value"))
    for key in sorted(keys - {"value"}):
        issues.append(
            _issue(
                f"value.{key}",
                "unexpected_key",
                "该字段不属于 gpa.score 的值",
            )
        )
    if issues:
        raise FactValueError(issues)

    parsed = _as_number(value["value"])
    if parsed is None or parsed < 0 or parsed > GPA_SCALE:
        raise FactValueError(
            [
                _issue(
                    "value.value",
                    "gpa_out_of_range",
                    "GPA 必须是 0 到 4.0 之间的数值",
                )
            ]
        )
    normalized = parsed.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
    if normalized > GPA_SCALE:
        raise FactValueError(
            [
                _issue(
                    "value.value",
                    "gpa_out_of_range",
                    "GPA 必须是 0 到 4.0 之间的数值",
                )
            ]
        )
    return {"value": float(normalized), "scale": float(GPA_SCALE)}


def _render_gpa_score(value: Mapping[str, Any]) -> FactRender:
    return FactRender(
        value_text=f"{_format_decimal(value['value'], TWO_PLACES, at_least_one_decimal=True)}/4.0",
        agent_value=value["value"],
    )


def _make_count_type(
    fact_key: str,
    label: str,
) -> FactTypeSpec:
    def normalize(value: Mapping[str, Any]) -> dict[str, Any]:
        keys = set(value)
        issues: list[dict[str, str]] = []
        if "count" not in keys:
            issues.append(
                _issue("value.count", "required", f"{label}门数需要提供 count")
            )
        for key in sorted(keys - {"count"}):
            issues.append(
                _issue(
                    f"value.{key}",
                    "unexpected_key",
                    f"该字段不属于 {fact_key} 的值",
                )
            )
        if issues:
            raise FactValueError(issues)
        count = _as_non_negative_int(value["count"])
        if count is None:
            raise FactValueError(
                [
                    _issue(
                        "value.count",
                        "non_negative_integer_required",
                        f"{label}门数必须是非负整数",
                    )
                ]
            )
        return {"count": count}

    def render(value: Mapping[str, Any]) -> FactRender:
        return FactRender(
            value_text=f"{label} {value['count']} 门",
            agent_value=value["count"],
        )

    return FactTypeSpec(
        category=ACADEMIC, fact_key=fact_key, normalize=normalize, render=render
    )


def _make_score_type(
    fact_key: str,
    label: str,
    maximum: int,
) -> FactTypeSpec:
    def normalize(value: Mapping[str, Any]) -> dict[str, Any]:
        keys = set(value)
        issues: list[dict[str, str]] = []
        if "score" not in keys:
            issues.append(_issue("value.score", "required", f"{label} 需要提供 score"))
        for key in sorted(keys - {"score"}):
            issues.append(
                _issue(
                    f"value.{key}",
                    "unexpected_key",
                    f"该字段不属于 {fact_key} 的值",
                )
            )
        if issues:
            raise FactValueError(issues)
        score = _as_integer(value["score"])
        if score is None or score < 0 or score > maximum:
            raise FactValueError(
                [
                    _issue(
                        "value.score",
                        "score_out_of_range",
                        f"{label} 分数必须是 0 到 {maximum} 之间的整数",
                    )
                ]
            )
        return {"score": score}

    def render(value: Mapping[str, Any]) -> FactRender:
        return FactRender(
            value_text=f"{label} {value['score']}",
            agent_value=value["score"],
        )

    return FactTypeSpec(
        category=LANGUAGE, fact_key=fact_key, normalize=normalize, render=render
    )


def _normalize_ielts(value: Mapping[str, Any]) -> dict[str, Any]:
    keys = set(value)
    issues: list[dict[str, str]] = []
    if "overall" not in keys:
        issues.append(_issue("value.overall", "required", "IELTS 需要提供 overall"))
    for key in sorted(keys - {"overall"}):
        issues.append(
            _issue(
                f"value.{key}",
                "unexpected_key",
                "该字段不属于 ielts 的值",
            )
        )
    if issues:
        raise FactValueError(issues)

    parsed = _as_number(value["overall"])
    if parsed is None or parsed < 0 or parsed > 9:
        raise FactValueError(
            [
                _issue(
                    "value.overall",
                    "score_out_of_range",
                    "IELTS 总分必须是 0 到 9 之间的数值",
                )
            ]
        )
    normalized = parsed.quantize(ONE_PLACE, rounding=ROUND_HALF_UP)
    if normalized > 9:
        raise FactValueError(
            [
                _issue(
                    "value.overall",
                    "score_out_of_range",
                    "IELTS 总分必须是 0 到 9 之间的数值",
                )
            ]
        )
    return {"overall": float(normalized)}


def _render_ielts(value: Mapping[str, Any]) -> FactRender:
    return FactRender(
        value_text=(
            f"IELTS {_format_decimal(value['overall'], ONE_PLACE, at_least_one_decimal=True)}"
        ),
        agent_value=value["overall"],
    )


def _make_level_type(fact_key: str, category: str, label: str) -> FactTypeSpec:
    def normalize(value: Mapping[str, Any]) -> dict[str, Any]:
        keys = set(value)
        issues: list[dict[str, str]] = []
        if "level" not in keys:
            issues.append(_issue("value.level", "required", f"{label}需要提供 level"))
        for key in sorted(keys - {"level"}):
            issues.append(
                _issue(
                    f"value.{key}",
                    "unexpected_key",
                    f"该字段不属于 {fact_key} 的值",
                )
            )
        if issues:
            raise FactValueError(issues)
        raw = value["level"]
        level = raw.strip() if isinstance(raw, str) else ""
        if not level or len(level) > 32:
            raise FactValueError(
                [
                    _issue(
                        "value.level",
                        "invalid_level",
                        f"{label}等级必须是非空字符串，最长 32 字符",
                    )
                ]
            )
        return {"level": level}

    def render(value: Mapping[str, Any]) -> FactRender:
        return FactRender(
            value_text=f"{label} {value['level']}",
            agent_value=value["level"],
        )

    return FactTypeSpec(
        category=category, fact_key=fact_key, normalize=normalize, render=render
    )


def _parse_date(value: Any, path: str) -> date:
    if isinstance(value, date) and not isinstance(value, bool):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip())
        except ValueError:
            pass
    raise FactValueError([_issue(path, "invalid_date", "日期格式必须为 YYYY-MM-DD")])


def _normalize_experience(value: Mapping[str, Any]) -> dict[str, Any]:
    allowed = {
        "kind",
        "organization",
        "role",
        "start_date",
        "end_date",
        "ongoing",
        "description",
        "outcome",
        "hours",
    }
    keys = set(value)
    issues: list[dict[str, str]] = []
    if "kind" not in keys:
        issues.append(_issue("value.kind", "required", "经历需要提供 kind"))
    if "start_date" not in keys:
        issues.append(_issue("value.start_date", "required", "经历需要提供开始日期"))
    for key in sorted(keys - allowed):
        issues.append(
            _issue(f"value.{key}", "unexpected_key", "该字段不属于个人经历的值")
        )
    if issues:
        raise FactValueError(issues)

    kind = value["kind"]
    if not isinstance(kind, str) or kind not in EXPERIENCE_KINDS:
        raise FactValueError(
            [
                _issue(
                    "value.kind",
                    "invalid_experience_kind",
                    "经历类型必须取自 " + "、".join(sorted(EXPERIENCE_KINDS)),
                )
            ]
        )

    def _text(key: str, maximum: int) -> str | None:
        raw = value.get(key)
        if raw is None:
            return None
        if not isinstance(raw, str):
            raise FactValueError(
                [_issue(f"value.{key}", "invalid_text", "该字段必须为文本")]
            )
        text = raw.strip()
        if len(text) > maximum:
            raise FactValueError(
                [_issue(f"value.{key}", "too_long", f"该字段最长 {maximum} 字符")]
            )
        return text or None

    organization = _text("organization", 120)
    role = _text("role", 120)
    description = _text("description", 2000)
    outcome = _text("outcome", 500)

    ongoing = value.get("ongoing", False)
    if not isinstance(ongoing, bool):
        raise FactValueError(
            [_issue("value.ongoing", "invalid_ongoing", "ongoing 必须是布尔值")]
        )

    start = _parse_date(value["start_date"], "value.start_date")
    end: date | None = None
    raw_end = value.get("end_date")
    if ongoing:
        if raw_end is not None:
            raise FactValueError(
                [
                    _issue(
                        "value.end_date",
                        "unexpected_end_date",
                        "进行中的经历不得提供结束日期",
                    )
                ]
            )
    else:
        if raw_end is None:
            raise FactValueError(
                [_issue("value.end_date", "required", "已结束的经历需要提供结束日期")]
            )
        end = _parse_date(raw_end, "value.end_date")
        if end < start:
            raise FactValueError(
                [
                    _issue(
                        "value.end_date", "end_before_start", "结束日期不得早于开始日期"
                    )
                ]
            )

    hours: float | None = None
    raw_hours = value.get("hours")
    if raw_hours is not None:
        parsed_hours = _as_number(raw_hours)
        if parsed_hours is None or parsed_hours < 0 or parsed_hours > 100000:
            raise FactValueError(
                [
                    _issue(
                        "value.hours",
                        "hours_out_of_range",
                        "时数必须是 0 到 100000 之间的数值",
                    )
                ]
            )
        hours = float(parsed_hours.quantize(ONE_PLACE, rounding=ROUND_HALF_UP))

    return {
        "kind": kind,
        "organization": organization,
        "role": role,
        "start_date": start.isoformat(),
        "end_date": end.isoformat() if end is not None else None,
        "ongoing": ongoing,
        "description": description,
        "outcome": outcome,
        "hours": hours,
    }


def _render_experience(value: Mapping[str, Any]) -> FactRender:
    label = EXPERIENCE_KINDS[value["kind"]]
    parts = [label, value.get("organization") or "", value.get("role") or ""]
    return FactRender(
        value_text=" ".join(part for part in parts if part),
        agent_value=dict(value),
    )


def _normalize_recommendation(value: Mapping[str, Any]) -> dict[str, Any]:
    allowed = {"recommender", "rank", "organization", "signed_date", "document"}
    keys = set(value)
    issues: list[dict[str, str]] = []
    if "recommender" not in keys:
        issues.append(_issue("value.recommender", "required", "推荐信需要提供推荐人"))
    if "document" not in keys:
        issues.append(_issue("value.document", "required", "推荐信需要提供电子文档"))
    for key in sorted(keys - allowed):
        issues.append(
            _issue(f"value.{key}", "unexpected_key", "该字段不属于推荐信的值")
        )
    if issues:
        raise FactValueError(issues)

    def _text(key: str, maximum: int, *, required: bool) -> str | None:
        raw = value.get(key)
        if raw is None:
            if required:
                raise FactValueError(
                    [_issue(f"value.{key}", "required", f"{key} 不能为空")]
                )
            return None
        if not isinstance(raw, str):
            raise FactValueError(
                [_issue(f"value.{key}", "invalid_text", "该字段必须为文本")]
            )
        text = raw.strip()
        if required and not text:
            raise FactValueError(
                [_issue(f"value.{key}", "required", f"{key} 不能为空")]
            )
        if len(text) > maximum:
            raise FactValueError(
                [_issue(f"value.{key}", "too_long", f"该字段最长 {maximum} 字符")]
            )
        return text or None

    recommender = _text("recommender", 60, required=True)
    rank = _text("rank", 32, required=False)
    organization = _text("organization", 120, required=False)

    raw_date = value.get("signed_date")
    if raw_date is None or (isinstance(raw_date, str) and not raw_date.strip()):
        signed_date = None
    else:
        parsed_date = _parse_date(raw_date, "value.signed_date")
        if not 1900 <= parsed_date.year <= 2100:
            raise FactValueError(
                [
                    _issue(
                        "value.signed_date",
                        "date_out_of_range",
                        "签署日期必须在 1900 至 2100 年之间",
                    )
                ]
            )
        signed_date = parsed_date.isoformat()

    document = value["document"]
    if not isinstance(document, dict):
        raise FactValueError(
            [_issue("value.document", "invalid_document", "电子文档必须是对象")]
        )
    document_issues: list[dict[str, str]] = []
    if "document_id" not in document:
        document_issues.append(
            _issue(
                "value.document.document_id",
                "required",
                "电子文档需要提供 document_id",
            )
        )
    for key in sorted(set(document) - {"document_id"}):
        document_issues.append(
            _issue(
                f"value.document.{key}",
                "unexpected_key",
                "该字段不属于电子文档的值",
            )
        )
    if document_issues:
        raise FactValueError(document_issues)
    raw_document_id = document["document_id"]
    if not isinstance(raw_document_id, str):
        raise FactValueError(
            [
                _issue(
                    "value.document.document_id",
                    "invalid_document_id",
                    "document_id 必须是 UUID",
                )
            ]
        )
    try:
        document_id = str(UUID(raw_document_id.strip()))
    except ValueError:
        raise FactValueError(
            [
                _issue(
                    "value.document.document_id",
                    "invalid_document_id",
                    "document_id 必须是 UUID",
                )
            ]
        ) from None

    return {
        "recommender": recommender,
        "rank": rank,
        "organization": organization,
        "signed_date": signed_date,
        "document": {"document_id": document_id},
    }


def _render_recommendation(value: Mapping[str, Any]) -> FactRender:
    recommender = str(value["recommender"])
    details = [
        str(item)
        for item in (
            value.get("rank"),
            value.get("organization"),
            value.get("signed_date"),
        )
        if item
    ]
    text = f"推荐人：{recommender}"
    if details:
        text += f"（{'，'.join(details)}）"
    return FactRender(
        value_text=text,
        agent_value={
            "alias": recommender,
            "rank": value.get("rank"),
            "organization": value.get("organization"),
            "signed_date": value.get("signed_date"),
            "letter_present": True,
        },
    )


def _make_text_value_type(
    fact_key: str,
    label: str,
    maximum: int,
) -> FactTypeSpec:
    def normalize(value: Mapping[str, Any]) -> dict[str, Any]:
        keys = set(value)
        issues: list[dict[str, str]] = []
        if "value" not in keys:
            issues.append(_issue("value.value", "required", f"{label}需要提供 value"))
        for key in sorted(keys - {"value"}):
            issues.append(
                _issue(
                    f"value.{key}",
                    "unexpected_key",
                    f"该字段不属于 {fact_key} 的值",
                )
            )
        if issues:
            raise FactValueError(issues)

        raw = value["value"]
        text = raw.strip() if isinstance(raw, str) else ""
        if not text or len(text) > maximum:
            raise FactValueError(
                [
                    _issue(
                        "value.value",
                        "invalid_text",
                        f"{label}必须是非空字符串，最长 {maximum} 字符",
                    )
                ]
            )
        return {"value": text}

    def render(value: Mapping[str, Any]) -> FactRender:
        return FactRender(value_text=value["value"], agent_value=value["value"])

    return FactTypeSpec(
        category=BASIC, fact_key=fact_key, normalize=normalize, render=render
    )


def _make_year_type(fact_key: str, label: str) -> FactTypeSpec:
    def normalize(value: Mapping[str, Any]) -> dict[str, Any]:
        keys = set(value)
        issues: list[dict[str, str]] = []
        if "year" not in keys:
            issues.append(_issue("value.year", "required", f"{label}需要提供 year"))
        for key in sorted(keys - {"year"}):
            issues.append(
                _issue(
                    f"value.{key}",
                    "unexpected_key",
                    f"该字段不属于 {fact_key} 的值",
                )
            )
        if issues:
            raise FactValueError(issues)

        year = _as_integer(value["year"])
        if year is None or year < 1900 or year > 2100:
            raise FactValueError(
                [
                    _issue(
                        "value.year",
                        "year_out_of_range",
                        f"{label}必须是 1900 到 2100 之间的整数",
                    )
                ]
            )
        return {"year": year}

    def render(value: Mapping[str, Any]) -> FactRender:
        return FactRender(
            value_text=f"{value['year']} 年",
            agent_value=value["year"],
        )

    return FactTypeSpec(
        category=BASIC, fact_key=fact_key, normalize=normalize, render=render
    )


def _normalize_gender(value: Mapping[str, Any]) -> dict[str, Any]:
    keys = set(value)
    issues: list[dict[str, str]] = []
    if "code" not in keys:
        issues.append(_issue("value.code", "required", "性别需要提供代码"))
    for key in sorted(keys - {"code"}):
        issues.append(_issue(f"value.{key}", "unexpected_key", "该字段不属于性别的值"))
    if issues:
        raise FactValueError(issues)

    code = value["code"]
    if not isinstance(code, str) or code not in GENDERS:
        raise FactValueError(
            [_issue("value.code", "invalid_gender", "性别必须为 male 或 female")]
        )
    return {"code": code}


def _render_gender(value: Mapping[str, Any]) -> FactRender:
    label = GENDERS[value["code"]]
    return FactRender(value_text=label, agent_value=label)


def _normalize_birth_date(value: Mapping[str, Any]) -> dict[str, Any]:
    keys = set(value)
    issues: list[dict[str, str]] = []
    if "date" not in keys:
        issues.append(_issue("value.date", "required", "出生日期需要提供 date"))
    for key in sorted(keys - {"date"}):
        issues.append(
            _issue(f"value.{key}", "unexpected_key", "该字段不属于出生日期的值")
        )
    if issues:
        raise FactValueError(issues)

    parsed = _parse_date(value["date"], "value.date")
    if not 1900 <= parsed.year <= 2100:
        raise FactValueError(
            [
                _issue(
                    "value.date",
                    "date_out_of_range",
                    "出生日期必须在 1900 至 2100 年之间",
                )
            ]
        )
    return {"date": parsed.isoformat()}


def _render_birth_date(value: Mapping[str, Any]) -> FactRender:
    return FactRender(value_text=value["date"], agent_value=value["date"])


def _normalize_political_status(value: Mapping[str, Any]) -> dict[str, Any]:
    keys = set(value)
    issues: list[dict[str, str]] = []
    if "code" not in keys:
        issues.append(_issue("value.code", "required", "政治面貌需要提供代码"))
    for key in sorted(keys - {"code"}):
        issues.append(
            _issue(f"value.{key}", "unexpected_key", "该字段不属于政治面貌的值")
        )
    if issues:
        raise FactValueError(issues)

    code = value["code"]
    if not isinstance(code, str) or code not in POLITICAL_STATUSES:
        raise FactValueError(
            [
                _issue(
                    "value.code",
                    "invalid_political_status",
                    "政治面貌必须取自 GB/T 4762-1984 的 01 至 13",
                )
            ]
        )
    return {"code": code}


def _render_political_status(value: Mapping[str, Any]) -> FactRender:
    label = POLITICAL_STATUSES[value["code"]]
    return FactRender(value_text=label, agent_value=label)


def _normalize_other(value: Mapping[str, Any]) -> dict[str, Any]:
    keys = set(value)
    issues: list[dict[str, str]] = []
    if "value" not in keys:
        issues.append(_issue("value.value", "required", "其他事实需要提供 value"))
    for key in sorted(keys - {"value"}):
        issues.append(
            _issue(f"value.{key}", "unexpected_key", "该字段不属于其他事实的值")
        )
    if issues:
        raise FactValueError(issues)

    raw = value["value"]
    if isinstance(raw, bool):
        return {"value": raw}
    if isinstance(raw, (int, float)):
        parsed = _as_number(raw)
        if parsed is None:
            raise FactValueError(
                [_issue("value.value", "invalid_value", "数值必须有限")]
            )
        return {
            "value": int(parsed)
            if parsed == parsed.to_integral_value()
            else float(parsed)
        }
    if isinstance(raw, str):
        text = raw.strip()
        if not text or len(text) > 500:
            raise FactValueError(
                [_issue("value.value", "invalid_value", "文本必须非空且最长 500 字符")]
            )
        return {"value": text}
    raise FactValueError(
        [_issue("value.value", "invalid_value", "值必须是布尔、数值或字符串")]
    )


def _render_other(value: Mapping[str, Any]) -> FactRender:
    raw = value["value"]
    if isinstance(raw, bool):
        text = "true" if raw else "false"
    else:
        text = str(raw)
    return FactRender(value_text=text, agent_value=raw)


GPA_RANK = FactTypeSpec(
    category=ACADEMIC,
    fact_key="gpa.rank",
    normalize=_normalize_gpa_rank,
    render=_render_gpa_rank,
)

GPA_SCORE = FactTypeSpec(
    category=ACADEMIC,
    fact_key="gpa.score",
    normalize=_normalize_gpa_score,
    render=_render_gpa_score,
)

MAKEUP_OR_REPEAT_COURSES = _make_count_type(MAKEUP_OR_REPEAT_KEY, "补考／重修")


def _normalize_credits_completed(value: Mapping[str, Any]) -> dict[str, Any]:
    completed = value.get("value")
    if set(value) != {"value"} or not isinstance(completed, bool):
        raise FactValueError(
            [
                _issue(
                    "value.value",
                    "invalid_boolean",
                    "请提供布尔值，表示是否已修完除毕业年级外的应修学分",
                )
            ]
        )
    return {"value": completed}


def _render_credits_completed(value: Mapping[str, Any]) -> FactRender:
    completed = value["value"]
    return FactRender(value_text="是" if completed else "否", agent_value=completed)


NON_GRADUATION_YEAR_CREDITS = FactTypeSpec(
    category=ACADEMIC,
    fact_key=NON_GRADUATION_YEAR_CREDITS_KEY,
    normalize=_normalize_credits_completed,
    render=_render_credits_completed,
)

CET4 = _make_score_type("cet4", "CET-4", 710)
CET6 = _make_score_type("cet6", "CET-6", 710)
TOEFL = _make_score_type("toefl", "TOEFL", 120)

IELTS = FactTypeSpec(
    category=LANGUAGE,
    fact_key="ielts",
    normalize=_normalize_ielts,
    render=_render_ielts,
)

CERT = _make_level_type("cert", CERTIFICATE, "证书")
COMP = _make_level_type("comp", COMPETITION, "竞赛")

EXPERIENCE_SPEC = FactTypeSpec(
    category=EXPERIENCE,
    fact_key="experience",
    normalize=_normalize_experience,
    render=_render_experience,
)

RECOMMENDATION_SPEC = FactTypeSpec(
    category=RECOMMENDATION,
    fact_key="letters",
    normalize=_normalize_recommendation,
    render=_render_recommendation,
)

POLITICAL_STATUS_SPEC = FactTypeSpec(
    category=BASIC,
    fact_key="political_status",
    normalize=_normalize_political_status,
    render=_render_political_status,
)

BASIC_NAME = _make_text_value_type("name", "姓名", 60)
BASIC_GENDER = FactTypeSpec(
    category=BASIC,
    fact_key="gender",
    normalize=_normalize_gender,
    render=_render_gender,
)
BASIC_BIRTH_DATE = FactTypeSpec(
    category=BASIC,
    fact_key="birth_date",
    normalize=_normalize_birth_date,
    render=_render_birth_date,
)
BASIC_SCHOOL = _make_text_value_type("school", "院校", 120)
BASIC_MAJOR = _make_text_value_type("major", "专业", 120)
BASIC_ENROLLMENT_YEAR = _make_year_type("enrollment_year", "入学年份")
BASIC_GRADUATION_YEAR = _make_year_type("graduation_year", "毕业年份")

BASIC_SPECS: dict[str, FactTypeSpec] = {
    spec.fact_key: spec
    for spec in (
        BASIC_NAME,
        BASIC_GENDER,
        BASIC_BIRTH_DATE,
        BASIC_SCHOOL,
        BASIC_MAJOR,
        BASIC_ENROLLMENT_YEAR,
        BASIC_GRADUATION_YEAR,
        POLITICAL_STATUS_SPEC,
    )
}

ACADEMIC_SPECS: dict[str, FactTypeSpec] = {
    spec.fact_key: spec
    for spec in (
        GPA_RANK,
        GPA_SCORE,
        MAKEUP_OR_REPEAT_COURSES,
        NON_GRADUATION_YEAR_CREDITS,
    )
}

LANGUAGE_KNOWN_SPECS: dict[str, FactTypeSpec] = {
    spec.fact_key: spec for spec in (CET4, CET6, TOEFL, IELTS)
}

FIXED_SPECS: dict[tuple[str, str], FactTypeSpec] = {
    (BASIC, spec.fact_key): spec for spec in BASIC_SPECS.values()
}
FIXED_SPECS.update(
    {(ACADEMIC, spec.fact_key): spec for spec in ACADEMIC_SPECS.values()}
)
FIXED_SPECS.update(
    {(LANGUAGE, spec.fact_key): spec for spec in LANGUAGE_KNOWN_SPECS.values()}
)
FIXED_SPECS[(CERTIFICATE, "cert")] = CERT
FIXED_SPECS[(COMPETITION, "comp")] = COMP
FIXED_SPECS[(EXPERIENCE, "experience")] = EXPERIENCE_SPEC
FIXED_SPECS[(RECOMMENDATION, "letters")] = RECOMMENDATION_SPEC

REGISTERED_FACT_KEYS = frozenset(
    {
        *BASIC_SPECS,
        *ACADEMIC_SPECS,
        *LANGUAGE_KNOWN_SPECS,
        "cert",
        "comp",
        "experience",
        "letters",
        *EXPERIENCE_KIND_KEYS,
    }
)


def get_category_spec(category: str) -> CategorySpec | None:
    return CATEGORY_SPECS.get(category)


def supported_categories() -> list[str]:
    return list(CATEGORIES)


def is_valid_fact_key(fact_key: str) -> bool:
    return bool(FACT_KEY_RE.fullmatch(fact_key))


def resolve_fact_spec(
    category: str,
    fact_key: str,
    value: Mapping[str, Any],
) -> FactTypeSpec:
    spec = FIXED_SPECS.get((category, fact_key))
    if spec is not None:
        return spec
    if category == OTHER:
        if (
            not is_valid_fact_key(fact_key)
            or fact_key in REGISTERED_FACT_KEYS
            or fact_key in LEGACY_COURSE_COUNT_KEYS
        ):
            raise FactKeyError("unsupported_fact_key", "其他事实键名不合法或已被占用")
        return FactTypeSpec(
            category=OTHER,
            fact_key=fact_key,
            normalize=_normalize_other,
            render=_render_other,
        )
    raise FactKeyError("unsupported_fact_key", "该类别不支持此事实键")


def normalize_title(
    category: str,
    title: str | None,
) -> str | None:
    spec = get_category_spec(category)
    if spec is None:
        raise FactKeyError("unsupported_fact_category", "事实类别未注册")
    text = title.strip() if isinstance(title, str) else ""
    if not spec.title_allowed:
        if text:
            raise FactTitleError("该类别不支持标题")
        return None
    if not text:
        if spec.title_required:
            raise FactTitleError("该类别需要标题")
        return None
    if len(text) > 120:
        raise FactTitleError("标题最长 120 字符")
    return text


def registered_fact_keys() -> list[str]:
    return sorted(REGISTERED_FACT_KEYS)


def is_registered_fact_key(fact_key: str) -> bool:
    return fact_key in REGISTERED_FACT_KEYS


def derived_dependencies(fact_key: str) -> frozenset[str]:
    if fact_key in EXPERIENCE_KIND_KEYS:
        return frozenset({"experience"})
    return frozenset()


def expand_fact_keys(keys: Iterable[str]) -> list[str]:
    expanded: set[str] = set()
    for key in keys:
        if not key:
            continue
        expanded.add(key)
        expanded.update(derived_dependencies(key))
    return sorted(expanded)


def stored_fact_keys(keys: Iterable[str]) -> list[str]:
    """Return keys that can be persisted, excluding derived keys."""
    expanded = expand_fact_keys(keys)
    return [
        key
        for key in expanded
        if key not in EXPERIENCE_KIND_KEYS and key not in LEGACY_COURSE_COUNT_KEYS
    ]


def experience_months(value: Mapping[str, Any], as_of: date | None) -> float:
    start = date.fromisoformat(str(value["start_date"]))
    if value.get("ongoing"):
        end = as_of
    else:
        end = date.fromisoformat(str(value["end_date"]))
        if end < start:
            raise ValueError("结束日期不得早于开始日期")
    if end is None or end < start:
        return 0.0
    return (end - start).days / 30.4375
