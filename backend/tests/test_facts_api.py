"""End-to-end tests for user-level personal fact persistence."""

from __future__ import annotations

import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from threading import Event
from time import monotonic, sleep
from typing import Any
from uuid import uuid4

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.agent.backend_bridge import SqlWorkspaceBackend
from backend.agent.gateway import GatewayError, ToolGateway
from backend.agent.schemas import AgentErrorCode
from backend.errors import ApiError
from backend.security import hash_password
from backend.services.auth import SESSION_COOKIE_NAME, authenticate_session
from backend.services.common import transaction
from backend.services.facts import assert_fact_versions, expected_fact_entries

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


def test_basic_info_rejects_invalid_values(client: TestClient) -> None:
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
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
    client: TestClient,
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
    fact_id = created.json()["fact"]["fact_id"]

    plan_a = _create_plan_for_matter(client, matter_a)
    plan_b = _create_plan_for_matter(client, matter_b)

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
    backend = SqlWorkspaceBackend(user, sessions, expected_fact_entries=snapshot)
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
                    "SELECT EXISTS(SELECT 1 FROM pg_locks "
                    "WHERE locktype = 'advisory' AND NOT granted)"
                ).fetchone()
                if waiting == (True,):
                    break
                sleep(0.02)
            else:
                pytest.fail("写入未等待出站校验持有的事务锁")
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
