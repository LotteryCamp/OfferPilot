"""End-to-end tests for matter, source, candidate, decision, and task flows."""

from __future__ import annotations

import gzip
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from threading import Barrier
from typing import Any
from uuid import UUID

import psycopg
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.routers.deps import get_source_reader
from backend.sources import PublicSourceResult, parse_public_html

FX_URL = "https://math.fzu.edu.cn/info/1171/10393.htm"
FX_TEXT = (
    "（5）符合推荐条件的学生，由本人自愿向学院提出申请，并于2026年9月10日"
    "下午15:00前提交《推荐免试攻读研究生资格申请表》以及相应科研成果和学科"
    "竞赛等奖项证明材料及成绩单（符合推免条件但放弃的同学需要提供放弃推免资格"
    "承诺书，本人签字按手印）。"
)
FX_HASH = "34599dc85bf72ca19837918f55c7cd275b9505bde994bbbea898ac7fa7b3abea"

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "sources"
NOTICE_HTML = FIXTURES / "fzu_notice.html.gz"
NOTICE_PROVENANCE = json.loads(
    (FIXTURES / "fzu_notice_provenance.json").read_text(encoding="utf-8")
)


def test_create_and_read_matter(client: TestClient) -> None:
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
    matter = created.json()["matter"]
    assert matter["status"] == "draft"
    assert matter["tasks"] == {"total": 0, "done": 0, "open": 0}

    read = client.get(f"/api/v1/matters/{matter['id']}")
    assert read.status_code == 200
    assert read.json()["matter"]["goal"] == matter["goal"]

    listed = client.get("/api/v1/matters")
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()["matters"]] == [matter["id"]]


def test_matter_purpose_requires_matching_school(client: TestClient) -> None:
    missing_target = client.post(
        "/api/v1/matters",
        json={
            "goal": "申请外校接收",
            "type_code": "pre_recommend",
            "scope_year": 2027,
            "scope_attrs": {"purpose": "admission", "home_school": "福州大学"},
        },
    )
    assert missing_target.status_code == 422, missing_target.text
    assert missing_target.json()["error"]["code"] == "validation_error"

    recommendation = client.post(
        "/api/v1/matters",
        json={
            "goal": "申请本校推免",
            "type_code": "pre_recommend",
            "scope_year": 2027,
            "scope_attrs": {
                "purpose": "recommendation",
                "home_school": "福州大学",
                "college": "数学与统计学院",
            },
        },
    )
    assert recommendation.status_code == 201, recommendation.text
    assert recommendation.json()["matter"]["scope_attrs"]["home_school"] == "福州大学"

    admission = client.post(
        "/api/v1/matters",
        json={
            "goal": "申请厦门大学接收",
            "type_code": "pre_recommend",
            "scope_year": 2027,
            "scope_attrs": {
                "purpose": "admission",
                "home_school": "福州大学",
                "target_school": "厦门大学",
                "program": "计算机科学与技术",
            },
        },
    )
    assert admission.status_code == 201, admission.text
    assert admission.json()["matter"]["scope_attrs"]["target_school"] == "厦门大学"


def test_source_requirement_and_plan_read(client: TestClient) -> None:
    matter_id = _create_matter(client)
    source = _create_source(client, matter_id)
    assert source["snapshot"]["content_hash"] == FX_HASH
    requirement = _create_requirement(client, matter_id, source)
    plan = _create_plan(client, matter_id, source, requirement)

    sources = client.get(f"/api/v1/matters/{matter_id}/sources")
    assert sources.status_code == 200, sources.text
    source_body = sources.json()["sources"][0]
    assert source_body["url"] == FX_URL
    assert source_body["snapshots"][0]["title"].startswith("福州大学")
    assert source_body["snapshots"][0]["is_current"] is True
    assert source_body["snapshots"][0]["requirements"][0]["field_key"] == (
        "application.deadline"
    )
    assert (
        source_body["snapshots"][0]["requirements"][0]["evidence"][0]["locator"]
        == "第（5）项"
    )
    assert source_body["snapshots"][0]["requirements"][0]["self_check"] is None

    detail = client.get(f"/api/v1/candidate-plans/{plan['plan']['id']}")
    assert detail.status_code == 200, detail.text
    plan_body = detail.json()["plan"]
    assert plan_body["status"] == "pending"
    assert [item["title"] for item in plan_body["items"]] == [
        "提交申请表",
        "准备成绩单",
    ]
    assert plan_body["items"][1]["depends_on_item_ids"] == [plan_body["items"][0]["id"]]
    assert plan_body["items"][0]["sources"][0]["quote"] == FX_TEXT


