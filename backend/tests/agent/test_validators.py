"""Tests for deterministic domain-constraint validators and four-state evaluation."""

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from backend.agent import (
    AgentErrorCode,
    CandidatePlan,
    CandidateTask,
    EvaluationStatus,
    ExtractedRequirement,
    ObligationType,
    RequirementEvaluation,
    SourceCitation,
    SourceDocument,
    SourceGap,
    collect_source_gaps,
    evaluate_requirements,
    find_expired_plan_tasks,
    validate_candidate_plan,
)
from backend.agent.validators import (
    merge_model_source_gaps,
    normalize_candidate_deadlines,
)
from backend.fact_types import GPA_RANK

SHANGHAI = ZoneInfo("Asia/Shanghai")


def _cite() -> SourceCitation:
    return SourceCitation(source_version_id="src-v1", locator="第三条第1款")


def _task(
    task_id: str,
    *,
    depends_on: list[str] | None = None,
    deadline: datetime | None = None,
    suggested_date: date | None = None,
) -> CandidateTask:
    return CandidateTask(
        task_id=task_id,
        title=f"任务 {task_id}",
        basis=[_cite()],
        obligation=ObligationType.OFFICIAL_REQUIRED,
        official_deadline=deadline,
        suggested_date=suggested_date,
        depends_on=depends_on or [],
        evidence_required="导出的 DOCX 副本",
    )


def test_validate_candidate_plan_valid() -> None:
    plan = CandidatePlan(
        candidate_id="plan-1",
        workspace_version=3,
        candidate_version=1,
        input_snapshot_id="snap-1",
        tasks=[
            _task(
                "t1",
                deadline=datetime(2027, 6, 10, 17, 0, tzinfo=UTC),
                suggested_date=date(2027, 6, 3),
            ),
            _task("t2", depends_on=["t1"]),
        ],
    )
    assert (
        validate_candidate_plan(plan, expected_workspace_version=3, timezone=SHANGHAI)
        == []
    )


def test_validate_candidate_plan_detects_cycle_and_bad_dates() -> None:
    plan = CandidatePlan(
        candidate_id="plan-2",
        workspace_version=2,
        candidate_version=1,
        input_snapshot_id="snap-1",
        tasks=[
            _task(
                "t1",
                depends_on=["t2"],
                deadline=datetime(2027, 6, 10, tzinfo=UTC),
                suggested_date=date(2027, 6, 12),
            ),
            _task("t2", depends_on=["t1"]),
        ],
    )
    violations = validate_candidate_plan(
        plan, expected_workspace_version=3, timezone=SHANGHAI
    )
    assert any("工作区版本不匹配" in v for v in violations)
    assert any("晚于官方期限" in v for v in violations)
    assert any("存在环路" in v for v in violations)


def test_evaluate_requirements_four_states() -> None:
    sources = {
        "src-ok": SourceDocument(
            source_version_id="src-ok",
            title="某校夏令营通知",
            publisher="某校研招办",
            content="要求提交成绩单与个人陈述。",
        ),
        "src-repost": SourceDocument(
            source_version_id="src-repost",
            title="论坛转载通知",
            publisher="第三方论坛",
            content="转载内容",
            is_repost=True,
        ),
    }

    reqs = [
        ExtractedRequirement(
            requirement_id="req-1",
            title="成绩排名",
            obligation=ObligationType.OFFICIAL_REQUIRED,
            basis=[SourceCitation(source_version_id="src-ok", locator="第二条")],
            required_fact_keys=["gpa.rank"],
            rule_kind="any_of",
            rule_parameters={
                "paths": [
                    {
                        "label": "前10%",
                        "checks": [{"fact": "gpa.rank", "operator": "<=", "value": 10}],
                    }
                ]
            },
        ),
        ExtractedRequirement(
            requirement_id="req-2",
            title="转载条款",
            obligation=ObligationType.PENDING_VERIFICATION,
            basis=[SourceCitation(source_version_id="src-repost", locator="全文")],
        ),
    ]

    evals_missing, err_missing = evaluate_requirements(reqs[:1], sources, {})
    assert err_missing is not None
    assert err_missing.code == AgentErrorCode.MISSING_PERSONAL_FACT
    assert err_missing.missing_fields == ["gpa.rank"]
    assert evals_missing[0].status == EvaluationStatus.MISSING_INFO

    evals_review, err_review = evaluate_requirements(reqs, sources, {"gpa.rank": 5.0})
    assert err_review is not None
    assert err_review.code == AgentErrorCode.RULE_CONFLICT_OR_AMBIGUOUS
    assert evals_review[0].status == EvaluationStatus.MATCHED
    assert evals_review[1].status == EvaluationStatus.NEEDS_USER_REVIEW


def test_normalize_candidate_deadlines_uses_configured_timezone() -> None:
    plan = CandidatePlan(
        candidate_id="plan-tz",
        workspace_version=1,
        candidate_version=1,
        input_snapshot_id="snap-1",
        tasks=[
            CandidateTask(
                task_id="t1",
                title="提交材料",
                basis=[_cite()],
                obligation=ObligationType.OFFICIAL_REQUIRED,
                official_deadline_at=datetime(2026, 9, 11, 6, 0, tzinfo=UTC),
                evidence_required="回执",
            )
        ],
    )

    assert normalize_candidate_deadlines(plan, ZoneInfo("America/Los_Angeles")) == []
    assert plan.tasks[0].official_deadline_date == date(2026, 9, 10)

    plan.tasks[0].official_deadline_date = date(2026, 9, 11)
    violations = normalize_candidate_deadlines(plan, ZoneInfo("America/Los_Angeles"))
    assert len(violations) == 1
    assert "official_deadline_date" in violations[0]


def test_find_expired_plan_tasks_uses_configured_timezone() -> None:
    plan = CandidatePlan(
        candidate_id="plan-expiry",
        workspace_version=1,
        candidate_version=1,
        input_snapshot_id="snap-1",
        tasks=[
            CandidateTask(
                task_id="t1",
                title="提交材料",
                basis=[_cite()],
                obligation=ObligationType.OFFICIAL_REQUIRED,
                official_deadline_date=date(2026, 9, 10),
                evidence_required="回执",
            )
        ],
    )
    now = datetime(2026, 9, 11, 6, 0, tzinfo=UTC)

    assert (
        find_expired_plan_tasks(plan, now, timezone=ZoneInfo("America/Los_Angeles"))
        == []
    )
    assert find_expired_plan_tasks(plan, now, timezone=SHANGHAI) == ["t1"]


def test_validate_candidate_plan_uses_configured_timezone() -> None:
    plan = CandidatePlan(
        candidate_id="plan-suggested-date",
        workspace_version=1,
        candidate_version=1,
        input_snapshot_id="snap-1",
        tasks=[
            CandidateTask(
                task_id="t1",
                title="准备材料",
                basis=[_cite()],
                obligation=ObligationType.OFFICIAL_REQUIRED,
                official_deadline_at=datetime(2026, 9, 11, 6, 0, tzinfo=UTC),
                suggested_date=date(2026, 9, 11),
                evidence_required="回执",
            )
        ],
    )

    la_violations = validate_candidate_plan(
        plan, 1, timezone=ZoneInfo("America/Los_Angeles")
    )
    assert any("晚于官方期限" in violation for violation in la_violations)
    assert validate_candidate_plan(plan, 1, timezone=SHANGHAI) == []


