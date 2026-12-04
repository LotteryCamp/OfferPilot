"""End-to-end tests for Agent runs driven by the backend business API."""

from __future__ import annotations

import gzip
import json
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast
from uuid import UUID

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

from backend.agent import (
    CandidatePlanDraftPayload,
    CandidateTaskDraft,
    ExtractedRequirementDraft,
    ObligationType,
    RequirementExtractionPayload,
    SourceCitation,
    StructuredModelAdapter,
)
from backend.config import Settings
from backend.main import create_app
from backend.sources import PublicSourceResult, parse_public_html

SOURCE_URL = "https://math.fzu.edu.cn/info/1171/10393.htm"
UNUSABLE_SOURCE_URL = "http://127.0.0.1/notice"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "sources"
NOTICE_HTML = FIXTURES / "fzu_notice.html.gz"
FETCHED_AT = datetime.fromisoformat("2026-09-09T01:00:00+00:00")
USER_ID = UUID("00000000-0000-7000-8000-000000000001")


class _ReplayState:
    def __init__(self) -> None:
        self.source: PublicSourceResult | None = None
        self.requirement_field_key = "application.deadline"
        self.before_source_read: Callable[[], None] | None = None
        self.before_candidate_plan: Callable[[], None] | None = None


def _fixture_reader(state: _ReplayState):
    def read(request: dict[str, Any]) -> PublicSourceResult:
        if state.before_source_read is not None:
            state.before_source_read()
        result = parse_public_html(
            gzip.decompress(NOTICE_HTML.read_bytes()),
            content_type="text/html; charset=UTF-8",
            final_url=str(request["url"]),
            request=request,
            fetched_at=FETCHED_AT,
        )
        state.source = result
        return result

    return read


def _replay_call_model(state: _ReplayState):
    def call_model[T: BaseModel](
        instruction: str,
        text: str,
        response_model: type[T],
    ) -> T:
        payload = json.loads(text)
        source_version_id = payload["sources"][0]["source_version_id"]
        assert state.source is not None
        fragment = next(
            item for item in state.source.fragments if item.quote.startswith("（5）")
        )

        if response_model is RequirementExtractionPayload:
            extracted = RequirementExtractionPayload(
                requirements=[
                    ExtractedRequirementDraft(
                        requirement_id="GR-02",
                        title="向学院提交申请材料截止",
                        obligation=ObligationType.OFFICIAL_REQUIRED,
                        field_key=state.requirement_field_key,
                        scope="2027 届、福州大学数学与统计学院、校内推荐申请",
                        value_text="2026-09-10T15:00:00+08:00",
                        value_type="text",
                        confidence=0.95,
                        basis=[
                            SourceCitation(
                                source_version_id=source_version_id,
                                locator_kind=fragment.locator.kind,
                                locator=fragment.locator_text,
                                excerpt="2026年9月10日下午15:00前",
                            )
                        ],
                        official_deadline=datetime.fromisoformat(
                            "2026-09-10T15:00:00+08:00"
                        ),
                    )
                ],
                gaps=[],
                scope_summary={
                    "intake_year": 2027,
                    "school": "福州大学",
                    "college": "数学与统计学院",
                },
            )
            return response_model.model_validate(extracted.model_dump())

        if state.before_candidate_plan is not None:
            state.before_candidate_plan()

        plan_payload = CandidatePlanDraftPayload(
            tasks=[
                CandidateTaskDraft(
                    task_id="T-01",
                    title="准备并提交申请表、奖项证明及成绩单",
                    requirement_id="GR-02",
                    basis=[
                        SourceCitation(
                            source_version_id=source_version_id,
                            locator_kind=fragment.locator.kind,
                            locator=fragment.locator_text,
                            excerpt="2026年9月10日下午15:00前",
                        )
                    ],
                    obligation=ObligationType.OFFICIAL_REQUIRED,
                    official_deadline_at=datetime.fromisoformat(
                        "2026-09-10T15:00:00+08:00"
                    ),
                    suggested_date=datetime.fromisoformat("2026-09-09").date(),
                    depends_on=[],
                    evidence_required="已准备申请表、科研与竞赛证明、成绩单",
                )
            ]
        )
        return response_model.model_validate(plan_payload.model_dump())

    return call_model


@pytest.fixture()
def agent_client(
    database_urls: tuple[str, str],
    admin: psycopg.Connection,
    clock,
    login,
) -> Iterator[TestClient]:
    app_url, _ = database_urls
    settings = Settings(
        database_url=app_url,
        timezone="Asia/Shanghai",
    )
    state = _ReplayState()
    app: FastAPI = create_app(
        settings,
        clock=clock,
        model_adapter=StructuredModelAdapter(_replay_call_model(state)),
        agent_source_reader=_fixture_reader(state),
    )
    app.state.replay_state = state
    with TestClient(app, headers={"Origin": "http://testserver"}) as client:
        login(client)
        yield client


def test_agent_run_generates_candidate_then_confirms(agent_client: TestClient) -> None:
    matter_id = _create_matter(agent_client)
    _enable_fact_access(agent_client)

    created = agent_client.post(
        f"/api/v1/matters/{matter_id}/agent-runs",
        json={
            "source_urls": [SOURCE_URL],
            "publisher": "福州大学数学与统计学院",
            "scope": "2027 届、本院、校内推免推荐",
            "operation_id": "run-operation-1",
        },
    )
    assert created.status_code == 200, created.text
    run = created.json()["run"]
    assert run["status"] == "等待确认", run["error"]
    assert run["persisted_plan_id"] is not None
    assert run["error"] is None
    assert all(
        record["tool_name"] != "write_personal_tasks"
        for record in run["execution_records"]
    )

    plan_id = run["persisted_plan_id"]
    plan = agent_client.get(f"/api/v1/candidate-plans/{plan_id}")
    assert plan.status_code == 200, plan.text
    assert plan.json()["plan"]["status"] == "pending"
    assert plan.json()["plan"]["tasks"] == []
    assert agent_client.get(f"/api/v1/matters/{matter_id}/tasks").json()["tasks"] == []

    confirmed = agent_client.post(
        f"/api/v1/agent-runs/{run['run_id']}/confirm",
        json={"candidate_version": 1},
        headers={"Idempotency-Key": "11111111-1111-7111-8111-111111111111"},
    )
    assert confirmed.status_code == 200, confirmed.text
    confirmed_run = confirmed.json()["run"]
    assert confirmed_run["status"] == "已完成"
    assert len(confirmed_run["written_tasks"]) == 1
    assert [
        record["succeeded"]
        for record in confirmed_run["execution_records"]
        if record["tool_name"] == "write_personal_tasks"
    ] == [True]

    tasks = agent_client.get(f"/api/v1/matters/{matter_id}/tasks").json()["tasks"]
    assert [task["title"] for task in tasks] == ["准备并提交申请表、奖项证明及成绩单"]


def test_agent_run_without_fact_access_can_start(client: TestClient) -> None:
    matter_id = _create_matter(client)
    created = client.post(
        f"/api/v1/matters/{matter_id}/agent-runs",
        json={
            "source_urls": [UNUSABLE_SOURCE_URL],
            "operation_id": "run-without-fact-access",
        },
    )
    assert created.status_code == 200, created.text
    run = created.json()["run"]
    assert run["fact_access_mode"] == "none"
    assert run["fact_access_grant_id"] is None
    assert run["persisted_plan_id"] is None