def test_reject_does_not_create_tasks(client: TestClient) -> None:
    matter_id = _create_matter(client)
    source = _create_source(client, matter_id)
    requirement = _create_requirement(client, matter_id, source)
    plan = _create_plan(client, matter_id, source, requirement)
    plan_id = plan["plan"]["id"]

    response = client.post(
        f"/api/v1/candidate-plans/{plan_id}/reject",
        headers={"Idempotency-Key": "11111111-1111-7111-8111-111111111111"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "rejected"
    assert body["decision"]["decision"] == "rejected"
    assert body["tasks"] == []

    detail = client.get(f"/api/v1/candidate-plans/{plan_id}").json()["plan"]
    assert detail["status"] == "rejected"
    assert detail["decision"]["decision"] == "rejected"
    assert detail["tasks"] == []
    assert client.get(f"/api/v1/matters/{matter_id}/tasks").json()["tasks"] == []


def test_confirm_is_idempotent_and_tasks_trace_sources(
    client: TestClient,
) -> None:
    matter_id = _create_matter(client)
    source = _create_source(client, matter_id)
    requirement = _create_requirement(client, matter_id, source)
    plan = _create_plan(client, matter_id, source, requirement)
    plan_id = plan["plan"]["id"]
    key = "22222222-2222-7222-8222-222222222222"

    first = client.post(
        f"/api/v1/candidate-plans/{plan_id}/confirm",
        headers={"Idempotency-Key": key},
    )
    assert first.status_code == 200, first.text
    first_body = first.json()
    assert first_body["status"] == "confirmed"
    assert len(first_body["tasks"]) == 2
    assert first_body["replayed"] is False
    first_task_ids = [task["id"] for task in first_body["tasks"]]

    replay = client.post(
        f"/api/v1/candidate-plans/{plan_id}/confirm",
        headers={"Idempotency-Key": key},
    )
    assert replay.status_code == 200, replay.text
    replay_body = replay.json()
    assert replay_body["replayed"] is True
    assert [task["id"] for task in replay_body["tasks"]] == first_task_ids

    conflict = client.post(
        f"/api/v1/candidate-plans/{plan_id}/confirm",
        headers={"Idempotency-Key": "33333333-3333-7333-8333-333333333333"},
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "plan_already_decided"

    tasks = client.get(f"/api/v1/matters/{matter_id}/tasks").json()["tasks"]
    assert len(tasks) == 2
    assert [task["title"] for task in tasks] == ["提交申请表", "准备成绩单"]
    application_task = next(task for task in tasks if task["title"] == "提交申请表")
    assert application_task["official_deadline_at"] == "2026-09-10T07:00:00+00:00"
    assert application_task["sources"][0]["locator"] == "第（5）项"
    assert application_task["sources"][0]["quote"] == FX_TEXT

    matter = client.get(f"/api/v1/matters/{matter_id}").json()["matter"]
    assert matter["tasks"] == {"total": 2, "done": 0, "open": 2}
    assert matter["latest_plan"]["status"] == "confirmed"


def test_critical_basis_gap_blocks_confirm(client: TestClient) -> None:
    matter_id = _create_matter(client)
    source = _create_source(client, matter_id)
    requirement = _create_requirement(
        client,
        matter_id,
        source,
        self_check={
            "conclusion": "needs_user_review",
            "reason": "材料范围表述需核对",
            "gaps": [
                {
                    "gap_type": "ambiguous_clause",
                    "description": "材料范围表述需核对",
                    "locator": "第（5）项",
                    "source_id": source["source"]["id"],
                    "snapshot_id": source["snapshot"]["id"],
                }
            ],
        },
    )
    plan = _create_plan(client, matter_id, source, requirement)

    response = client.post(
        f"/api/v1/candidate-plans/{plan['plan']['id']}/confirm",
        headers={"Idempotency-Key": "55555555-5555-7555-8555-555555555555"},
    )
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "basis_unresolved"
    detail = client.get(f"/api/v1/candidate-plans/{plan['plan']['id']}").json()
    assert detail["plan"]["status"] == "pending"


def test_missing_basis_gap_blocks_confirm(client: TestClient) -> None:
    matter_id = _create_matter(client)
    source = _create_source(client, matter_id)
    requirement = _create_requirement(
        client,
        matter_id,
        source,
        self_check={
            "conclusion": "missing_info",
            "reason": "缺少来源依据",
            "missing_fields": [],
            "gaps": [
                {
                    "gap_type": "missing_basis",
                    "description": "缺少来源依据",
                    "locator": "第（5）项",
                    "source_id": source["source"]["id"],
                    "snapshot_id": source["snapshot"]["id"],
                }
            ],
        },
    )
    plan = _create_plan(client, matter_id, source, requirement)

    response = client.post(
        f"/api/v1/candidate-plans/{plan['plan']['id']}/confirm",
        headers={"Idempotency-Key": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1"},
    )
    assert response.status_code == 409, response.text
    error = response.json()["error"]
    assert error["code"] == "basis_unresolved"
    assert error["details"]["gaps"][0]["gap_type"] == "missing_basis"
    detail = client.get(f"/api/v1/candidate-plans/{plan['plan']['id']}").json()
    assert detail["plan"]["status"] == "pending"


def test_plan_level_missing_basis_gap_blocks_confirm(client: TestClient) -> None:
    matter_id = _create_matter(client)
    source = _create_source(client, matter_id)
    requirement = _create_requirement(client, matter_id, source)
    plan = _create_plan(
        client,
        matter_id,
        source,
        requirement,
        gaps=[
            {
                "gap_type": "missing_basis",
                "description": "缺少校级推免细则",
                "locator": None,
                "source_id": source["source"]["id"],
                "snapshot_id": source["snapshot"]["id"],
            }
        ],
    )
    assert plan["plan"]["gaps"] == [
        {
            "gap_type": "missing_basis",
            "description": "缺少校级推免细则",
            "locator": None,
            "source_id": source["source"]["id"],
            "snapshot_id": source["snapshot"]["id"],
        }
    ]

    detail = client.get(f"/api/v1/candidate-plans/{plan['plan']['id']}").json()
    assert detail["plan"]["gaps"] == plan["plan"]["gaps"]

    response = client.post(
        f"/api/v1/candidate-plans/{plan['plan']['id']}/confirm",
        headers={"Idempotency-Key": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa2"},
    )
    assert response.status_code == 409, response.text
    error = response.json()["error"]
    assert error["code"] == "basis_unresolved"
    assert error["details"]["gaps"][0]["gap_type"] == "missing_basis"
    detail = client.get(f"/api/v1/candidate-plans/{plan['plan']['id']}").json()
    assert detail["plan"]["status"] == "pending"


def test_plan_level_non_critical_gaps_allow_confirm(client: TestClient) -> None:
    matter_id = _create_matter(client)
    source = _create_source(client, matter_id)
    requirement = _create_requirement(client, matter_id, source)
    plan = _create_plan(
        client,
        matter_id,
        source,
        requirement,
        gaps=[
            {
                "gap_type": "missing_attachment",
                "description": "来源缺少附件：成绩折算说明",
                "locator": None,
                "source_id": source["source"]["id"],
                "snapshot_id": source["snapshot"]["id"],
            },
            {
                "gap_type": "missing_personal_fact",
                "description": "待补充英语水平",
                "locator": None,
                "source_id": source["source"]["id"],
                "snapshot_id": source["snapshot"]["id"],
            },
        ],
    )

    response = client.post(
        f"/api/v1/candidate-plans/{plan['plan']['id']}/confirm",
        headers={"Idempotency-Key": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa3"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "confirmed"


def test_missing_personal_fact_allows_confirm(client: TestClient) -> None:
    matter_id = _create_matter(client)
    source = _create_source(client, matter_id)
    requirement = _create_requirement(
        client,
        matter_id,
        source,
        self_check={
            "conclusion": "missing_info",
            "reason": "待补充英语水平",
            "missing_fields": ["cet6"],
            "gaps": [
                {
                    "gap_type": "missing_personal_fact",
                    "description": "待补充英语水平",
                    "locator": "第（5）项",
                    "source_id": source["source"]["id"],
                    "snapshot_id": source["snapshot"]["id"],
                }
            ],
        },
    )
    plan = _create_plan(client, matter_id, source, requirement)

    response = client.post(
        f"/api/v1/candidate-plans/{plan['plan']['id']}/confirm",
        headers={"Idempotency-Key": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbb2"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "confirmed"
    assert len(body["tasks"]) == 2


def test_source_doubt_blocks_confirm(client: TestClient) -> None:
    matter_id = _create_matter(client)
    payload = _source_payload()
    payload["auto_check_status"] = "conflict"
    source = client.post(f"/api/v1/matters/{matter_id}/sources", json=payload).json()
    requirement = _create_requirement(client, matter_id, source)
    plan = _create_plan(client, matter_id, source, requirement)

    response = client.post(
        f"/api/v1/candidate-plans/{plan['plan']['id']}/confirm",
        headers={"Idempotency-Key": "66666666-6666-7666-8666-666666666666"},
    )
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "source_unavailable"
    assert response.json()["error"]["details"]["source_ids"] == [source["source"]["id"]]


def test_basis_change_expires_plan(
    client: TestClient, admin: psycopg.Connection
) -> None:
    matter_id = _create_matter(client)
    source = _create_source(client, matter_id)
    requirement = _create_requirement(client, matter_id, source)
    plan = _create_plan(client, matter_id, source, requirement)
    plan_id = plan["plan"]["id"]

    admin.execute(
        "UPDATE ops.source SET status = 'withdrawn' WHERE id = %s",
        (UUID(source["source"]["id"]),),
    )

    response = client.post(
        f"/api/v1/candidate-plans/{plan_id}/confirm",
        headers={"Idempotency-Key": "44444444-4444-7444-8444-444444444444"},
    )
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "basis_changed"

    detail = client.get(f"/api/v1/candidate-plans/{plan_id}").json()["plan"]
    assert detail["status"] == "expired"
    assert detail["expired_at"] is not None
    assert detail["decision"] is None
    assert detail["tasks"] == []


def test_official_deadline_passed_blocks_confirm(
    client: TestClient, clock, login
) -> None:
    matter_id = _create_matter(client)
    source = _create_source(client, matter_id)
    requirement = _create_requirement(client, matter_id, source)
    plan = _create_plan(client, matter_id, source, requirement)
    plan_id = plan["plan"]["id"]
    clock.value = datetime(2026, 9, 11, 0, 0, tzinfo=UTC)
    login(client)

    response = client.post(
        f"/api/v1/candidate-plans/{plan_id}/confirm",
        headers={"Idempotency-Key": "55555555-5555-7555-8555-555555555555"},
    )
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "official_deadline_passed"
    detail = client.get(f"/api/v1/candidate-plans/{plan_id}").json()["plan"]
    assert detail["status"] == "pending"


def test_cross_workspace_matter_is_not_visible(
    client: TestClient, admin: psycopg.Connection
) -> None:
    other_user = UUID("99999999-9999-7999-8999-999999999999")
    other_workspace = UUID("99999999-9999-7999-8999-999999999998")
    other_matter = UUID("99999999-9999-7999-8999-999999999997")
    admin.execute(
        """
        INSERT INTO core.app_user
            (id, email, display_name, password_hash, account_type, status)
        VALUES (%s, 'other@offerpilot.local', '其他用户', 'x', 'applicant', 'active')
        """,
        (other_user,),
    )
    admin.execute(
        "INSERT INTO core.workspace (id, owner_id) VALUES (%s, %s)",
        (other_workspace, other_user),
    )
    admin.execute(
        """
        INSERT INTO core.matter
            (id, workspace_id, type_code, template_version_id, goal, status,
             scope_year, scope_attrs)
        SELECT %s, %s, 'pre_recommend', template_version.id, '其他用户的事项',
               'draft', 2027, '{}'
        FROM core.template_version
        WHERE type_code = 'pre_recommend' AND status = 'published'
        ORDER BY published_at DESC
        LIMIT 1
        """,
        (other_matter, other_workspace),
    )

    response = client.get(f"/api/v1/matters/{other_matter}")
    assert response.status_code == 404
    listed = client.get("/api/v1/matters").json()["matters"]
    assert all(item["id"] != str(other_matter) for item in listed)


def test_source_registration_versions_snapshots(client: TestClient) -> None:
    matter_id = _create_matter(client)
    first = _create_source(client, matter_id)
    _create_requirement(client, matter_id, first)
    second = client.post(
        f"/api/v1/matters/{matter_id}/sources",
        json=_source_payload(),
    )
    assert second.status_code == 201, second.text
    assert second.json()["created"] == {"source": False, "snapshot": False}
    assert second.json()["snapshot"]["id"] == first["snapshot"]["id"]

    changed = client.post(
        f"/api/v1/matters/{matter_id}/sources",
        json=_source_payload(content=FX_TEXT + "（更新）"),
    )
    assert changed.status_code == 201, changed.text
    assert changed.json()["snapshot"]["version_no"] == 2
    assert changed.json()["snapshot"]["is_current"] is True

    sources = client.get(f"/api/v1/matters/{matter_id}/sources").json()
    versions = {
        item["version_no"]: item["is_current"]
        for item in sources["sources"][0]["snapshots"]
    }
    assert versions == {1: False, 2: True}


def test_concurrent_source_registrations_share_source_and_snapshot(
    client: TestClient,
) -> None:
    matter_id = _create_matter(client)
    start = Barrier(4)

    def register(content: str) -> dict[str, Any]:
        start.wait(timeout=10)
        response = client.post(
            f"/api/v1/matters/{matter_id}/sources",
            json=_source_payload(content=content),
        )
        assert response.status_code == 201, response.text
        return response.json()

    changed_text = FX_TEXT + "（更新）"
    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(register, [FX_TEXT, changed_text] * 2))

    assert len({result["source"]["id"] for result in results}) == 1
    assert sum(result["created"]["source"] for result in results) == 1
    assert sum(result["created"]["snapshot"] for result in results) == 2
    assert results[0]["snapshot"]["id"] == results[2]["snapshot"]["id"]
    assert results[1]["snapshot"]["id"] == results[3]["snapshot"]["id"]

    sources = client.get(f"/api/v1/matters/{matter_id}/sources").json()["sources"]
    assert len(sources) == 1
    assert {
        item["version_no"]: item["is_current"] for item in sources[0]["snapshots"]
    } == {1: False, 2: True}


def _captured_notice_reader(request: dict[str, Any]) -> PublicSourceResult:
    return parse_public_html(
        gzip.decompress(NOTICE_HTML.read_bytes()),
        content_type="text/html; charset=UTF-8",
        final_url=str(request["url"]),
        request=request,
        fetched_at=datetime.fromisoformat(NOTICE_PROVENANCE["retrieved_at"]),
    )


def test_read_public_source_registers_snapshot_for_citation(
    app: FastAPI, client: TestClient
) -> None:
    app.dependency_overrides[get_source_reader] = lambda: _captured_notice_reader
    try:
        matter_id = _create_matter(client)
        request_body = {
            "url": NOTICE_PROVENANCE["url"],
            "publisher": "福州大学数学与统计学院",
            "scope_year": 2027,
            "scope": "2027 届、本院、校内推免推荐",
        }
        response = client.post(
            f"/api/v1/matters/{matter_id}/sources/read", json=request_body
        )
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["created"] == {"source": True, "snapshot": True}
        assert body["source"]["url"] == NOTICE_PROVENANCE["url"]
        assert (
            body["snapshot"]["content_hash"]
            == hashlib.sha256(body["snapshot"]["text"].encode("utf-8")).hexdigest()
        )
        assert body["snapshot"]["version_no"] == 1
        assert body["snapshot"]["published_date"] == "2026-09-08"
        assert body["snapshot"]["title"] == (
            "福州大学数学与统计学院2027年推荐优秀应届本科毕业生免试攻读研究生的工作方案"
            "-福州大学数学统计学院"
        )
        excerpt = next(
            fragment
            for fragment in body["snapshot"]["fragments"]
            if fragment["quote"].startswith("（5）")
        )
        assert excerpt["locator_kind"] == "text_span"
        assert excerpt["locator"] == "第31段，字符[0:124]"

        document = body["document"]
        assert document["source_id"] == body["source"]["id"]
        assert document["snapshot_id"] == document["source_version_id"]
        assert document["snapshot_id"] == body["snapshot"]["id"]
        assert document["version_no"] == 1
        assert document["fragments"] == body["snapshot"]["fragments"]
        assert document["is_expired"] is False

        replay = client.post(
            f"/api/v1/matters/{matter_id}/sources/read", json=request_body
        )
        assert replay.status_code == 201, replay.text
        assert replay.json()["created"] == {"source": False, "snapshot": False}
        assert replay.json()["snapshot"]["id"] == body["snapshot"]["id"]

        linked = client.get(f"/api/v1/matters/{matter_id}/sources")
        assert linked.status_code == 200, linked.text
        linked_sources = linked.json()["sources"]
        assert len(linked_sources) == 1
        assert linked_sources[0]["id"] == body["source"]["id"]
        assert linked_sources[0]["snapshots"][0]["requirements"] == []

        requirement = client.post(
            f"/api/v1/matters/{matter_id}/requirements",
            json={
                "requirements": [
                    {
                        "field_key": "application.material",
                        "label": "提交申请与材料",
                        "obligation_nature": "required",
                        "extract_status": "checked",
                        "snapshot_id": body["snapshot"]["id"],
                        "evidence": [
                            {
                                "source_id": body["source"]["id"],
                                "snapshot_id": body["snapshot"]["id"],
                                "locator_kind": excerpt["locator_kind"],
                                "locator": excerpt["locator"],
                                "quote": excerpt["quote"],
                            }
                        ],
                        "self_check": {
                            "conclusion": "needs_user_review",
                            "reason": "原文表述需结合申请材料确认",
                            "missing_fields": [],
                            "computed_deadline_at": "2026-09-10T15:00:00+08:00",
                            "gaps": [
                                {
                                    "gap_type": "ambiguous_clause",
                                    "description": "材料范围表述需核对",
                                    "locator": excerpt["locator"],
                                    "source_id": body["source"]["id"],
                                    "snapshot_id": body["snapshot"]["id"],
                                }
                            ],
                        },
                    }
                ]
            },
        )
        assert requirement.status_code == 201, requirement.text
        created_requirement = requirement.json()["requirements"][0]
        assert created_requirement["self_check"]["conclusion"] == "needs_user_review"
        assert created_requirement["self_check"]["missing_fields"] == []
        assert (
            created_requirement["self_check"]["computed_deadline_at"]
            == "2026-09-10T07:00:00+00:00"
        )

        sources = client.get(f"/api/v1/matters/{matter_id}/sources").json()["sources"]
        assert len(sources) == 1
        assert (
            sources[0]["snapshots"][0]["requirements"][0]["evidence"][0]["locator"]
            == excerpt["locator"]
        )
        self_check = sources[0]["snapshots"][0]["requirements"][0]["self_check"]
        assert self_check["conclusion"] == "needs_user_review"
        assert self_check["reason"] == "原文表述需结合申请材料确认"
        assert self_check["missing_fields"] == []
        assert self_check["computed_deadline_at"] == "2026-09-10T07:00:00+00:00"
        assert self_check["gaps"][0]["gap_type"] == "ambiguous_clause"
    finally:
        app.dependency_overrides.clear()


def test_read_public_source_reports_unreadable_source(
    client: TestClient,
) -> None:
    matter_id = _create_matter(client)
    response = client.post(
        f"/api/v1/matters/{matter_id}/sources/read",
        json={
            "url": "http://127.0.0.1/notice",
            "publisher": "福州大学",
            "scope_year": 2027,
        },
    )
    assert response.status_code == 422, response.text
    error = response.json()["error"]
    assert error["code"] == "source_read_failed"
    assert error["details"] == {"code": "unsafe_url", "retryable": False}


def test_read_public_source_requires_owned_matter(client: TestClient) -> None:
    response = client.post(
        "/api/v1/matters/aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa/sources/read",
        json={
            "url": NOTICE_PROVENANCE["url"],
            "publisher": "福州大学数学与统计学院",
            "scope_year": 2027,
        },
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "matter_not_found"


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


def _source_payload(content: str = FX_TEXT) -> dict:
    return {
        "url": FX_URL,
        "publisher": "福州大学数学与统计学院",
        "title": "福州大学数学与统计学院2027年推荐优秀应届本科毕业生免试攻读研究生的工作方案",
        "scope": "2027 届、本院、校内推免推荐",
        "scope_year": 2027,
        "published_date": "2026-09-08",
        "content": content,
        "fragments": [
            {
                "locator_kind": "section",
                "locator": "第（5）项",
                "quote": content,
            }
        ],
    }


def _create_source(client: TestClient, matter_id: str) -> dict:
    response = client.post(
        f"/api/v1/matters/{matter_id}/sources",
        json=_source_payload(),
    )
    assert response.status_code == 201, response.text
    return response.json()


def _create_requirement(
    client: TestClient,
    matter_id: str,
    source: dict,
    *,
    self_check: dict[str, Any] | None = None,
) -> dict:
    item: dict[str, Any] = {
        "field_key": "application.deadline",
        "label": "提交申请与材料截止",
        "obligation_nature": "required",
        "extract_status": "checked",
        "scope": "2027 届、本院",
        "value_text": "2026-09-10T15:00:00+08:00",
        "value_type": "text",
        "confidence": 0.9,
        "snapshot_id": source["snapshot"]["id"],
        "evidence": [
            {
                "source_id": source["source"]["id"],
                "snapshot_id": source["snapshot"]["id"],
                "locator_kind": "section",
                "locator": "第（5）项",
                "quote": FX_TEXT,
            }
        ],
    }
    if self_check is not None:
        item["self_check"] = self_check
    response = client.post(
        f"/api/v1/matters/{matter_id}/requirements",
        json={"requirements": [item]},
    )
    assert response.status_code == 201, response.text
    return response.json()["requirements"][0]


def _create_plan(
    client: TestClient,
    matter_id: str,
    source: dict,
    requirement: dict,
    *,
    gaps: list[dict[str, Any]] | None = None,
) -> dict:
    citation = {
        "source_id": source["source"]["id"],
        "snapshot_id": source["snapshot"]["id"],
        "locator_kind": "section",
        "locator": "第（5）项",
        "quote": FX_TEXT,
    }
    response = client.post(
        f"/api/v1/matters/{matter_id}/candidate-plans",
        json={
            "items": [
                {
                    "client_item_id": "t1",
                    "title": "提交申请表",
                    "detail": "按学院要求提交资格申请表",
                    "obligation_nature": "required",
                    "official_deadline_date": "2026-09-10",
                    "official_deadline_at": "2026-09-10T15:00:00+08:00",
                    "suggested_date": "2026-09-09",
                    "depends_on": [],
                    "evidence_required": True,
                    "requirement_id": requirement["id"],
                    "sources": [citation],
                },
                {
                    "client_item_id": "t2",
                    "title": "准备成绩单",
                    "obligation_nature": "required",
                    "official_deadline_date": "2026-09-10",
                    "suggested_date": "2026-09-09",
                    "depends_on": ["t1"],
                    "evidence_required": True,
                    "sources": [citation],
                },
            ],
            "gaps": gaps or [],
        },
    )
    assert response.status_code == 201, response.text
    return response.json()