def _rank_compound_requirement() -> ExtractedRequirement:
    return ExtractedRequirement(
        requirement_id="GR-01",
        title="校内学业排名与课程条件",
        field_key="gpa.rank",
        obligation=ObligationType.OFFICIAL_REQUIRED,
        basis=[SourceCitation(source_version_id="src-v1", locator="一、2（3）")],
        required_fact_keys=[
            "gpa.rank",
            "all_required_credits",
            "makeup_or_repeat_courses",
        ],
        rule_kind="any_of",
        rule_parameters={
            "all_required": [
                {
                    "fact": "all_required_credits",
                    "operator": "==",
                    "value": True,
                }
            ],
            "paths": [
                {
                    "label": "前35%无补考重修路径",
                    "checks": [
                        {"fact": "gpa.rank", "operator": "<=", "value": 35},
                        {
                            "fact": "makeup_or_repeat_courses",
                            "operator": "<=",
                            "value": 0,
                        },
                    ],
                },
                {
                    "label": "前20%至多1门补考重修路径",
                    "checks": [
                        {"fact": "gpa.rank", "operator": "<=", "value": 20},
                        {
                            "fact": "makeup_or_repeat_courses",
                            "operator": "<=",
                            "value": 1,
                        },
                    ],
                },
            ],
        },
    )


def _rank_doc() -> dict[str, SourceDocument]:
    return {
        "src-v1": SourceDocument(
            source_version_id="src-v1",
            title="材料学院2027届推荐工作方案",
            publisher="福州大学材料科学与工程学院",
            content="排名前35%且无补考或重修，或前20%且允许1门补考或重修。",
        )
    }


def test_evaluate_any_of_rank_compound_rule_truth_table() -> None:
    rank_spec = GPA_RANK
    req = _rank_compound_requirement()
    docs = _rank_doc()

    cases = [
        (35, 100, 0, True, EvaluationStatus.MATCHED),
        (20, 100, 1, True, EvaluationStatus.MATCHED),
        (21, 100, 1, True, EvaluationStatus.NOT_MATCHED),
        (36, 100, 0, True, EvaluationStatus.NOT_MATCHED),
        (1, 100, 0, False, EvaluationStatus.NOT_MATCHED),
    ]
    for position, cohort_size, makeup_count, credits_ok, expected_status in cases:
        normalized = rank_spec.normalize(
            {"position": position, "cohort_size": cohort_size}
        )
        rank_percentile = rank_spec.render(normalized).agent_value
        assert rank_percentile is not None
        evals, err = evaluate_requirements(
            [req],
            docs,
            {
                "gpa.rank": rank_percentile,
                "makeup_or_repeat_courses": makeup_count,
                "all_required_credits": credits_ok,
            },
        )
        assert evals[0].status == expected_status
        assert err is None


def test_evaluate_any_of_rank_partial_facts_and_single_path() -> None:
    rank_spec = GPA_RANK
    req = _rank_compound_requirement()
    docs = _rank_doc()

    evals_empty, err_empty = evaluate_requirements([req], docs, {})
    assert evals_empty[0].status == EvaluationStatus.MISSING_INFO
    assert "gpa.rank" in evals_empty[0].missing_fields
    assert err_empty is not None
    assert err_empty.code == AgentErrorCode.MISSING_PERSONAL_FACT

    rank_10 = rank_spec.render(
        rank_spec.normalize({"position": 10, "cohort_size": 100})
    ).agent_value
    assert rank_10 == 10.0
    evals_rank_10, err_rank_10 = evaluate_requirements(
        [req], docs, {"gpa.rank": rank_10}
    )
    assert evals_rank_10[0].status == EvaluationStatus.MISSING_INFO
    assert "gpa.rank" not in evals_rank_10[0].missing_fields
    assert evals_rank_10[0].missing_fields == [
        "all_required_credits",
        "makeup_or_repeat_courses",
    ]
    assert "gpa.rank" in evals_rank_10[0].reason
    assert err_rank_10 is not None
    assert err_rank_10.missing_fields == [
        "all_required_credits",
        "makeup_or_repeat_courses",
    ]

    evals_rank_25, _ = evaluate_requirements([req], docs, {"gpa.rank": 25.0})
    assert evals_rank_25[0].status == EvaluationStatus.MISSING_INFO
    assert "gpa.rank" not in evals_rank_25[0].missing_fields
    assert evals_rank_25[0].missing_fields == [
        "all_required_credits",
        "makeup_or_repeat_courses",
    ]
    assert "gpa.rank=25 <= 35" in evals_rank_25[0].reason

    evals_rank_40, err_rank_40 = evaluate_requirements([req], docs, {"gpa.rank": 40.0})
    assert evals_rank_40[0].status == EvaluationStatus.NOT_MATCHED
    assert err_rank_40 is None

    single_rank_req = ExtractedRequirement(
        requirement_id="GR-RANK",
        title="学业排名前35%",
        field_key="gpa.rank",
        obligation=ObligationType.OFFICIAL_REQUIRED,
        basis=[_cite()],
        rule_kind="any_of",
        rule_parameters={
            "paths": [
                {
                    "label": "前35%",
                    "checks": [{"fact": "gpa.rank", "operator": "<=", "value": 35}],
                }
            ]
        },
    )
    assert (
        evaluate_requirements([single_rank_req], docs, {})[0][0].status
        == EvaluationStatus.MISSING_INFO
    )
    assert (
        evaluate_requirements([single_rank_req], docs, {"gpa.rank": 10.0})[0][0].status
        == EvaluationStatus.MATCHED
    )
    assert (
        evaluate_requirements([single_rank_req], docs, {"gpa.rank": 36.0})[0][0].status
        == EvaluationStatus.NOT_MATCHED
    )


def test_evaluate_any_of_invalid_params_or_fact_values_require_review() -> None:
    docs = _rank_doc()
    bad_param_sets = [
        {"paths": []},
        {"paths": [{"checks": [{"fact": "gpa.rank", "operator": "!=", "value": 35}]}]},
        {
            "paths": [
                {"checks": [{"fact": "gpa.rank", "operator": "<=", "value": True}]}
            ]
        },
        {
            "paths": [
                {
                    "checks": [
                        {"fact": "gpa.rank", "operator": "<=", "value": float("nan")}
                    ]
                }
            ]
        },
    ]
    for params in bad_param_sets:
        req = ExtractedRequirement(
            requirement_id="GR-BAD",
            title="异常规则参数",
            obligation=ObligationType.OFFICIAL_REQUIRED,
            basis=[_cite()],
            rule_kind="any_of",
            rule_parameters=params,
        )
        evals, err = evaluate_requirements([req], docs, {"gpa.rank": 10.0})
        assert evals[0].status == EvaluationStatus.NEEDS_USER_REVIEW
        assert err is not None
        assert err.code == AgentErrorCode.RULE_CONFLICT_OR_AMBIGUOUS

    req = _rank_compound_requirement()
    evals_bad_fact, err_bad_fact = evaluate_requirements(
        [req],
        docs,
        {
            "gpa.rank": "前十名",
            "all_required_credits": True,
            "makeup_or_repeat_courses": 0,
        },
    )
    assert evals_bad_fact[0].status == EvaluationStatus.NEEDS_USER_REVIEW
    assert evals_bad_fact[0].missing_fields == ["gpa.rank"]
    assert err_bad_fact is not None
    assert err_bad_fact.code == AgentErrorCode.RULE_CONFLICT_OR_AMBIGUOUS


