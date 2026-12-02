"""End-to-end tests for private matter materials."""

from __future__ import annotations

from io import BytesIO
from typing import Any
from uuid import UUID, uuid4

import pytest
from docx import Document
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import create_app
from backend.materials import (
    DraftBlockResult,
    LocalMaterialExportStorage,
    MaterialDraftError,
    MaterialDraftInput,
    MaterialDraftOutput,
)


class FakeDrafter:
    def __init__(self) -> None:
        self.calls: list[MaterialDraftInput] = []
        self.response: MaterialDraftOutput | None = None
        self.error: MaterialDraftError | None = None

    def draft(self, payload: MaterialDraftInput) -> MaterialDraftOutput:
        self.calls.append(payload)
        if self.error is not None:
            raise self.error
        assert self.response is not None
        return self.response


@pytest.fixture()
def material_client(
    database_urls: tuple[str, str],
    admin: Any,
    clock: Any,
    tmp_path: Any,
    login: Any,
) -> Any:
    app_url, _ = database_urls
    drafter = FakeDrafter()
    app: FastAPI = create_app(
        Settings(database_url=app_url, timezone="Asia/Shanghai"),
        clock=clock,
        material_drafter=drafter,
        material_export_storage=LocalMaterialExportStorage(tmp_path / "exports"),
    )
    with TestClient(app, headers={"Origin": "http://testserver"}) as client:
        login(client)
        yield client, drafter


