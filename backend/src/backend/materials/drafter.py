"""Material drafting through the configured structured model endpoint."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any, Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from backend.config import Settings
from backend.model_adapter import ModelAdapterError, call_model

_DRAFT_INSTRUCTION = """你是研究生推免事项的材料草拟助手。
根据给定的事项、要求、用户事实与基线区块，为事项材料生成可审阅的区块文本。

规则：
1. 只使用输入中提供的公开事项信息、要求内容与用户事实值，不得虚构经历、成绩、奖项或日期。
2. 每段候选文本应当完整、可直接放入材料；使用中文，保持正式、克制的表达。
3. 修订模式下只返回 selected_block_ids 指定的区块，block_id 必须原样返回；新草稿模式的 block_id 可以省略。
4. fact_refs 只能填写输入 facts 中实际支撑该区块的 fact_id。
5. missing_fact_keys 只填写材料完整所缺、且符合事实键格式的键；没有缺失时返回空数组。
6. reason 说明本次候选文本相对基线文本改动的原因；候选文本与基线文本相同时可以省略 reason。"""


class MaterialDraftError(RuntimeError):
    """Model drafting failed with a stable reason for the API envelope."""

    def __init__(self, code: str, retryable: bool, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable


class MaterialDraftMatter(BaseModel):
    goal: str
    type_code: str
    scope_year: int | None
    scope_attrs: dict[str, Any]


class MaterialDraftRequirement(BaseModel):
    requirement_id: UUID
    label: str
    obligation_nature: str
    value_text: str | None
    scope: str | None
    source_url: str | None
    publisher: str | None


class MaterialDraftFact(BaseModel):
    fact_id: UUID
    fact_key: str
    title: str | None
    value_text: str
    value_json: dict[str, Any]
    version_no: int
    value_hash: str


class MaterialDraftBlock(BaseModel):
    block_id: UUID
    title: str | None
    text: str


class MaterialDraftInput(BaseModel):
    mode: Literal["draft", "revision"]
    material_type: str
    instruction: str | None
    matter: MaterialDraftMatter
    requirement: MaterialDraftRequirement | None
    facts: list[MaterialDraftFact] = Field(max_length=50)
    base_blocks: list[MaterialDraftBlock] = Field(default_factory=list)
    selected_block_ids: list[UUID] = Field(default_factory=list)


class DraftBlockResult(BaseModel):
    model_config = ConfigDict(extra="ignore")

    block_id: UUID | None = None
    title: str | None = Field(default=None, max_length=120)
    candidate_text: str = Field(max_length=20000)
    reason: str | None = Field(default=None, max_length=500)
    fact_refs: list[UUID] = Field(default_factory=list, max_length=50)


class MaterialDraftOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    blocks: list[DraftBlockResult] = Field(min_length=1, max_length=100)
    missing_fact_keys: list[str] = Field(default_factory=list, max_length=100)


class MaterialDrafterPort(Protocol):
    def draft(self, payload: MaterialDraftInput) -> MaterialDraftOutput: ...


class MaterialDrafter:
    """Invoke the structured model endpoint with the runtime settings."""

    def __init__(self, settings_provider: Callable[[], Settings]) -> None:
        self._settings_provider = settings_provider

    def draft(self, payload: MaterialDraftInput) -> MaterialDraftOutput:
        user_text = json.dumps(
            payload.model_dump(mode="json"),
            ensure_ascii=False,
        )
        try:
            return call_model(
                _DRAFT_INSTRUCTION,
                user_text,
                MaterialDraftOutput,
                settings=self._settings_provider(),
            )
        except ModelAdapterError as exc:
            raise _map_adapter_error(exc) from exc
        except TimeoutError as exc:
            raise MaterialDraftError("timeout", True, "模型请求超时。") from exc
        except ValidationError as exc:
            raise MaterialDraftError(
                "validation_failed", True, "模型输出不符合材料草拟结构。"
            ) from exc
        except Exception as exc:
            raise MaterialDraftError("model_error", True, "模型服务调用失败。") from exc


def _map_adapter_error(exc: ModelAdapterError) -> MaterialDraftError:
    match exc.code:
        case "CONFIG_ERROR":
            return MaterialDraftError("model_not_configured", False, "模型服务未配置。")
        case "TIMEOUT":
            return MaterialDraftError("timeout", True, "模型请求超时。")
        case "INVALID_RESPONSE":
            return MaterialDraftError(
                "validation_failed", True, "模型输出不符合材料草拟结构。"
            )
        case _:
            return MaterialDraftError("model_error", True, "模型服务调用失败。")