def test_evaluate_any_of_handles_oversized_ints_malformed_shapes_and_all_operators() -> (
    None
):
    docs = _rank_doc()
    huge_int = 10**400

    for params in (
        {
            "all_required": "bad",
            "paths": [{"checks": [{"fact": "a", "operator": "==", "value": True}]}],
        },
        {"paths": ["bad"]},
        {"paths": [{}]},
        {"paths": [{"checks": ["bad"]}]},
        {"paths": [{"checks": [{"fact": " ", "operator": "==", "value": True}]}]},
        {
            "paths": [
                {"checks": [{"fact": "gpa.rank", "operator": "<=", "value": huge_int}]}
            ]
        },
        {
            "paths": [
                {"checks": [{"fact": "gpa.rank", "operator": "==", "value": huge_int}]}
            ]
        },
        {"paths": [{"checks": [{"fact": "tag", "operator": "==", "value": "   "}]}]},
    ):
        req = ExtractedRequirement(
            requirement_id="GR-SHAPE",
            title="格式边界",
            obligation=ObligationType.OFFICIAL_REQUIRED,
            basis=[_cite()],
            rule_kind="any_of",
            rule_parameters=params,
        )
        evals, err = evaluate_requirements([req], docs, {"gpa.rank": 10.0})
        assert evals[0].status == EvaluationStatus.NEEDS_USER_REVIEW
        assert err is not None

    huge_fact_req = ExtractedRequirement(
        requirement_id="GR-HUGE-FACT",
        title="超大整数事实",
        obligation=ObligationType.OFFICIAL_REQUIRED,
        basis=[_cite()],
        rule_kind="any_of",
        rule_parameters={
            "paths": [
                {"checks": [{"fact": "gpa.rank", "operator": "<=", "value": 35}]},
            ]
        },
    )
    for bad_fact in (huge_int, "1" + ("0" * 400)):
        evals, err = evaluate_requirements(
            [huge_fact_req], docs, {"gpa.rank": bad_fact}
        )
        assert evals[0].status == EvaluationStatus.NEEDS_USER_REVIEW
        assert evals[0].missing_fields == ["gpa.rank"]
        assert err is not None

    ops_req = ExtractedRequirement(
        requirement_id="GR-OPS",
        title="全操作符覆盖",
        obligation=ObligationType.OFFICIAL_REQUIRED,
        basis=[_cite()],
        rule_kind="any_of",
        rule_parameters={
            "all_required": [
                {"fact": "credits", "operator": ">", "value": 10},
                {"fact": "flag", "operator": "==", "value": "Yes"},
            ],
            "paths": [
                {
                    "checks": [
                        {"fact": "rank", "operator": "<", "value": 20},
                        {"fact": "gpa", "operator": ">=", "value": 3.5},
                        {"fact": "tier", "operator": "==", "value": 1},
                        {"fact": "active", "operator": "==", "value": True},
                    ]
                }
            ],
        },
    )
    ok_evals, ok_err = evaluate_requirements(
        [ops_req],
        docs,
        {
            "credits": 12,
            "flag": "yes",
            "rank": 15,
            "gpa": 3.8,
            "tier": 1,
            "active": "true",
        },
    )
    assert ok_evals[0].status == EvaluationStatus.MATCHED
    assert "路径 1" in ok_evals[0].reason
    assert ok_err is None

    fail_eq_evals, _ = evaluate_requirements(
        [ops_req],
        docs,
        {
            "credits": 12,
            "flag": "no",
            "rank": 15,
            "gpa": 3.8,
            "tier": 2,
            "active": "false",
        },
    )
    assert fail_eq_evals[0].status == EvaluationStatus.NOT_MATCHED

    bad_facts_list: tuple[dict[str, object], ...] = (
        {"credits": 12, "flag": 123, "rank": 15, "gpa": 3.8, "tier": 1, "active": True},
        {
            "credits": 12,
            "flag": "yes",
            "rank": 15,
            "gpa": 3.8,
            "tier": "abc",
            "active": True,
        },
        {
            "credits": 12,
            "flag": "yes",
            "rank": 15,
            "gpa": 3.8,
            "tier": 1,
            "active": "maybe",
        },
    )
    for bad_facts in bad_facts_list:
        inv_evals, inv_err = evaluate_requirements([ops_req], docs, bad_facts)
        assert inv_evals[0].status == EvaluationStatus.NEEDS_USER_REVIEW
        assert inv_err is not None

    # passed path with invalid or missing all_required prereq
    inv_req_evals, _ = evaluate_requirements(
        [ops_req],
        docs,
        {
            "credits": "nan",
            "flag": "yes",
            "rank": 15,
            "gpa": 3.8,
            "tier": 1,
            "active": True,
        },
    )
    assert inv_req_evals[0].status == EvaluationStatus.NEEDS_USER_REVIEW
    assert inv_req_evals[0].missing_fields == ["credits"]

    miss_req_evals, _ = evaluate_requirements(
        [ops_req],
        docs,
        {"credits": 12, "rank": 15, "gpa": 3.8, "tier": 1, "active": True},
    )
    assert miss_req_evals[0].status == EvaluationStatus.MISSING_INFO
    assert miss_req_evals[0].missing_fields == ["flag"]

    # pending path + invalid prereq -> needs_user_review
    pending_inv_evals, _ = evaluate_requirements(
        [ops_req],
        docs,
        {"credits": "bad", "flag": "yes", "rank": 15},
    )
    assert pending_inv_evals[0].status == EvaluationStatus.NEEDS_USER_REVIEW
    assert pending_inv_evals[0].missing_fields == ["credits"]

    # failed path + pending path with invalid prereq
    both_invalid_evals, _ = evaluate_requirements(
        [ops_req],
        docs,
        {"credits": "bad", "flag": "yes", "tier": "bad"},
    )
    assert both_invalid_evals[0].status == EvaluationStatus.NEEDS_USER_REVIEW
    assert both_invalid_evals[0].missing_fields == ["credits", "tier"]


