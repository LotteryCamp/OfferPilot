"""Conversation lifecycle, streaming tool loop, and confirmed writes."""

from __future__ import annotations

import json
import logging
from collections.abc import Generator
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from pydantic import ValidationError
from sqlalchemy import func, insert, select, text, update
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session, sessionmaker

from backend.chat.contracts import (
    ChatConversationCreate,
    ChatMessageCreate,
    serialize_action,
    serialize_conversation,
    serialize_message,
)
from backend.chat.model import (
    ChatModelError,
    ChatModelPort,
    TextDelta,
    ToolCallRequest,
    TurnComplete,
)
from backend.chat.prompts import build_system_prompt
from backend.chat.tools import (
    ToolContext,
    ToolSpec,
    get_tool,
    require_fact_access,
    tool_schemas,
)
from backend.clock import Clock
from backend.db import workspace_transaction
from backend.errors import ApiError
from backend.identity import CurrentUser
from backend.materials import MaterialDrafterPort, MaterialExportStorage
from backend.runtime_config import RuntimeConfig
from backend.services import fact_access as fact_access_service
from backend.services import matters as matter_service
from backend.services.agent_runs import AgentRunService
from backend.services.common import require_matter, transaction
from backend.services.sources import SourceReader
from backend.sources.discovery.service import DiscoveryService
from backend.tables import (
    chat_action,
    chat_conversation,
    chat_message,
    workspace,
)

logger = logging.getLogger(__name__)

MAX_STEPS = 8
MAX_TOOL_CALLS = 20
MAX_HISTORY_MESSAGES = 40
MAX_HISTORY_CHARS = 60_000
MAX_TOOL_RESULT_CHARS = 12_000
MAX_STRING_CHARS = 2_000
MAX_LIST_ITEMS = 50
MAX_ACTION_RESULT_CHARS = 50_000

_TURN_IN_PROGRESS = "上一条消息仍在处理中，请稍后重试。"


@dataclass(frozen=True)
class _TurnState:
    turn_id: UUID
    user_message_id: UUID
    context_matter_id: UUID | None
    system_prompt: str


@dataclass(frozen=True)
class _TurnLock:
    connection: Connection
    key: str


