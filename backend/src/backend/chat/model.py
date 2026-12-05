"""Streaming tool-calling model adapter for the Pilot assistant."""

from __future__ import annotations

from collections.abc import AsyncGenerator, Callable, Generator
from dataclasses import dataclass
from typing import Any, Protocol, cast

from anyio import CancelScope, from_thread
from openai import APIError, APIResponseValidationError, APITimeoutError, AsyncOpenAI
from openai.types.chat import (
    ChatCompletionMessageParam,
    ChatCompletionToolUnionParam,
)

from backend.config import Settings


class ChatModelError(Exception):
    """Raised when the assistant model is unavailable or returns an unusable turn."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ToolCallRequest:
    id: str
    name: str
    arguments: str


@dataclass(frozen=True)
class TextDelta:
    text: str


@dataclass(frozen=True)
class TurnComplete:
    text: str
    tool_calls: tuple[ToolCallRequest, ...]


ModelEvent = TextDelta | TurnComplete


class ChatModelPort(Protocol):
    """Stream one assistant turn with optional tool calls."""

    def stream_turn(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> Generator[ModelEvent]:
        """Yield text deltas followed by exactly one complete turn."""
        ...


class OpenAIChatModel:
    """OpenAI-compatible chat completions with function calling."""

    def __init__(self, settings_provider: Callable[[], Settings]) -> None:
        self._settings_provider = settings_provider

    def stream_turn(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> Generator[ModelEvent]:
        events = self._stream_turn(messages, tools)
        try:
            while (event := from_thread.run(anext, events, None)) is not None:
                yield event
        finally:
            from_thread.run(_close_model_stream, events)

    async def _stream_turn(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> AsyncGenerator[ModelEvent]:
        settings = self._settings_provider()
        api_key = settings.model_api_key.strip()
        api_url = settings.model_api_url.strip()
        model = settings.model_name.strip()
        if not api_key or not api_url or not model:
            raise ChatModelError("CONFIG_ERROR", "缺少模型地址、模型名或 API Key。")

        text_parts: list[str] = []
        pending_calls: dict[int, dict[str, str]] = {}
        try:
            async with AsyncOpenAI(
                api_key=api_key,
                base_url=api_url,
                timeout=settings.model_timeout_seconds,
                max_retries=0,
            ) as client:
                stream = await client.chat.completions.create(
                    model=model,
                    messages=cast(list[ChatCompletionMessageParam], messages),
                    tools=cast(list[ChatCompletionToolUnionParam], tools),
                    tool_choice="auto",
                    stream=True,
                )
                async for chunk in stream:
                    if not getattr(chunk, "choices", None):
                        continue
                    choice = chunk.choices[0]
                    delta = getattr(choice, "delta", None)
                    if delta is None:
                        continue
                    content = getattr(delta, "content", None)
                    if content:
                        text_parts.append(content)
                        yield TextDelta(content)
                    for tool_delta in getattr(delta, "tool_calls", None) or ():
                        index = int(getattr(tool_delta, "index", 0) or 0)
                        entry = pending_calls.setdefault(
                            index, {"id": "", "name": "", "arguments": ""}
                        )
                        call_id = getattr(tool_delta, "id", None)
                        if call_id:
                            entry["id"] = call_id
                        function = getattr(tool_delta, "function", None)
                        if function is not None:
                            name = getattr(function, "name", None)
                            if name:
                                entry["name"] = name
                            arguments = getattr(function, "arguments", None)
                            if arguments:
                                entry["arguments"] += arguments
        except APITimeoutError:
            raise ChatModelError("TIMEOUT", "模型请求超时。") from None
        except APIResponseValidationError:
            raise ChatModelError("INVALID_RESPONSE", "模型服务回包格式异常。") from None
        except APIError:
            raise ChatModelError("SERVICE_ERROR", "模型服务调用失败。") from None

        calls = tuple(
            ToolCallRequest(
                id=entry["id"] or f"call-{index}",
                name=entry["name"],
                arguments=entry["arguments"],
            )
            for index, entry in sorted(pending_calls.items())
        )
        text = "".join(text_parts)
        if not text.strip() and not calls:
            raise ChatModelError("INVALID_RESPONSE", "模型未返回可用的文本或工具调用。")
        yield TurnComplete(text=text, tool_calls=calls)


async def _close_model_stream(events: AsyncGenerator[ModelEvent]) -> None:
    with CancelScope(shield=True):
        await events.aclose()