def test_analysis_rejects_a_changed_fact_access_mode_without_creating_a_run(
    client: TestClient, admin: psycopg.Connection
) -> None:
    matter_id = _create_matter(client)
    created_grant = _create_fact_access_grant(client, matter_id)
    assert created_grant.status_code == 200, created_grant.text
    grant_id = created_grant.json()["grant"]["grant_id"]
    _enable_fact_access(client)

    url = f"/api/v1/matters/{matter_id}/agent-runs"
    for expected, extra in (
        ("none", {}),
        ("temporary", {"fact_access_grant_id": grant_id}),
    ):
        rejected = client.post(
            url,
            json={
                "source_urls": [UNUSABLE_SOURCE_URL],
                "expected_fact_access_mode": expected,
                **extra,
            },
        )
        assert rejected.status_code == 409, rejected.text
        assert rejected.json()["error"]["code"] == "fact_access_mode_changed"

    assert admin.execute("SELECT count(*) FROM core.agent_run").fetchone() == (0,)
    assert admin.execute(
        "SELECT status, bound_operation_id FROM core.model_fact_access_grant WHERE id = %s",
        (UUID(grant_id),),
    ).fetchone() == ("active", None)

    disabled = client.put("/api/v1/model-fact-access", json={"enabled": False})
    assert disabled.status_code == 200, disabled.text
    rejected = client.post(
        url,
        json={
            "source_urls": [UNUSABLE_SOURCE_URL],
            "expected_fact_access_mode": "standing",
        },
    )
    assert rejected.status_code == 409, rejected.text
    assert rejected.json()["error"]["code"] == "fact_access_mode_changed"
    assert admin.execute("SELECT count(*) FROM core.agent_run").fetchone() == (0,)


def test_recovery_reads_a_saved_run_after_authorization_changes(
    client: TestClient, admin: psycopg.Connection
) -> None:
    from psycopg.types.json import Jsonb

    matter_id = _create_matter(client)
    url = f"/api/v1/matters/{matter_id}/agent-runs"
    operation_id = "recover-saved-fact-access-mode"
    run_id = "run-waiting-for-source"
    admin.execute(
        """
        INSERT INTO core.agent_run
            (run_id, matter_id, user_id, status, operation_id, checkpoint)
        VALUES (%s, %s, %s, 'waiting_user', %s, %s)
        """,
        (
            run_id,
            UUID(matter_id),
            USER_ID,
            operation_id,
            Jsonb(
                {
                    "run_id": run_id,
                    "user_id": str(USER_ID),
                    "matter_id": matter_id,
                    "workspace_version": 1,
                    "status": "等待用户",
                    "fact_access_mode": "none",
                    "error": {
                        "code": "SOURCE_UNAVAILABLE",
                        "message": "未取得可用来源",
                    },
                }
            ),
        ),
    )
    original = client.get(f"/api/v1/agent-runs/{run_id}")
    assert original.status_code == 200, original.text
    original_run = original.json()["run"]
    assert original_run["status"] == "等待用户"
    assert original_run["fact_access_mode"] == "none"
    body = {
        "source_urls": [UNUSABLE_SOURCE_URL],
        "operation_id": operation_id,
        "expected_fact_access_mode": "none",
    }

    _enable_fact_access(client)
    recovered = client.post(url, json=body)
    assert recovered.status_code == 200, recovered.text
    assert recovered.json()["run"] == original_run
    assert admin.execute("SELECT count(*) FROM core.agent_run").fetchone() == (1,)

    cancelled = client.post(f"/api/v1/agent-runs/{run_id}/cancel")
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["run"]["status"] == "已取消"
    rejected = client.post(url, json=body)
    assert rejected.status_code == 409, rejected.text
    assert rejected.json()["error"]["code"] == "fact_access_mode_changed"
    assert admin.execute("SELECT count(*) FROM core.agent_run").fetchone() == (1,)
    restarted = client.post(url, json={**body, "expected_fact_access_mode": "standing"})
    assert restarted.status_code == 200, restarted.text
    assert restarted.json()["run"]["run_id"] != original_run["run_id"]
    assert restarted.json()["run"]["fact_access_mode"] == "standing"


def test_fact_access_switch_lifecycle(client: TestClient) -> None:
    before = client.get("/api/v1/model-fact-access")
    assert before.status_code == 200, before.text
    body = before.json()
    assert body["enabled"] is False
    assert body["consent"] is None
    disclosure = body["disclosure"]
    assert disclosure["provider"]
    assert disclosure["purposes"] == [
        "requirement_extraction",
        "candidate_planning",
        "material_drafting",
    ]
    assert disclosure["fact_categories"] == [
        "basic",
        "academic",
        "language",
        "certificate",
        "competition",
        "experience",
        "recommendation",
        "other",
    ]
    assert disclosure["scope_version"] == "fact-access-v2"
    assert disclosure["consent_scope"]
    assert disclosure["data_handling"]

    granted = client.put("/api/v1/model-fact-access", json={"enabled": True})
    assert granted.status_code == 200, granted.text
    granted_body = granted.json()
    assert granted_body["enabled"] is True
    assert granted_body["changed"] is True
    consent = granted_body["consent"]
    assert consent["status"] == "active"
    assert "matter_id" not in consent
    assert "provider" not in consent
    assert consent["version_no"] == 1
    assert consent["revoked_at"] is None

    replayed = client.put("/api/v1/model-fact-access", json={"enabled": True})
    assert replayed.status_code == 200, replayed.text
    assert replayed.json()["changed"] is False
    assert replayed.json()["consent"]["consent_id"] == consent["consent_id"]

    current = client.get("/api/v1/model-fact-access")
    assert current.status_code == 200, current.text
    assert current.json()["enabled"] is True
    assert current.json()["consent"]["consent_id"] == consent["consent_id"]

    revoked = client.put("/api/v1/model-fact-access", json={"enabled": False})
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["enabled"] is False
    assert revoked.json()["consent"] is None
    assert revoked.json()["changed"] is True

    after = client.get("/api/v1/model-fact-access")
    assert after.status_code == 200, after.text
    assert after.json()["enabled"] is False
    assert after.json()["consent"] is None

    renewed = client.put("/api/v1/model-fact-access", json={"enabled": True})
    assert renewed.status_code == 200, renewed.text
    renewed_consent = renewed.json()["consent"]
    assert renewed_consent["consent_id"] != consent["consent_id"]
    assert renewed_consent["version_no"] == 2


