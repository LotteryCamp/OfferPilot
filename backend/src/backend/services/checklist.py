"""User-facing descriptions and follow-up actions for saved plan checks."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

_FIELD_NAMES = {
    "gpa.rank": "本人排名和参与排名的总人数",
    "gpa.score": "本科绩点",
    "cet4": "英语四级成绩",
    "cet6": "英语六级成绩",
    "toefl": "托福成绩",
    "ielts": "雅思成绩",
    "cert": "相关证书",
    "comp": "竞赛获奖证明",
    "experience": "相关经历",
    "letters": "推荐信",
    "makeup_or_repeat_courses": "补考或重修课程数",
    "non_graduation_year_credits_completed": "除毕业年级外的应修学分是否已修完",
    "school": "本科院校",
    "major": "本科专业",
    "has_illegal_or_disciplinary_punishment": "是否有违法违纪处分记录",
    "undergraduate_major_is_science_or_engineering": "本科专业是否属于理工科",
    "preregistration_submitted": "是否已完成预报名",
    "reexamination_passed": "是否已通过院系复试",
    "home_university_recommendation_obtained": "是否已获本科院校推免资格",
    "training_commitment_signed": "培养承诺书是否已签署",
    "application_submitted_at": "提交申请的时间",
    "submitted_at": "提交申请的时间",
    "application_form": "推免申请表",
    "recommendation_application_form": "推免资格申请表",
    "undergraduate_transcript_printed_copy": "本科成绩单纸质版",
    "undergraduate_transcript_electronic_pdf": "本科成绩单电子版",
    "paper_transcript": "本科成绩单纸质版",
    "comprehensive_assessment_supporting_materials_copies_signed": "本人签字的综合测评证明材料复印件",
    "campus_cet4_score": "校内英语四级成绩",
    "all_required_credits": "是否修完规定学分",
    "comprehensive_assessment_scores": "综合测评成绩",
    "academic_comprehensive_score": "学业综合成绩",
    "major_top_student_grade_point": "本专业最高绩点",
    "research_quality_assessment_score": "科研素质测评成绩",
    "moral_quality_assessment_score": "德育素质测评成绩",
    "publicity_working_days": "公示工作日数",
}
_KEY = re.compile(r"[a-z][a-z0-9_.]*\Z")
_TAG = re.compile(
    r"(?<![a-z0-9_.])(?:sources\.fragments|evaluations\.basis|basis|scope)(?![a-z0-9_.])"
)
_CJK = re.compile(r"[\u3400-\u9fff]")

_GAP_ACTIONS = {
    "missing_basis": "查找缺少的官方文件或安排",
    "missing_attachment": "查找官方附件",
    "scope_unclear": "核对公告适用的院系、批次或专项",
    "expired_source": "核对最新公告和截止时间",
    "repost_only": "查找发布单位的公告原文",
    "read_failed": "重新查看无法读取的官方来源",
    "ambiguous_clause": "对照原文核对申请条件",
    "citation_unverified": "核对尚未定位的公告条款",
}


def field_name(field: str) -> str:
    return _FIELD_NAMES.get(field) or (
        "本条要求中的相关信息" if _KEY.fullmatch(field) else field
    )


def gap_notice(gap: Mapping[str, Any], *, clause: str = "") -> str:
    kind = gap.get("gap_type")
    description = str(gap.get("description", "")).strip()
    if clause and description.startswith(clause):
        description = description.removeprefix(clause).lstrip("：: ")
    if kind == "missing_personal_fact":
        return "根据本条要求补充个人信息或证明材料。"
    if _TAG.search(description) and (
        "sources.fragments" in description or "evaluations.basis" in description
    ):
        return "当前计划仅采用已定位的条款，请对照公告查漏补缺。"
    description = _TAG.sub(
        lambda match: "适用范围" if match[0] == "scope" else "原文依据", description
    )
    description = re.sub(
        r"(?<![a-z0-9_.])(?:gpa\.(?:rank|score)|[a-z][a-z0-9]*(?:_[a-z0-9]+)+)(?![a-z0-9_.])",
        lambda match: field_name(match[0]),
        description,
    )
    return (
        description
        if _CJK.search(description)
        else _GAP_ACTIONS.get(kind, "核对原文依据")
    )


def present_self_check(row: Mapping[str, Any], clause: str) -> dict[str, Any]:
    fields = list(dict.fromkeys(row["missing_fields"] or []))
    reason = row["reason"]
    if fields and row["conclusion"] == "missing_info":
        reason = "请补充下列个人信息或材料，再更新自查结果。"
    else:
        reason = gap_notice({"description": reason}, clause=clause)
    gaps = [
        {**gap, "description": gap_notice(gap, clause=clause)}
        for gap in row["gaps"] or []
        if not fields or gap.get("gap_type") != "missing_personal_fact"
    ]
    return {
        "reason": reason,
        "missing_fields": fields,
        "missing_names": {field: field_name(field) for field in fields},
        "gaps": gaps,
    }


def follow_up_actions(
    checks: Iterable[Mapping[str, Any]], plan_gaps: Iterable[Mapping[str, Any]]
) -> list[tuple[str, str]]:
    actions: dict[str, list[str]] = {}
    for check in checks:
        for field in check["missing_fields"] or []:
            name = field_name(field)
            action = (
                "准备或核对"
                if not _KEY.fullmatch(field)
                or any(
                    word in name
                    for word in (
                        "证明",
                        "申请表",
                        "成绩单",
                        "推荐信",
                        "材料",
                        "相关证书",
                    )
                )
                else "补充或核对"
            )
            title = f"{action}：{name}"
            details = actions.setdefault(title[:160], [])
            if check["label"] not in details:
                details.append(check["label"])
    for gap in plan_gaps:
        kind = gap.get("gap_type")
        if kind not in _GAP_ACTIONS:
            continue
        details = actions.setdefault(_GAP_ACTIONS[kind], [])
        notice = gap_notice(gap)
        if notice not in details:
            details.append(notice)
    return [(title, "\n\n".join(details)) for title, details in actions.items()]
