"""Integration tests for the Pilot assistant harness."""

from __future__ import annotations

import json
from collections.abc import Generator, Iterator
from pathlib import Path
from typing import Any
from uuid import UUID

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.chat.model import TextDelta, ToolCallRequest, TurnComplete
from backend.config import Settings
from backend.main import create_app


class ScriptedChatModel:
    """Deterministic chat model that replays queued assistant turns."""

    def __init__(self) -> None:
        self.turns: list[tuple[str, list[ToolCallRequest]]] = []
        self.requests: list[list[dict[str, Any]]] = []

    def queue(self, text: str, calls: list[ToolCallRequest] | None = None) -> None:
        self.turns.append((text, list(calls or [])))

    def stream_turn(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> Generator[TextDelta | TurnComplete]:
        self.requests.append(messages)
        text, calls = self.turns.pop(0)
        if text:
            yield TextDelta(text)
        yield TurnComplete(text=text, tool_calls=tuple(calls))


@pytest.fixture()
def chat_model() -> ScriptedChatModel:
    return ScriptedChatModel()


@pytest.fixture()
def chat_app(
    database_urls: tuple[str, str],
    admin: psycopg.Connection,
    clock: Any,
    tmp_path: Path,
    chat_model: ScriptedChatModel,
) -> FastAPI:
    app_url, _ = database_urls
    settings = Settings(
        database_url=app_url,
        timezone="Asia/Shanghai",
        redis_url="redis://127.0.0.1:1/0",
        avatar_dir=str(tmp_path / "avatars"),
        material_export_dir=str(tmp_path / "exports"),
    )
    return create_app(settings, clock=clock, chat_model=chat_model)


@pytest.fixture()
def chat_client(
    chat_app: FastAPI, chat_model: ScriptedChatModel
) -> Iterator[tuple[TestClient, ScriptedChatModel]]:
    with TestClient(chat_app, headers={"Origin": "http://testserver"}) as client:
        response = client.post(
            "/api/v1/auth/login",
            json={
                "email": "demo@example.com",
                "password": "demo" + "-password-2026",
                "remember": False,
            },
        )
        assert response.status_code == 200, response.text
        yield client, chat_model


def test_chat_read_tool_persists_stream(chat_client, chat_model) -> None:
    client, _ = chat_client
    matter_id = _create_matter(client)
    conversation_id = _create_conversation(client, matter_id)

    chat_model.queue(
        "",
        [
            ToolCallRequest(
                id="call_tasks",
                name="list_tasks",
                arguments=json.dumps({"matter_id": matter_id}),
            )
        ],
    )
    chat_model.queue("该事项目前没有任务。")

    response = client.post(
        f"/api/v1/chat/conversations/{conversation_id}/messages",
        json={"content": "这个事项有哪些任务？"},
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")

    events = _parse_sse(response.text)
    names = [name for name, _ in events]
    assert names[0] == "turn_start"
    assert "tool_start" in names
    assert "tool_result" in names
    assert "action_required" not in names
    assert names[-1] == "turn_end"

    tool_result = next(data for name, data in events if name == "tool_result")
    assert tool_result["status"] == "complete"
    assert tool_result["result"]["tasks"] == []

    detail = client.get(f"/api/v1/chat/conversations/{conversation_id}").json()
    roles = [message["role"] for message in detail["messages"]]
    assert roles == ["user", "assistant", "tool", "assistant"]
    tool_message = detail["messages"][2]
    assert json.loads(tool_message["content"])["tasks"] == []
    assert tool_message["status"] == "complete"
    assert detail["messages"][3]["content"] == "该事项目前没有任务。"

    second_request = chat_model.requests[1]
    tool_messages = [item for item in second_request if item["role"] == "tool"]
    assert tool_messages[0]["tool_call_id"] == "call_tasks"


def test_chat_write_action_requires_confirmation(chat_client, chat_model) -> None:
    client, _ = chat_client
    matter_id = _create_matter(client)
    conversation_id = _create_conversation(client, matter_id)

    chat_model.queue(
        "",
        [
            ToolCallRequest(
                id="call_create",
                name="create_matter",
                arguments=json.dumps(
                    {
                        "goal": "申请 2027 年推免",
                        "type_code": "pre_recommend",
                        "scope_year": 2027,
                        "scope_attrs": {
                            "purpose": "recommendation",
                            "home_school": "福州大学",
                        },
                    },
                    ensure_ascii=False,
                ),
            )
        ],
    )
    chat_model.queue("请在卡片中确认创建事项。")

    response = client.post(
        f"/api/v1/chat/conversations/{conversation_id}/messages",
        json={"content": "帮我创建一个推免事项"},
    )
    events = _parse_sse(response.text)
    action_event = next(data for name, data in events if name == "action_required")
    action = action_event["action"]
    assert action["status"] == "pending"
    assert action["tool_name"] == "create_matter"

    assert len(client.get("/api/v1/matters").json()["matters"]) == 1

    confirmed = client.post(f"/api/v1/chat/actions/{action['id']}/confirm")
    assert confirmed.status_code == 200, confirmed.text
    body = confirmed.json()["action"]
    assert body["status"] == "succeeded"
    assert body["result"]["matter"]["goal"] == "申请 2027 年推免"
    assert len(client.get("/api/v1/matters").json()["matters"]) == 2

    replayed = client.post(f"/api/v1/chat/actions/{action['id']}/confirm")
    assert replayed.status_code == 200
    assert replayed.json()["action"]["status"] == "succeeded"
    assert len(client.get("/api/v1/matters").json()["matters"]) == 2

    detail = client.get(f"/api/v1/chat/conversations/{conversation_id}").json()
    tool_message = next(
        message for message in detail["messages"] if message["role"] == "tool"
    )
    assert tool_message["status"] == "succeeded"
    assert json.loads(tool_message["content"])["status"] == "succeeded"
    assert tool_message["action"]["status"] == "succeeded"


def test_chat_reject_action_does_not_write(chat_client, chat_model) -> None:
    client, _ = chat_client
    matter_id = _create_matter(client)
    conversation_id = _create_conversation(client, matter_id)

    chat_model.queue(
        "",
        [
            ToolCallRequest(
                id="call_create",
                name="create_matter",
                arguments=json.dumps(
                    {
                        "goal": "不会创建的事项",
                        "scope_year": 2027,
                        "scope_attrs": {},
                    },
                    ensure_ascii=False,
                ),
            )
        ],
    )
    chat_model.queue("请确认。")

    response = client.post(
        f"/api/v1/chat/conversations/{conversation_id}/messages",
        json={"content": "创建事项"},
    )
    action = next(
        data["action"]
        for name, data in _parse_sse(response.text)
        if name == "action_required"
    )

    rejected = client.post(f"/api/v1/chat/actions/{action['id']}/reject")
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["action"]["status"] == "rejected"
    assert len(client.get("/api/v1/matters").json()["matters"]) == 1

    detail = client.get(f"/api/v1/chat/conversations/{conversation_id}").json()
    tool_message = next(
        message for message in detail["messages"] if message["role"] == "tool"
    )
    assert tool_message["status"] == "rejected"
    assert json.loads(tool_message["content"])["status"] == "rejected"


def test_chat_fact_access_required(chat_client, chat_model, admin) -> None:
    client, _ = chat_client
    conversation_id = _create_conversation(client)

    chat_model.queue(
        "",
        [
            ToolCallRequest(
                id="call_facts",
                name="list_facts",
                arguments="{}",
            )
        ],
    )
    chat_model.queue("请先在设置中开启个人事实访问授权。")

    response = client.post(
        f"/api/v1/chat/conversations/{conversation_id}/messages",
        json={"content": "我有哪些个人事实？"},
    )
    tool_result = next(
        data for name, data in _parse_sse(response.text) if name == "tool_result"
    )
    assert tool_result["status"] == "error"
    assert tool_result["result"]["error"]["code"] == "fact_access_required"

    rows = admin.execute(
        "SELECT contains_personal_data FROM core.chat_message ORDER BY seq"
    ).fetchall()
    assert rows and all(row[0] is False for row in rows)


def test_chat_personal_turn_excluded_after_consent_revoked(
    chat_client, chat_model, admin
) -> None:
    client, _ = chat_client
    user_id, workspace_id = admin.execute(
        """
        SELECT u.id, w.id
        FROM core.app_user u
        JOIN core.workspace w ON w.owner_id = u.id
        WHERE u.email = 'demo@example.com'
        """
    ).fetchone()
    admin.execute(
        """
        INSERT INTO core.model_fact_access_consent
            (id, workspace_id, owner_id, fact_categories, scope_version,
             disclosure, consent_status, version_no, created_at)
        VALUES (gen_random_uuid(), %s, %s, '{basic_info}', 'fact-access-v2',
                '{}', 'active', 1, now())
        """,
        (workspace_id, user_id),
    )
    conversation_id = _create_conversation(client)

    chat_model.queue(
        "",
        [ToolCallRequest(id="call_facts", name="list_facts", arguments="{}")],
    )
    chat_model.queue("你的个人事实库目前是空的。")
    first = client.post(
        f"/api/v1/chat/conversations/{conversation_id}/messages",
        json={"content": "我有哪些个人事实？"},
    )
    first_tool = next(
        data for name, data in _parse_sse(first.text) if name == "tool_result"
    )
    assert first_tool["status"] == "complete"

    flags = admin.execute(
        "SELECT contains_personal_data FROM core.chat_message ORDER BY seq"
    ).fetchall()
    assert flags and all(row[0] is True for row in flags)

    admin.execute(
        """
        UPDATE core.model_fact_access_consent
        SET consent_status = 'revoked', revoked_at = now()
        WHERE owner_id = %s AND consent_status = 'active'
        """,
        (user_id,),
    )

    chat_model.queue("好的。")
    second = client.post(
        f"/api/v1/chat/conversations/{conversation_id}/messages",
        json={"content": "继续"},
    )
    assert second.status_code == 200

    request = chat_model.requests[-1]
    contents = [message.get("content") or "" for message in request]
    assert all("我有哪些个人事实？" not in text for text in contents)
    assert all("你的个人事实库目前是空的。" not in text for text in contents)
    assert any("继续" in text for text in contents)

    stored = admin.execute(
        "SELECT count(*) FROM core.chat_message WHERE content = '我有哪些个人事实？'"
    ).fetchone()
    assert stored is not None and stored[0] == 1


def test_chat_unknown_tool_returns_error(chat_client, chat_model) -> None:
    client, _ = chat_client
    conversation_id = _create_conversation(client)

    chat_model.queue(
        "",
        [
            ToolCallRequest(
                id="call_unknown",
                name="delete_everything",
                arguments="{}",
            )
        ],
    )
    chat_model.queue("该操作不可用。")

    response = client.post(
        f"/api/v1/chat/conversations/{conversation_id}/messages",
        json={"content": "删除全部数据"},
    )
    tool_result = next(
        data for name, data in _parse_sse(response.text) if name == "tool_result"
    )
    assert tool_result["status"] == "error"
    assert tool_result["result"]["error"]["code"] == "unknown_tool"

    detail = client.get(f"/api/v1/chat/conversations/{conversation_id}").json()
    assert any(
        message["role"] == "tool"
        and json.loads(message["content"])["error"]["code"] == "unknown_tool"
        for message in detail["messages"]
    )


def test_chat_conversation_isolated_by_owner(chat_client, admin) -> None:
    client, _ = chat_client
    other_user = UUID("99999999-9999-7999-8999-999999999999")
    other_workspace = UUID("99999999-9999-7999-8999-999999999998")
    other_conversation = UUID("99999999-9999-7999-8999-999999999997")
    admin.execute(
        """
        INSERT INTO core.app_user
            (id, email, display_name, password_hash, account_type, status)
        VALUES (%s, 'acceptance-other@offerpilot.local', '其他用户', 'x', 'applicant', 'active')
        """,
        (other_user,),
    )
    admin.execute(
        "INSERT INTO core.workspace (id, owner_id) VALUES (%s, %s)",
        (other_workspace, other_user),
    )
    admin.execute(
        """
        INSERT INTO core.chat_conversation
            (id, workspace_id, owner_id, title, created_at, updated_at)
        VALUES (%s, %s, %s, '其他用户的对话', now(), now())
        """,
        (other_conversation, other_workspace, other_user),
    )

    assert (
        client.get(f"/api/v1/chat/conversations/{other_conversation}").status_code
        == 404
    )
    assert (
        client.delete(f"/api/v1/chat/conversations/{other_conversation}").status_code
        == 404
    )
    listed = client.get("/api/v1/chat/conversations").json()["conversations"]
    assert all(item["id"] != str(other_conversation) for item in listed)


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


def _create_conversation(client: TestClient, matter_id: str | None = None) -> str:
    response = client.post(
        "/api/v1/chat/conversations",
        json={"context_matter_id": matter_id},
    )
    assert response.status_code == 201, response.text
    return response.json()["conversation"]["id"]


def _parse_sse(body: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in body.strip().split("\n\n"):
        name = ""
        data_lines: list[str] = []
        for line in block.splitlines():
            if line.startswith("event: "):
                name = line[len("event: ") :]
            elif line.startswith("data: "):
                data_lines.append(line[len("data: ") :])
        if name:
            events.append((name, json.loads("\n".join(data_lines))))
    return events