def test_standing_fact_access_covers_all_matters(
    client: TestClient, admin: psycopg.Connection
) -> None:
    matter_a = _create_matter(client)
    matter_b = _create_matter(client)
    _enable_fact_access(client)

    for matter_id, operation_id in (
        (matter_a, "global-fact-access-matter-a"),
        (matter_b, "global-fact-access-matter-b"),
    ):
        created = client.post(
            f"/api/v1/matters/{matter_id}/agent-runs",
            json={
                "source_urls": [UNUSABLE_SOURCE_URL],
                "operation_id": operation_id,
            },
        )
        assert created.status_code == 200, created.text
        run = created.json()["run"]
        assert run["persisted_plan_id"] is None
        assert run["fact_access_mode"] == "standing"
        assert run["fact_access_grant_id"] is None

    run_count = admin.execute("SELECT count(*) FROM core.agent_run").fetchone()
    assert run_count is not None
    assert run_count[0] == 2


def test_temporary_fact_access_grant_is_single_use_and_bound_to_operation(
    client: TestClient, admin: psycopg.Connection
) -> None:
    matter_id = _create_matter(client)
    other_matter_id = _create_matter(client)

    created_grant = _create_fact_access_grant(client, matter_id)
    assert created_grant.status_code == 200, created_grant.text
    grant = created_grant.json()["grant"]
    assert grant["status"] == "active"
    assert grant["operation_type"] == "agent_run"
    assert grant["operation_ref"] == matter_id
    assert grant["fact_scope"] == {"mode": "matter_relevant"}
    assert grant["fact_categories"] == [
        "basic",
        "academic",
        "language",
        "certificate",
        "competition",
        "experience",
        "recommendation",
        "other",
    ]

    created = client.post(
        f"/api/v1/matters/{matter_id}/agent-runs",
        json={
            "source_urls": [UNUSABLE_SOURCE_URL],
            "operation_id": "temporary-grant-run",
            "fact_access_grant_id": grant["grant_id"],
        },
    )
    assert created.status_code == 200, created.text
    run = created.json()["run"]
    assert run["persisted_plan_id"] is None
    assert run["fact_access_mode"] == "temporary"
    assert run["fact_access_grant_id"] == grant["grant_id"]

    grant_row = admin.execute(
        "SELECT status, bound_operation_id FROM core.model_fact_access_grant WHERE id = %s",
        (UUID(grant["grant_id"]),),
    ).fetchone()
    assert grant_row == ("used", run["run_id"])

    replayed = client.post(
        f"/api/v1/matters/{matter_id}/agent-runs",
        json={
            "source_urls": [UNUSABLE_SOURCE_URL],
            "operation_id": "temporary-grant-replay",
            "fact_access_grant_id": grant["grant_id"],
        },
    )
    assert replayed.status_code == 422, replayed.text
    assert replayed.json()["error"]["code"] == "fact_access_grant_invalid"

    other_grant = _create_fact_access_grant(client, other_matter_id).json()["grant"]
    mismatched = client.post(
        f"/api/v1/matters/{matter_id}/agent-runs",
        json={
            "source_urls": [UNUSABLE_SOURCE_URL],
            "operation_id": "temporary-grant-mismatch",
            "fact_access_grant_id": other_grant["grant_id"],
        },
    )
    assert mismatched.status_code == 422, mismatched.text
    assert mismatched.json()["error"]["code"] == "fact_access_grant_invalid"

    run_count = admin.execute("SELECT count(*) FROM core.agent_run").fetchone()
    assert run_count is not None
    assert run_count[0] == 1


def test_temporary_fact_access_requires_switch_off_and_can_be_withdrawn(
    client: TestClient, admin: psycopg.Connection
) -> None:
    matter_id = _create_matter(client)
    _enable_fact_access(client)

    blocked = _create_fact_access_grant(client, matter_id)
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["error"]["code"] == "fact_access_standing_active"

    off = client.put("/api/v1/model-fact-access", json={"enabled": False})
    assert off.status_code == 200, off.text
    assert off.json()["revoked_grants"] == 0

    created_grant = _create_fact_access_grant(client, matter_id)
    assert created_grant.status_code == 200, created_grant.text
    grant = created_grant.json()["grant"]

    cancelled = client.delete(f"/api/v1/model-fact-access-grants/{grant['grant_id']}")
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["revoked"] is True
    assert cancelled.json()["grant"]["status"] == "revoked"

    rejected = client.post(
        f"/api/v1/matters/{matter_id}/agent-runs",
        json={
            "source_urls": [UNUSABLE_SOURCE_URL],
            "operation_id": "cancelled-grant-run",
            "fact_access_grant_id": grant["grant_id"],
        },
    )
    assert rejected.status_code == 422, rejected.text
    assert rejected.json()["error"]["code"] == "fact_access_grant_invalid"

    second_grant = _create_fact_access_grant(client, matter_id).json()["grant"]
    switched_off = client.put("/api/v1/model-fact-access", json={"enabled": False})
    assert switched_off.status_code == 200, switched_off.text
    assert switched_off.json()["revoked_grants"] == 1
    status = admin.execute(
        "SELECT status FROM core.model_fact_access_grant WHERE id = %s",
        (UUID(second_grant["grant_id"]),),
    ).fetchone()
    assert status == ("revoked",)

    rejected_again = client.post(
        f"/api/v1/matters/{matter_id}/agent-runs",
        json={
            "source_urls": [UNUSABLE_SOURCE_URL],
            "operation_id": "switched-off-grant-run",
            "fact_access_grant_id": second_grant["grant_id"],
        },
    )
    assert rejected_again.status_code == 422, rejected_again.text
    assert rejected_again.json()["error"]["code"] == "fact_access_grant_invalid"

    public_run = client.post(
        f"/api/v1/matters/{matter_id}/agent-runs",
        json={
            "source_urls": [UNUSABLE_SOURCE_URL],
            "operation_id": "public-run-after-switch-off",
        },
    )
    assert public_run.status_code == 200, public_run.text
    assert public_run.json()["run"]["fact_access_mode"] == "none"


def test_expired_temporary_fact_access_grant_is_rejected(
    client: TestClient, admin: psycopg.Connection
) -> None:
    matter_id = _create_matter(client)
    grant = _create_fact_access_grant(client, matter_id).json()["grant"]
    admin.execute(
        "UPDATE core.model_fact_access_grant SET expires_at = %s WHERE id = %s",
        (datetime(2000, 1, 1, tzinfo=UTC), UUID(grant["grant_id"])),
    )

    created = client.post(
        f"/api/v1/matters/{matter_id}/agent-runs",
        json={
            "source_urls": [UNUSABLE_SOURCE_URL],
            "operation_id": "expired-grant-run",
            "fact_access_grant_id": grant["grant_id"],
        },
    )
    assert created.status_code == 422, created.text
    assert created.json()["error"]["code"] == "fact_access_grant_invalid"

    switched_off = client.put("/api/v1/model-fact-access", json={"enabled": False})
    assert switched_off.status_code == 200, switched_off.text
    assert switched_off.json()["changed"] is False
    assert switched_off.json()["revoked_grants"] == 0

    cancelled = client.delete(f"/api/v1/model-fact-access-grants/{grant['grant_id']}")
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["revoked"] is False
    assert cancelled.json()["grant"]["status"] == "expired"