def test_evaluate_any_of_rejects_subsumed_paths_and_unmodeled_required_facts() -> None:
    docs = _rank_doc()

    degraded_rank_only = ExtractedRequirement(
        requirement_id="R-004",
        title="排名及补考/重修课程限制",
        field_key="gpa.rank",
        obligation=ObligationType.OFFICIAL_REQUIRED,
        basis=[_cite()],
        rule_kind="any_of",
        rule_parameters={
            "paths": [
                {
                    "label": "前35%",
                    "checks": [{"fact": "gpa.rank", "operator": "<=", "value": 35}],
                },
                {
                    "label": "前20%",
                    "checks": [{"fact": "gpa.rank", "operator": "<=", "value": 20}],
                },
            ]
        },
    )
    partial_omission = ExtractedRequirement(
        requirement_id="R-004-PARTIAL",
        title="排名及补考/重修课程限制",
        field_key="gpa.rank",
        obligation=ObligationType.OFFICIAL_REQUIRED,
        basis=[_cite()],
        rule_kind="any_of",
        rule_parameters={
            "paths": [
                {
                    "label": "前35%（缺失补考条件）",
                    "checks": [{"fact": "gpa.rank", "operator": "<=", "value": 35}],
                },
                {
                    "label": "前20%至多1门补考重修",
                    "checks": [
                        {"fact": "gpa.rank", "operator": "<=", "value": 20},
                        {
                            "fact": "makeup_or_repeat_courses",
                            "operator": "<=",
                            "value": 1,
                        },
                    ],
                },
            ]
        },
    )
    lower_bound_subsumed = ExtractedRequirement(
        requirement_id="R-ENG-SUBSUMED",
        title="外语成绩分层冗余路径",
        obligation=ObligationType.OFFICIAL_REQUIRED,
        basis=[_cite()],
        rule_kind="any_of",
        rule_parameters={
            "paths": [
                {"checks": [{"fact": "cet6", "operator": ">=", "value": 425}]},
                {"checks": [{"fact": "cet6", "operator": ">=", "value": 500}]},
            ]
        },
    )
    eq_and_bound_subsumed = ExtractedRequirement(
        requirement_id="R-EQ-SUBSUMED",
        title="档位包含路径",
        obligation=ObligationType.OFFICIAL_REQUIRED,
        basis=[_cite()],
        rule_kind="any_of",
        rule_parameters={
            "paths": [
                {"checks": [{"fact": "tier", "operator": "<=", "value": 1}]},
                {
                    "checks": [
                        {"fact": "tier", "operator": "==", "value": 1},
                        {"fact": "bonus", "operator": ">=", "value": 2},
                    ]
                },
            ]
        },
    )
    strict_bound_subsumed = ExtractedRequirement(
        requirement_id="R-STRICT-SUBSUMED",
        title="严格不等式包含路径",
        obligation=ObligationType.OFFICIAL_REQUIRED,
        basis=[_cite()],
        rule_kind="any_of",
        rule_parameters={
            "paths": [
                {"checks": [{"fact": "score", "operator": "<=", "value": 60}]},
                {"checks": [{"fact": "score", "operator": "<", "value": 60}]},
            ]
        },
    )
    subsumed_cases: tuple[tuple[ExtractedRequirement, dict[str, object]], ...] = (
        (degraded_rank_only, {"gpa.rank": 10.0}),
        (partial_omission, {"gpa.rank": 10.0}),
        (lower_bound_subsumed, {"cet6": 520}),
        (eq_and_bound_subsumed, {"tier": 1, "bonus": 3}),
        (strict_bound_subsumed, {"score": 50}),
    )
    for req, facts in subsumed_cases:
        evals, err = evaluate_requirements([req], docs, facts)
        assert evals[0].status == EvaluationStatus.NEEDS_USER_REVIEW
        assert "包含" in evals[0].reason
        assert err is not None
        assert err.code == AgentErrorCode.RULE_CONFLICT_OR_AMBIGUOUS

    # Non-subsuming multi-path compound rule evaluates normally without triggering subsumption guard
    valid_multi_path = _rank_compound_requirement()
    ev_valid_partial, _ = evaluate_requirements(
        [valid_multi_path], docs, {"gpa.rank": 10.0}
    )
    assert ev_valid_partial[0].status == EvaluationStatus.MISSING_INFO
    ev_valid_matched, err_valid_matched = evaluate_requirements(
        [valid_multi_path],
        docs,
        {"gpa.rank": 10.0, "makeup_or_repeat_courses": 0, "all_required_credits": True},
    )
    assert ev_valid_matched[0].status == EvaluationStatus.MATCHED
    assert err_valid_matched is None

    single_path_with_extra_keys = ExtractedRequirement(
        requirement_id="R-004-EXTRA",
        title="排名及补考/重修课程限制",
        field_key="gpa.rank",
        obligation=ObligationType.OFFICIAL_REQUIRED,
        basis=[_cite()],
        required_fact_keys=[
            "gpa.rank",
            "makeup_or_repeat_courses",
            "all_required_credits",
        ],
        rule_kind="any_of",
        rule_parameters={
            "paths": [
                {
                    "label": "前35%",
                    "checks": [{"fact": "gpa.rank", "operator": "<=", "value": 35}],
                }
            ]
        },
    )
    # Only gpa.rank=10 is provided; credits and makeup/repeat are missing -> MISSING_INFO
    evals_missing, err_missing = evaluate_requirements(
        [single_path_with_extra_keys], docs, {"gpa.rank": 10.0}
    )
    assert evals_missing[0].status == EvaluationStatus.MISSING_INFO
    assert evals_missing[0].missing_fields == [
        "makeup_or_repeat_courses",
        "all_required_credits",
    ]
    assert err_missing is not None
    assert err_missing.code == AgentErrorCode.MISSING_PERSONAL_FACT

    # Even when extra keys are populated, unmodeled checks keep NEEDS_USER_REVIEW
    evals_unmodeled, err_unmodeled = evaluate_requirements(
        [single_path_with_extra_keys],
        docs,
        {
            "gpa.rank": 10.0,
            "makeup_or_repeat_courses": 0,
            "all_required_credits": True,
        },
    )
    assert evals_unmodeled[0].status == EvaluationStatus.NEEDS_USER_REVIEW
    assert "makeup_or_repeat_courses" in evals_unmodeled[0].reason
    assert err_unmodeled is not None
    assert err_unmodeled.code == AgentErrorCode.RULE_CONFLICT_OR_AMBIGUOUS

    # Modeled rank failure still reports NOT_MATCHED
    evals_failed, _ = evaluate_requirements(
        [single_path_with_extra_keys], docs, {"gpa.rank": 40.0}
    )
    assert evals_failed[0].status == EvaluationStatus.NOT_MATCHED


