"""End-to-end tests for user-level personal fact persistence."""

from __future__ import annotations

import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from threading import Event
from time import monotonic, sleep
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.agent import (
    CandidatePlan,
    CandidateTask,
    EvaluationStatus,
    ExtractedRequirement,
    ObligationType,
    SourceCitation,
    SourceDocument,
    build_candidate_plan_create_payload,
    evaluate_requirements,
)
from backend.agent.backend_bridge import SqlWorkspaceBackend
from backend.agent.gateway import GatewayError, ToolGateway
from backend.agent.schemas import AgentErrorCode, FactAccessMode, RuleKind
from backend.basis import canonical_json, compute_basis_version
from backend.errors import ApiError
from backend.security import hash_password
from backend.services.auth import SESSION_COOKIE_NAME, authenticate_session
from backend.services.common import transaction
from backend.services.facts import (
    agent_fact_values,
    assert_fact_versions,
    expected_fact_entries,
    fact_catalog,
)

FX_URL = "https://example.edu/admission/notice"
FX_TEXT = "申请条件：成绩排名位于专业前 10%。"
FOREIGN_USER_ID = uuid4()
FOREIGN_WORKSPACE_ID = uuid4()
FOREIGN_EMAIL = "foreign@example.com"


def test_first_fact_is_created_as_version_one(client: TestClient) -> None:
    response = _create_fact(
        client,
        category="academic",
        fact_key="gpa.rank",
        value={"position": 5, "cohort_size": 120},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    fact = body["fact"]
    assert body["created"] is True
    assert fact["category"] == "academic"
    assert fact["fact_key"] == "gpa.rank"
    assert fact["version_no"] == 1
    assert fact["status"] == "active"
    assert fact["version_status"] == "confirmed"
    assert fact["value"] == {
        "position": 5,
        "cohort_size": 120,
        "percentile": 4.1667,
    }
    assert fact["value_text"] == "5/120"
    assert fact["trust_level"] == "self"
    assert fact["confirmed_at"] == "2026-09-09T09:00:00+00:00"
    assert fact["superseded_at"] is None
    assert body["affected_plans"] == []
    assert body["affected_matters"] == []


def test_single_value_category_rejects_a_second_active_instance(
    client: TestClient,
) -> None:
    first = _create_fact(
        client,
        category="academic",
        fact_key="gpa.rank",
        value={"position": 5, "cohort_size": 120},
    )
    assert first.status_code == 201, first.text

    duplicate = _create_fact(
        client,
        category="academic",
        fact_key="gpa.rank",
        value={"position": 8, "cohort_size": 120},
    )
    assert duplicate.status_code == 409, duplicate.text
    assert duplicate.json()["error"]["code"] == "fact_key_occupied"

    second_key = _create_fact(
        client,
        category="academic",
        fact_key="gpa.score",
        value={"value": 3.8},
    )
    assert second_key.status_code == 201, second_key.text


def test_academic_facts_drive_self_check_and_candidate_versions(
    client: TestClient, admin: psycopg.Connection
) -> None:
    count_key = "makeup_or_repeat_courses"
    credits_key = "non_graduation_year_credits_completed"
    matter_id = _create_matter(client)

    def new_plan() -> str:
        response = client.post(
            f"/api/v1/matters/{matter_id}/candidate-plans",
            json={
                "items": [{"client_item_id": "academic", "title": "核对学业条件"}],
                "referenced_fact_keys": [count_key, credits_key],
            },
        )
        assert response.status_code == 201, response.text
        return response.json()["plan"]["id"]

    source = SourceDocument(
        source_version_id="academic-notice",
        title="申请资格",
        publisher="教务处",
        content="补考或重修合计不得超过一门，且已修完除毕业年级外的应修学分。",
    )
    requirement = ExtractedRequirement(
        requirement_id="academic",
        title="学业条件",
        obligation=ObligationType.OFFICIAL_REQUIRED,
        basis=[
            SourceCitation(source_version_id=source.source_version_id, locator="资格")
        ],
        rule_kind="any_of",
        rule_parameters={
            "paths": [
                {
                    "label": "学业条件",
                    "checks": [
                        {"fact": count_key, "operator": "<=", "value": 1},
                        {"fact": credits_key, "operator": "==", "value": True},
                    ],
                }
            ]
        },
    )
    app = client.app
    assert isinstance(app, FastAPI)
    with app.state.session_factory() as session:
        user = authenticate_session(
            session, client.cookies[SESSION_COOKIE_NAME], now=app.state.clock.now()
        )
    assert user is not None

    def evaluate():
        with app.state.session_factory() as session, transaction(session, user):
            facts = agent_fact_values(session, user.user_id, [count_key, credits_key])
        return evaluate_requirements(
            [requirement], {source.source_version_id: source}, facts
        )[0][0]

    missing_plan = new_plan()
    count = _create_fact(
        client, category="academic", fact_key=count_key, value={"count": 0}
    )
    assert count.status_code == 201, count.text
    assert count.json()["fact"]["value_text"] == "补考／重修 0 门"
    assert [row["plan_id"] for row in count.json()["affected_plans"]] == [missing_plan]
    missing = evaluate()
    assert missing.status == EvaluationStatus.MISSING_INFO
    assert missing.missing_fields == [credits_key]

    count_plan = new_plan()
    credits = _create_fact(
        client, category="academic", fact_key=credits_key, value={"value": False}
    )
    assert credits.status_code == 201, credits.text
    credit_fact = credits.json()["fact"]
    assert credit_fact["value"] == {"value": False}
    assert credit_fact["value_text"] == "否"
    assert count_plan in {row["plan_id"] for row in credits.json()["affected_plans"]}
    assert evaluate().status == EvaluationStatus.NOT_MATCHED

    confirmed_plan = new_plan()
    assert {
        entry["fact_key"]: entry["fact_id"]
        for entry in _plan_basis(admin, confirmed_plan)["confirmed_facts"]
    } == {
        count_key: count.json()["fact"]["fact_id"],
        credits_key: credit_fact["fact_id"],
    }
    updated = _update_fact(
        client,
        credit_fact["fact_id"],
        category="academic",
        fact_key=credits_key,
        value={"value": True},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["fact"]["version_no"] == 2
    assert updated.json()["fact"]["value_text"] == "是"
    assert confirmed_plan in {
        row["plan_id"] for row in updated.json()["affected_plans"]
    }
    assert evaluate().status == EvaluationStatus.MATCHED
    details = client.get(f"/api/v1/candidate-plans/{confirmed_plan}")
    assert details.status_code == 200, details.text
    assert [
        (fact["fact_key"], fact["change"])
        for fact in details.json()["plan"]["stale_facts"]
    ] == [(credits_key, "version_changed")]
    with app.state.session_factory() as session, transaction(session, user):
        catalog = fact_catalog(session, user.user_id)
    assert {item["fact_key"]: item["value_type"] for item in catalog} == {
        count_key: "number",
        credits_key: "boolean",
    }


@pytest.mark.parametrize(
    ("category", "key", "value", "code"),
    [
        ("academic", "makeup_courses", {"count": 1}, "unsupported_fact_key"),
        ("other", "repeat_courses", {"value": 1}, "unsupported_fact_key"),
        ("academic", "makeup_or_repeat_courses", {"count": -1}, "invalid_fact_value"),
        ("academic", "makeup_or_repeat_courses", {"count": True}, "invalid_fact_value"),
        (
            "academic",
            "non_graduation_year_credits_completed",
            {"value": 1},
            "invalid_fact_value",
        ),
        (
            "academic",
            "non_graduation_year_credits_completed",
            {"value": None},
            "invalid_fact_value",
        ),
        (
            "other",
            "non_graduation_year_credits_completed",
            {"value": True},
            "unsupported_fact_key",
        ),
    ],
)
def test_academic_fact_writes_validate_keys_and_values(
    client: TestClient, category: str, key: str, value: dict[str, Any], code: str
) -> None:
    response = _create_fact(client, category=category, fact_key=key, value=value)
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == code


def test_political_status_uses_standard_codes_as_a_single_value(
    client: TestClient,
) -> None:
    created = _create_fact(
        client,
        category="basic",
        fact_key="political_status",
        value={"code": "01"},
    )
    assert created.status_code == 201, created.text
    fact = created.json()["fact"]
    assert fact["category"] == "basic"
    assert fact["fact_key"] == "political_status"
    assert fact["value"] == {"code": "01"}
    assert fact["value_text"] == "中共党员"
    assert fact["title"] is None

    duplicate = _create_fact(
        client,
        category="basic",
        fact_key="political_status",
        value={"code": "13"},
    )
    assert duplicate.status_code == 409, duplicate.text
    assert duplicate.json()["error"]["code"] == "fact_key_occupied"

    invalid = _create_fact(
        client,
        category="basic",
        fact_key="political_status",
        value={"code": "14"},
    )
    assert invalid.status_code == 422, invalid.text
    assert invalid.json()["error"]["code"] == "invalid_fact_value"
    assert (
        invalid.json()["error"]["details"]["issues"][0]["code"]
        == "invalid_political_status"
    )

    updated = _update_fact(
        client,
        fact["fact_id"],
        category="basic",
        fact_key="political_status",
        value={"code": "02"},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["fact"]["version_no"] == 2
    assert updated.json()["fact"]["value_text"] == "中共预备党员"


def test_basic_info_uses_fixed_single_value_keys(client: TestClient) -> None:
    cases = [
        ("name", {"value": "  张三  "}, {"value": "张三"}, "张三"),
        ("gender", {"code": "male"}, {"code": "male"}, "男"),
        ("birth_date", {"date": "2000-05-12"}, {"date": "2000-05-12"}, "2000-05-12"),
        ("school", {"value": " 福州大学 "}, {"value": "福州大学"}, "福州大学"),
        (
            "major",
            {"value": " 计算机科学与技术 "},
            {"value": "计算机科学与技术"},
            "计算机科学与技术",
        ),
        ("enrollment_year", {"year": 2022}, {"year": 2022}, "2022 年"),
        ("graduation_year", {"year": 2026}, {"year": 2026}, "2026 年"),
    ]
    for key, value, normalized, value_text in cases:
        response = _create_fact(
            client,
            category="basic",
            fact_key=key,
            value=value,
        )
        assert response.status_code == 201, response.text
        fact = response.json()["fact"]
        assert fact["category"] == "basic"
        assert fact["fact_key"] == key
        assert fact["value"] == normalized
        assert fact["value_text"] == value_text
        assert fact["title"] is None
        assert fact["version_no"] == 1

    duplicate = _create_fact(
        client,
        category="basic",
        fact_key="name",
        value={"value": "李四"},
    )
    assert duplicate.status_code == 409, duplicate.text


def test_basic_info_rejects_invalid_values(client: TestClient, clock) -> None:
    tomorrow = (
        clock.now().astimezone(ZoneInfo("Asia/Shanghai")).date() + timedelta(days=1)
    ).isoformat()
    cases = [
        ("name", {"value": "   "}, "value.value", "invalid_text"),
        ("gender", {"code": "unknown"}, "value.code", "invalid_gender"),
        ("birth_date", {"date": "2000/05/12"}, "value.date", "invalid_date"),
        ("birth_date", {"date": tomorrow}, "value.date", "date_out_of_range"),
        ("enrollment_year", {"year": 1899}, "value.year", "year_out_of_range"),
        ("graduation_year", {"year": 2101}, "value.year", "year_out_of_range"),
    ]
    for key, value, path, code in cases:
        response = _create_fact(
            client,
            category="basic",
            fact_key=key,
            value=value,
        )
        assert response.status_code == 422, response.text
        error = response.json()["error"]
        assert error["code"] == "invalid_fact_value"
        issue = error["details"]["issues"][0]
        assert issue["path"] == path
        assert issue["code"] == code

    removed = _create_fact(
        client,
        category="political",
        fact_key="political_status",
        value={"code": "01"},
    )
    assert removed.status_code == 422, removed.text
    assert removed.json()["error"]["code"] == "unsupported_fact_category"


def test_birth_date_uses_the_business_date_on_create_and_update(
    client: TestClient, clock
) -> None:
    clock.value = datetime(2026, 9, 9, 16, 30, tzinfo=UTC)
    saved = _create_fact(
        client, category="basic", fact_key="birth_date", value={"date": "2026-09-10"}
    )
    assert saved.status_code == 201, saved.text
    rejected = _update_fact(
        client,
        saved.json()["fact"]["fact_id"],
        category="basic",
        fact_key="birth_date",
        value={"date": "2026-09-11"},
    )
    assert rejected.status_code == 422, rejected.text
    assert (
        rejected.json()["error"]["details"]["issues"][0]["code"] == "date_out_of_range"
    )


@pytest.mark.parametrize("field", ["organization", "role", "description", "outcome"])
def test_experience_rejects_non_text_optional_fields(
    client: TestClient, field: str
) -> None:
    rejected = _create_fact(
        client,
        category="experience",
        fact_key="experience",
        title="科研项目",
        value={
            "kind": "research",
            "start_date": "2026-01-01",
            "ongoing": True,
            field: 12345,
        },
    )
    assert rejected.status_code == 422, rejected.text
    error = rejected.json()["error"]
    assert error["code"] == "invalid_fact_value"
    issue = error["details"]["issues"][0]
    assert (issue["path"], issue["code"]) == (f"value.{field}", "invalid_text")
    assert client.get("/api/v1/facts").json()["facts"] == []


def test_update_creates_a_new_version_and_keeps_history(client: TestClient) -> None:
    created = _create_fact(
        client,
        category="academic",
        fact_key="gpa.rank",
        value={"position": 5, "cohort_size": 120},
    )
    assert created.status_code == 201, created.text
    fact = created.json()["fact"]
    fact_id = fact["fact_id"]

    replay = _update_fact(
        client,
        fact_id,
        category="academic",
        fact_key="gpa.rank",
        value={"position": 5, "cohort_size": 120},
    )
    assert replay.status_code == 200, replay.text
    assert replay.json()["created"] is False
    assert replay.json()["fact"]["version_no"] == 1

    updated = _update_fact(
        client,
        fact_id,
        category="academic",
        fact_key="gpa.rank",
        value={"position": 8, "cohort_size": 120},
    )
    assert updated.status_code == 200, updated.text
    new_fact = updated.json()["fact"]
    assert updated.json()["created"] is True
    assert new_fact["fact_id"] == fact_id
    assert new_fact["version_no"] == 2
    assert new_fact["value_text"] == "8/120"

    detail = client.get(_fact_url(fact_id)).json()
    assert detail["fact"]["version_no"] == 2
    versions = detail["versions"]
    assert [item["version_no"] for item in versions] == [2, 1]
    assert versions[0]["version_status"] == "confirmed"
    assert versions[1]["version_status"] == "superseded"
    assert versions[1]["superseded_at"] == "2026-09-09T09:00:00+00:00"


def test_title_change_updates_the_instance_and_creates_one_version(
    client: TestClient,
) -> None:
    created = _create_fact(
        client,
        category="certificate",
        fact_key="cert",
        title="计算机等级考试",
        value={"level": "二级"},
    )
    assert created.status_code == 201, created.text
    fact = created.json()["fact"]
    data = {"level": "二级"}
    updated = _update_fact(
        client,
        fact["fact_id"],
        category="certificate",
        fact_key="cert",
        title=" 全国计算机等级考试 ",
        value=data,
    )
    assert updated.status_code == 200, updated.text
    current = updated.json()["fact"]
    assert updated.json()["created"] is True
    assert current["title"] == "全国计算机等级考试"
    assert current["version_no"] == 2
    assert current["value_hash"] != fact["value_hash"]

    replay = _update_fact(
        client,
        fact["fact_id"],
        category="certificate",
        fact_key="cert",
        title=current["title"],
        value=data,
    )
    assert replay.status_code == 200, replay.text
    assert replay.json()["created"] is False
    assert replay.json()["fact"] == current
    detail = client.get(_fact_url(fact["fact_id"])).json()
    assert detail["instance"]["title"] == current["title"]
    assert detail["fact"] == current
    assert [version["version_no"] for version in detail["versions"]] == [2, 1]


def test_unchanged_migrated_fact_keeps_its_version_and_plan_basis(
    client: TestClient, admin: psycopg.Connection
) -> None:
    created = _create_fact(
        client,
        category="academic",
        fact_key="gpa.rank",
        value={"percentile": 5},
    )
    assert created.status_code == 201, created.text
    fact = created.json()["fact"]
    legacy_hash = sha256(
        canonical_json(
            {
                "fact_type": "gpa.rank",
                "scope": "2027 届本科",
                "valid_from": "2026-09-01",
                "value_json": fact["value"],
                "value_text": fact["value_text"],
            }
        ).encode("utf-8")
    ).hexdigest()
    admin.execute(
        "UPDATE core.fact_version SET value_hash = %s WHERE id = %s",
        (legacy_hash, fact["version_id"]),
    )
    plan_id = _create_plan_for_matter(client, _create_matter(client))

    replay = _update_fact(
        client,
        fact["fact_id"],
        category="academic",
        fact_key="gpa.rank",
        value={"percentile": 5.0},
    )
    assert replay.status_code == 200, replay.text
    body = replay.json()
    assert body["created"] is False
    assert body["fact"]["version_id"] == fact["version_id"]
    assert body["fact"]["value_hash"] == legacy_hash
    assert body["affected_plans"] == []
    assert (
        client.get(f"/api/v1/candidate-plans/{plan_id}").json()["plan"]["basis_status"]
        == "current"
    )


def test_custom_fact_boolean_and_number_have_distinct_versions(
    client: TestClient,
) -> None:
    created = _create_fact(
        client, category="other", fact_key="paper_transcript", value={"value": True}
    )
    assert created.status_code == 201, created.text
    updated = _update_fact(
        client,
        created.json()["fact"]["fact_id"],
        category="other",
        fact_key="paper_transcript",
        value={"value": 1},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["created"] is True
    assert updated.json()["fact"]["version_no"] == 2
    assert type(updated.json()["fact"]["value"]["value"]) is int


def test_multi_instance_categories_store_several_records(client: TestClient) -> None:
    cert_a = _create_fact(
        client,
        category="certificate",
        fact_key="cert",
        title="计算机等级考试",
        value={"level": "二级"},
    )
    assert cert_a.status_code == 201, cert_a.text
    cert_b = _create_fact(
        client,
        category="certificate",
        fact_key="cert",
        title="教师资格证",
        value={"level": "高中"},
    )
    assert cert_b.status_code == 201, cert_b.text
    assert cert_a.json()["fact"]["fact_id"] != cert_b.json()["fact"]["fact_id"]

    language = _create_fact(
        client,
        category="language",
        fact_key="cet6",
        value={"score": 580},
    )
    assert language.status_code == 201, language.text
    assert language.json()["fact"]["value_text"] == "CET-6 580"

    listed = client.get("/api/v1/facts?category=certificate").json()["facts"]
    assert len(listed) == 2
    assert {item["title"] for item in listed} == {"计算机等级考试", "教师资格证"}

    app = client.app
    assert isinstance(app, FastAPI)
    with app.state.session_factory() as session:
        user = authenticate_session(
            session, client.cookies[SESSION_COOKIE_NAME], now=app.state.clock.now()
        )
    assert user is not None
    with app.state.session_factory() as session, transaction(session, user):
        catalog = fact_catalog(session, user.user_id)
        values = agent_fact_values(session, user.user_id, ["cert"])
    assert [item["title"] for item in catalog if item["fact_key"] == "cert"] == [None]
    assert {item["title"] for item in values["cert"]} == {
        "计算机等级考试",
        "教师资格证",
    }

    missing_title = _create_fact(
        client,
        category="certificate",
        fact_key="cert",
        value={"level": "二级"},
    )
    assert missing_title.status_code == 422, missing_title.text
    assert missing_title.json()["error"]["code"] == "invalid_fact_title"


def test_fact_values_and_keys_are_validated(client: TestClient) -> None:
    unknown_category = _create_fact(
        client,
        category="unknown",
        fact_key="gpa.rank",
        value={"position": 1, "cohort_size": 10},
    )
    assert unknown_category.status_code == 422
    assert unknown_category.json()["error"]["code"] == "unsupported_fact_category"

    unknown_key = _create_fact(
        client,
        category="academic",
        fact_key="gre.score",
        value={"value": 320},
    )
    assert unknown_key.status_code == 422
    assert unknown_key.json()["error"]["code"] == "unsupported_fact_key"

    custom_language = _create_fact(
        client,
        category="language",
        fact_key="duolingo",
        value={"test_name": "Duolingo English Test", "score": 125, "max_score": 160},
    )
    assert custom_language.status_code == 422
    assert custom_language.json()["error"]["code"] == "unsupported_fact_key"

    bad_rank = _create_fact(
        client,
        category="academic",
        fact_key="gpa.rank",
        value={"position": 130, "cohort_size": 120},
    )
    assert bad_rank.status_code == 422
    assert bad_rank.json()["error"]["code"] == "invalid_fact_value"
    assert (
        bad_rank.json()["error"]["details"]["issues"][0]["code"]
        == "greater_than_cohort"
    )

    assert client.get("/api/v1/facts").json()["facts"] == []


def test_revoke_removes_fact_and_allows_a_new_instance(client: TestClient) -> None:
    created = _create_fact(
        client,
        category="academic",
        fact_key="gpa.rank",
        value={"position": 5, "cohort_size": 120},
    )
    fact_id = created.json()["fact"]["fact_id"]

    revoked = client.delete(_fact_url(fact_id))
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["fact"]["status"] == "revoked"
    assert client.get("/api/v1/facts").json()["facts"] == []

    rejected = _update_fact(
        client,
        fact_id,
        category="academic",
        fact_key="gpa.rank",
        value={"position": 6, "cohort_size": 120},
    )
    assert rejected.status_code == 409
    assert rejected.json()["error"]["code"] == "fact_revoked"

    recreated = _create_fact(
        client,
        category="academic",
        fact_key="gpa.rank",
        value={"position": 6, "cohort_size": 120},
    )
    assert recreated.status_code == 201, recreated.text
    assert recreated.json()["fact"]["fact_id"] != fact_id


def test_facts_are_scoped_to_the_owner(
    client: TestClient,
    admin: psycopg.Connection,
    login,
) -> None:
    foreign_password = secrets.token_urlsafe(16)
    admin.execute(
        "INSERT INTO core.app_user"
        " (id, email, display_name, password_hash, account_type, status)"
        " VALUES (%s, %s, '外部用户', %s, 'applicant', 'active')",
        (FOREIGN_USER_ID, FOREIGN_EMAIL, hash_password(foreign_password)),
    )
    admin.execute(
        "INSERT INTO core.workspace (id, owner_id) VALUES (%s, %s)",
        (FOREIGN_WORKSPACE_ID, FOREIGN_USER_ID),
    )

    created = _create_fact(
        client,
        category="academic",
        fact_key="gpa.rank",
        value={"position": 5, "cohort_size": 120},
    )
    assert created.status_code == 201, created.text

    login(client, email=FOREIGN_EMAIL, password=foreign_password)
    assert client.get("/api/v1/facts").json()["facts"] == []
    foreign_detail = client.get(_fact_url(created.json()["fact"]["fact_id"]))
    assert foreign_detail.status_code == 404


def test_fact_changes_mark_pending_plans_across_matters_stale(
    client: TestClient, admin: psycopg.Connection
) -> None:
    matter_a = _create_matter(client)
    matter_b = _create_matter(client)
    created = _create_fact(
        client,
        category="academic",
        fact_key="gpa.rank",
        value={"position": 5, "cohort_size": 120},
    )
    assert created.status_code == 201, created.text
    fact = created.json()["fact"]
    fact_id = fact["fact_id"]

    plan_a = _create_plan_for_matter(client, matter_a)
    plan_b = _create_plan_for_matter(client, matter_b)
    assert _plan_basis(admin, plan_b)["confirmed_facts"] == [
        {
            "fact_key": "gpa.rank",
            "fact_id": fact_id,
            "version_no": 1,
            "value_hash": fact["value_hash"],
        }
    ]

    updated = _update_fact(
        client,
        fact_id,
        category="academic",
        fact_key="gpa.rank",
        value={"position": 8, "cohort_size": 120},
    )
    assert updated.status_code == 200, updated.text
    affected_ids = {item["plan_id"] for item in updated.json()["affected_plans"]}
    assert affected_ids == {plan_a, plan_b}
    affected_matter_ids = {
        item["matter_id"] for item in updated.json()["affected_matters"]
    }
    assert affected_matter_ids == {matter_a, matter_b}

    for plan_id in (plan_a, plan_b):
        plan = client.get(f"/api/v1/candidate-plans/{plan_id}").json()["plan"]
        assert plan["basis_status"] == "stale"
        assert [item["fact_key"] for item in plan["stale_facts"]] == ["gpa.rank"]
        assert plan["stale_facts"][0]["change"] == "version_changed"

    confirmed = client.post(
        f"/api/v1/candidate-plans/{plan_a}/confirm",
        headers={"Idempotency-Key": "f0000000-0000-4000-8000-000000000009"},
    )
    assert confirmed.status_code == 409, confirmed.text
    error = confirmed.json()["error"]
    assert error["code"] == "basis_changed"
    assert [item["fact_key"] for item in error["details"]["stale_facts"]] == [
        "gpa.rank"
    ]


def test_legacy_pending_plan_with_missing_fact_reports_added_version(
    client: TestClient, admin: psycopg.Connection
) -> None:
    plan_id = _create_plan_for_matter(client, _create_matter(client))
    admin.execute(
        """
        UPDATE core.candidate_plan
        SET basis_input = jsonb_set(basis_input, '{confirmed_facts}', %s::jsonb)
        WHERE id = %s
        """,
        ('[{"fact_type":"gpa.rank","fact_id":null,"version_no":null}]', plan_id),
    )
    before = client.get(f"/api/v1/candidate-plans/{plan_id}")
    assert before.status_code == 200, before.text
    assert before.json()["plan"]["basis_status"] == "current"

    created = _create_fact(
        client,
        category="academic",
        fact_key="gpa.rank",
        value={"position": 5, "cohort_size": 120},
    )
    assert created.status_code == 201, created.text
    fact_id = created.json()["fact"]["fact_id"]
    after = client.get(f"/api/v1/candidate-plans/{plan_id}")
    assert after.status_code == 200, after.text
    plan = after.json()["plan"]
    assert plan["basis_status"] == "stale"
    assert [(item["fact_id"], item["change"]) for item in plan["stale_facts"]] == [
        (fact_id, "added")
    ]


def test_plan_recheck_accepts_an_unchanged_absent_fact_dependency(
    client: TestClient, admin: psycopg.Connection
) -> None:
    for record_absence in (True, False):
        plan_id = _create_plan_for_matter(client, _create_matter(client))
        basis = _plan_basis(admin, plan_id)
        assert basis["confirmed_facts"] == [
            {
                "fact_key": "gpa.rank",
                "fact_id": None,
                "version_no": None,
                "value_hash": None,
            }
        ]
        if not record_absence:
            basis["confirmed_facts"] = []
            admin.execute(
                "UPDATE core.candidate_plan SET basis_input = %s::jsonb, basis_version = %s"
                " WHERE id = %s",
                (canonical_json(basis), compute_basis_version(basis), plan_id),
            )
        confirmed = client.post(
            f"/api/v1/candidate-plans/{plan_id}/confirm",
            headers={"Idempotency-Key": str(uuid4())},
        )
        assert confirmed.status_code == 200, confirmed.text
        assert confirmed.json()["status"] == "confirmed"


def test_alternate_language_route_stales_when_its_first_score_is_added(
    client: TestClient, admin: psycopg.Connection
) -> None:
    matter_id = _create_matter(client)
    text = "全国六级425分以上或四级480分以上。"
    cet6_response = _create_fact(
        client, category="language", fact_key="cet6", value={"score": 450}
    )
    assert cet6_response.status_code == 201, cet6_response.text
    cet6 = cet6_response.json()["fact"]
    source = client.post(
        f"/api/v1/matters/{matter_id}/sources",
        json={
            "url": FX_URL,
            "publisher": "福州大学",
            "title": "推免通知",
            "scope_year": 2027,
            "content": text,
        },
    )
    assert source.status_code == 201, source.text
    source_body = source.json()
    snap_id = source_body["snapshot"]["id"]
    src_id = source_body["source"]["id"]
    citation = SourceCitation(
        source_version_id=snap_id,
        source_id=src_id,
        snapshot_id=snap_id,
        locator_kind="text_span",
        locator="英语成绩",
        excerpt=text,
    )
    doc = SourceDocument(
        source_version_id=snap_id,
        source_id=src_id,
        snapshot_id=snap_id,
        title="推免通知",
        publisher="福州大学",
        content=text,
    )
    requirement = ExtractedRequirement(
        requirement_id="REQ-ENG",
        title="英语成绩要求",
        obligation=ObligationType.OFFICIAL_REQUIRED,
        basis=[citation],
        field_key="english.proficiency",
        rule_kind="any_minimum",
        rule_parameters={"minimum": {"cet4": 480, "cet6": 425}, "operator": ">="},
    )
    payload = build_candidate_plan_create_payload(
        CandidatePlan(
            candidate_id="foreign-language-candidate",
            workspace_version=1,
            candidate_version=1,
            input_snapshot_id=snap_id,
            tasks=[
                CandidateTask(
                    task_id="T-01",
                    title="核对英语成绩",
                    basis=[citation],
                    obligation=ObligationType.OFFICIAL_REQUIRED,
                    evidence_required="成绩单",
                )
            ],
        ),
        {snap_id: doc},
        requirements=[requirement],
        timezone=ZoneInfo("Asia/Shanghai"),
    )
    assert payload["referenced_fact_keys"] == ["cet4", "cet6"]
    response = client.post(f"/api/v1/matters/{matter_id}/candidate-plans", json=payload)
    assert response.status_code == 201, response.text
    plan = response.json()["plan"]
    assert plan["basis_status"] == "current"
    plan_id = plan["id"]
    assert _plan_basis(admin, plan_id)["confirmed_facts"] == [
        {"fact_key": "cet4", "fact_id": None, "version_no": None, "value_hash": None},
        {
            "fact_key": "cet6",
            "fact_id": cet6["fact_id"],
            "version_no": 1,
            "value_hash": cet6["value_hash"],
        },
    ]

    created = _create_fact(
        client, category="language", fact_key="cet4", value={"score": 510}
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert [
        (item["plan_id"], item["changed_fact_keys"]) for item in body["affected_plans"]
    ] == [(plan_id, ["cet4"])]
    stale_facts = [
        {
            "fact_key": "cet4",
            "fact_id": body["fact"]["fact_id"],
            "title": None,
            "change": "added",
            "stored_version_no": None,
            "current_version_no": 1,
            "current_fact_id": body["fact"]["fact_id"],
        }
    ]
    detail = client.get(f"/api/v1/candidate-plans/{plan_id}").json()["plan"]
    assert detail["basis_status"] == "stale"
    assert detail["stale_facts"] == stale_facts
    listed = client.get(f"/api/v1/matters/{matter_id}/candidate-plans").json()["plans"]
    assert listed[0]["basis_status"] == "stale"
    assert listed[0]["stale_facts"] == stale_facts
    confirmed = client.post(
        f"/api/v1/candidate-plans/{plan_id}/confirm",
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert confirmed.status_code == 409, confirmed.text
    error = confirmed.json()["error"]
    assert error["code"] == "basis_changed"
    assert error["details"]["stale_facts"] == stale_facts


def test_snapshot_detects_first_fact_created_during_run(client: TestClient) -> None:
    app = client.app
    assert isinstance(app, FastAPI)
    token = client.cookies[SESSION_COOKIE_NAME]
    with app.state.session_factory() as session:
        user = authenticate_session(session, token, now=app.state.clock.now())
    assert user is not None
    with app.state.session_factory() as session, transaction(session, user):
        snapshot = expected_fact_entries(session, user.user_id)
    assert snapshot == []

    created = _create_fact(
        client,
        category="academic",
        fact_key="gpa.rank",
        value={"position": 5, "cohort_size": 120},
    )
    assert created.status_code == 201, created.text
    with (
        app.state.session_factory() as session,
        transaction(session, user),
        pytest.raises(ApiError) as error,
    ):
        assert_fact_versions(session, user.user_id, snapshot)
    assert error.value.code == "version_conflict"
    assert error.value.details["stale_facts"][0]["change"] == "added"


@pytest.mark.parametrize(
    ("change", "expected_error"),
    [
        ("revoke_access", AgentErrorCode.FACT_ACCESS_REQUIRED_OR_REVOKED),
        ("update_fact", AgentErrorCode.VERSION_CONFLICT),
        ("revoke_fact", AgentErrorCode.VERSION_CONFLICT),
    ],
)
def test_outbound_fact_guard_serializes_writes_and_checks_the_next_call(
    client: TestClient,
    admin: psycopg.Connection,
    change: str,
    expected_error: AgentErrorCode,
) -> None:
    matter_id = _create_matter(client)
    categories = () if change == "revoke_access" else ("academic",)
    fact_id = None
    if categories:
        created = _create_fact(
            client,
            category="academic",
            fact_key="gpa.rank",
            value={"position": 5, "cohort_size": 120},
        )
        assert created.status_code == 201, created.text
        fact_id = created.json()["fact"]["fact_id"]
    enabled = client.put("/api/v1/model-fact-access", json={"enabled": True})
    assert enabled.status_code == 200, enabled.text

    app = client.app
    assert isinstance(app, FastAPI)
    sessions = app.state.session_factory
    with sessions() as session:
        user = authenticate_session(
            session, client.cookies[SESSION_COOKIE_NAME], now=app.state.clock.now()
        )
    assert user is not None
    with sessions() as session, transaction(session, user):
        snapshot = expected_fact_entries(session, user.user_id)
    run_id = f"run-{uuid4().hex[:12]}"
    access_mode, standing_consent_id = app.state.agent_runs._create_run(
        run_id=run_id,
        matter_id=UUID(matter_id),
        operation_id=None,
        fact_access_grant_id=None,
        current_user=user,
    )
    assert access_mode == FactAccessMode.STANDING
    assert standing_consent_id == UUID(enabled.json()["consent"]["consent_id"])
    lock_engine = app.state.agent_runs._lock_engine
    backend = SqlWorkspaceBackend(
        user,
        sessions,
        lock_engine=lock_engine,
        expected_fact_entries=snapshot,
        standing_consent_id=standing_consent_id,
    )
    gateway = ToolGateway(backend)
    workspace_version = backend.get_workspace_version(matter_id)
    entered, release = Event(), Event()

    def guarded_action() -> None:
        entered.set()
        assert release.wait(timeout=15)

    def invoke(action, fact_categories=categories):
        return gateway.invoke(
            tool_name="generate_candidate_plan",
            user_id=str(user.user_id),
            matter_id=matter_id,
            expected_workspace_version=workspace_version,
            fn=action,
            fact_categories=fact_categories,
            run_id=run_id,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(invoke, guarded_action)
        try:
            assert entered.wait(timeout=5)
            if change == "revoke_access":
                write = pool.submit(
                    client.put, "/api/v1/model-fact-access", json={"enabled": False}
                )
            elif change == "revoke_fact":
                write = pool.submit(client.delete, _fact_url(fact_id))
            else:
                assert fact_id is not None
                write = pool.submit(
                    _update_fact,
                    client,
                    fact_id,
                    category="academic",
                    fact_key="gpa.rank",
                    value={"position": 8, "cohort_size": 120},
                )
            deadline = monotonic() + 5
            while not write.done() and monotonic() < deadline:
                waiting = admin.execute(
                    "SELECT holder.state, holder.xact_start IS NULL "
                    "FROM pg_locks waiting JOIN pg_stat_activity holder "
                    "ON holder.pid = ANY(pg_blocking_pids(waiting.pid)) "
                    "WHERE waiting.locktype = 'advisory' AND NOT waiting.granted "
                    "AND holder.datname = current_database()"
                ).fetchone()
                if waiting is not None:
                    assert waiting == ("idle", True)
                    break
                sleep(0.02)
            else:
                pytest.fail("写入未等待出站校验持有的会话锁")
            assert not write.done()
        finally:
            release.set()
        _, record = first.result(timeout=5)
        assert record.succeeded
        response = write.result(timeout=5)
        assert response.status_code == 200, response.text

    entered.clear()
    with pytest.raises(GatewayError) as error:
        invoke(entered.set)
    assert error.value.error.code == expected_error
    assert not entered.is_set()
    if change == "revoke_access":
        reenabled = client.put("/api/v1/model-fact-access", json={"enabled": True})
        assert reenabled.status_code == 200, reenabled.text
        new_run_id = f"run-{uuid4().hex[:12]}"
        renewed_mode, renewed_consent_id = app.state.agent_runs._create_run(
            run_id=new_run_id,
            matter_id=UUID(matter_id),
            operation_id=None,
            fact_access_grant_id=None,
            current_user=user,
        )
        assert renewed_mode == FactAccessMode.STANDING
        assert renewed_consent_id == UUID(reenabled.json()["consent"]["consent_id"])
        assert renewed_consent_id != standing_consent_id
        with pytest.raises(GatewayError) as error:
            invoke(entered.set)
        assert error.value.error.code == AgentErrorCode.FACT_ACCESS_REQUIRED_OR_REVOKED
        assert not entered.is_set()
        renewed_backend = SqlWorkspaceBackend(
            user,
            sessions,
            lock_engine=lock_engine,
            standing_consent_id=renewed_consent_id,
        )
        with renewed_backend.guard_fact_access(
            str(user.user_id), run_id=new_run_id, fact_categories=(), outbound=True
        ) as authorized:
            assert authorized
    _, public_record = invoke(entered.set, None)
    assert public_record.succeeded
    assert entered.is_set()


def test_custom_fact_changes_only_stale_the_plan_using_it(client: TestClient) -> None:
    matter_id = _create_matter(client)
    first_plan = _create_plan_for_matter(client, matter_id)
    created = _create_fact(
        client,
        category="other",
        fact_key="paper_transcript",
        title="纸质成绩单",
        value={"value": True},
    )
    assert created.status_code == 201, created.text
    second_plan = client.post(
        f"/api/v1/matters/{matter_id}/candidate-plans",
        json={
            "items": [{"client_item_id": "transcript", "title": "核对纸质成绩单"}],
            "referenced_fact_keys": ["paper_transcript"],
        },
    )
    assert second_plan.status_code == 201, second_plan.text
    second_id = second_plan.json()["plan"]["id"]

    updated = _update_fact(
        client,
        created.json()["fact"]["fact_id"],
        category="other",
        fact_key="paper_transcript",
        title="纸质成绩单",
        value={"value": False},
    )
    assert updated.status_code == 200, updated.text
    assert [row["plan_id"] for row in updated.json()["affected_plans"]] == [second_id]
    listing = client.get(f"/api/v1/matters/{matter_id}/candidate-plans")
    assert listing.status_code == 200, listing.text
    assert {plan["id"]: plan["basis_status"] for plan in listing.json()["plans"]} == {
        first_plan: "current",
        second_id: "stale",
    }


def test_first_custom_fact_version_expires_a_candidate_that_references_it(
    client: TestClient, admin: psycopg.Connection
) -> None:
    matter_id = _create_matter(client)
    created_plan = client.post(
        f"/api/v1/matters/{matter_id}/candidate-plans",
        json={
            "items": [{"client_item_id": "credits", "title": "核对应修学分"}],
            "referenced_fact_keys": ["all_required_credits"],
        },
    )
    assert created_plan.status_code == 201, created_plan.text
    plan = created_plan.json()["plan"]
    plan_id = plan["id"]
    assert plan["basis_status"] == "current"
    assert _plan_basis(admin, plan_id)["confirmed_facts"] == [
        {
            "fact_key": "all_required_credits",
            "fact_id": None,
            "version_no": None,
            "value_hash": None,
        }
    ]

    created_fact = _create_fact(
        client,
        category="other",
        fact_key="all_required_credits",
        value={"value": False},
    )
    assert created_fact.status_code == 201, created_fact.text
    assert [row["plan_id"] for row in created_fact.json()["affected_plans"]] == [
        plan_id
    ]
    details = client.get(f"/api/v1/candidate-plans/{plan_id}")
    assert details.status_code == 200, details.text
    assert details.json()["plan"]["basis_status"] == "stale"

    confirmed = client.post(
        f"/api/v1/candidate-plans/{plan_id}/confirm",
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert confirmed.status_code == 409, confirmed.text
    error = confirmed.json()["error"]
    assert error["code"] == "basis_changed"
    assert [
        (item["fact_key"], item["change"]) for item in error["details"]["stale_facts"]
    ] == [("all_required_credits", "added")]
    tasks = client.get(f"/api/v1/matters/{matter_id}/tasks")
    assert tasks.status_code == 200, tasks.text
    assert tasks.json()["tasks"] == []


@pytest.mark.parametrize("rule_kind", ["relative_deadline", "notice_deadline"])
def test_deadline_fact_versions_are_bound_to_candidate_basis(
    client: TestClient, admin: psycopg.Connection, rule_kind: RuleKind
) -> None:
    matter_id = _create_matter(client)
    receipt_key = "notice_received_at"
    deadline_key = "notice_deadline_at"
    action_key = "notice_confirmed_at"
    times = {
        receipt_key: "2026-09-09T09:00:00+00:00",
        deadline_key: "2026-09-10T09:00:00+00:00",
        action_key: "2026-09-09T10:00:00+00:00",
    }
    if rule_kind == "relative_deadline":
        reference_key = receipt_key
        parameters = {
            "received_fact": reference_key,
            "action_fact": action_key,
            "duration_hours": 24,
        }
    else:
        reference_key = deadline_key
        parameters = {"deadline_fact": reference_key, "action_fact": action_key}

    facts = {}
    for key in (reference_key, action_key):
        created = _create_fact(
            client, category="other", fact_key=key, value={"value": times[key]}
        )
        assert created.status_code == 201, created.text
        facts[key] = created.json()["fact"]

    text = "请在规定期限内完成确认。"
    source = client.post(
        f"/api/v1/matters/{matter_id}/sources",
        json={
            "url": FX_URL,
            "publisher": "福州大学",
            "title": "推免通知",
            "scope_year": 2027,
            "content": text,
        },
    )
    assert source.status_code == 201, source.text
    source_body = source.json()
    snap_id = source_body["snapshot"]["id"]
    cite = SourceCitation(
        source_version_id=snap_id,
        source_id=source_body["source"]["id"],
        snapshot_id=snap_id,
        locator_kind="text_span",
        locator="确认时限",
        excerpt=text,
    )
    doc = SourceDocument(
        source_version_id=snap_id,
        source_id=cite.source_id,
        snapshot_id=snap_id,
        title="推免通知",
        publisher="福州大学",
        content=text,
    )
    requirement = ExtractedRequirement(
        requirement_id="REQ-CONFIRM",
        title="确认时限",
        obligation=ObligationType.OFFICIAL_REQUIRED,
        basis=[cite],
        field_key="confirmation_window",
        rule_kind=rule_kind,
        rule_parameters=parameters,
    )
    evaluations, _ = evaluate_requirements(
        [requirement], {snap_id: doc}, {key: times[key] for key in facts}
    )
    assert evaluations[0].status == EvaluationStatus.MATCHED
    assert evaluations[0].missing_fields == []

    payload = build_candidate_plan_create_payload(
        CandidatePlan(
            candidate_id="confirmation-deadline-candidate",
            workspace_version=1,
            candidate_version=1,
            input_snapshot_id=snap_id,
            tasks=[
                CandidateTask(
                    task_id="T-01",
                    title="核对确认时间",
                    basis=[cite],
                    obligation=ObligationType.OFFICIAL_REQUIRED,
                    evidence_required="确认回执",
                )
            ],
        ),
        {snap_id: doc},
        requirements=[requirement],
        known_fact_keys=facts,
        timezone=ZoneInfo("Asia/Shanghai"),
    )
    assert payload["referenced_fact_keys"] == sorted(facts)
    response = client.post(f"/api/v1/matters/{matter_id}/candidate-plans", json=payload)
    assert response.status_code == 201, response.text
    plan = response.json()["plan"]
    assert plan["basis_status"] == "current"
    plan_id = plan["id"]
    assert _plan_basis(admin, plan_id)["confirmed_facts"] == [
        {
            "fact_key": key,
            "fact_id": facts[key]["fact_id"],
            "version_no": facts[key]["version_no"],
            "value_hash": facts[key]["value_hash"],
        }
        for key in sorted(facts)
    ]

    updated = _update_fact(
        client,
        facts[action_key]["fact_id"],
        category="other",
        fact_key=action_key,
        value={"value": "2026-09-11T09:00:00+00:00"},
    )
    assert updated.status_code == 200, updated.text
    confirmed = client.post(
        f"/api/v1/candidate-plans/{plan_id}/confirm",
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert confirmed.status_code == 409, confirmed.text
    error = confirmed.json()["error"]
    assert error["code"] == "basis_changed"
    assert [fact["fact_key"] for fact in error["details"]["stale_facts"]] == [
        action_key
    ]


def _plan_basis(admin: psycopg.Connection, plan_id: str) -> dict[str, Any]:
    row = admin.execute(
        "SELECT basis_input FROM core.candidate_plan WHERE id = %s", (plan_id,)
    ).fetchone()
    assert row is not None
    return row[0]


def _fact_url(fact_id: str | None = None) -> str:
    base = "/api/v1/facts"
    return f"{base}/{fact_id}" if fact_id is not None else base


def _create_fact(
    client: TestClient,
    *,
    category: str,
    fact_key: str,
    value: dict[str, Any],
    title: str | None = None,
):
    payload: dict[str, Any] = {
        "category": category,
        "fact_key": fact_key,
        "value": value,
    }
    if title is not None:
        payload["title"] = title
    return client.post(_fact_url(), json=payload)


def _update_fact(
    client: TestClient,
    fact_id: str,
    *,
    category: str,
    fact_key: str,
    value: dict[str, Any],
    title: str | None = None,
):
    payload: dict[str, Any] = {
        "category": category,
        "fact_key": fact_key,
        "value": value,
    }
    if title is not None:
        payload["title"] = title
    return client.put(_fact_url(fact_id), json=payload)


def _create_matter(client: TestClient) -> str:
    response = client.post(
        "/api/v1/matters",
        json={
            "goal": "申请 2027 年福州大学数学与统计学院推免",
            "type_code": "pre_recommend",
            "scope_year": 2027,
            "scope_attrs": {
                "school": "福州大学",
                "college": "数学与统计学院",
            },
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["matter"]["id"]


def _create_plan_for_matter(client: TestClient, matter_id: str) -> str:
    source = client.post(
        f"/api/v1/matters/{matter_id}/sources",
        json={
            "url": FX_URL,
            "publisher": "福州大学数学与统计学院",
            "title": "2027 年推荐免试攻读研究生工作方案",
            "scope": "2027 届、本院",
            "scope_year": 2027,
            "published_date": "2026-09-08",
            "content": FX_TEXT,
            "fragments": [
                {
                    "locator_kind": "section",
                    "locator": "第（1）项",
                    "quote": FX_TEXT,
                }
            ],
        },
    )
    assert source.status_code == 201, source.text
    source_body = source.json()

    requirement = client.post(
        f"/api/v1/matters/{matter_id}/requirements",
        json={
            "requirements": [
                {
                    "field_key": "gpa.rank",
                    "label": "专业成绩排名",
                    "obligation_nature": "required",
                    "extract_status": "checked",
                    "scope": "2027 届、本院",
                    "value_text": "前 10%",
                    "value_type": "text",
                    "confidence": 0.9,
                    "snapshot_id": source_body["snapshot"]["id"],
                    "evidence": [
                        {
                            "source_id": source_body["source"]["id"],
                            "snapshot_id": source_body["snapshot"]["id"],
                            "locator_kind": "section",
                            "locator": "第（1）项",
                            "quote": FX_TEXT,
                        }
                    ],
                }
            ]
        },
    )
    assert requirement.status_code == 201, requirement.text
    requirement_id = requirement.json()["requirements"][0]["id"]

    plan = client.post(
        f"/api/v1/matters/{matter_id}/candidate-plans",
        json={
            "items": [
                {
                    "client_item_id": "rank-check",
                    "title": "核对成绩排名",
                    "obligation_nature": "required",
                    "requirement_id": str(requirement_id),
                }
            ]
        },
    )
    assert plan.status_code == 201, plan.text
    return plan.json()["plan"]["id"]