class ChatService:
    """Pilot assistant orchestration with a fixed tool catalog."""

    def __init__(
        self,
        config: RuntimeConfig,
        session_factory: sessionmaker[Session],
        lock_engine: Engine,
        clock: Clock,
        model: ChatModelPort,
        *,
        agent_runs: AgentRunService,
        material_drafter: MaterialDrafterPort,
        material_export_storage: MaterialExportStorage,
        source_reader: SourceReader,
        discovery: DiscoveryService,
    ) -> None:
        self._config = config
        self._session_factory = session_factory
        self._lock_engine = lock_engine
        self._clock = clock
        self._model = model
        self._agent_runs = agent_runs
        self._material_drafter = material_drafter
        self._material_export_storage = material_export_storage
        self._source_reader = source_reader
        self._discovery = discovery

    # ------------------------------------------------------------------
    # Conversation reads and lifecycle
    # ------------------------------------------------------------------

    def list_conversations(self, user: CurrentUser) -> dict[str, Any]:
        with self._session_factory() as session, transaction(session, user):
            rows = (
                session.execute(
                    select(chat_conversation)
                    .where(
                        chat_conversation.c.owner_id == user.user_id,
                        chat_conversation.c.workspace_id == user.workspace_id,
                    )
                    .order_by(chat_conversation.c.updated_at.desc())
                    .limit(100)
                )
                .mappings()
                .all()
            )
        return {"conversations": [serialize_conversation(row) for row in rows]}

    def create_conversation(
        self, user: CurrentUser, body: ChatConversationCreate
    ) -> dict[str, Any]:
        now = self._clock.now()
        title = "新对话"
        if body.context_matter_id is not None:
            with self._session_factory() as session:
                matter = matter_service.get_matter(
                    session, user, body.context_matter_id
                )
            title = _truncate(matter["goal"], 60) or title
        conversation_id = uuid4()
        with self._session_factory() as session, transaction(session, user):
            session.execute(
                insert(chat_conversation).values(
                    id=conversation_id,
                    workspace_id=user.workspace_id,
                    owner_id=user.user_id,
                    context_matter_id=body.context_matter_id,
                    title=title,
                    created_at=now,
                    updated_at=now,
                    last_message_at=None,
                )
            )
            row = _require_conversation(session, user, conversation_id)
        return {"conversation": serialize_conversation(row)}

    def get_conversation(
        self, user: CurrentUser, conversation_id: UUID
    ) -> dict[str, Any]:
        with self._session_factory() as session, transaction(session, user):
            conversation = _require_conversation(session, user, conversation_id)
            messages = (
                session.execute(
                    select(chat_message)
                    .where(chat_message.c.conversation_id == conversation_id)
                    .order_by(chat_message.c.seq)
                )
                .mappings()
                .all()
            )
            actions = (
                session.execute(
                    select(chat_action)
                    .where(chat_action.c.conversation_id == conversation_id)
                    .order_by(chat_action.c.created_at)
                )
                .mappings()
                .all()
            )
        actions_by_message = {row["tool_message_id"]: row for row in actions}
        return {
            "conversation": serialize_conversation(conversation),
            "messages": [
                serialize_message(row, action=actions_by_message.get(row["id"]))
                for row in messages
            ],
        }

    def delete_conversation(self, user: CurrentUser, conversation_id: UUID) -> None:
        with self._session_factory() as session, transaction(session, user):
            _require_conversation(session, user, conversation_id)
            session.execute(
                chat_conversation.delete().where(
                    chat_conversation.c.id == conversation_id
                )
            )

    def mark_interrupted_turns(self) -> None:
        """Close turns and actions left running by a previous process."""
        now = self._clock.now()
        with self._session_factory() as session:
            workspace_ids = session.execute(select(workspace.c.id)).scalars().all()
        for workspace_id in workspace_ids:
            with (
                self._session_factory() as session,
                workspace_transaction(session, workspace_id),
            ):
                session.execute(
                    update(chat_message)
                    .where(chat_message.c.status.in_(("running", "executing")))
                    .values(
                        status="failed",
                        error={
                            "code": "interrupted",
                            "message": "服务重启前未完成的助手操作已中断",
                        },
                    )
                )
                session.execute(
                    update(chat_action)
                    .where(chat_action.c.status == "executing")
                    .values(
                        status="failed",
                        error={
                            "code": "interrupted",
                            "message": "服务重启前未完成的操作已中断",
                        },
                        decided_at=now,
                    )
                )

    # ------------------------------------------------------------------
    # Streaming turns
    # ------------------------------------------------------------------

    def prepare_turn(
        self, user: CurrentUser, conversation_id: UUID, body: ChatMessageCreate
    ) -> None:
        """Reject invalid targets before the SSE response begins."""
        with self._session_factory() as session, transaction(session, user):
            _require_conversation(session, user, conversation_id)
            if body.matter_id is not None:
                require_matter(session, user, body.matter_id)

    def stream_turn(
        self,
        user: CurrentUser,
        conversation_id: UUID,
        body: ChatMessageCreate,
    ) -> Generator[str]:
        try:
            lock = self._acquire_turn_lock(conversation_id)
        except Exception:
            logger.exception("无法获取对话锁 %s", conversation_id)
            yield _sse(
                "error",
                {
                    "code": "chat_unavailable",
                    "message": "助手暂时不可用，请稍后重试",
                },
            )
            return
        if lock is None:
            yield _sse(
                "error",
                {"code": "turn_in_progress", "message": _TURN_IN_PROGRESS},
            )
            return

        turn: _TurnState | None = None
        current_assistant_id: UUID | None = None
        current_text = ""
        current_tool_calls: list[dict[str, Any]] = []
        current_finalized = False
        try:
            try:
                turn = self._begin_turn(user, conversation_id, body)
            except ApiError as exc:
                yield _sse("error", _api_error_event(exc))
                return

            yield _sse(
                "turn_start",
                {
                    "conversation_id": str(conversation_id),
                    "turn_id": str(turn.turn_id),
                    "user_message_id": str(turn.user_message_id),
                },
            )

            context = self._tool_context(user)
            history = self._load_history(
                user,
                conversation_id,
                system_prompt=turn.system_prompt,
            )
            turn_has_personal_data = False
            tool_call_count = 0

            for _step in range(MAX_STEPS):
                if turn_has_personal_data and not self._fact_access_enabled(user):
                    notice = (
                        "个人事实访问授权已关闭，助手已停止继续发送个人事实。"
                        "如需继续，请在「设置 → 隐私」中重新开启授权。"
                    )
                    notice_id = self._append_notice(
                        user,
                        conversation_id,
                        turn.turn_id,
                        notice,
                        personal_data=True,
                    )
                    yield _sse("message_start", {"message_id": str(notice_id)})
                    yield _sse(
                        "delta",
                        {"message_id": str(notice_id), "text": notice},
                    )
                    yield _sse(
                        "message_end",
                        {"message_id": str(notice_id), "status": "complete"},
                    )
                    yield _sse("turn_end", {"turn_id": str(turn.turn_id)})
                    return

                current_assistant_id = self._start_assistant_message(
                    user,
                    conversation_id,
                    turn.turn_id,
                    contains_personal_data=turn_has_personal_data,
                )
                current_text = ""
                current_tool_calls = []
                current_finalized = False
                yield _sse(
                    "message_start",
                    {"message_id": str(current_assistant_id)},
                )

                turn_result: TurnComplete | None = None
                try:
                    with closing(
                        self._model.stream_turn(history, tool_schemas())
                    ) as events:
                        for event in events:
                            if isinstance(event, TextDelta):
                                current_text += event.text
                                yield _sse(
                                    "delta",
                                    {
                                        "message_id": str(current_assistant_id),
                                        "text": event.text,
                                    },
                                )
                            else:
                                turn_result = event
                except ChatModelError as exc:
                    self._fail_assistant_message(
                        user,
                        current_assistant_id,
                        current_text,
                        {"code": exc.code, "message": exc.message},
                    )
                    current_finalized = True
                    yield _sse("error", {"code": exc.code, "message": exc.message})
                    yield _sse("turn_end", {"turn_id": str(turn.turn_id)})
                    return

                if turn_result is None:
                    self._fail_assistant_message(
                        user,
                        current_assistant_id,
                        current_text,
                        {"code": "invalid_response", "message": "模型未返回完整回复"},
                    )
                    current_finalized = True
                    yield _sse(
                        "error",
                        {
                            "code": "invalid_response",
                            "message": "模型未返回完整回复",
                        },
                    )
                    yield _sse("turn_end", {"turn_id": str(turn.turn_id)})
                    return

                parsed_calls: list[
                    tuple[ToolCallRequest, dict[str, Any] | None, str | None]
                ] = []
                for call in turn_result.tool_calls:
                    arguments, error = _parse_arguments(call.arguments)
                    parsed_calls.append((call, arguments, error))
                current_tool_calls = [
                    {
                        "id": call.id,
                        "name": call.name,
                        "arguments": arguments if arguments is not None else {},
                    }
                    for call, arguments, _error in parsed_calls
                ]
                self._finish_assistant_message(
                    user,
                    current_assistant_id,
                    current_text,
                    current_tool_calls,
                )
                current_finalized = True
                yield _sse(
                    "message_end",
                    {
                        "message_id": str(current_assistant_id),
                        "status": "complete",
                    },
                )

                if not parsed_calls:
                    yield _sse("turn_end", {"turn_id": str(turn.turn_id)})
                    self._touch_conversation(user, conversation_id)
                    return

                history.append(
                    {
                        "role": "assistant",
                        "content": current_text,
                        "tool_calls": [
                            {
                                "id": call.id,
                                "type": "function",
                                "function": {
                                    "name": call.name,
                                    "arguments": json.dumps(
                                        arguments or {}, ensure_ascii=False
                                    ),
                                },
                            }
                            for call, arguments, _error in parsed_calls
                        ],
                    }
                )

                wrote_action = False
                for call, arguments, argument_error in parsed_calls:
                    tool_call_count += 1
                    if tool_call_count > MAX_TOOL_CALLS:
                        notice = (
                            "本次回复的工具调用次数已达到上限。"
                            "请缩小问题范围后重新提问。"
                        )
                        notice_id = self._append_notice(
                            user,
                            conversation_id,
                            turn.turn_id,
                            notice,
                            personal_data=turn_has_personal_data,
                        )
                        yield _sse(
                            "message_start",
                            {"message_id": str(notice_id)},
                        )
                        yield _sse(
                            "delta",
                            {"message_id": str(notice_id), "text": notice},
                        )
                        yield _sse(
                            "message_end",
                            {"message_id": str(notice_id), "status": "complete"},
                        )
                        yield _sse("turn_end", {"turn_id": str(turn.turn_id)})
                        self._touch_conversation(user, conversation_id)
                        return

                    spec = get_tool(call.name)
                    yield _sse(
                        "tool_start",
                        {
                            "message_id": str(current_assistant_id),
                            "call_id": call.id,
                            "tool_name": call.name,
                            "arguments": arguments or {},
                        },
                    )

                    if spec is None:
                        result = {
                            "error": {
                                "code": "unknown_tool",
                                "message": f"工具 {call.name} 不在可用清单内",
                            }
                        }
                        tool_message_id = self._append_tool_message(
                            user,
                            conversation_id,
                            turn.turn_id,
                            call,
                            result,
                            status="complete",
                            contains_personal_data=turn_has_personal_data,
                        )
                        yield _sse(
                            "tool_result",
                            {
                                "message_id": str(tool_message_id),
                                "call_id": call.id,
                                "tool_name": call.name,
                                "status": "error",
                                "result": _compact(result),
                            },
                        )
                        history.append(_tool_history_message(call.id, result))
                        continue

                    if argument_error is not None:
                        result = {
                            "error": {
                                "code": "invalid_tool_arguments",
                                "message": argument_error,
                            }
                        }
                        tool_message_id = self._append_tool_message(
                            user,
                            conversation_id,
                            turn.turn_id,
                            call,
                            result,
                            status="complete",
                            contains_personal_data=turn_has_personal_data,
                        )
                        yield _sse(
                            "tool_result",
                            {
                                "message_id": str(tool_message_id),
                                "call_id": call.id,
                                "tool_name": call.name,
                                "status": "error",
                                "result": _compact(result),
                            },
                        )
                        history.append(_tool_history_message(call.id, result))
                        continue

                    try:
                        typed_args = spec.args_model.model_validate_json(
                            call.arguments.strip() or "{}"
                        )
                    except ValidationError as exc:
                        result = {
                            "error": {
                                "code": "invalid_tool_arguments",
                                "message": "工具参数不符合约定",
                                "details": {
                                    "issues": [
                                        {
                                            "path": ".".join(
                                                str(part) for part in issue["loc"]
                                            ),
                                            "message": issue["msg"],
                                        }
                                        for issue in exc.errors()
                                    ]
                                },
                            }
                        }
                        tool_message_id = self._append_tool_message(
                            user,
                            conversation_id,
                            turn.turn_id,
                            call,
                            result,
                            status="complete",
                            contains_personal_data=turn_has_personal_data,
                        )
                        yield _sse(
                            "tool_result",
                            {
                                "message_id": str(tool_message_id),
                                "call_id": call.id,
                                "tool_name": call.name,
                                "status": "error",
                                "result": _compact(result),
                            },
                        )
                        history.append(_tool_history_message(call.id, result))
                        continue

                    if spec.mode == "read":
                        result = self._execute_tool(spec, typed_args, user, None)
                        personal = spec.fact_access and not _has_error(result)
                        if personal:
                            turn_has_personal_data = True
                            self._mark_turn_personal_data(
                                user, conversation_id, turn.turn_id
                            )
                        tool_message_id = self._append_tool_message(
                            user,
                            conversation_id,
                            turn.turn_id,
                            call,
                            result,
                            status="complete",
                            contains_personal_data=turn_has_personal_data,
                        )
                        yield _sse(
                            "tool_result",
                            {
                                "message_id": str(tool_message_id),
                                "call_id": call.id,
                                "tool_name": call.name,
                                "status": (
                                    "error" if _has_error(result) else "complete"
                                ),
                                "result": _compact(result),
                            },
                        )
                        history.append(_tool_history_message(call.id, result))
                        continue

                    if spec.fact_access:
                        try:
                            require_fact_access(context)
                        except ApiError as exc:
                            result = {
                                "error": {
                                    "code": exc.code,
                                    "message": exc.message,
                                    "next": exc.next_step,
                                }
                            }
                            tool_message_id = self._append_tool_message(
                                user,
                                conversation_id,
                                turn.turn_id,
                                call,
                                result,
                                status="complete",
                                contains_personal_data=turn_has_personal_data,
                            )
                            yield _sse(
                                "tool_result",
                                {
                                    "message_id": str(tool_message_id),
                                    "call_id": call.id,
                                    "tool_name": call.name,
                                    "status": "error",
                                    "result": _compact(result),
                                },
                            )
                            history.append(_tool_history_message(call.id, result))
                            continue

                    summary = spec.summarize(typed_args)
                    action_id = uuid4()
                    operation_id = uuid4()
                    action_result = {
                        "status": "awaiting_confirmation",
                        "action_id": str(action_id),
                        "summary": summary,
                    }
                    tool_message_id = self._append_tool_message(
                        user,
                        conversation_id,
                        turn.turn_id,
                        call,
                        action_result,
                        status="awaiting_confirmation",
                        contains_personal_data=turn_has_personal_data,
                    )
                    action = self._insert_action(
                        user,
                        conversation_id,
                        turn.turn_id,
                        current_assistant_id,
                        tool_message_id,
                        call,
                        typed_args,
                        summary,
                        action_id,
                        operation_id,
                    )
                    if spec.fact_access:
                        turn_has_personal_data = True
                        self._mark_turn_personal_data(
                            user, conversation_id, turn.turn_id
                        )
                    yield _sse(
                        "action_required",
                        {
                            "message_id": str(tool_message_id),
                            "call_id": call.id,
                            "action": serialize_action(action),
                        },
                    )
                    history.append(_tool_history_message(call.id, action_result))
                    wrote_action = True

                if wrote_action:
                    if not current_text.strip():
                        notice = "以下操作需要你确认后才会执行。"
                        notice_id = self._append_notice(
                            user,
                            conversation_id,
                            turn.turn_id,
                            notice,
                            personal_data=turn_has_personal_data,
                        )
                        yield _sse(
                            "message_start",
                            {"message_id": str(notice_id)},
                        )
                        yield _sse(
                            "delta",
                            {"message_id": str(notice_id), "text": notice},
                        )
                        yield _sse(
                            "message_end",
                            {"message_id": str(notice_id), "status": "complete"},
                        )
                    yield _sse("turn_end", {"turn_id": str(turn.turn_id)})
                    self._touch_conversation(user, conversation_id)
                    return

            notice = "本次回复已达到工具调用步数上限。请缩小问题范围后重新提问。"
            notice_id = self._append_notice(
                user,
                conversation_id,
                turn.turn_id,
                notice,
                personal_data=turn_has_personal_data,
            )
            yield _sse("message_start", {"message_id": str(notice_id)})
            yield _sse("delta", {"message_id": str(notice_id), "text": notice})
            yield _sse(
                "message_end",
                {"message_id": str(notice_id), "status": "complete"},
            )
            yield _sse("turn_end", {"turn_id": str(turn.turn_id)})
            self._touch_conversation(user, conversation_id)
        finally:
            try:
                if (
                    turn is not None
                    and current_assistant_id is not None
                    and not current_finalized
                ):
                    self._fail_assistant_message(
                        user,
                        current_assistant_id,
                        current_text,
                        {
                            "code": "connection_closed",
                            "message": "连接已关闭，回复未完成",
                        },
                    )
            except Exception:
                logger.warning("无法标记中断的助手消息", exc_info=True)
            finally:
                try:
                    if turn is not None:
                        self._touch_conversation(user, conversation_id)
                finally:
                    self._release_turn_lock(lock)

    # ------------------------------------------------------------------
    # Confirmed actions
    # ------------------------------------------------------------------

    def confirm_action(self, user: CurrentUser, action_id: UUID) -> dict[str, Any]:
        now = self._clock.now()
        claimed = self._claim_action(user, action_id, now)
        if isinstance(claimed, dict):
            return claimed

        action_row, action_operation = claimed
        spec = get_tool(action_row["tool_name"])
        if spec is None:
            return self._finish_action(
                user,
                action_row,
                status="failed",
                error={
                    "code": "unknown_tool",
                    "message": f"工具 {action_row['tool_name']} 不在可用清单内",
                },
            )
        try:
            typed_args = spec.args_model.model_validate(action_row["arguments"])
        except ValidationError as exc:
            return self._finish_action(
                user,
                action_row,
                status="failed",
                error={
                    "code": "invalid_tool_arguments",
                    "message": "工具参数不符合要求",
                    "details": {
                        "issues": [
                            {
                                "path": ".".join(str(part) for part in issue["loc"]),
                                "message": issue["msg"],
                            }
                            for issue in exc.errors()
                        ]
                    },
                },
            )

        result = self._execute_tool(spec, typed_args, user, action_operation)
        if _has_error(result):
            return self._finish_action(
                user,
                action_row,
                status="failed",
                error=result["error"],
            )
        return self._finish_action(
            user,
            action_row,
            status="succeeded",
            result=_compact(result),
        )

    def reject_action(self, user: CurrentUser, action_id: UUID) -> dict[str, Any]:
        now = self._clock.now()
        with self._session_factory() as session, transaction(session, user):
            row = (
                session.execute(
                    select(chat_action)
                    .join(
                        chat_conversation,
                        chat_conversation.c.id == chat_action.c.conversation_id,
                    )
                    .where(
                        chat_action.c.id == action_id,
                        chat_conversation.c.owner_id == user.user_id,
                    )
                    .with_for_update()
                )
                .mappings()
                .first()
            )
            if row is None:
                raise ApiError(404, "action_not_found", "未找到待确认操作")
            if row["status"] == "rejected":
                return {"action": serialize_action(row)}
            if row["status"] != "pending":
                raise ApiError(
                    409,
                    "action_not_pending",
                    "该操作已执行或正在执行，不能再拒绝",
                )
            result = {
                "status": "rejected",
                "message": "用户已拒绝执行该操作",
            }
            session.execute(
                update(chat_action)
                .where(chat_action.c.id == action_id)
                .values(status="rejected", decided_at=now)
            )
            session.execute(
                update(chat_message)
                .where(chat_message.c.id == row["tool_message_id"])
                .values(
                    status="rejected",
                    content=json.dumps(result, ensure_ascii=False),
                )
            )
            session.execute(
                update(chat_conversation)
                .where(chat_conversation.c.id == row["conversation_id"])
                .values(updated_at=now)
            )
            updated = (
                session.execute(
                    select(chat_action).where(chat_action.c.id == action_id)
                )
                .mappings()
                .one()
            )
        return {"action": serialize_action(updated)}

    def _claim_action(
        self, user: CurrentUser, action_id: UUID, now: datetime
    ) -> dict[str, Any] | tuple[Any, UUID]:
        with self._session_factory() as session, transaction(session, user):
            row = (
                session.execute(
                    select(chat_action)
                    .join(
                        chat_conversation,
                        chat_conversation.c.id == chat_action.c.conversation_id,
                    )
                    .where(
                        chat_action.c.id == action_id,
                        chat_conversation.c.owner_id == user.user_id,
                    )
                    .with_for_update()
                )
                .mappings()
                .first()
            )
            if row is None:
                raise ApiError(404, "action_not_found", "未找到待确认操作")
            if row["status"] == "succeeded":
                return {"action": serialize_action(row)}
            if row["status"] == "rejected":
                return {"action": serialize_action(row)}
            if row["status"] != "pending":
                raise ApiError(
                    409,
                    "action_not_pending",
                    "该操作正在执行或已失败，请刷新后查看结果",
                )
            session.execute(
                update(chat_action)
                .where(chat_action.c.id == action_id)
                .values(status="executing", decided_at=now)
            )
            session.execute(
                update(chat_message)
                .where(chat_message.c.id == row["tool_message_id"])
                .values(status="executing")
            )
            action_operation = row["operation_id"]
        return row, action_operation

    def _finish_action(
        self,
        user: CurrentUser,
        action_row: Any,
        *,
        status: str,
        result: Any = None,
        error: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        now = self._clock.now()
        message_payload = (
            {"status": "succeeded", "result": result}
            if status == "succeeded"
            else {"status": "failed", "error": error}
        )
        text = json.dumps(message_payload, ensure_ascii=False, default=str)
        if len(text) > MAX_ACTION_RESULT_CHARS:
            text = json.dumps(
                {
                    "status": status,
                    "truncated": True,
                    "preview": text[:MAX_ACTION_RESULT_CHARS],
                },
                ensure_ascii=False,
            )
        with self._session_factory() as session, transaction(session, user):
            session.execute(
                update(chat_action)
                .where(chat_action.c.id == action_row["id"])
                .values(
                    status=status,
                    result=result,
                    error=error,
                    decided_at=now,
                )
            )
            session.execute(
                update(chat_message)
                .where(chat_message.c.id == action_row["tool_message_id"])
                .values(status=status, content=text)
            )
            session.execute(
                update(chat_conversation)
                .where(chat_conversation.c.id == action_row["conversation_id"])
                .values(updated_at=now)
            )
            updated = (
                session.execute(
                    select(chat_action).where(chat_action.c.id == action_row["id"])
                )
                .mappings()
                .one()
            )
        return {"action": serialize_action(updated)}

    # ------------------------------------------------------------------
    # Turn persistence helpers
    # ------------------------------------------------------------------

    def _begin_turn(
        self, user: CurrentUser, conversation_id: UUID, body: ChatMessageCreate
    ) -> _TurnState:
        now = self._clock.now()
        turn_id = uuid4()
        user_message_id = uuid4()
        with self._session_factory() as session, transaction(session, user):
            conversation = _require_conversation(
                session, user, conversation_id, for_update=True
            )
            context_matter_id = (
                body.matter_id
                if body.matter_id is not None
                else conversation["context_matter_id"]
            )
            if body.matter_id is not None:
                require_matter(session, user, body.matter_id)
            title = conversation["title"]
            if title == "新对话":
                title = _title_from_content(body.content)
            seq = _next_seq(session, conversation_id)
            session.execute(
                insert(chat_message).values(
                    id=user_message_id,
                    conversation_id=conversation_id,
                    turn_id=turn_id,
                    seq=seq,
                    role="user",
                    content=body.content,
                    tool_calls=[],
                    tool_call_id=None,
                    tool_name=None,
                    status="complete",
                    error=None,
                    contains_personal_data=False,
                    created_at=now,
                )
            )
            session.execute(
                update(chat_conversation)
                .where(chat_conversation.c.id == conversation_id)
                .values(
                    context_matter_id=context_matter_id,
                    title=title,
                    updated_at=now,
                    last_message_at=now,
                )
            )
        matter = None
        if context_matter_id is not None:
            try:
                with self._session_factory() as session:
                    matter = matter_service.get_matter(session, user, context_matter_id)
            except ApiError:
                matter = None
        system_prompt = build_system_prompt(
            user=user,
            now=now,
            timezone=ZoneInfo(self._config.current().timezone),
            matter=matter,
            fact_access_enabled=self._fact_access_enabled(user),
        )
        return _TurnState(
            turn_id=turn_id,
            user_message_id=user_message_id,
            context_matter_id=context_matter_id,
            system_prompt=system_prompt,
        )

    def _start_assistant_message(
        self,
        user: CurrentUser,
        conversation_id: UUID,
        turn_id: UUID,
        *,
        contains_personal_data: bool,
    ) -> UUID:
        message_id = uuid4()
        now = self._clock.now()
        with self._session_factory() as session, transaction(session, user):
            seq = _next_seq(session, conversation_id)
            session.execute(
                insert(chat_message).values(
                    id=message_id,
                    conversation_id=conversation_id,
                    turn_id=turn_id,
                    seq=seq,
                    role="assistant",
                    content="",
                    tool_calls=[],
                    tool_call_id=None,
                    tool_name=None,
                    status="running",
                    error=None,
                    contains_personal_data=contains_personal_data,
                    created_at=now,
                )
            )
        return message_id

    def _finish_assistant_message(
        self,
        user: CurrentUser,
        message_id: UUID,
        content: str,
        tool_calls: list[dict[str, Any]],
    ) -> None:
        with self._session_factory() as session, transaction(session, user):
            session.execute(
                update(chat_message)
                .where(chat_message.c.id == message_id)
                .values(
                    content=content,
                    tool_calls=tool_calls,
                    status="complete",
                    error=None,
                )
            )

    def _fail_assistant_message(
        self,
        user: CurrentUser,
        message_id: UUID,
        content: str,
        error: dict[str, Any],
    ) -> None:
        with self._session_factory() as session, transaction(session, user):
            session.execute(
                update(chat_message)
                .where(chat_message.c.id == message_id)
                .values(content=content, status="failed", error=error)
            )

    def _append_notice(
        self,
        user: CurrentUser,
        conversation_id: UUID,
        turn_id: UUID,
        notice: str,
        *,
        personal_data: bool,
    ) -> UUID:
        message_id = self._start_assistant_message(
            user,
            conversation_id,
            turn_id,
            contains_personal_data=personal_data,
        )
        self._finish_assistant_message(user, message_id, notice, [])
        return message_id

    def _append_tool_message(
        self,
        user: CurrentUser,
        conversation_id: UUID,
        turn_id: UUID,
        call: ToolCallRequest,
        result: Any,
        *,
        status: str,
        contains_personal_data: bool,
    ) -> UUID:
        message_id = uuid4()
        now = self._clock.now()
        content = json.dumps(_compact(result), ensure_ascii=False, default=str)
        with self._session_factory() as session, transaction(session, user):
            seq = _next_seq(session, conversation_id)
            session.execute(
                insert(chat_message).values(
                    id=message_id,
                    conversation_id=conversation_id,
                    turn_id=turn_id,
                    seq=seq,
                    role="tool",
                    content=content,
                    tool_calls=[],
                    tool_call_id=call.id,
                    tool_name=call.name,
                    status=status,
                    error=None,
                    contains_personal_data=contains_personal_data,
                    created_at=now,
                )
            )
        return message_id

    def _insert_action(
        self,
        user: CurrentUser,
        conversation_id: UUID,
        turn_id: UUID,
        assistant_message_id: UUID,
        tool_message_id: UUID,
        call: ToolCallRequest,
        typed_args: Any,
        summary: str,
        action_id: UUID,
        operation_id: UUID,
    ) -> Any:
        now = self._clock.now()
        arguments = typed_args.model_dump(mode="json")
        with self._session_factory() as session, transaction(session, user):
            session.execute(
                insert(chat_action).values(
                    id=action_id,
                    conversation_id=conversation_id,
                    assistant_message_id=assistant_message_id,
                    tool_message_id=tool_message_id,
                    tool_call_id=call.id,
                    tool_name=call.name,
                    arguments=arguments,
                    summary=summary,
                    status="pending",
                    operation_id=operation_id,
                    result=None,
                    error=None,
                    created_at=now,
                    decided_at=None,
                )
            )
            row = (
                session.execute(
                    select(chat_action).where(chat_action.c.id == action_id)
                )
                .mappings()
                .one()
            )
        return row

    def _mark_turn_personal_data(
        self, user: CurrentUser, conversation_id: UUID, turn_id: UUID
    ) -> None:
        with self._session_factory() as session, transaction(session, user):
            session.execute(
                update(chat_message)
                .where(
                    chat_message.c.conversation_id == conversation_id,
                    chat_message.c.turn_id == turn_id,
                )
                .values(contains_personal_data=True)
            )

    def _touch_conversation(self, user: CurrentUser, conversation_id: UUID) -> None:
        now = self._clock.now()
        try:
            with self._session_factory() as session, transaction(session, user):
                session.execute(
                    update(chat_conversation)
                    .where(chat_conversation.c.id == conversation_id)
                    .values(updated_at=now)
                )
        except Exception:
            logger.warning("无法更新对话时间 %s", conversation_id, exc_info=True)

    # ------------------------------------------------------------------
    # Tool execution and history
    # ------------------------------------------------------------------

    def _execute_tool(
        self,
        spec: ToolSpec,
        args: Any,
        user: CurrentUser,
        operation_id: UUID | None,
    ) -> Any:
        try:
            return spec.handler(self._tool_context(user), args, operation_id)
        except ApiError as exc:
            return {
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "next": exc.next_step,
                    "details": exc.details,
                }
            }
        except Exception:
            logger.exception("助手工具 %s 执行失败", spec.name)
            return {
                "error": {
                    "code": "tool_failed",
                    "message": f"工具 {spec.name} 执行失败，请稍后重试",
                }
            }

    def _load_history(
        self,
        user: CurrentUser,
        conversation_id: UUID,
        *,
        system_prompt: str,
    ) -> list[dict[str, Any]]:
        fact_access_enabled = self._fact_access_enabled(user)
        with self._session_factory() as session, transaction(session, user):
            rows = (
                session.execute(
                    select(chat_message)
                    .where(chat_message.c.conversation_id == conversation_id)
                    .order_by(chat_message.c.seq.desc())
                    .limit(MAX_HISTORY_MESSAGES * 4)
                )
                .mappings()
                .all()
            )
        rows = list(reversed(rows))
        turns: dict[UUID, list[Any]] = {}
        for row in rows:
            turns.setdefault(row["turn_id"], []).append(row)

        history: list[dict[str, Any]] = []
        for turn_messages in turns.values():
            if not fact_access_enabled and any(
                row["contains_personal_data"] for row in turn_messages
            ):
                continue
            history.extend(_turn_to_model_messages(turn_messages))

        while history and history[0]["role"] != "user":
            history.pop(0)
        while len(history) > MAX_HISTORY_MESSAGES:
            history.pop(0)
            while history and history[0]["role"] != "user":
                history.pop(0)
        while _history_chars(history) > MAX_HISTORY_CHARS and len(history) > 1:
            history.pop(0)
            while history and history[0]["role"] != "user":
                history.pop(0)
        return [{"role": "system", "content": system_prompt}, *history]

    def _fact_access_enabled(self, user: CurrentUser) -> bool:
        with self._session_factory() as session, transaction(session, user):
            return fact_access_service.active_consent(session, user) is not None

    def _tool_context(self, user: CurrentUser) -> ToolContext:
        return ToolContext(
            session_factory=self._session_factory,
            lock_engine=self._lock_engine,
            user=user,
            clock=self._clock,
            runtime_config=self._config,
            agent_runs=self._agent_runs,
            material_drafter=self._material_drafter,
            material_export_storage=self._material_export_storage,
            source_reader=self._source_reader,
            discovery=self._discovery,
        )

    # ------------------------------------------------------------------
    # Turn lock
    # ------------------------------------------------------------------

    def _acquire_turn_lock(self, conversation_id: UUID) -> _TurnLock | None:
        key = f"offerpilot:chat:{conversation_id}"
        connection = self._lock_engine.connect()
        try:
            acquired = connection.execute(
                text("SELECT pg_try_advisory_lock(hashtext(:key))"),
                {"key": key},
            ).scalar()
        except Exception:
            connection.close()
            raise
        if not acquired:
            connection.close()
            return None
        return _TurnLock(connection=connection, key=key)

    def _release_turn_lock(self, lock: _TurnLock) -> None:
        try:
            lock.connection.execute(
                text("SELECT pg_advisory_unlock(hashtext(:key))"),
                {"key": lock.key},
            )
        except Exception:
            logger.warning("无法释放对话锁 %s", lock.key, exc_info=True)
        finally:
            lock.connection.close()