def test_evaluate_conservative_fallbacks_for_legacy_and_empty_materials() -> None:
    docs = _rank_doc()
    deadline = datetime(2026, 9, 10, 15, 0, tzinfo=SHANGHAI)

    # Ruleless requirement without required facts (e.g. unmodeled credit requirement)
    r003 = ExtractedRequirement(
        requirement_id="R-003",
        title="应修学分要求",
        obligation=ObligationType.OFFICIAL_REQUIRED,
        basis=[_cite()],
    )
    ev_r003, err_r003 = evaluate_requirements([r003], docs, {"gpa.rank": 10.0})
    assert ev_r003[0].status == EvaluationStatus.NEEDS_USER_REVIEW
    assert err_r003 is not None
    assert err_r003.code == AgentErrorCode.RULE_CONFLICT_OR_AMBIGUOUS

    # Empty or malformed materials rule stays conservative
    empty_mat = ExtractedRequirement(
        requirement_id="R-MAT-EMPTY",
        title="未定义字段的材料要求",
        obligation=ObligationType.OFFICIAL_REQUIRED,
        basis=[_cite()],
        rule_kind="materials",
        rule_parameters={},
    )
    bad_mat = ExtractedRequirement(
        requirement_id="R-MAT-BAD",
        title="非列表参数材料要求",
        obligation=ObligationType.OFFICIAL_REQUIRED,
        basis=[_cite()],
        rule_kind="materials",
        rule_parameters={"required_facts": "all_required_credits"},
    )
    non_str_mat = ExtractedRequirement(
        requirement_id="R-MAT-NONSTR",
        title="含非字符串键的材料要求",
        obligation=ObligationType.OFFICIAL_REQUIRED,
        basis=[_cite()],
        rule_kind="materials",
        rule_parameters={"required_facts": [123]},
    )
    blank_str_mat = ExtractedRequirement(
        requirement_id="R-MAT-BLANK",
        title="含空白键的材料要求",
        obligation=ObligationType.OFFICIAL_REQUIRED,
        basis=[_cite()],
        rule_kind="materials",
        rule_parameters={"required_facts": ["paper_transcript", "   "]},
    )
    merged_mat = ExtractedRequirement(
        requirement_id="R-MAT-MERGE",
        title="合并清单材料要求",
        obligation=ObligationType.OFFICIAL_REQUIRED,
        basis=[_cite()],
        required_fact_keys=["sealed_transcript"],
        rule_kind="materials",
        rule_parameters={"required_facts": ["paper_transcript"]},
    )
    for req in (empty_mat, bad_mat, non_str_mat, blank_str_mat):
        ev, err = evaluate_requirements(
            [req], docs, {"123": True, "paper_transcript": True}
        )
        assert ev[0].status == EvaluationStatus.NEEDS_USER_REVIEW
        assert err is not None

    # Standalone boolean eligibility (e.g. credits) modeled as any_of handles False -> NOT_MATCHED
    credit_req = ExtractedRequirement(
        requirement_id="R-003-BOOL",
        title="应修学分要求",
        obligation=ObligationType.OFFICIAL_REQUIRED,
        basis=[_cite()],
        required_fact_keys=["all_required_credits"],
        rule_kind="any_of",
        rule_parameters={
            "paths": [
                {
                    "label": "修满应修学分",
                    "checks": [
                        {
                            "fact": "all_required_credits",
                            "operator": "==",
                            "value": True,
                        }
                    ],
                }
            ]
        },
    )
    assert (
        evaluate_requirements([credit_req], docs, {})[0][0].status
        == EvaluationStatus.MISSING_INFO
    )
    assert (
        evaluate_requirements([credit_req], docs, {"all_required_credits": False})[0][
            0
        ].status
        == EvaluationStatus.NOT_MATCHED
    )
    assert (
        evaluate_requirements([credit_req], docs, {"all_required_credits": True})[0][
            0
        ].status
        == EvaluationStatus.MATCHED
    )

    # Ruleless key-only requirement without executable checks never returns MATCHED
    key_only_req = ExtractedRequirement(
        requirement_id="R-KEY-ONLY",
        title="无可执行规则的仅键要求",
        obligation=ObligationType.OFFICIAL_REQUIRED,
        basis=[_cite()],
        required_fact_keys=["all_required_credits"],
    )
    assert (
        evaluate_requirements([key_only_req], docs, {})[0][0].status
        == EvaluationStatus.MISSING_INFO
    )
    assert (
        evaluate_requirements([key_only_req], docs, {"all_required_credits": False})[0][
            0
        ].status
        == EvaluationStatus.NOT_MATCHED
    )
    ev_key_populated, err_key_populated = evaluate_requirements(
        [key_only_req], docs, {"all_required_credits": True}
    )
    assert ev_key_populated[0].status == EvaluationStatus.NEEDS_USER_REVIEW
    assert err_key_populated is not None
    assert err_key_populated.code == AgentErrorCode.RULE_CONFLICT_OR_AMBIGUOUS
    ev_merged, _ = evaluate_requirements([merged_mat], docs, {"paper_transcript": True})
    assert ev_merged[0].status == EvaluationStatus.MISSING_INFO
    assert ev_merged[0].missing_fields == ["sealed_transcript"]

    # Legacy official_deadline with no required_fact_keys confirms deadline basis without inventing facts
    legacy_dl = ExtractedRequirement(
        requirement_id="GR-02",
        title="提交申请材料截止",
        obligation=ObligationType.OFFICIAL_REQUIRED,
        basis=[_cite()],
        official_deadline=deadline,
    )
    ev_dl_basis, err_dl_basis = evaluate_requirements([legacy_dl], docs, {})
    assert ev_dl_basis[0].status == EvaluationStatus.MATCHED
    assert ev_dl_basis[0].missing_fields == []
    assert ev_dl_basis[0].computed_deadline == deadline
    assert err_dl_basis is None

    naive_dl = ExtractedRequirement(
        requirement_id="GR-02-NAIVE",
        title="未带时区的提交截止",
        obligation=ObligationType.OFFICIAL_REQUIRED,
        basis=[_cite()],
        official_deadline=datetime(2026, 9, 10, 15, 0),
    )
    ev_dl_naive_rule, _ = evaluate_requirements([naive_dl], docs, {})
    assert ev_dl_naive_rule[0].status == EvaluationStatus.NEEDS_USER_REVIEW

    # Legacy official_deadline declaring one time fact checks that fact cleanly
    legacy_dl_with_key = ExtractedRequirement(
        requirement_id="GR-02-FACT",
        title="按操作时间核对提交截止",
        obligation=ObligationType.OFFICIAL_REQUIRED,
        basis=[_cite()],
        official_deadline=deadline,
        required_fact_keys=["submitted_at"],
    )
    ev_dl_missing, err_dl_missing = evaluate_requirements(
        [legacy_dl_with_key], docs, {}
    )
    assert ev_dl_missing[0].status == EvaluationStatus.MISSING_INFO
    assert ev_dl_missing[0].missing_fields == ["submitted_at"]
    assert ev_dl_missing[0].computed_deadline == deadline
    assert err_dl_missing is not None
    assert err_dl_missing.code == AgentErrorCode.MISSING_PERSONAL_FACT
    assert "missing_personal_fact" in {
        g.gap_type for g in collect_source_gaps(list(docs.values()), ev_dl_missing)
    }

    ev_dl_naive, _ = evaluate_requirements(
        [legacy_dl_with_key], docs, {"submitted_at": "2026-09-10T14:00:00"}
    )
    assert ev_dl_naive[0].status == EvaluationStatus.NEEDS_USER_REVIEW
    assert ev_dl_naive[0].computed_deadline == deadline

    ev_dl_ok, _ = evaluate_requirements(
        [legacy_dl_with_key], docs, {"submitted_at": "2026-09-10T14:59:00+08:00"}
    )
    assert ev_dl_ok[0].status == EvaluationStatus.MATCHED

    ev_dl_late, _ = evaluate_requirements(
        [legacy_dl_with_key], docs, {"submitted_at": "2026-09-10T15:01:00+08:00"}
    )
    assert ev_dl_late[0].status == EvaluationStatus.NOT_MATCHED

    legacy_dl_multi = ExtractedRequirement(
        requirement_id="GR-02-MULTI",
        title="多字段截止核对",
        obligation=ObligationType.OFFICIAL_REQUIRED,
        basis=[_cite()],
        official_deadline=deadline,
        required_fact_keys=["submitted_at", "stamped_at"],
    )
    ev_dl_multi_missing, _ = evaluate_requirements(
        [legacy_dl_multi], docs, {"submitted_at": "2026-09-10T14:59:00+08:00"}
    )
    assert ev_dl_multi_missing[0].status == EvaluationStatus.MISSING_INFO
    assert ev_dl_multi_missing[0].missing_fields == ["stamped_at"]

    ev_dl_multi_review, _ = evaluate_requirements(
        [legacy_dl_multi],
        docs,
        {
            "submitted_at": "2026-09-10T14:59:00+08:00",
            "stamped_at": "2026-09-10T14:30:00+08:00",
        },
    )
    assert ev_dl_multi_review[0].status == EvaluationStatus.NEEDS_USER_REVIEW


