"""End-to-end tests for private matter materials."""

from __future__ import annotations

import json
import threading
import time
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

DEMO_USER_ID = UUID("00000000-0000-7000-8000-000000000001")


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


class BlockingDrafter(FakeDrafter):
    def __init__(self) -> None:
        super().__init__()
        self.started = threading.Event()
        self.release = threading.Event()

    def draft(self, payload: MaterialDraftInput) -> MaterialDraftOutput:
        self.started.set()
        assert self.release.wait(10)
        return super().draft(payload)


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


def test_revision_keeps_baseline_block_title(material_client: Any) -> None:
    client, drafter = material_client
    matter_id = _create_matter(client)
    material_id = _create_material(client, matter_id)["material_id"]
    fact_id = _create_fact(client)
    _enable_standing_access(client)

    base = _create_manual_version(
        client,
        material_id,
        blocks=[{"title": "基线标题", "text": "基线正文"}],
        key=str(uuid4()),
    )
    block_id = base["blocks"][0]["block_id"]

    drafter.response = MaterialDraftOutput(
        blocks=[
            DraftBlockResult(
                block_id=UUID(block_id),
                title="模型标题",
                candidate_text="基线正文",
            )
        ]
    )
    unchanged = client.post(
        f"/api/v1/materials/{material_id}/versions",
        headers={"Idempotency-Key": str(uuid4())},
        json={
            "base_version_id": base["version_id"],
            "block_ids": [block_id],
            "fact_ids": [fact_id],
        },
    )
    assert unchanged.status_code == 201, unchanged.text
    unchanged_version = unchanged.json()["version"]
    assert unchanged_version["blocks"][0]["title"] == "基线标题"
    assert unchanged_version["blocks"][0]["suggestion"] is None

    drafter.response = MaterialDraftOutput(
        blocks=[
            DraftBlockResult(
                block_id=UUID(block_id),
                title="另一个模型标题",
                candidate_text="改写正文",
                reason="补充科研经历",
            )
        ]
    )
    revision = client.post(
        f"/api/v1/materials/{material_id}/versions",
        headers={"Idempotency-Key": str(uuid4())},
        json={
            "base_version_id": base["version_id"],
            "block_ids": [block_id],
            "fact_ids": [fact_id],
        },
    )
    assert revision.status_code == 201, revision.text
    version = revision.json()["version"]
    assert version["blocks"][0]["title"] == "基线标题"
    assert version["blocks"][0]["text"] == "基线正文"
    assert version["blocks"][0]["decision"] == "pending"

    accepted = client.patch(
        f"/api/v1/material-versions/{version['version_id']}/blocks/{block_id}",
        json={"decision": "accepted"},
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["block"]["title"] == "基线标题"
    assert accepted.json()["block"]["text"] == "改写正文"

    final = _finalize(client, version["version_id"], contribution_confirmed=True)
    assert final["blocks"][0]["title"] == "基线标题"
    assert final["blocks"][0]["text"] == "改写正文"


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


def test_material_type_must_be_declared_by_template(
    material_client: Any, admin: Any
) -> None:
    client, _ = material_client
    matter_id = _create_matter(client)
    template_id = admin.execute(
        "SELECT template_version_id FROM core.matter WHERE id = %s", (matter_id,)
    ).fetchone()[0]
    admin.execute(
        "UPDATE core.template_version SET material_types = %s::jsonb WHERE id = %s",
        (json.dumps(["个人陈述"]), template_id),
    )
    try:
        rejected = client.post(
            f"/api/v1/matters/{matter_id}/materials",
            json={"material_type": "推荐信"},
        )
        assert rejected.status_code == 422
        error = rejected.json()["error"]
        assert error["code"] == "material_type_not_declared"
        assert error["details"]["declared_types"] == ["个人陈述"]

        accepted = client.post(
            f"/api/v1/matters/{matter_id}/materials",
            json={"material_type": "个人陈述"},
        )
        assert accepted.status_code == 201, accepted.text
    finally:
        admin.execute(
            "UPDATE core.template_version SET material_types = '[]'::jsonb "
            "WHERE id = %s",
            (template_id,),
        )


def test_new_draft_exposes_block_and_version_fact_refs(
    material_client: Any,
) -> None:
    client, drafter = material_client
    matter_id = _create_matter(client)
    material_id = _create_material(client, matter_id)["material_id"]
    fact_id = _create_fact(client)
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
    version = response.json()["version"]
    assert version["fact_refs"][0]["fact_id"] == fact_id
    assert version["blocks"][0]["fact_refs"][0]["fact_id"] == fact_id
    assert version["blocks"][0]["fact_refs"][0]["fact_key"] == "gpa.rank"


def test_failed_draft_releases_grant_and_reuses_idempotency_key(
    material_client: Any,
) -> None:
    client, drafter = material_client
    matter_id = _create_matter(client)
    material_id = _create_material(client, matter_id)["material_id"]
    fact_id = _create_fact(client)
    key = str(uuid4())

    first_grant = _create_grant(client, matter_id, [fact_id])
    drafter.error = MaterialDraftError("model_error", True, "模型服务调用失败。")
    failed = client.post(
        f"/api/v1/materials/{material_id}/versions",
        headers={"Idempotency-Key": key},
        json={"fact_ids": [fact_id], "fact_access_grant_id": first_grant},
    )
    assert failed.status_code == 502
    assert failed.json()["error"]["code"] == "material_draft_failed"

    drafter.error = None
    drafter.response = MaterialDraftOutput(
        blocks=[DraftBlockResult(candidate_text="重试成功")]
    )
    second_grant = _create_grant(client, matter_id, [fact_id])
    retried = client.post(
        f"/api/v1/materials/{material_id}/versions",
        headers={"Idempotency-Key": key},
        json={"fact_ids": [fact_id], "fact_access_grant_id": second_grant},
    )
    assert retried.status_code == 201, retried.text
    assert retried.json()["replayed"] is False
    assert retried.json()["version"]["blocks"][0]["text"] == "重试成功"


def test_concurrent_finalize_with_same_key_replays(
    material_client: Any, admin: Any
) -> None:
    client, _ = material_client
    matter_id = _create_matter(client)
    material_id = _create_material(client, matter_id)["material_id"]
    version = _create_manual_version(
        client,
        material_id,
        blocks=[{"title": "正文", "text": "定稿文本"}],
        key=str(uuid4()),
    )
    key = str(uuid4())
    lock_key = _operation_lock_key(key)
    admin.execute("SELECT pg_advisory_lock(hashtextextended(%s::text, 0))", (lock_key,))
    barrier = threading.Barrier(2)
    responses: list[Any] = [None, None]

    def run_finalize(index: int) -> None:
        barrier.wait()
        responses[index] = client.post(
            f"/api/v1/material-versions/{version['version_id']}/finalize",
            headers={"Idempotency-Key": key},
            json={"contribution_confirmed": True},
        )

    threads = [
        threading.Thread(target=run_finalize, args=(index,)) for index in range(2)
    ]
    try:
        for thread in threads:
            thread.start()
        _wait_for_advisory_waiters(admin, lock_key, expected=2)
    finally:
        admin.execute(
            "SELECT pg_advisory_unlock(hashtextextended(%s::text, 0))", (lock_key,)
        )
        for thread in threads:
            thread.join(20)

    assert all(response.status_code == 200 for response in responses), [
        response.text for response in responses
    ]
    assert {response.json()["replayed"] for response in responses} == {False, True}
    assert {response.json()["version"]["version_id"] for response in responses} == {
        version["version_id"]
    }
    assert all(
        response.json()["version"]["status"] == "final" for response in responses
    )


def test_idempotency_key_conflicts_across_operations(
    material_client: Any, admin: Any
) -> None:
    client, _ = material_client
    matter_id = _create_matter(client)
    drafted_material = _create_material(client, matter_id)["material_id"]
    manual_material = _create_material(client, matter_id, material_type="推荐信")[
        "material_id"
    ]
    fact_id = _create_fact(client)
    _enable_standing_access(client)

    drafter = BlockingDrafter()
    drafter.response = MaterialDraftOutput(
        blocks=[DraftBlockResult(candidate_text="模型草稿")]
    )
    client.app.state.material_drafter = drafter
    key = str(uuid4())
    lock_key = _operation_lock_key(key)
    draft_response: dict[str, Any] = {}
    manual_response: dict[str, Any] = {}

    def run_draft() -> None:
        draft_response["response"] = client.post(
            f"/api/v1/materials/{drafted_material}/versions",
            headers={"Idempotency-Key": key},
            json={"fact_ids": [fact_id]},
        )

    def run_manual() -> None:
        manual_response["response"] = client.post(
            f"/api/v1/materials/{manual_material}/versions/manual",
            headers={"Idempotency-Key": key},
            json={"blocks": [{"text": "手工草稿"}]},
        )

    draft_thread = threading.Thread(target=run_draft)
    manual_thread = threading.Thread(target=run_manual)
    draft_thread.start()
    try:
        assert drafter.started.wait(10)
        manual_thread.start()
        _wait_for_advisory_waiters(admin, lock_key, expected=1)
    finally:
        drafter.release.set()
        draft_thread.join(20)
        if manual_thread.ident is not None:
            manual_thread.join(20)

    assert draft_response["response"].status_code == 201, draft_response[
        "response"
    ].text
    conflict = manual_response["response"]
    assert conflict.status_code == 409, conflict.text
    assert conflict.json()["error"]["code"] == "operation_conflict"


def test_cancel_in_flight_draft_keeps_current_state(
    material_client: Any,
) -> None:
    client, _ = material_client
    matter_id = _create_matter(client)
    material = _create_material(client, matter_id)
    material_id = material["material_id"]
    fact_id = _create_fact(client)
    _enable_standing_access(client)

    missing = client.post(
        f"/api/v1/materials/{material_id}/operations/{uuid4()}/cancel"
    )
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "material_operation_not_found"

    drafter = BlockingDrafter()
    drafter.response = MaterialDraftOutput(
        blocks=[DraftBlockResult(candidate_text="不会写入的草稿")]
    )
    client.app.state.material_drafter = drafter
    key = str(uuid4())
    result: dict[str, Any] = {}

    def run_draft() -> None:
        result["response"] = client.post(
            f"/api/v1/materials/{material_id}/versions",
            headers={"Idempotency-Key": key},
            json={"fact_ids": [fact_id]},
        )

    thread = threading.Thread(target=run_draft)
    thread.start()
    try:
        assert drafter.started.wait(10)
        cancelled = client.post(
            f"/api/v1/materials/{material_id}/operations/{key}/cancel"
        )
        assert cancelled.status_code == 200, cancelled.text
        assert cancelled.json()["cancelled"] is True
        assert cancelled.json()["material"]["current_version"] is None
    finally:
        drafter.release.set()
        thread.join(20)

    response = result["response"]
    assert response.status_code == 409, response.text
    error = response.json()["error"]
    assert error["code"] == "operation_cancelled"
    assert error["details"]["material"]["material_id"] == material_id

    detail = client.get(f"/api/v1/materials/{material_id}").json()["material"]
    assert detail["current_version"] is None
    assert detail["versions"] == []


def test_draft_rejects_base_version_changed_during_call(
    material_client: Any,
) -> None:
    client, _ = material_client
    matter_id = _create_matter(client)
    material_id = _create_material(client, matter_id)["material_id"]
    fact_id = _create_fact(client)
    _enable_standing_access(client)
    base = _create_manual_version(
        client,
        material_id,
        blocks=[{"title": "正文", "text": "基线文本"}],
        key=str(uuid4()),
    )
    block_id = base["blocks"][0]["block_id"]

    drafter = BlockingDrafter()
    drafter.response = MaterialDraftOutput(
        blocks=[
            DraftBlockResult(
                block_id=UUID(block_id),
                candidate_text="改写文本",
                reason="补充科研经历",
                fact_refs=[UUID(fact_id)],
            )
        ]
    )
    client.app.state.material_drafter = drafter
    result: dict[str, Any] = {}

    def run_draft() -> None:
        result["response"] = client.post(
            f"/api/v1/materials/{material_id}/versions",
            headers={"Idempotency-Key": str(uuid4())},
            json={
                "base_version_id": base["version_id"],
                "block_ids": [block_id],
                "fact_ids": [fact_id],
            },
        )

    thread = threading.Thread(target=run_draft)
    thread.start()
    try:
        assert drafter.started.wait(10)
        patched = client.patch(
            f"/api/v1/material-versions/{base['version_id']}/blocks/{block_id}",
            json={"text": "草拟期间修改的基线"},
        )
        assert patched.status_code == 200, patched.text
    finally:
        drafter.release.set()
        thread.join(20)

    response = result["response"]
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "material_version_conflict"


def _operation_lock_key(operation_id: str) -> str:
    return f"offerpilot:material_op:{DEMO_USER_ID}:{operation_id}"


def _wait_for_advisory_waiters(admin: Any, key: str, *, expected: int) -> None:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        row = admin.execute(
            """
            SELECT count(*)
            FROM pg_locks
            WHERE locktype = 'advisory'
              AND NOT granted
              AND classid = ((hashtextextended(%s::text, 0) >> 32) & 4294967295)::oid
              AND objid = (hashtextextended(%s::text, 0) & 4294967295)::oid
              AND objsubid = 1
            """,
            (key, key),
        ).fetchone()
        if row[0] >= expected:
            return
        time.sleep(0.02)
    pytest.fail(f"等待 {expected} 个幂等键咨询锁请求超时")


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


def _create_grant(client: TestClient, matter_id: str, fact_ids: list[str]) -> str:
    response = client.post(
        "/api/v1/model-fact-access-grants",
        json={
            "operation_type": "material_draft",
            "operation_ref": matter_id,
            "fact_ids": fact_ids,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["grant"]["grant_id"]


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
