"""Request contracts for the business API."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    HttpUrl,
    field_validator,
    model_validator,
)

from backend.config import MAX_DURATION_SECONDS
from backend.fact_types import is_valid_fact_key

CONTENT_HASH_PATTERN = re.compile(r"^[0-9a-f]{64}$")
NUMBER_PATTERN = re.compile(r"^-?\d+(?:\.\d+)?$")
FIELD_KEY_PATTERN = r"^[a-z][a-z0-9_.]{1,63}$"


class RequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class AuthRequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RegisterRequest(AuthRequestModel):
    email: EmailStr
    display_name: str = Field(min_length=1, max_length=60)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: object) -> object:
        if isinstance(value, str):
            normalized = value.strip().lower()
            if len(normalized) > 160:
                raise ValueError("email exceeds 160 characters")
            return normalized
        return value

    @field_validator("display_name")
    @classmethod
    def normalize_display_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("display_name must not be blank")
        return normalized


class LoginRequest(AuthRequestModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)
    remember: bool = False

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: object) -> object:
        if isinstance(value, str):
            normalized = value.strip().lower()
            if len(normalized) > 160:
                raise ValueError("email exceeds 160 characters")
            return normalized
        return value


class PasswordChangeRequest(AuthRequestModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)

    @model_validator(mode="after")
    def check_password_changed(self) -> PasswordChangeRequest:
        if self.current_password == self.new_password:
            raise ValueError("new_password must differ from current_password")
        return self


class ProfileUpdateRequest(AuthRequestModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=60)
    email: EmailStr | None = None
    current_password: str | None = Field(default=None, min_length=1, max_length=128)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: object) -> object:
        if isinstance(value, str):
            normalized = value.strip().lower()
            if len(normalized) > 160:
                raise ValueError("email exceeds 160 characters")
            return normalized
        return value

    @field_validator("display_name")
    @classmethod
    def normalize_display_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("display_name must not be blank")
        return normalized

    @model_validator(mode="after")
    def check_profile_fields(self) -> ProfileUpdateRequest:
        if self.display_name is None and self.email is None:
            raise ValueError("display_name or email is required")
        return self


class AdminUserStatusUpdate(AuthRequestModel):
    status: Literal["active", "disabled"]


class AdminUserRoleUpdate(AuthRequestModel):
    account_type: Literal["applicant", "admin"]


class AdminPasswordReset(AuthRequestModel):
    new_password: str = Field(min_length=8, max_length=128)


class AdminModelSettingsUpdate(AuthRequestModel):
    provider: str | None = None
    name: str | None = None
    api_url: str | None = None
    api_key: str | None = None
    timeout_seconds: float | None = Field(default=None, gt=0)


class AdminAuthSettingsUpdate(AuthRequestModel):
    session_ttl_seconds: int | None = Field(default=None, gt=0, le=MAX_DURATION_SECONDS)
    remember_session_ttl_seconds: int | None = Field(
        default=None, gt=0, le=MAX_DURATION_SECONDS
    )
    cookie_secure: bool | None = None
    login_ip_window_seconds: int | None = Field(
        default=None, gt=0, le=MAX_DURATION_SECONDS
    )
    login_ip_limit: int | None = Field(default=None, ge=0)
    login_email_window_seconds: int | None = Field(
        default=None, gt=0, le=MAX_DURATION_SECONDS
    )
    login_email_limit: int | None = Field(default=None, ge=0)
    login_lock_seconds: int | None = Field(default=None, gt=0, le=MAX_DURATION_SECONDS)


class AdminSourceDiscoverySettingsUpdate(AuthRequestModel):
    search_provider: Literal["bocha", "serper"] | None = None
    bocha_api_key: str | None = None
    serper_api_key: str | None = None
    search_api_url: str | None = None
    search_timeout_seconds: float | None = Field(default=None, gt=0)
    search_max_results: int | None = Field(default=None, gt=0, le=50)
    crawler_enabled: bool | None = None
    crawler_max_pages: int | None = Field(default=None, gt=0, le=10)
    crawler_per_host_delay_seconds: float | None = Field(default=None, ge=0)
    crawler_max_candidates_per_site: int | None = Field(default=None, gt=0, le=100)
    patrol_tick_seconds: int | None = Field(default=None, gt=0, le=MAX_DURATION_SECONDS)
    patrol_refresh_interval_seconds: int | None = Field(
        default=None, gt=0, le=MAX_DURATION_SECONDS
    )
    patrol_discovery_interval_seconds: int | None = Field(
        default=None, gt=0, le=MAX_DURATION_SECONDS
    )
    patrol_batch_size: int | None = Field(default=None, gt=0, le=200)


class AdminSettingsUpdate(AuthRequestModel):
    timezone: str | None = None
    model: AdminModelSettingsUpdate | None = None
    auth: AdminAuthSettingsUpdate | None = None
    source_discovery: AdminSourceDiscoverySettingsUpdate | None = None


class MatterCreate(RequestModel):
    goal: str = Field(min_length=1, max_length=200)
    type_code: str = Field(default="pre_recommend", min_length=2, max_length=32)
    scope_year: int = Field(ge=2020, le=2100)
    scope_attrs: dict[str, Any] = Field(default_factory=dict)

    @field_validator("scope_attrs")
    @classmethod
    def check_scope_purpose(cls, value: dict[str, Any]) -> dict[str, Any]:
        purpose = value.get("purpose")
        if purpose is None:
            return value
        if purpose not in {"recommendation", "admission"}:
            raise ValueError("purpose must be recommendation or admission")
        cleaned = dict(value)
        home_school = _scope_school(cleaned.get("home_school"), "home_school")
        target_school = _scope_school(cleaned.get("target_school"), "target_school")
        if purpose == "recommendation":
            if home_school is None:
                raise ValueError("home_school is required for recommendation")
            if target_school is not None:
                raise ValueError("recommendation matters must not set target_school")
        elif target_school is None:
            raise ValueError("target_school is required for admission")
        if home_school is not None:
            cleaned["home_school"] = home_school
        if target_school is not None:
            cleaned["target_school"] = target_school
        return cleaned


class TaskStatusUpdate(RequestModel):
    status: Literal["in_progress", "done", "cancelled"]
    completion_evidence: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def validate_evidence(self) -> TaskStatusUpdate:
        if self.status == "done" and not self.completion_evidence:
            raise ValueError("完成任务须填写完成证据")
        if self.status != "done" and self.completion_evidence is not None:
            raise ValueError("只有完成任务可以填写完成证据")
        return self


class AgentRunCreate(RequestModel):
    source_urls: list[HttpUrl] = Field(default_factory=list, max_length=10)
    auto_discover: bool = False
    discovery_keywords: list[str] = Field(default_factory=list, max_length=8)
    goal: str | None = Field(default=None, min_length=1, max_length=200)
    publisher: str = Field(default="官方公开来源", min_length=1, max_length=160)
    scope: str | None = Field(default=None, max_length=200)
    scope_year: int | None = Field(default=None, ge=2020, le=2100)
    confirmed_facts: dict[str, Any] = Field(default_factory=dict)
    operation_id: str | None = Field(default=None, min_length=1, max_length=200)
    fact_access_grant_id: UUID | None = None
    expected_fact_access_mode: Literal["none", "standing", "temporary"] | None = None

    @field_validator("source_urls")
    @classmethod
    def check_source_urls(cls, value: list[HttpUrl]) -> list[HttpUrl]:
        return [_check_public_url(url) for url in value]

    @field_validator("discovery_keywords")
    @classmethod
    def check_discovery_keywords(cls, value: list[str]) -> list[str]:
        return _check_discovery_keywords(value)

    @model_validator(mode="after")
    def check_source_or_discovery(self) -> AgentRunCreate:
        if not self.source_urls and not self.auto_discover:
            raise ValueError(
                "source_urls must not be empty unless auto_discover is true"
            )
        return self


class FactAccessToggle(RequestModel):
    enabled: bool


class FactAccessGrantCreate(RequestModel):
    operation_type: Literal["agent_run", "material_draft"]
    operation_ref: UUID
    fact_ids: list[UUID] | None = None


class MaterialCreate(RequestModel):
    material_type: str = Field(min_length=1, max_length=48)
    requirement_id: UUID | None = None

    @field_validator("material_type")
    @classmethod
    def check_single_line(cls, value: str) -> str:
        if "\n" in value or "\r" in value:
            raise ValueError("material_type must not contain line breaks")
        return value


class MaterialVersionCreate(RequestModel):
    base_version_id: UUID | None = None
    block_ids: list[UUID] | None = Field(default=None, min_length=1, max_length=100)
    instruction: str | None = Field(default=None, min_length=1, max_length=500)
    fact_ids: list[UUID] = Field(min_length=1, max_length=50)
    fact_access_grant_id: UUID | None = None
    expected_fact_access_mode: Literal["none", "standing", "temporary"] | None = None

    @field_validator("fact_ids")
    @classmethod
    def check_fact_ids(cls, values: list[UUID]) -> list[UUID]:
        return list(dict.fromkeys(values))

    @model_validator(mode="after")
    def check_revision_fields(self) -> MaterialVersionCreate:
        if self.block_ids is not None and self.base_version_id is None:
            raise ValueError("block_ids requires base_version_id")
        if self.block_ids is not None and len(set(self.block_ids)) != len(
            self.block_ids
        ):
            raise ValueError("block_ids must not contain duplicates")
        return self


class ManualMaterialBlock(RequestModel):
    title: str | None = Field(default=None, max_length=120)
    text: str = Field(max_length=20000)


class ManualMaterialVersionCreate(RequestModel):
    blocks: list[ManualMaterialBlock] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def check_non_empty(self) -> ManualMaterialVersionCreate:
        if not any(block.text.strip() for block in self.blocks):
            raise ValueError("at least one block must have text")
        return self


class MaterialBlockUpdate(RequestModel):
    text: str | None = Field(default=None, max_length=20000)
    decision: Literal["accepted", "rejected", "pending"] | None = None

    @model_validator(mode="after")
    def check_single_change(self) -> MaterialBlockUpdate:
        submitted = self.model_fields_set & {"text", "decision"}
        if len(submitted) != 1:
            raise ValueError("submit exactly one of text or decision")
        if "text" in submitted and self.text is None:
            raise ValueError("text must be a string")
        if "decision" in submitted and self.decision is None:
            raise ValueError("decision must be a string")
        return self


class MaterialFinalizeRequest(RequestModel):
    authors: str | None = Field(default=None, max_length=200)
    contributors: str | None = Field(default=None, max_length=500)
    contribution_confirmed: bool


class AgentRunConfirm(RequestModel):
    candidate_version: int = Field(ge=1)
    plan_id: UUID | None = None


class FactWriteRequest(RequestModel):
    category: str = Field(min_length=1, max_length=32)
    fact_key: str = Field(min_length=1, max_length=64)
    title: str | None = Field(default=None, max_length=120)
    value: dict[str, Any]


class SourceFragmentInput(RequestModel):
    locator_kind: Literal["section", "page", "text_span", "table_row", "list_item"]
    locator: str = Field(min_length=1, max_length=300)
    quote: str | None = None


class SourceCreate(RequestModel):
    source_id: UUID | None = None
    snapshot_id: UUID | None = None
    version_no: int | None = Field(default=None, gt=0)
    url: HttpUrl
    publisher: str = Field(min_length=1, max_length=160)
    title: str = Field(min_length=1, max_length=500)
    scope: str | None = Field(default=None, max_length=200)
    scope_year: int = Field(ge=2020, le=2100)
    published_date: date | None = None
    valid_from: date | None = None
    valid_to: date | None = None
    content: str = Field(min_length=1)
    content_hash: str | None = None
    fetched_at: AwareDatetime | None = None
    status: Literal["active", "withdrawn", "invalid"] = "active"
    auto_check_status: Literal["pending", "passed", "failed", "conflict"] = "pending"
    roi_status: Literal["original", "reposted", "expired", "ambiguous"] = "original"
    origin: Literal["manual_url", "search_api", "site_crawler", "patrol"] = "manual_url"
    fragments: list[SourceFragmentInput] = Field(default_factory=list)

    @field_validator("url")
    @classmethod
    def check_url(cls, value: HttpUrl) -> HttpUrl:
        return _check_public_url(value)

    @field_validator("content_hash")
    @classmethod
    def check_content_hash(cls, value: str | None) -> str | None:
        if value is not None and not CONTENT_HASH_PATTERN.fullmatch(value):
            raise ValueError("content_hash must be 64 lowercase hex characters")
        return value

    @model_validator(mode="after")
    def check_valid_range(self) -> SourceCreate:
        if (
            self.valid_from is not None
            and self.valid_to is not None
            and self.valid_to < self.valid_from
        ):
            raise ValueError("valid_to must not be earlier than valid_from")
        return self


class SourceReadRequest(RequestModel):
    url: HttpUrl
    publisher: str = Field(min_length=1, max_length=160)
    scope: str | None = Field(default=None, max_length=200)
    scope_year: int = Field(ge=2020, le=2100)
    title: str | None = Field(default=None, min_length=1, max_length=500)

    @field_validator("url")
    @classmethod
    def check_url(cls, value: HttpUrl) -> HttpUrl:
        return _check_public_url(value)


class SourceDiscoveryCreate(RequestModel):
    operation_id: str | None = Field(default=None, min_length=1, max_length=200)
    keywords: list[str] = Field(default_factory=list, max_length=8)

    @field_validator("keywords")
    @classmethod
    def check_keywords(cls, value: list[str]) -> list[str]:
        return _check_discovery_keywords(value)


class PatrolUpdate(RequestModel):
    enabled: bool


class OfficialSiteEntryInput(RequestModel):
    url: HttpUrl
    label: str | None = Field(default=None, max_length=120)
    enabled: bool = True
    purpose: Literal["recommendation", "admission", "both"] = "both"

    @field_validator("url")
    @classmethod
    def check_url(cls, value: HttpUrl) -> HttpUrl:
        return _check_public_url(value)


class OfficialSiteCreate(RequestModel):
    school: str = Field(min_length=1, max_length=120)
    domain: str = Field(min_length=3, max_length=255)
    enabled: bool = True
    notes: str | None = Field(default=None, max_length=2000)
    entries: list[OfficialSiteEntryInput] = Field(default_factory=list, max_length=20)

    @field_validator("domain")
    @classmethod
    def check_domain(cls, value: str) -> str:
        return _check_site_domain(value)


class OfficialSiteUpdate(RequestModel):
    school: str | None = Field(default=None, min_length=1, max_length=120)
    domain: str | None = Field(default=None, min_length=3, max_length=255)
    enabled: bool | None = None
    notes: str | None = Field(default=None, max_length=2000)
    entries: list[OfficialSiteEntryInput] | None = Field(default=None, max_length=20)

    @field_validator("domain")
    @classmethod
    def check_domain(cls, value: str | None) -> str | None:
        return _check_site_domain(value) if value is not None else None


def _check_public_url(value: HttpUrl) -> HttpUrl:
    if value.username is not None or value.password is not None:
        raise ValueError("URL credentials are not allowed")
    if len(str(value)) > 500:
        raise ValueError("URL exceeds 500 characters")
    return value


def _check_discovery_keywords(value: list[str]) -> list[str]:
    cleaned: list[str] = []
    for item in value:
        text = item.strip()
        if not text or len(text) > 40:
            raise ValueError("keywords must be 1 to 40 characters")
        if any(ord(char) < 32 or ord(char) == 127 for char in text):
            raise ValueError("keywords must not contain control characters")
        if text not in cleaned:
            cleaned.append(text)
    return cleaned


def _scope_school(value: object, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{field} must be a string")
    text = value.strip()
    if not text:
        return None
    if len(text) > 120:
        raise ValueError(f"{field} exceeds 120 characters")
    if any(ord(char) < 32 or ord(char) == 127 for char in text):
        raise ValueError(f"{field} must not contain control characters")
    return text


def _check_site_domain(value: str) -> str:
    domain = value.strip().lower().lstrip(".")
    if not re.fullmatch(
        r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+",
        domain,
    ):
        raise ValueError("domain must be a bare hostname")
    return domain


class EvidenceInput(RequestModel):
    source_id: UUID
    snapshot_id: UUID
    locator_kind: Literal["section", "page", "text_span", "table_row"]
    locator: str = Field(min_length=1, max_length=300)
    quote: str | None = None


class SelfCheckGapInput(RequestModel):
    gap_type: Literal[
        "missing_attachment",
        "missing_basis",
        "citation_unverified",
        "missing_personal_fact",
        "repost_only",
        "expired_source",
        "scope_unclear",
        "ambiguous_clause",
        "read_failed",
    ]
    description: str = Field(min_length=1)
    locator: str | None = Field(default=None, max_length=300)
    source_id: UUID | None = None
    snapshot_id: UUID | None = None


class RequirementSelfCheckInput(RequestModel):
    conclusion: Literal["matched", "not_matched", "missing_info", "needs_user_review"]
    reason: str = Field(min_length=1)
    missing_fields: list[str] = Field(default_factory=list)
    computed_deadline_at: AwareDatetime | None = None
    gaps: list[SelfCheckGapInput] = Field(default_factory=list)


class RequirementInput(RequestModel):
    field_key: str = Field(pattern=FIELD_KEY_PATTERN)
    label: str = Field(min_length=1)
    obligation_nature: Literal["required", "advised", "optional", "to_verify"] = (
        "to_verify"
    )
    extract_status: Literal["extracted", "checked", "to_review", "rejected"] = (
        "extracted"
    )
    scope: str | None = Field(default=None, max_length=200)
    value_text: str | None = None
    value_type: Literal["text", "date", "number", "boolean", "enum"] = "text"
    confidence: Decimal | None = Field(default=None, ge=0, le=1)
    snapshot_id: UUID
    evidence: list[EvidenceInput] = Field(min_length=1)
    self_check: RequirementSelfCheckInput | None = None

    @model_validator(mode="after")
    def check_value(self) -> RequirementInput:
        if self.value_text is None:
            return self
        if self.value_type == "date":
            if len(self.value_text) != 10:
                raise ValueError("date value_text must be YYYY-MM-DD")
            date.fromisoformat(self.value_text)
        elif self.value_type == "number":
            if not NUMBER_PATTERN.fullmatch(self.value_text):
                raise ValueError(
                    "number value_text must be a decimal without separators"
                )
        elif self.value_type == "boolean" and self.value_text not in {
            "true",
            "false",
        }:
            raise ValueError("boolean value_text must be true or false")
        return self


class RequirementBatchCreate(RequestModel):
    requirements: list[RequirementInput] = Field(min_length=1)


class PlanItemSourceInput(RequestModel):
    source_id: UUID
    snapshot_id: UUID
    locator_kind: Literal["section", "page", "text_span", "table_row"]
    locator: str = Field(min_length=1, max_length=300)
    quote: str | None = None


class CandidatePlanItemInput(RequestModel):
    client_item_id: str = Field(min_length=1, max_length=80)
    title: str = Field(min_length=1, max_length=160)
    detail: str | None = None
    obligation_nature: Literal["required", "advised", "optional", "to_verify"] = (
        "to_verify"
    )
    official_deadline_date: date | None = None
    official_deadline_at: AwareDatetime | None = None
    suggested_date: date | None = None
    depends_on: list[str] = Field(default_factory=list)
    evidence_required: bool = False
    requirement_id: UUID | None = None
    sources: list[PlanItemSourceInput] = Field(default_factory=list)


class CandidatePlanConfirm(RequestModel):
    reviewed_with_followups: bool = False


class CandidatePlanCreate(RequestModel):
    items: list[CandidatePlanItemInput] = Field(min_length=1)
    referenced_fact_keys: list[str] = Field(default_factory=list)
    gaps: list[SelfCheckGapInput] = Field(default_factory=list)

    @field_validator("referenced_fact_keys")
    @classmethod
    def check_referenced_fact_keys(cls, values: list[str]) -> list[str]:
        invalid = [value for value in values if not is_valid_fact_key(value)]
        if invalid:
            raise ValueError(
                f"referenced_fact_keys contains invalid keys: {', '.join(invalid)}"
            )
        return sorted(set(values))

    @model_validator(mode="after")
    def check_dependencies(self) -> CandidatePlanCreate:
        keys = [item.client_item_id for item in self.items]
        if len(set(keys)) != len(keys):
            raise ValueError("client_item_id must be unique within a plan")
        known = set(keys)
        for item in self.items:
            source_keys = [
                (item_source.snapshot_id, item_source.locator)
                for item_source in item.sources
            ]
            if len(set(source_keys)) != len(source_keys):
                raise ValueError(
                    "sources must be unique by snapshot_id and locator within an item"
                )
            if len(set(item.depends_on)) != len(item.depends_on):
                raise ValueError("depends_on must not contain duplicates")
            if item.client_item_id in item.depends_on:
                raise ValueError("a candidate item cannot depend on itself")
            missing = [key for key in item.depends_on if key not in known]
            if missing:
                raise ValueError(f"unknown dependency keys: {', '.join(missing)}")
        _assert_acyclic(self.items)
        return self


def _assert_acyclic(items: list[CandidatePlanItemInput]) -> None:
    graph = {item.client_item_id: list(item.depends_on) for item in items}
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(node: str) -> None:
        if node in visited:
            return
        if node in visiting:
            raise ValueError("candidate item dependencies contain a cycle")
        visiting.add(node)
        for dependency in graph[node]:
            visit(dependency)
        visiting.remove(node)
        visited.add(node)

    for node in graph:
        visit(node)