def test_evaluate_requirements_deterministic_conclusions_and_objective_review_boundaries() -> (
    None
):
    docs = _rank_doc()
    full_rank_facts = {
        "gpa.rank": 10.0,
        "all_required_credits": True,
        "makeup_or_repeat_courses": 0,
    }
    compound = _rank_compound_requirement()
    compound_custom_key = compound.model_copy(update={"field_key": "academic.ranking"})

    for req in (compound, compound_custom_key):
        ev_10_missing, err_10 = evaluate_requirements([req], docs, {"gpa.rank": 10.0})
        assert ev_10_missing[0].status == EvaluationStatus.MISSING_INFO
        assert ev_10_missing[0].missing_fields == [
            "all_required_credits",
            "makeup_or_repeat_courses",
        ]
        assert err_10 is not None
        assert err_10.code == AgentErrorCode.MISSING_PERSONAL_FACT

        ev_10_matched, err_ok = evaluate_requirements([req], docs, full_rank_facts)
        assert ev_10_matched[0].status == EvaluationStatus.MATCHED
        assert err_ok is None

        ev_40_not_matched, err_40 = evaluate_requirements(
            [req], docs, {"gpa.rank": 40.0}
        )
        assert ev_40_not_matched[0].status == EvaluationStatus.NOT_MATCHED
        assert ev_40_not_matched[0].missing_fields == []
        assert err_40 is None

    lang_req = ExtractedRequirement(
        requirement_id="GR-02",
        title="外语水平要求",
        field_key="cet4",
        obligation=ObligationType.OFFICIAL_REQUIRED,
        basis=[SourceCitation(source_version_id="src-v1", locator="一、2（4）")],
        rule_kind="any_minimum",
        rule_parameters={"minimum": {"cet4": 480, "cet6": 425}, "operator": ">="},
    )
    mat_req = ExtractedRequirement(
        requirement_id="GR-04",
        title="提交纸质成绩单",
        obligation=ObligationType.OFFICIAL_REQUIRED,
        basis=[SourceCitation(source_version_id="src-v1", locator="二、1（3）")],
        rule_kind="materials",
        rule_parameters={"required_facts": ["paper_transcript"]},
    )
    dl_req = ExtractedRequirement(
        requirement_id="GR-03",
        title="提交推荐申请截止",
        obligation=ObligationType.OFFICIAL_REQUIRED,
        basis=[SourceCitation(source_version_id="src-v1", locator="二、1")],
        rule_kind="fixed_deadline",
        rule_parameters={
            "before": "2026-09-10T15:00:00+08:00",
            "fact": "submitted_at",
            "operator": "<",
        },
    )
    assert (
        evaluate_requirements([lang_req], docs, {"cet4": 400})[0][0].status
        == EvaluationStatus.MISSING_INFO
    )
    assert (
        evaluate_requirements([lang_req], docs, {"cet6": 430})[0][0].status
        == EvaluationStatus.MATCHED
    )
    assert (
        evaluate_requirements([lang_req], docs, {"cet4": 400, "cet6": 400})[0][0].status
        == EvaluationStatus.NOT_MATCHED
    )
    assert (
        evaluate_requirements([mat_req], docs, {})[0][0].status
        == EvaluationStatus.MISSING_INFO
    )
    assert (
        evaluate_requirements([mat_req], docs, {"paper_transcript": True})[0][0].status
        == EvaluationStatus.MATCHED
    )
    assert (
        evaluate_requirements(
            [dl_req], docs, {"submitted_at": "2026-09-10T14:59:00+08:00"}
        )[0][0].status
        == EvaluationStatus.MATCHED
    )
    assert (
        evaluate_requirements(
            [dl_req], docs, {"submitted_at": "2026-09-10T15:00:00+08:00"}
        )[0][0].status
        == EvaluationStatus.NOT_MATCHED
    )

    ambiguous_req = compound.model_copy(update={"is_ambiguous": True})
    ev_amb, err_amb = evaluate_requirements([ambiguous_req], docs, full_rank_facts)
    assert ev_amb[0].status == EvaluationStatus.NEEDS_USER_REVIEW
    assert err_amb is not None
    assert err_amb.code == AgentErrorCode.RULE_CONFLICT_OR_AMBIGUOUS

    coverage_req = ExtractedRequirement(
        requirement_id="GR-05",
        title="校级推荐办法补充条件",
        obligation=ObligationType.PENDING_VERIFICATION,
        basis=[SourceCitation(source_version_id="src-v1", locator="首段")],
        rule_kind="coverage_gap",
        rule_parameters={"missing_documents": ["福大招考〔2022〕5号"]},
    )
    ev_cov, err_cov = evaluate_requirements([coverage_req], docs, {})
    assert ev_cov[0].status == EvaluationStatus.NEEDS_USER_REVIEW
    assert ev_cov[0].missing_fields == ["福大招考〔2022〕5号"]
    assert err_cov is not None
    assert err_cov.code == AgentErrorCode.RULE_CONFLICT_OR_AMBIGUOUS

    for source_patch in (
        {"is_repost": True},
        {"is_expired": True},
        {"auto_check_status": "conflict"},
        {"roi_status": "ambiguous"},
    ):
        bad_docs = {"src-v1": docs["src-v1"].model_copy(update=source_patch)}
        ev_src, err_src = evaluate_requirements([compound], bad_docs, full_rank_facts)
        assert ev_src[0].status == EvaluationStatus.NEEDS_USER_REVIEW
        assert err_src is not None
        assert err_src.code == AgentErrorCode.RULE_CONFLICT_OR_AMBIGUOUS

    attachment_docs = {
        "src-v1": docs["src-v1"].model_copy(
            update={"missing_attachments": ["附件4：体检表"]}
        )
    }
    att_req = mat_req.model_copy(update={"required_attachments": ["附件4：体检表"]})
    ev_att, err_att = evaluate_requirements(
        [att_req, compound],
        attachment_docs,
        {**full_rank_facts, "paper_transcript": True},
    )
    assert [ev.status for ev in ev_att] == [
        EvaluationStatus.NEEDS_USER_REVIEW,
        EvaluationStatus.MATCHED,
    ]
    assert err_att is not None
    assert err_att.code == AgentErrorCode.RULE_CONFLICT_OR_AMBIGUOUS