def test_material_draft_grant_covers_selected_fact_categories(
    client: TestClient, admin: psycopg.Connection
) -> None:
    matter_id = _create_matter(client)
    saved = _save_fact(
        client,
        category="academic",
        fact_key="gpa.rank",
        value={"position": 5, "cohort_size": 120},
    )
    assert saved.status_code == 201, saved.text
    fact_id = saved.json()["fact"]["fact_id"]

    for fact_ids in (None, [], [fact_id]):
        invalid = client.post(
            "/api/v1/model-fact-access-grants",
            json={
                "operation_type": "agent_run",
                "operation_ref": matter_id,
                "fact_ids": fact_ids,
            },
        )
        assert invalid.status_code == 422, invalid.text
        assert invalid.json()["error"]["code"] == "fact_access_grant_invalid"

    created = _create_fact_access_grant(
        client,
        matter_id,
        operation_type="material_draft",
        fact_ids=[fact_id],
    )
    assert created.status_code == 200, created.text
    grant = created.json()["grant"]
    assert grant["operation_type"] == "material_draft"
    assert grant["fact_scope"] == {"mode": "fact_ids", "fact_ids": [fact_id]}
    assert grant["fact_categories"] == ["academic"]

    run = client.post(
        f"/api/v1/matters/{matter_id}/agent-runs",
        json={
            "source_urls": [UNUSABLE_SOURCE_URL],
            "operation_id": "material-draft-grant-for-agent-run",
            "fact_access_grant_id": grant["grant_id"],
        },
    )
    assert run.status_code == 422, run.text
    assert run.json()["error"]["code"] == "fact_access_grant_invalid"
    assert admin.execute("SELECT count(*) FROM core.agent_run").fetchone() == (0,)
    assert admin.execute(
        "SELECT status, bound_operation_id FROM core.model_fact_access_grant WHERE id = %s",
        (UUID(grant["grant_id"]),),
    ).fetchone() == ("active", None)

    missing = _create_fact_access_grant(
        client,
        matter_id,
        operation_type="material_draft",
        fact_ids=["00000000-0000-4000-8000-000000000099"],
    )
    assert missing.status_code == 422, missing.text
    assert missing.json()["error"]["code"] == "fact_access_grant_invalid"


def test_temporary_fact_access_grant_is_private_to_owner(
    client: TestClient, app: FastAPI, admin: psycopg.Connection
) -> None:
    matter_id = _create_matter(client)
    created = _create_fact_access_grant(client, matter_id)
    assert created.status_code == 200, created.text
    grant_id = created.json()["grant"]["grant_id"]

    with TestClient(app, headers={"Origin": "http://testserver"}) as other_client:
        registered = other_client.post(
            "/api/v1/auth/register",
            json={
                "email": "grant-other@example.com",
                "display_name": "独立账号",
                "password": "Independent grant test password!",
            },
        )
        assert registered.status_code == 201, registered.text
        other_matter_id = _create_matter(other_client)

        cancelled = other_client.delete(f"/api/v1/model-fact-access-grants/{grant_id}")
        assert cancelled.status_code == 404, cancelled.text
        assert cancelled.json()["error"]["code"] == "fact_access_grant_not_found"

        run = other_client.post(
            f"/api/v1/matters/{other_matter_id}/agent-runs",
            json={
                "source_urls": [UNUSABLE_SOURCE_URL],
                "operation_id": "independent-account-with-unavailable-grant",
                "fact_access_grant_id": grant_id,
            },
        )
        assert run.status_code == 404, run.text
        assert run.json()["error"]["code"] == "fact_access_grant_not_found"

    assert admin.execute("SELECT count(*) FROM core.agent_run").fetchone() == (0,)
    assert admin.execute(
        "SELECT status, bound_operation_id FROM core.model_fact_access_grant WHERE id = %s",
        (UUID(grant_id),),
    ).fetchone() == ("active", None)


def test_fact_access_survives_model_provider_change(
    client: TestClient,
    database_urls: tuple[str, str],
    clock,
    login,
) -> None:
    matter_id = _create_matter(client)
    _enable_fact_access(client)

    app_url, _ = database_urls
    changed_app: FastAPI = create_app(
        Settings(
            database_url=app_url,
            timezone="Asia/Shanghai",
            model_provider="另一模型服务",
            model_name="another-model",
        ),
        clock=clock,
    )
    with TestClient(
        changed_app, headers={"Origin": "http://testserver"}
    ) as changed_client:
        login(changed_client)
        current = changed_client.get("/api/v1/model-fact-access")
        assert current.status_code == 200, current.text
        assert current.json()["enabled"] is True
        assert current.json()["consent"] is not None
        assert current.json()["disclosure"]["provider"] == "另一模型服务"

        created = changed_client.post(
            f"/api/v1/matters/{matter_id}/agent-runs",
            json={
                "source_urls": [UNUSABLE_SOURCE_URL],
                "operation_id": "provider-change-run",
            },
        )
        assert created.status_code == 200, created.text
        run = created.json()["run"]
        assert run["persisted_plan_id"] is None
        assert run["fact_access_mode"] == "standing"


def test_agent_run_reject_creates_no_tasks(agent_client: TestClient) -> None:
    matter_id = _create_matter(agent_client)
    _enable_fact_access(agent_client)
    created = agent_client.post(
        f"/api/v1/matters/{matter_id}/agent-runs",
        json={
            "source_urls": [SOURCE_URL],
            "publisher": "福州大学数学与统计学院",
            "scope": "2027 届、本院、校内推免推荐",
        },
    )
    run = created.json()["run"]
    assert run["status"] == "等待确认", run["error"]

    rejected = agent_client.post(
        f"/api/v1/agent-runs/{run['run_id']}/reject",
        headers={"Idempotency-Key": "22222222-2222-7222-8222-222222222222"},
    )
    assert rejected.status_code == 200, rejected.text
    rejected_run = rejected.json()["run"]
    assert rejected_run["status"] == "已取消"
    assert rejected_run["written_tasks"] == []
    assert agent_client.get(f"/api/v1/matters/{matter_id}/tasks").json()["tasks"] == []


def test_agent_run_cancel_during_model_call_leaves_no_candidate(
    agent_client: TestClient, admin: psycopg.Connection
) -> None:
    state = cast(FastAPI, agent_client.app).state.replay_state
    matter_id = _create_matter(agent_client)
    _enable_fact_access(agent_client)

    def cancel_running_run() -> None:
        state.before_candidate_plan = None
        running = admin.execute(
            "SELECT run_id FROM core.agent_run WHERE status = 'running'"
        ).fetchone()
        assert running is not None
        cancelled = agent_client.post(f"/api/v1/agent-runs/{running[0]}/cancel")
        assert cancelled.status_code == 200, cancelled.text
        assert cancelled.json()["run"]["status"] == "已取消"

    state.before_candidate_plan = cancel_running_run
    created = agent_client.post(
        f"/api/v1/matters/{matter_id}/agent-runs",
        json={
            "source_urls": [SOURCE_URL],
            "publisher": "福州大学数学与统计学院",
            "scope": "2027 届、本院、校内推免推荐",
            "operation_id": "cancel-during-model-call",
        },
    )
    assert created.status_code == 200, created.text
    run = created.json()["run"]
    assert run["status"] == "已取消"
    assert run["error"]["code"] == "CANCELLED"
    assert run["persisted_plan_id"] is None

    fetched = agent_client.get(f"/api/v1/agent-runs/{run['run_id']}")
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["run"]["status"] == "已取消"

    plan_count = admin.execute(
        "SELECT count(*) FROM core.candidate_plan WHERE matter_id = %s",
        (UUID(matter_id),),
    ).fetchone()
    assert plan_count is not None
    assert plan_count[0] == 0
    requirement_count = admin.execute(
        "SELECT count(*) FROM core.requirement WHERE matter_id = %s",
        (UUID(matter_id),),
    ).fetchone()
    assert requirement_count is not None
    assert requirement_count[0] == 0


