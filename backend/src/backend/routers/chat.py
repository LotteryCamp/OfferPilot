"""Pilot assistant routes."""

from __future__ import annotations

from collections.abc import AsyncGenerator, Generator
from concurrent.futures import CancelledError
from contextlib import aclosing
from functools import partial
from uuid import UUID

from anyio import CancelScope, to_thread
from fastapi import APIRouter, status
from fastapi.responses import Response, StreamingResponse
from starlette.types import Send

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
    return _ChatStream(service.stream_turn(current_user, conversation_id, body))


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


class _ChatStream(StreamingResponse):
    def __init__(self, events: Generator[str]) -> None:
        self._events = self._iterate(events)
        super().__init__(
            self._events, media_type="text/event-stream", headers=_SSE_HEADERS
        )

    async def stream_response(self, send: Send) -> None:
        async with aclosing(self._events):
            await super().stream_response(send)

    @staticmethod
    async def _iterate(events: Generator[str]) -> AsyncGenerator[str]:
        try:
            while (
                event := await to_thread.run_sync(partial(next, events, None))
            ) is not None:
                yield event
        except CancelledError:
            return
        finally:
            with CancelScope(shield=True):
                await to_thread.run_sync(events.close)