def _candidate(
    value: object, *, title: str | None = None, fact_id: str = "fact-1"
) -> dict:
    return {"fact_id": fact_id, "title": title, "value": value}


def _experience(key: str, **value: object) -> dict:
    base = {
        "kind": "research",
        "organization": "示例实验室",
        "role": None,
        "start_date": "2026-01-01",
        "end_date": "2026-08-01",
        "ongoing": False,
        "description": None,
        "outcome": None,
        "hours": None,
    }
    base.update(value)
    return _candidate(base, fact_id=key)


def test_multi_instance_facts_satisfy_a_condition_when_any_candidate_matches() -> None:
    req = ExtractedRequirement(
        requirement_id="GR-RANK",
        title="学业排名前35%",
        field_key="gpa.rank",
        obligation=ObligationType.OFFICIAL_REQUIRED,
        basis=[_cite()],
        rule_kind="any_of",
        rule_parameters={
            "paths": [
                {
                    "label": "前35%",
                    "checks": [{"fact": "gpa.rank", "operator": "<=", "value": 35}],
                }
            ]
        },
    )
    docs = _rank_doc()

    matched, err = evaluate_requirements(
        [req],
        docs,
        {
            "gpa.rank": [
                _candidate(41.0, fact_id="rank-1"),
                _candidate(12.0, fact_id="rank-2"),
            ]
        },
    )
    assert matched[0].status == EvaluationStatus.MATCHED
    assert err is None

    not_matched, _ = evaluate_requirements(
        [req],
        docs,
        {
            "gpa.rank": [
                _candidate(41.0, fact_id="rank-1"),
                _candidate(50.0, fact_id="rank-2"),
            ]
        },
    )
    assert not_matched[0].status == EvaluationStatus.NOT_MATCHED


def test_certificate_conditions_match_by_title_and_level() -> None:
    req = ExtractedRequirement(
        requirement_id="CERT-1",
        title="计算机二级证书",
        field_key="cert",
        obligation=ObligationType.OFFICIAL_REQUIRED,
        basis=[_cite()],
        rule_kind="any_of",
        rule_parameters={
            "paths": [
                {
                    "label": "计算机二级",
                    "checks": [
                        {
                            "fact": "cert",
                            "operator": "==",
                            "value": "二级",
                            "title": "计算机等级",
                        }
                    ],
                }
            ]
        },
        required_fact_keys=["cert"],
    )
    docs = _rank_doc()
    facts = {
        "cert": [
            _candidate("高中", title="教师资格证", fact_id="cert-1"),
            _candidate("二级", title="全国计算机等级考试", fact_id="cert-2"),
        ]
    }

    matched, err = evaluate_requirements([req], docs, facts)
    assert matched[0].status == EvaluationStatus.MATCHED
    assert err is None

    mismatched, _ = evaluate_requirements(
        [req],
        docs,
        {"cert": [_candidate("三级", title="全国计算机等级考试", fact_id="cert-2")]},
    )
    assert mismatched[0].status == EvaluationStatus.NOT_MATCHED

    wrong_title, _ = evaluate_requirements(
        [req],
        docs,
        {"cert": [_candidate("二级", title="教师资格证", fact_id="cert-1")]},
    )
    assert wrong_title[0].status == EvaluationStatus.NOT_MATCHED

    unnamed, _ = evaluate_requirements(
        [req], docs, {"cert": [_candidate("二级", fact_id="cert-legacy")]}
    )
    assert unnamed[0].status == EvaluationStatus.NEEDS_USER_REVIEW

    wrong_level, _ = evaluate_requirements(
        [req], docs, {"cert": [_candidate("三级", fact_id="cert-legacy")]}
    )
    assert wrong_level[0].status == EvaluationStatus.NOT_MATCHED


def test_experience_rule_checks_count_months_and_hours() -> None:
    req = ExtractedRequirement(
        requirement_id="EXP-1",
        title="科研经历",
        field_key="experience.research",
        obligation=ObligationType.OFFICIAL_REQUIRED,
        basis=[_cite()],
        rule_kind="experience",
        rule_parameters={"kind": "research", "min_count": 1, "min_months": 6},
        required_fact_keys=["experience.research"],
    )
    docs = _rank_doc()
    as_of = date(2026, 9, 9)

    missing, err = evaluate_requirements([req], docs, {}, as_of=as_of)
    assert missing[0].status == EvaluationStatus.MISSING_INFO
    assert missing[0].missing_fields == ["experience.research"]
    assert err is not None

    other_kind, other_kind_err = evaluate_requirements(
        [req], docs, {"experience": [_experience("exp-club", kind="club")]}, as_of=as_of
    )
    assert other_kind[0].status == EvaluationStatus.MISSING_INFO
    assert other_kind[0].missing_fields == ["experience.research"]
    assert other_kind_err is not None
    assert other_kind_err.code == AgentErrorCode.MISSING_PERSONAL_FACT

    invalid = _experience("exp-invalid")
    invalid["value"].pop("start_date")
    needs_review, _ = evaluate_requirements(
        [req], docs, {"experience": [invalid]}, as_of=as_of
    )
    assert needs_review[0].status == EvaluationStatus.NEEDS_USER_REVIEW
    assert "起止日期无效" in needs_review[0].reason

    matched, _ = evaluate_requirements(
        [req], docs, {"experience": [_experience("exp-1")]}, as_of=as_of
    )
    assert matched[0].status == EvaluationStatus.MATCHED

    too_short, _ = evaluate_requirements(
        [req],
        docs,
        {"experience": [_experience("exp-1", end_date="2026-04-01")]},
        as_of=as_of,
    )
    assert too_short[0].status == EvaluationStatus.NOT_MATCHED

    hours_req = ExtractedRequirement(
        requirement_id="EXP-2",
        title="志愿服务时数",
        field_key="experience.volunteer",
        obligation=ObligationType.OFFICIAL_REQUIRED,
        basis=[_cite()],
        rule_kind="experience",
        rule_parameters={"kind": "volunteer", "min_hours": 100},
        required_fact_keys=["experience.volunteer"],
    )
    hours_missing, _ = evaluate_requirements(
        [hours_req],
        docs,
        {"experience": [_experience("exp-2", kind="volunteer", hours=None)]},
        as_of=as_of,
    )
    assert hours_missing[0].status == EvaluationStatus.NEEDS_USER_REVIEW

    hours_matched, _ = evaluate_requirements(
        [hours_req],
        docs,
        {"experience": [_experience("exp-3", kind="volunteer", hours=120)]},
        as_of=as_of,
    )
    assert hours_matched[0].status == EvaluationStatus.MATCHED


def _letters_requirement(**parameters: object) -> ExtractedRequirement:
    return ExtractedRequirement(
        requirement_id="LETTERS-1",
        title="两封教授推荐信",
        field_key="letters",
        obligation=ObligationType.OFFICIAL_REQUIRED,
        basis=[_cite()],
        rule_kind="letters",
        rule_parameters={
            "min_distinct": 2,
            "accepted_ranks": ["教授", "副教授"],
            "checks": {"hand_signed": True, "unit_seal": True},
            "document_name": "推荐信",
            **parameters,
        },
        required_fact_keys=["letters"],
    )