def test_manual_version_finalize_export_and_idempotency(
    material_client: Any,
) -> None:
    client, _ = material_client
    matter_id = _create_matter(client)
    material = _create_material(client, matter_id)
    material_id = material["material_id"]

    create_key = str(uuid4())
    version = _create_manual_version(
        client,
        material_id,
        blocks=[{"title": "正文", "text": "初稿文本"}],
        key=create_key,
    )
    assert version["version_no"] == 1
    assert version["status"] == "draft"
    assert version["fact_access_mode"] == "none"
    assert version["is_current"] is True
    assert version["block_count"] == 1
    assert version["blocks"][0]["decision"] is None
    assert version["blocks"][0]["suggestion"] is None
    block_id = version["blocks"][0]["block_id"]

    replay = _create_manual_version(
        client,
        material_id,
        blocks=[{"title": "正文", "text": "初稿文本"}],
        key=create_key,
    )
    assert replay["version_id"] == version["version_id"]

    other_material = _create_material(client, matter_id, material_type="推荐信")
    conflict = client.post(
        f"/api/v1/materials/{other_material['material_id']}/versions/manual",
        headers={"Idempotency-Key": create_key},
        json={"blocks": [{"text": "另一份材料"}]},
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "operation_conflict"

    detail = client.get(f"/api/v1/materials/{material_id}").json()["material"]
    assert detail["material_type"] == "个人陈述"
    assert detail["current_version"]["version_id"] == version["version_id"]
    assert detail["latest_final_version"] is None
    assert len(detail["versions"]) == 1

    listing = client.get(f"/api/v1/matters/{matter_id}/materials")
    assert listing.status_code == 200, listing.text
    assert len(listing.json()["materials"]) == 2
    assert listing.json()["materials"][0]["versions"] == []

    patched = client.patch(
        f"/api/v1/material-versions/{version['version_id']}/blocks/{block_id}",
        json={"text": "定稿文本"},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["block"]["text"] == "定稿文本"
    assert patched.json()["version"]["block_count"] == 1

    final = _finalize(client, version["version_id"], contribution_confirmed=True)
    assert final["status"] == "final"
    assert final["authors"] == "演示用户"
    assert final["finalized_at"] is not None

    again = client.post(
        f"/api/v1/material-versions/{version['version_id']}/finalize",
        headers={"Idempotency-Key": str(uuid4())},
        json={"contribution_confirmed": True},
    )
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "material_version_not_draft"

    export = _create_export(client, version["version_id"])
    assert export["is_draft"] is False
    assert export["filename"] == "个人陈述-v1.docx"
    assert export["byte_size"] > 0

    download = client.get(export["download_path"])
    assert download.status_code == 200, download.text
    assert download.content.startswith(b"PK")
    assert download.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument"
    )
    assert download.headers["etag"] == export["content_hash"]
    document = Document(BytesIO(download.content))
    text = "\n".join(paragraph.text for paragraph in document.paragraphs)
    assert "定稿文本" in text
    assert "未定稿" not in text


def test_model_draft_requires_fact_access_and_replays(
    material_client: Any,
) -> None:
    client, drafter = material_client
    matter_id = _create_matter(client)
    material_id = _create_material(client, matter_id)["material_id"]
    fact_id = _create_fact(client)

    blocked = client.post(
        f"/api/v1/materials/{material_id}/versions",
        headers={"Idempotency-Key": str(uuid4())},
        json={"fact_ids": [fact_id]},
    )
    assert blocked.status_code == 422
    assert blocked.json()["error"]["code"] == "fact_access_required"
    assert drafter.calls == []

    _enable_standing_access(client)
    drafter.response = MaterialDraftOutput(
        blocks=[
            DraftBlockResult(
                title="个人陈述",
                candidate_text="我立志从事运筹优化研究。",
                fact_refs=[UUID(fact_id)],
            )
        ],
        missing_fact_keys=[],
    )
    key = str(uuid4())
    response = client.post(
        f"/api/v1/materials/{material_id}/versions",
        headers={"Idempotency-Key": key},
        json={"fact_ids": [fact_id]},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["fact_access_mode"] == "standing"
    assert body["replayed"] is False
    version = body["version"]
    assert version["version_no"] == 1
    assert version["blocks"][0]["text"] == "我立志从事运筹优化研究。"
    assert version["blocks"][0]["decision"] is None
    assert version["blocks"][0]["suggestion"] is None
    assert drafter.calls[0].mode == "draft"
    assert drafter.calls[0].facts[0].fact_id == UUID(fact_id)

    replay = client.post(
        f"/api/v1/materials/{material_id}/versions",
        headers={"Idempotency-Key": key},
        json={"fact_ids": [fact_id]},
    )
    assert replay.status_code == 201, replay.text
    assert replay.json()["replayed"] is True
    assert replay.json()["version"]["version_id"] == version["version_id"]
    assert len(drafter.calls) == 1

    export = _create_export(client, version["version_id"])
    assert export["is_draft"] is True
    assert export["filename"] == "个人陈述-v1-未定稿.docx"
    document = Document(BytesIO(client.get(export["download_path"]).content))
    text = "\n".join(paragraph.text for paragraph in document.paragraphs)
    assert "未定稿" in text


def test_revision_keeps_unselected_blocks_and_requires_decisions(
    material_client: Any,
) -> None:
    client, drafter = material_client
    matter_id = _create_matter(client)
    material_id = _create_material(client, matter_id)["material_id"]
    fact_id = _create_fact(client)
    _enable_standing_access(client)

    base = _create_manual_version(
        client,
        material_id,
        blocks=[
            {"title": "第一段", "text": "基线一"},
            {"title": "第二段", "text": "基线二"},
        ],
        key=str(uuid4()),
    )
    first_block = base["blocks"][0]["block_id"]
    second_block = base["blocks"][1]["block_id"]
    drafter.response = MaterialDraftOutput(
        blocks=[
            DraftBlockResult(
                block_id=UUID(first_block),
                candidate_text="改写一",
                reason="补充科研经历",
                fact_refs=[UUID(fact_id)],
            )
        ]
    )
    response = client.post(
        f"/api/v1/materials/{material_id}/versions",
        headers={"Idempotency-Key": str(uuid4())},
        json={
            "base_version_id": base["version_id"],
            "block_ids": [first_block],
            "fact_ids": [fact_id],
        },
    )
    assert response.status_code == 201, response.text
    version = response.json()["version"]
    blocks = {block["block_id"]: block for block in version["blocks"]}
    assert blocks[first_block]["text"] == "基线一"
    assert blocks[first_block]["decision"] == "pending"
    assert blocks[first_block]["suggestion"]["candidate_text"] == "改写一"
    assert blocks[second_block]["text"] == "基线二"
    assert blocks[second_block]["decision"] is None
    assert version["pending_block_count"] == 1
    assert drafter.calls[-1].mode == "revision"
    assert drafter.calls[-1].selected_block_ids == [UUID(first_block)]

    pending = client.post(
        f"/api/v1/material-versions/{version['version_id']}/finalize",
        headers={"Idempotency-Key": str(uuid4())},
        json={"contribution_confirmed": True},
    )
    assert pending.status_code == 409
    assert pending.json()["error"]["code"] == "material_pending_blocks"
    assert pending.json()["error"]["details"]["block_ids"] == [first_block]

    accepted = client.patch(
        f"/api/v1/material-versions/{version['version_id']}/blocks/{first_block}",
        json={"decision": "accepted"},
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["block"]["text"] == "改写一"
    assert accepted.json()["block"]["decision"] == "accepted"
    assert accepted.json()["version"]["pending_block_count"] == 0

    final = _finalize(client, version["version_id"], contribution_confirmed=True)
    assert final["status"] == "final"
    assert final["blocks"][0]["text"] == "改写一"


def test_finalize_rejects_stale_fact_versions(
    material_client: Any,
) -> None:
    client, drafter = material_client
    matter_id = _create_matter(client)
    material_id = _create_material(client, matter_id)["material_id"]
    fact = _create_fact(client, return_fact=True)
    fact_id = fact["fact_id"]
    _enable_standing_access(client)

    drafter.response = MaterialDraftOutput(
        blocks=[
            DraftBlockResult(
                candidate_text="排名位于专业前 10%。",
                fact_refs=[UUID(fact_id)],
            )
        ]
    )
    response = client.post(
        f"/api/v1/materials/{material_id}/versions",
        headers={"Idempotency-Key": str(uuid4())},
        json={"fact_ids": [fact_id]},
    )
    assert response.status_code == 201, response.text
    version_id = response.json()["version"]["version_id"]

    updated = client.put(
        f"/api/v1/facts/{fact_id}",
        json={
            "category": "academic",
            "fact_key": "gpa.rank",
            "value": {"position": 4, "cohort_size": 120},
        },
    )
    assert updated.status_code == 200, updated.text

    stale = client.post(
        f"/api/v1/material-versions/{version_id}/finalize",
        headers={"Idempotency-Key": str(uuid4())},
        json={"contribution_confirmed": True},
    )
    assert stale.status_code == 409
    error = stale.json()["error"]
    assert error["code"] == "material_basis_changed"
    assert error["details"]["stale_facts"][0]["change"] == "version_changed"

    fetched = client.get(f"/api/v1/material-versions/{version_id}")
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["version"]["stale_facts"][0]["fact_key"] == "gpa.rank"


def test_revision_inherits_base_fact_basis(material_client: Any) -> None:
    client, drafter = material_client
    matter_id = _create_matter(client)
    material_id = _create_material(client, matter_id)["material_id"]
    rank_fact = _create_fact(client, return_fact=True)["fact_id"]
    score_fact = _create_fact(
        client,
        fact_key="gpa.score",
        value={"value": 3.8},
        return_fact=True,
    )["fact_id"]
    _enable_standing_access(client)

    drafter.response = MaterialDraftOutput(
        blocks=[
            DraftBlockResult(
                candidate_text="排名位于专业前 10%。",
                fact_refs=[UUID(rank_fact)],
            )
        ]
    )
    base = client.post(
        f"/api/v1/materials/{material_id}/versions",
        headers={"Idempotency-Key": str(uuid4())},
        json={"fact_ids": [rank_fact]},
    )
    assert base.status_code == 201, base.text
    base_version = base.json()["version"]
    base_block = base_version["blocks"][0]["block_id"]

    drafter.response = MaterialDraftOutput(
        blocks=[
            DraftBlockResult(
                block_id=UUID(base_block),
                candidate_text="GPA 为 3.8。",
                reason="改用绩点表述",
                fact_refs=[UUID(score_fact)],
            )
        ]
    )
    revision = client.post(
        f"/api/v1/materials/{material_id}/versions",
        headers={"Idempotency-Key": str(uuid4())},
        json={
            "base_version_id": base_version["version_id"],
            "block_ids": [base_block],
            "fact_ids": [score_fact],
        },
    )
    assert revision.status_code == 201, revision.text
    version = revision.json()["version"]
    accepted = client.patch(
        f"/api/v1/material-versions/{version['version_id']}/blocks/{base_block}",
        json={"decision": "accepted"},
    )
    assert accepted.status_code == 200, accepted.text

    updated = client.put(
        f"/api/v1/facts/{rank_fact}",
        json={
            "category": "academic",
            "fact_key": "gpa.rank",
            "value": {"position": 4, "cohort_size": 120},
        },
    )
    assert updated.status_code == 200, updated.text

    stale = client.post(
        f"/api/v1/material-versions/{version['version_id']}/finalize",
        headers={"Idempotency-Key": str(uuid4())},
        json={"contribution_confirmed": True},
    )
    assert stale.status_code == 409
    error = stale.json()["error"]
    assert error["code"] == "material_basis_changed"
    assert {item["fact_key"] for item in error["details"]["stale_facts"]} == {
        "gpa.rank"
    }


def test_temporary_grant_is_consumed_once(material_client: Any) -> None:
    client, drafter = material_client
    matter_id = _create_matter(client)
    material_id = _create_material(client, matter_id)["material_id"]
    fact_id = _create_fact(client)

    grant_response = client.post(
        "/api/v1/model-fact-access-grants",
        json={
            "operation_type": "material_draft",
            "operation_ref": matter_id,
            "fact_ids": [fact_id],
        },
    )
    assert grant_response.status_code == 200, grant_response.text
    grant_id = grant_response.json()["grant"]["grant_id"]

    drafter.response = MaterialDraftOutput(
        blocks=[DraftBlockResult(candidate_text="临时授权草稿")]
    )
    first = client.post(
        f"/api/v1/materials/{material_id}/versions",
        headers={"Idempotency-Key": str(uuid4())},
        json={"fact_ids": [fact_id], "fact_access_grant_id": grant_id},
    )
    assert first.status_code == 201, first.text
    assert first.json()["fact_access_mode"] == "temporary"

    second = client.post(
        f"/api/v1/materials/{material_id}/versions",
        headers={"Idempotency-Key": str(uuid4())},
        json={"fact_ids": [fact_id], "fact_access_grant_id": grant_id},
    )
    assert second.status_code == 422
    assert second.json()["error"]["code"] == "fact_access_grant_invalid"


def test_duplicate_material_returns_conflict(material_client: Any) -> None:
    client, _ = material_client
    matter_id = _create_matter(client)
    _create_material(client, matter_id)
    duplicate = client.post(
        f"/api/v1/matters/{matter_id}/materials",
        json={"material_type": "个人陈述"},
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "material_exists"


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


def _create_material(
    client: TestClient,
    matter_id: str,
    *,
    material_type: str = "个人陈述",
) -> dict[str, Any]:
    response = client.post(
        f"/api/v1/matters/{matter_id}/materials",
        json={"material_type": material_type},
    )
    assert response.status_code == 201, response.text
    return response.json()["material"]


def _create_manual_version(
    client: TestClient,
    material_id: str,
    *,
    blocks: list[dict[str, Any]],
    key: str,
) -> dict[str, Any]:
    response = client.post(
        f"/api/v1/materials/{material_id}/versions/manual",
        headers={"Idempotency-Key": key},
        json={"blocks": blocks},
    )
    assert response.status_code == 201, response.text
    return response.json()["version"]


def _create_fact(
    client: TestClient,
    *,
    fact_key: str = "gpa.rank",
    value: dict[str, Any] | None = None,
    return_fact: bool = False,
) -> Any:
    response = client.post(
        "/api/v1/facts",
        json={
            "category": "academic",
            "fact_key": fact_key,
            "value": (
                value if value is not None else {"position": 5, "cohort_size": 120}
            ),
        },
    )
    assert response.status_code == 201, response.text
    fact = response.json()["fact"]
    return fact if return_fact else fact["fact_id"]


def _enable_standing_access(client: TestClient) -> None:
    response = client.put("/api/v1/model-fact-access", json={"enabled": True})
    assert response.status_code == 200, response.text


def _finalize(
    client: TestClient,
    version_id: str,
    *,
    contribution_confirmed: bool,
) -> dict[str, Any]:
    response = client.post(
        f"/api/v1/material-versions/{version_id}/finalize",
        headers={"Idempotency-Key": str(uuid4())},
        json={"contribution_confirmed": contribution_confirmed},
    )
    assert response.status_code == 200, response.text
    return response.json()["version"]


def _create_export(client: TestClient, version_id: str) -> dict[str, Any]:
    response = client.post(
        f"/api/v1/material-versions/{version_id}/exports",
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert response.status_code == 201, response.text
    return response.json()["export"]