def test_agent_run_cancel_rejects_pending_candidate(
    agent_client: TestClient, admin: psycopg.Connection
) -> None:
    matter_id = _create_matter(agent_client)
    _enable_fact_access(agent_client)
    created = agent_client.post(
        f"/api/v1/matters/{matter_id}/agent-runs",
        json={
            "source_urls": [SOURCE_URL],
            "publisher": "福州大学数学与统计学院",
            "scope": "2027 届、本院、校内推免推荐",
            "operation_id": "cancel-after-plan",
        },
    )
    run = created.json()["run"]
    assert run["status"] == "等待确认", run["error"]
    plan_id = run["persisted_plan_id"]
    assert plan_id is not None

    cancelled = agent_client.post(f"/api/v1/agent-runs/{run['run_id']}/cancel")
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["run"]["status"] == "已取消"

    plan = agent_client.get(f"/api/v1/candidate-plans/{plan_id}")
    assert plan.status_code == 200, plan.text
    assert plan.json()["plan"]["status"] == "rejected"

    requirements = admin.execute(
        "SELECT extract_status FROM core.requirement WHERE matter_id = %s",
        (UUID(matter_id),),
    ).fetchall()
    assert requirements
    assert {row[0] for row in requirements} == {"rejected"}

    confirmed = agent_client.post(
        f"/api/v1/candidate-plans/{plan_id}/confirm",
        headers={"Idempotency-Key": "33333333-3333-7333-8333-333333333333"},
    )
    assert confirmed.status_code == 409, confirmed.text
    assert confirmed.json()["error"]["code"] == "plan_already_decided"

    confirmed_run = agent_client.post(
        f"/api/v1/agent-runs/{run['run_id']}/confirm",
        json={"candidate_version": 1},
        headers={"Idempotency-Key": "44444444-4444-7444-8444-444444444444"},
    )
    assert confirmed_run.status_code == 200, confirmed_run.text
    assert confirmed_run.json()["run"]["status"] == "已取消"
    assert confirmed_run.json()["run"]["written_tasks"] == []
    assert agent_client.get(f"/api/v1/matters/{matter_id}/tasks").json()["tasks"] == []


def test_candidate_confirm_rejected_when_run_already_cancelled(
    agent_client: TestClient, admin: psycopg.Connection
) -> None:
    matter_id = _create_matter(agent_client)
    _enable_fact_access(agent_client)
    created = agent_client.post(
        f"/api/v1/matters/{matter_id}/agent-runs",
        json={
            "source_urls": [SOURCE_URL],
            "publisher": "福州大学数学与统计学院",
            "scope": "2027 届、本院、校内推免推荐",
            "operation_id": "page-confirm-after-cancel",
        },
    )
    assert created.status_code == 200, created.text
    run = created.json()["run"]
    assert run["status"] == "等待确认", run["error"]
    plan_id = run["persisted_plan_id"]
    assert plan_id is not None

    admin.execute(
        "UPDATE core.agent_run SET status = 'cancelled' WHERE run_id = %s",
        (run["run_id"],),
    )

    confirmed = agent_client.post(
        f"/api/v1/candidate-plans/{plan_id}/confirm",
        headers={"Idempotency-Key": "55555555-5555-7555-8555-555555555555"},
    )
    assert confirmed.status_code == 409, confirmed.text
    assert confirmed.json()["error"]["code"] == "plan_already_decided"

    plan = agent_client.get(f"/api/v1/candidate-plans/{plan_id}")
    assert plan.status_code == 200, plan.text
    assert plan.json()["plan"]["status"] == "rejected"
    assert plan.json()["plan"]["tasks"] == []

    requirements = admin.execute(
        "SELECT extract_status FROM core.requirement WHERE matter_id = %s",
        (UUID(matter_id),),
    ).fetchall()
    assert requirements
    assert {row[0] for row in requirements} == {"rejected"}
    assert _task_count(admin, matter_id) == 0
    assert agent_client.get(f"/api/v1/matters/{matter_id}/tasks").json()["tasks"] == []


def test_candidate_confirm_marks_run_completed_before_cancel(
    agent_client: TestClient, admin: psycopg.Connection
) -> None:
    matter_id = _create_matter(agent_client)
    _enable_fact_access(agent_client)
    created = agent_client.post(
        f"/api/v1/matters/{matter_id}/agent-runs",
        json={
            "source_urls": [SOURCE_URL],
            "publisher": "福州大学数学与统计学院",
            "scope": "2027 届、本院、校内推免推荐",
            "operation_id": "page-confirm-before-cancel",
        },
    )
    assert created.status_code == 200, created.text
    run = created.json()["run"]
    plan_id = run["persisted_plan_id"]
    assert plan_id is not None

    confirmed = agent_client.post(
        f"/api/v1/candidate-plans/{plan_id}/confirm",
        headers={"Idempotency-Key": "66666666-6666-7666-8666-666666666666"},
    )
    assert confirmed.status_code == 200, confirmed.text
    assert len(confirmed.json()["tasks"]) == 1

    fetched = agent_client.get(f"/api/v1/agent-runs/{run['run_id']}")
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["run"]["status"] == "已完成"

    cancelled = agent_client.post(f"/api/v1/agent-runs/{run['run_id']}/cancel")
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["run"]["status"] == "已完成"
    assert _task_count(admin, matter_id) == 1


def test_cancel_between_requirement_and_plan_persistence_rejects_requirements(
    agent_client: TestClient, admin: psycopg.Connection
) -> None:
    matter_id = _create_matter(agent_client)
    _enable_fact_access(agent_client)
    admin.execute(
        """
        CREATE OR REPLACE FUNCTION public.offerpilot_cancel_running_run()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            UPDATE core.agent_run
               SET status = 'cancelled'
             WHERE matter_id = NEW.matter_id
               AND status = 'running';
            RETURN NEW;
        END
        $$
        """
    )
    admin.execute(
        """
        CREATE TRIGGER offerpilot_cancel_running_run
        AFTER INSERT ON core.requirement
        FOR EACH ROW EXECUTE FUNCTION public.offerpilot_cancel_running_run()
        """
    )
    try:
        created = agent_client.post(
            f"/api/v1/matters/{matter_id}/agent-runs",
            json={
                "source_urls": [SOURCE_URL],
                "publisher": "福州大学数学与统计学院",
                "scope": "2027 届、本院、校内推免推荐",
                "operation_id": "cancel-between-requirements-and-plan",
            },
        )
    finally:
        admin.execute(
            "DROP TRIGGER IF EXISTS offerpilot_cancel_running_run ON core.requirement"
        )
        admin.execute("DROP FUNCTION IF EXISTS public.offerpilot_cancel_running_run()")

    assert created.status_code == 200, created.text
    run = created.json()["run"]
    assert run["status"] == "已取消"
    assert run["persisted_plan_id"] is None

    plan_count = admin.execute(
        "SELECT count(*) FROM core.candidate_plan WHERE matter_id = %s",
        (UUID(matter_id),),
    ).fetchone()
    assert plan_count is not None
    assert plan_count[0] == 0
    requirements = admin.execute(
        "SELECT extract_status FROM core.requirement WHERE matter_id = %s",
        (UUID(matter_id),),
    ).fetchall()
    assert requirements
    assert {row[0] for row in requirements} == {"rejected"}
    assert _task_count(admin, matter_id) == 0