def _letter(alias: str, **value: object) -> dict:
    base = {
        "alias": alias,
        "rank": "教授",
        "organization": "示例大学",
        "signed_date": "2026-09-01",
        "letter_present": True,
        "hand_signed": True,
        "unit_seal": True,
    }
    base.update(value)
    return _candidate(base, fact_id=f"letter-{alias}")


def test_letters_rule_counts_distinct_eligible_recommenders() -> None:
    req = _letters_requirement()
    docs = _rank_doc()

    matched, err = evaluate_requirements(
        [req],
        docs,
        {"letters": [_letter("张教授"), _letter("李教授")]},
    )
    assert matched[0].status == EvaluationStatus.MATCHED
    assert "2 份" in matched[0].reason
    assert err is None

    duplicate, _ = evaluate_requirements(
        [req],
        docs,
        {"letters": [_letter("张教授"), _letter("张教授", signed_date="2026-08-01")]},
    )
    assert duplicate[0].status == EvaluationStatus.MISSING_INFO
    assert duplicate[0].missing_fields == ["合规推荐信还缺1份"]


def test_letters_rule_marks_missing_qualification_records_for_review() -> None:
    req = _letters_requirement()
    docs = _rank_doc()

    missing_rank, _ = evaluate_requirements(
        [req],
        docs,
        {"letters": [_letter("张教授", rank=None), _letter("李教授")]},
    )
    assert missing_rank[0].status == EvaluationStatus.NEEDS_USER_REVIEW
    assert "缺少资格记录" in missing_rank[0].reason
    assert missing_rank[0].missing_fields == []

    unverified_seal, _ = evaluate_requirements(
        [req],
        docs,
        {
            "letters": [
                _letter("张教授", unit_seal=None),
                _letter("李教授"),
            ]
        },
    )
    assert unverified_seal[0].status == EvaluationStatus.NEEDS_USER_REVIEW
    assert "另有一份推荐信缺少资格记录" in unverified_seal[0].reason.replace("1", "一")

    unqualified_rank, _ = evaluate_requirements(
        [req],
        docs,
        {"letters": [_letter("张教授", rank="讲师"), _letter("李教授")]},
    )
    assert unqualified_rank[0].status == EvaluationStatus.MISSING_INFO


def test_letters_rule_ignores_candidates_without_recommender() -> None:
    req = _letters_requirement(min_distinct=1, checks={})
    docs = _rank_doc()

    result, _ = evaluate_requirements(
        [req],
        docs,
        {"letters": [_letter(""), _letter("张教授")]},
    )
    assert result[0].status == EvaluationStatus.MATCHED


def test_merge_model_source_gaps_filters_unambiguous_clauses() -> None:
    def _req(
        req_id: str, locator: str, *, is_ambiguous: bool = False
    ) -> ExtractedRequirement:
        return ExtractedRequirement(
            requirement_id=req_id,
            title=f"要求 {req_id}",
            field_key="gpa.rank",
            obligation=ObligationType.OFFICIAL_REQUIRED,
            basis=[SourceCitation(source_version_id="src-v1", locator=locator)],
            is_ambiguous=is_ambiguous,
        )

    def _ev(req_id: str, status: EvaluationStatus) -> RequirementEvaluation:
        return RequirementEvaluation(
            requirement_id=req_id,
            title=f"要求 {req_id}",
            status=status,
            reason="测试评估",
        )

    reqs = [
        _req("req-rank-missing", "第73段，字符[0:72]"),
        _req("req-rank-fail", "第74段"),
        _req("req-english-ok", "第75段"),
        _req("req-basic-ambig", "第70段", is_ambiguous=True),
        _req("req-det-review", "第76段", is_ambiguous=False),
    ]
    evals = [
        _ev("req-rank-missing", EvaluationStatus.MISSING_INFO),
        _ev("req-rank-fail", EvaluationStatus.NOT_MATCHED),
        _ev("req-english-ok", EvaluationStatus.MATCHED),
        _ev("req-basic-ambig", EvaluationStatus.NEEDS_USER_REVIEW),
        _ev("req-det-review", EvaluationStatus.NEEDS_USER_REVIEW),
    ]
    model_gaps = [
        SourceGap(
            gap_type="missing_personal_fact",
            description="个人事实缺失",
            source_version_id="src-v1",
            related_requirement_ids=["req-rank-missing"],
        ),
        SourceGap(
            gap_type="ambiguous_clause",
            description="第73段排名条款需确认",
            source_version_id="src-v1",
            locator="第73段，字符[0:72]",
            related_requirement_ids=["req-rank-missing"],
        ),
        SourceGap(
            gap_type="ambiguous_clause",
            description="跨确定性条款的多余歧义提示",
            source_version_id="src-v1",
            related_requirement_ids=["req-rank-fail", "req-english-ok"],
        ),
        SourceGap(
            gap_type="ambiguous_clause",
            description="混合绑定歧义条款",
            source_version_id="src-v1",
            related_requirement_ids=["req-rank-missing", "req-basic-ambig"],
        ),
        SourceGap(
            gap_type="ambiguous_clause",
            description="自查为待核对时的条款提示",
            source_version_id="src-v1",
            related_requirement_ids=["req-det-review"],
        ),
        SourceGap(
            gap_type="ambiguous_clause",
            description="同段国家级竞赛破格例外尚未说明认定口径",
            source_version_id="src-v1",
            locator=" 第73段，字符[0:72] ",
        ),
        SourceGap(
            gap_type="ambiguous_clause",
            description="req-rank-missing 的补考重修口径需确认",
            source_version_id="src-v1",
            locator="第73段，字符[0:72]",
        ),
        SourceGap(
            gap_type="ambiguous_clause",
            description="仅按定位绑定歧义条款",
            source_version_id="src-v1",
            locator="第70段",
        ),
        SourceGap(
            gap_type="ambiguous_clause",
            description="未匹配任何抽取要求的定位歧义",
            source_version_id="src-v1",
            locator="第99段",
        ),
        SourceGap(
            gap_type="ambiguous_clause",
            description="req-rank-missing 的计算口径供复核",
        ),
        SourceGap(
            gap_type="ambiguous_clause",
            description="req-basic-ambig 对应条款需确认",
        ),
        SourceGap(
            gap_type="missing_attachment",
            description="缺少排名证明模板",
            source_version_id="src-v1",
            related_requirement_ids=["req-rank-missing"],
        ),
        SourceGap(
            gap_type="missing_basis",
            description="缺少补考重修细则",
            source_version_id="src-v1",
            related_requirement_ids=["req-rank-missing"],
        ),
    ]

    merged = merge_model_source_gaps(
        [], model_gaps, requirements=reqs, evaluations=evals
    )
    assert [gap.description for gap in merged] == [
        "混合绑定歧义条款",
        "自查为待核对时的条款提示",
        "同段国家级竞赛破格例外尚未说明认定口径",
        "仅按定位绑定歧义条款",
        "未匹配任何抽取要求的定位歧义",
        "req-basic-ambig 对应条款需确认",
        "缺少排名证明模板",
        "缺少补考重修细则",
    ]
    assert merged[0].related_requirement_ids == ["req-basic-ambig"]
