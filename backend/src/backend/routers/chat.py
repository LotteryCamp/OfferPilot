"""Pilot assistant routes."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, status
from fastapi.responses import Response, StreamingResponse

from backend.chat.contracts import (
    ChatConversationCreate,
    ChatMessageCreate,
)
from backend.routers.deps import ChatServiceDep, CurrentUserDep

router = APIRouter(prefix="/chat", tags=["chat"])

_SSE_HEADERS = {
    "Cache-Control": "no-cache, no-transform",
    "X-Accel-Buffering": "no",
}


@router.get("/conversations")
def list_conversations(service: ChatServiceDep, current_user: CurrentUserDep) -> dict:
    return service.list_conversations(current_user)


@router.post(
    "/conversations",
    status_code=status.HTTP_201_CREATED,
)
def create_conversation(
    body: ChatConversationCreate,
    service: ChatServiceDep,
    current_user: CurrentUserDep,
) -> dict:
    return service.create_conversation(current_user, body)


@router.get("/conversations/{conversation_id}")
def get_conversation(
    conversation_id: UUID,
    service: ChatServiceDep,
    current_user: CurrentUserDep,
) -> dict:
    return service.get_conversation(current_user, conversation_id)


@router.delete(
    "/conversations/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_conversation(
    conversation_id: UUID,
    service: ChatServiceDep,
    current_user: CurrentUserDep,
) -> Response:
    service.delete_conversation(current_user, conversation_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/conversations/{conversation_id}/messages")
def send_message(
    conversation_id: UUID,
    body: ChatMessageCreate,
    service: ChatServiceDep,
    current_user: CurrentUserDep,
) -> StreamingResponse:
    service.prepare_turn(current_user, conversation_id, body)
    return _stream(service.stream_turn(current_user, conversation_id, body))


@router.post("/actions/{action_id}/confirm")
def confirm_action(
    action_id: UUID,
    service: ChatServiceDep,
    current_user: CurrentUserDep,
) -> dict:
    return service.confirm_action(current_user, action_id)


@router.post("/actions/{action_id}/reject")
def reject_action(
    action_id: UUID,
    service: ChatServiceDep,
    current_user: CurrentUserDep,
) -> dict:
    return service.reject_action(current_user, action_id)


def _stream(events) -> StreamingResponse:
    return StreamingResponse(
        events,
        media_type="text/event-stream",
        headers=_SSE_HEADERS,
    )