def test_agent_run_cancel_preserves_failed_result(
    agent_client: TestClient, admin: psycopg.Connection
) -> None:
    state = cast(FastAPI, agent_client.app).state.replay_state
    state.requirement_field_key = "gpa.rank"
    matter_id = _create_matter(agent_client)
    saved = _save_fact(
        agent_client,
        category="academic",
        fact_key="gpa.rank",
        value={"position": 5, "cohort_size": 120},
    )
    assert saved.status_code == 201, saved.text
    _enable_fact_access(agent_client)

    def change_fact() -> None:
        changed = _save_fact(
            agent_client,
            category="academic",
            fact_key="gpa.rank",
            value={"position": 8, "cohort_size": 120},
        )
        assert changed.status_code == 200, changed.text

    state.before_source_read = change_fact
    created = agent_client.post(
        f"/api/v1/matters/{matter_id}/agent-runs",
        json={
            "source_urls": [SOURCE_URL],
            "publisher": "福州大学数学与统计学院",
            "scope": "2027 届、本院、校内推免推荐",
            "operation_id": "cancel-failed-run",
        },
    )
    assert created.status_code == 200, created.text
    run = created.json()["run"]
    assert run["status"] == "失败"
    assert run["error"]["code"] == "VERSION_CONFLICT"

    admin.execute(
        "UPDATE core.agent_run SET checkpoint = NULL WHERE run_id = %s",
        (run["run_id"],),
    )
    cancelled = agent_client.post(f"/api/v1/agent-runs/{run['run_id']}/cancel")
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["run"]["status"] == "失败"

    stored = admin.execute(
        "SELECT status FROM core.agent_run WHERE run_id = %s",
        (run["run_id"],),
    ).fetchone()
    assert stored == ("failed",)


def test_agent_run_retry_after_cancel_starts_new_run(
    agent_client: TestClient,
) -> None:
    matter_id = _create_matter(agent_client)
    _enable_fact_access(agent_client)
    payload = {
        "source_urls": [SOURCE_URL],
        "publisher": "福州大学数学与统计学院",
        "scope": "2027 届、本院、校内推免推荐",
        "operation_id": "cancel-then-retry",
    }
    created = agent_client.post(f"/api/v1/matters/{matter_id}/agent-runs", json=payload)
    assert created.status_code == 200, created.text
    run = created.json()["run"]
    assert run["status"] == "等待确认"

    cancelled = agent_client.post(f"/api/v1/agent-runs/{run['run_id']}/cancel")
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["run"]["status"] == "已取消"

    retried = agent_client.post(f"/api/v1/matters/{matter_id}/agent-runs", json=payload)
    assert retried.status_code == 200, retried.text
    retried_run = retried.json()["run"]
    assert retried_run["run_id"] != run["run_id"]
    assert retried_run["status"] == "等待确认"


def test_concurrent_same_operation_start_returns_single_run(
    database_urls: tuple[str, str],
    admin: psycopg.Connection,
    clock,
    login,
) -> None:
    app_url, _ = database_urls
    settings = Settings(database_url=app_url, timezone="Asia/Shanghai")
    state = _ReplayState()
    started = threading.Event()
    release = threading.Event()

    def hold_before_candidate_plan() -> None:
        started.set()
        assert release.wait(timeout=30), "候选计划生成未被释放"

    state.before_candidate_plan = hold_before_candidate_plan

    with ExitStack() as stack:
        clients: list[TestClient] = []
        for _ in range(2):
            app = create_app(
                settings,
                clock=clock,
                model_adapter=StructuredModelAdapter(_replay_call_model(state)),
                agent_source_reader=_fixture_reader(state),
            )
            client = stack.enter_context(
                TestClient(app, headers={"Origin": "http://testserver"})
            )
            login(client)
            clients.append(client)

        matter_id = _create_matter(clients[0])
        _enable_fact_access(clients[0])
        payload = {
            "source_urls": [SOURCE_URL],
            "publisher": "福州大学数学与统计学院",
            "scope": "2027 届、本院、校内推免推荐",
            "operation_id": "concurrent-same-key",
        }
        run_url = f"/api/v1/matters/{matter_id}/agent-runs"

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(clients[0].post, run_url, json=payload)
            assert started.wait(timeout=30), "首个请求未进入候选计划生成"
            second = pool.submit(clients[1].post, run_url, json=payload)
            _wait_for_waiting_advisory_lock(admin)
            release.set()
            first_response = first.result(timeout=60)
            second_response = second.result(timeout=60)

    assert first_response.status_code == 200, first_response.text
    assert second_response.status_code == 200, second_response.text
    first_run = first_response.json()["run"]
    second_run = second_response.json()["run"]
    assert first_run["status"] == "等待确认"
    assert second_run["status"] == "等待确认"
    assert second_run["run_id"] == first_run["run_id"]

    run_row = admin.execute(
        "SELECT count(*) FROM core.agent_run WHERE operation_id = %s",
        (payload["operation_id"],),
    ).fetchone()
    assert run_row is not None
    assert run_row[0] == 1
    plan_row = admin.execute(
        "SELECT count(*) FROM core.candidate_plan WHERE matter_id = %s AND status = 'pending'",
        (UUID(matter_id),),
    ).fetchone()
    assert plan_row is not None
    assert plan_row[0] == 1


def test_agent_run_reads_and_confirms_after_restart(
    agent_client: TestClient,
    database_urls: tuple[str, str],
    clock,
    login,
) -> None:
    matter_id = _create_matter(agent_client)
    _enable_fact_access(agent_client)
    created = agent_client.post(
        f"/api/v1/matters/{matter_id}/agent-runs",
        json={
            "source_urls": [SOURCE_URL],
            "publisher": "福州大学数学与统计学院",
            "scope": "2027 届、本院、校内推免推荐",
            "operation_id": "restart-operation-1",
        },
    )
    assert created.status_code == 200, created.text
    run = created.json()["run"]
    assert run["status"] == "等待确认"

    app_url, _ = database_urls
    restarted_app = create_app(
        Settings(
            database_url=app_url,
            timezone="Asia/Shanghai",
        ),
        clock=clock,
    )
    with TestClient(
        restarted_app, headers={"Origin": "http://testserver"}
    ) as restarted:
        login(restarted)
        fetched = restarted.get(f"/api/v1/agent-runs/{run['run_id']}")
        assert fetched.status_code == 200, fetched.text
        fetched_run = fetched.json()["run"]
        assert fetched_run["status"] == "等待确认"
        assert fetched_run["persisted_plan_id"] == run["persisted_plan_id"]

        confirmed = restarted.post(
            f"/api/v1/agent-runs/{run['run_id']}/confirm",
            json={"candidate_version": 1},
            headers={"Idempotency-Key": "77777777-7777-7777-8777-777777777777"},
        )
        assert confirmed.status_code == 200, confirmed.text
        assert confirmed.json()["run"]["status"] == "已完成"
        assert confirmed.json()["run"]["candidate_plan"] is not None
        assert confirmed.json()["run"]["extracted_requirements"]

        refetched = restarted.get(f"/api/v1/agent-runs/{run['run_id']}")
        assert refetched.status_code == 200, refetched.text
        final_run = refetched.json()["run"]
        assert final_run["status"] == "已完成"
        assert final_run["candidate_plan"]["candidate_version"] == 1
        assert final_run["evaluations"]