def _require_conversation(
    session: Session,
    user: CurrentUser,
    conversation_id: UUID,
    *,
    for_update: bool = False,
) -> Any:
    statement = select(chat_conversation).where(
        chat_conversation.c.id == conversation_id,
        chat_conversation.c.owner_id == user.user_id,
        chat_conversation.c.workspace_id == user.workspace_id,
    )
    if for_update:
        statement = statement.with_for_update()
    row = session.execute(statement).mappings().first()
    if row is None:
        raise ApiError(404, "conversation_not_found", "未找到对话")
    return row


def _next_seq(session: Session, conversation_id: UUID) -> int:
    value = session.execute(
        select(func.coalesce(func.max(chat_message.c.seq), 0)).where(
            chat_message.c.conversation_id == conversation_id
        )
    ).scalar_one()
    return int(value) + 1


def _title_from_content(content: str) -> str:
    return _truncate(content.strip(), 40) or "新对话"


def _truncate(value: str, limit: int) -> str:
    text = value.strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def _parse_arguments(raw: str) -> tuple[dict[str, Any] | None, str | None]:
    text = raw.strip()
    if not text:
        return {}, None
    try:
        parsed = json.loads(text)
    except ValueError:
        return None, "工具参数不是有效的 JSON"
    if not isinstance(parsed, dict):
        return None, "工具参数必须是 JSON 对象"
    return parsed, None


