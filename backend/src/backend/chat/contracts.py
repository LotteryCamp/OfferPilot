"""Request models and API serializers for the Pilot assistant."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from uuid import UUID

from pydantic import Field

from backend.schemas import RequestModel
from backend.services.common import iso, uuid_text


class ChatConversationCreate(RequestModel):
    context_matter_id: UUID | None = None


class ChatMessageCreate(RequestModel):
    content: str = Field(min_length=1, max_length=20_000)
    matter_id: UUID | None = None


class ChatActionDecision(RequestModel):
    reason: str | None = Field(default=None, max_length=500)


def serialize_conversation(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "id": uuid_text(row["id"]),
        "context_matter_id": uuid_text(row["context_matter_id"]),
        "title": row["title"],
        "created_at": iso(row["created_at"]),
        "updated_at": iso(row["updated_at"]),
        "last_message_at": iso(row["last_message_at"]),
    }


def serialize_message(
    row: Mapping[str, Any],
    *,
    action: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "id": uuid_text(row["id"]),
        "conversation_id": uuid_text(row["conversation_id"]),
        "turn_id": uuid_text(row["turn_id"]),
        "seq": row["seq"],
        "role": row["role"],
        "content": row["content"],
        "tool_calls": list(row["tool_calls"] or []),
        "tool_call_id": row["tool_call_id"],
        "tool_name": row["tool_name"],
        "status": row["status"],
        "error": row["error"],
        "created_at": iso(row["created_at"]),
        "action": serialize_action(action) if action is not None else None,
    }


def serialize_action(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "id": uuid_text(row["id"]),
        "conversation_id": uuid_text(row["conversation_id"]),
        "assistant_message_id": uuid_text(row["assistant_message_id"]),
        "tool_message_id": uuid_text(row["tool_message_id"]),
        "tool_call_id": row["tool_call_id"],
        "tool_name": row["tool_name"],
        "arguments": row["arguments"],
        "summary": row["summary"],
        "status": row["status"],
        "result": row["result"],
        "error": row["error"],
        "created_at": iso(row["created_at"]),
        "decided_at": iso(row["decided_at"]),
    }