def test_confirm_uses_timezone_from_request_time(
    database_urls: tuple[str, str],
    clock,
    login,
    tmp_path: Path,
) -> None:
    app_url, _ = database_urls
    config_path = tmp_path / "config.yaml"
    config_path.write_text("timezone: Pacific/Honolulu\n", encoding="utf-8")
    state = _ReplayState()
    app: FastAPI = create_app(
        Settings(
            database_url=app_url,
            timezone="Asia/Shanghai",
            config_file=str(config_path),
        ),
        clock=clock,
        model_adapter=StructuredModelAdapter(_replay_call_model(state)),
        agent_source_reader=_fixture_reader(state),
    )

    with TestClient(app, headers={"Origin": "http://testserver"}) as client:
        clock.value = datetime(2026, 9, 10, 6, 0, tzinfo=UTC)
        login(client)
        matter_id = _create_matter(client)
        _enable_fact_access(client)
        created = client.post(
            f"/api/v1/matters/{matter_id}/agent-runs",
            json={
                "source_urls": [SOURCE_URL],
                "publisher": "福州大学数学与统计学院",
                "scope": "2027 届、本院、校内推免推荐",
                "operation_id": "timezone-change-run",
            },
        )
        assert created.status_code == 200, created.text
        run = created.json()["run"]
        assert run["status"] == "等待确认", run["error"]

        app.state.runtime_config.update({"timezone": "Asia/Shanghai"})

        confirmed = client.post(
            f"/api/v1/agent-runs/{run['run_id']}/confirm",
            json={"candidate_version": 1},
            headers={"Idempotency-Key": "99999999-9999-7999-8999-999999999999"},
        )
        assert confirmed.status_code == 200, confirmed.text
        failed = confirmed.json()["run"]
        assert failed["status"] == "失败"
        assert failed["error"]["code"] == "DEADLINE_EXPIRED"
        assert client.get(f"/api/v1/matters/{matter_id}/tasks").json()["tasks"] == []


def test_interrupted_run_is_reported_and_can_restart(
    agent_client: TestClient,
    admin: psycopg.Connection,
    database_urls: tuple[str, str],
    clock,
    login,
) -> None:
    matter_id = _create_matter(agent_client)
    _enable_fact_access(agent_client)
    admin.execute(
        """
        INSERT INTO core.agent_run
            (run_id, matter_id, user_id, status, operation_id)
        VALUES ('run-interrupted', %s, %s, 'interrupted', 'retry-after-interrupt')
        """,
        (UUID(matter_id), USER_ID),
    )

    app_url, _ = database_urls
    restarted_app = create_app(
        Settings(
            database_url=app_url,
            timezone="Asia/Shanghai",
        ),
        clock=clock,
    )
    with TestClient(
        restarted_app, headers={"Origin": "http://testserver"}
    ) as restarted:
        login(restarted)
        fetched = restarted.get("/api/v1/agent-runs/run-interrupted")
        assert fetched.status_code == 200, fetched.text
        interrupted = fetched.json()["run"]
        assert interrupted["status"] == "已中断"
        assert interrupted["error"]["code"] == "RUN_INTERRUPTED"
        assert interrupted["error"]["details"]["retryable"] is True

    retried = agent_client.post(
        f"/api/v1/matters/{matter_id}/agent-runs",
        json={
            "source_urls": [SOURCE_URL],
            "publisher": "福州大学数学与统计学院",
            "scope": "2027 届、本院、校内推免推荐",
            "operation_id": "retry-after-interrupt",
        },
    )
    assert retried.status_code == 200, retried.text
    retried_run = retried.json()["run"]
    assert retried_run["run_id"] != "run-interrupted"
    assert retried_run["status"] == "等待确认"


def test_historical_fact_access_failure_can_be_read(
    client: TestClient, admin: psycopg.Connection
) -> None:
    from psycopg.types.json import Jsonb

    matter_id = _create_matter(client)
    failure = {"code": "CONSENT_REQUIRED_OR_REVOKED", "message": "缺少有效授权"}
    run_id = "run-prior-fact-access"
    checkpoint = {
        "run_id": run_id,
        "user_id": str(USER_ID),
        "matter_id": matter_id,
        "workspace_version": 1,
        "status": "失败",
        "error": failure,
        "execution_records": [
            {
                "tool_name": "generate_candidate_plan",
                "auth_level": "L0",
                "input_version": 1,
                "succeeded": False,
                "error": failure,
            }
        ],
    }
    admin.execute(
        "INSERT INTO core.agent_run (run_id, matter_id, user_id, status, checkpoint) "
        "VALUES (%s, %s, %s, 'failed', %s)",
        (run_id, UUID(matter_id), USER_ID, Jsonb(checkpoint)),
    )
    response = client.get(f"/api/v1/agent-runs/{run_id}")
    assert response.status_code == 200, response.text
    run = response.json()["run"]
    assert run["status"] == "失败"
    assert run["error"]["code"] == "FACT_ACCESS_REQUIRED_OR_REVOKED"
    assert run["execution_records"][0]["error"]["code"] == run["error"]["code"]


def test_blocked_candidate_stays_pending_after_restart(
    agent_client: TestClient,
    admin: psycopg.Connection,
    database_urls: tuple[str, str],
    clock,
    login,
) -> None:
    matter_id = _create_matter(agent_client)
    _enable_fact_access(agent_client)
    created = agent_client.post(
        f"/api/v1/matters/{matter_id}/agent-runs",
        json={
            "source_urls": [SOURCE_URL],
            "publisher": "福州大学数学与统计学院",
            "scope": "2027 届、本院、校内推免推荐",
            "operation_id": "restart-block-operation-1",
        },
    )
    assert created.status_code == 200, created.text
    run = created.json()["run"]
    assert run["status"] == "等待确认"

    admin.execute("UPDATE ops.source SET auto_check_status = 'conflict'")

    app_url, _ = database_urls
    restarted_app = create_app(
        Settings(
            database_url=app_url,
            timezone="Asia/Shanghai",
        ),
        clock=clock,
    )
    with TestClient(
        restarted_app, headers={"Origin": "http://testserver"}
    ) as restarted:
        login(restarted)
        confirmed = restarted.post(
            f"/api/v1/agent-runs/{run['run_id']}/confirm",
            json={"candidate_version": 1},
            headers={"Idempotency-Key": "88888888-8888-7888-8888-888888888888"},
        )
        assert confirmed.status_code == 200, confirmed.text
        blocked = confirmed.json()["run"]
        assert blocked["status"] == "等待确认"
        assert blocked["error"]["details"]["backend_code"] == "source_unavailable"

        plan = restarted.get(f"/api/v1/candidate-plans/{run['persisted_plan_id']}")
        assert plan.status_code == 200, plan.text
        assert plan.json()["plan"]["status"] == "pending"