def _tool_history_message(call_id: str, result: Any) -> dict[str, Any]:
    return {
        "role": "tool",
        "tool_call_id": call_id,
        "content": json.dumps(_compact(result), ensure_ascii=False, default=str),
    }


def _turn_to_model_messages(rows: list[Any]) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    skipped_calls: set[str] = set()
    for row in rows:
        if row["role"] == "user":
            messages.append({"role": "user", "content": row["content"]})
            continue
        if row["role"] == "assistant":
            tool_calls = list(row["tool_calls"] or [])
            if tool_calls and not _calls_have_results(tool_calls, rows, row["seq"]):
                skipped_calls.update(call["id"] for call in tool_calls)
                continue
            message: dict[str, Any] = {
                "role": "assistant",
                "content": row["content"] or "",
            }
            if tool_calls:
                message["tool_calls"] = [
                    {
                        "id": call["id"],
                        "type": "function",
                        "function": {
                            "name": call["name"],
                            "arguments": json.dumps(
                                call.get("arguments") or {}, ensure_ascii=False
                            ),
                        },
                    }
                    for call in tool_calls
                ]
            messages.append(message)
            continue
        if row["role"] == "tool":
            if row["tool_call_id"] in skipped_calls:
                continue
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": row["tool_call_id"],
                    "content": row["content"],
                }
            )
    return messages


def _calls_have_results(
    tool_calls: list[dict[str, Any]], rows: list[Any], assistant_seq: int
) -> bool:
    call_ids = {call["id"] for call in tool_calls}
    found = {
        row["tool_call_id"]
        for row in rows
        if row["role"] == "tool" and row["seq"] > assistant_seq
    }
    return call_ids.issubset(found)


def _history_chars(history: list[dict[str, Any]]) -> int:
    total = 0
    for message in history:
        total += len(message.get("content") or "")
        for call in message.get("tool_calls") or ():
            total += len(call.get("function", {}).get("arguments") or "")
    return total


def _compact(value: Any, *, depth: int = 0) -> Any:
    if depth > 8:
        return "…（层级过深已截断）"
    if isinstance(value, str):
        if len(value) > MAX_STRING_CHARS:
            return value[:MAX_STRING_CHARS] + "…（已截断）"
        return value
    if isinstance(value, dict):
        return {
            str(key): _compact(item, depth=depth + 1) for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        items = [
            _compact(item, depth=depth + 1) for item in list(value)[:MAX_LIST_ITEMS]
        ]
        if len(value) > MAX_LIST_ITEMS:
            items.append(f"…（其余 {len(value) - MAX_LIST_ITEMS} 项已省略）")
        return items
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _has_error(result: Any) -> bool:
    return isinstance(result, dict) and "error" in result


def _api_error_event(exc: ApiError) -> dict[str, Any]:
    return {
        "code": exc.code,
        "message": exc.message,
        "next": exc.next_step,
        "details": exc.details,
    }


def _sse(event: str, data: dict[str, Any]) -> str:
    return (
        f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"
    )