def test_unknown_run_returns_not_found(agent_client: TestClient) -> None:
    response = agent_client.get("/api/v1/agent-runs/run-missing")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "agent_run_not_found"


def test_agent_run_records_confirmed_rank_fact(
    agent_client: TestClient, admin: psycopg.Connection
) -> None:
    state = cast(FastAPI, agent_client.app).state.replay_state
    state.requirement_field_key = "gpa.rank"
    matter_id = _create_matter(agent_client)
    saved = _save_fact(
        agent_client,
        category="academic",
        fact_key="gpa.rank",
        value={"position": 5, "cohort_size": 120},
    )
    assert saved.status_code == 201, saved.text
    fact = saved.json()["fact"]
    _enable_fact_access(agent_client)

    created = agent_client.post(
        f"/api/v1/matters/{matter_id}/agent-runs",
        json={
            "source_urls": [SOURCE_URL],
            "publisher": "福州大学数学与统计学院",
            "scope": "2027 届、本院、校内推免推荐",
            "operation_id": "rank-fact-operation",
        },
    )
    assert created.status_code == 200, created.text
    run = created.json()["run"]
    assert run["status"] == "等待确认", run["error"]

    plan_row = admin.execute(
        "SELECT basis_input FROM core.candidate_plan WHERE id = %s",
        (UUID(run["persisted_plan_id"]),),
    ).fetchone()
    assert plan_row is not None
    assert plan_row[0]["confirmed_facts"] == [
        {
            "fact_key": "gpa.rank",
            "fact_id": fact["fact_id"],
            "version_no": 1,
            "value_hash": fact["value_hash"],
        }
    ]


def test_agent_run_rejects_fact_version_change_at_persistence(
    agent_client: TestClient, admin: psycopg.Connection
) -> None:
    state = cast(FastAPI, agent_client.app).state.replay_state
    state.requirement_field_key = "gpa.rank"
    matter_id = _create_matter(agent_client)
    saved = _save_fact(
        agent_client,
        category="academic",
        fact_key="gpa.rank",
        value={"position": 5, "cohort_size": 120},
    )
    assert saved.status_code == 201, saved.text

    def change_fact() -> None:
        state.before_candidate_plan = None
        changed = _save_fact(
            agent_client,
            category="academic",
            fact_key="gpa.rank",
            value={"position": 8, "cohort_size": 120},
        )
        assert changed.status_code == 200, changed.text
        assert changed.json()["fact"]["version_no"] == 2

    state.before_candidate_plan = change_fact
    created = agent_client.post(
        f"/api/v1/matters/{matter_id}/agent-runs",
        json={
            "source_urls": [SOURCE_URL],
            "publisher": "福州大学数学与统计学院",
            "scope": "2027 届、本院、校内推免推荐",
            "operation_id": "rank-version-conflict",
        },
    )
    assert created.status_code == 200, created.text
    run = created.json()["run"]
    assert run["status"] == "失败"
    assert run["error"]["code"] == "VERSION_CONFLICT"
    assert [entry["fact_key"] for entry in run["error"]["details"]["stale_facts"]] == [
        "gpa.rank"
    ]
    assert run["persisted_plan_id"] is None

    plan_count = admin.execute(
        "SELECT count(*) FROM core.candidate_plan WHERE matter_id = %s",
        (UUID(matter_id),),
    ).fetchone()
    assert plan_count is not None
    assert plan_count[0] == 0

    requirements = admin.execute(
        "SELECT extract_status FROM core.requirement WHERE matter_id = %s",
        (UUID(matter_id),),
    ).fetchall()
    assert requirements
    assert {row[0] for row in requirements} == {"rejected"}
    assert _task_count(admin, matter_id) == 0


def test_agent_run_rejects_managed_fact_payload(agent_client: TestClient) -> None:
    matter_id = _create_matter(agent_client)
    _enable_fact_access(agent_client)
    response = agent_client.post(
        f"/api/v1/matters/{matter_id}/agent-runs",
        json={
            "source_urls": [SOURCE_URL],
            "publisher": "福州大学数学与统计学院",
            "scope": "2027 届、本院、校内推免推荐",
            "confirmed_facts": {"gpa.rank": {"percentile": 4.2}},
            "operation_id": "managed-fact-payload",
        },
    )
    assert response.status_code == 422, response.text
    error = response.json()["error"]
    assert error["code"] == "managed_fact_key"
    assert error["details"] == {"fact_keys": ["gpa.rank"]}


def _wait_for_waiting_advisory_lock(
    admin: psycopg.Connection, timeout: float = 10.0
) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        row = admin.execute(
            "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted"
        ).fetchone()
        assert row is not None
        if row[0]:
            return
        time.sleep(0.05)
    raise AssertionError("并发启动请求未等待操作锁")


def _task_count(admin: psycopg.Connection, matter_id: str) -> int:
    row = admin.execute(
        "SELECT count(*) FROM core.task WHERE matter_id = %s",
        (UUID(matter_id),),
    ).fetchone()
    assert row is not None
    return int(row[0])


def _create_matter(client: TestClient) -> str:
    created = client.post(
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
    assert created.status_code == 201, created.text
    return created.json()["matter"]["id"]


def _save_fact(
    client: TestClient,
    *,
    category: str,
    fact_key: str,
    value: dict,
    title: str | None = None,
):
    facts = client.get("/api/v1/facts", params={"category": category}).json()["facts"]
    existing = next(
        (
            fact
            for fact in facts
            if fact["fact_key"] == fact_key
            and (title is None or fact.get("title") == title)
        ),
        None,
    )
    payload: dict = {"category": category, "fact_key": fact_key, "value": value}
    if title is not None:
        payload["title"] = title
    if existing is not None:
        return client.put(f"/api/v1/facts/{existing['fact_id']}", json=payload)
    return client.post("/api/v1/facts", json=payload)


def _enable_fact_access(client: TestClient) -> str:
    response = client.put("/api/v1/model-fact-access", json={"enabled": True})
    assert response.status_code == 200, response.text
    return response.json()["consent"]["consent_id"]


def _create_fact_access_grant(
    client: TestClient,
    matter_id: str,
    *,
    operation_type: str = "agent_run",
    fact_ids: list[str] | None = None,
):
    payload: dict[str, Any] = {
        "operation_type": operation_type,
        "operation_ref": matter_id,
    }
    if fact_ids is not None:
        payload["fact_ids"] = fact_ids
    return client.post("/api/v1/model-fact-access-grants", json=payload)
