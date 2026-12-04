"""Central official-site index: contract, fetch, and revisioned synchronization."""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from typing import Any, Literal
from uuid import uuid4

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    ValidationError,
    field_validator,
    model_validator,
)
from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from backend.errors import ApiError
from backend.schemas import _check_public_url, _check_site_domain
from backend.services.common import iso
from backend.tables import official_index_sync, official_site, official_site_entry

logger = logging.getLogger(__name__)

MAX_DOCUMENT_BYTES = 8 * 1024 * 1024
MAX_SITES = 10_000
MAX_ALIASES = 10
MAX_ENTRIES = 20
FETCH_TIMEOUT_SECONDS = 15.0
SYNC_INTERVAL = timedelta(hours=24)
_GENERIC_ALIASES = frozenset({"大学", "学院", "学校", "本校", "研究生院"})
_SYNC_LOCK_KEY = "offerpilot:official-index-sync"


class IndexEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    url: HttpUrl
    label: str | None = Field(default=None, max_length=120)
    purpose: Literal["recommendation", "admission", "both"] = "both"

    @field_validator("url")
    @classmethod
    def check_url(cls, value: HttpUrl) -> HttpUrl:
        return _check_public_url(value)


class IndexSite(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    external_id: str = Field(pattern=r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
    school: str = Field(min_length=1, max_length=120)
    aliases: list[str] = Field(default_factory=list, max_length=MAX_ALIASES)
    domain: str = Field(min_length=3, max_length=255)
    entries: list[IndexEntry] = Field(default_factory=list, max_length=MAX_ENTRIES)

    @field_validator("school")
    @classmethod
    def check_school(cls, value: str) -> str:
        _check_text(value, "school")
        return value

    @field_validator("aliases")
    @classmethod
    def check_aliases(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        seen: set[str] = set()
        for item in value:
            text = " ".join(item.split())
            _check_text(text, "alias")
            if len(text) > 120:
                raise ValueError("alias exceeds 120 characters")
            if text in _GENERIC_ALIASES:
                raise ValueError(f"alias is too generic: {text}")
            key = text.lower()
            if key in seen:
                continue
            seen.add(key)
            cleaned.append(text)
        return cleaned

    @field_validator("domain")
    @classmethod
    def check_domain(cls, value: str) -> str:
        return _check_site_domain(value)

    @model_validator(mode="after")
    def check_entries(self) -> IndexSite:
        seen: set[str] = set()
        for entry in self.entries:
            url = str(entry.url)
            if url in seen:
                raise ValueError(f"duplicate entry url: {url}")
            seen.add(url)
            host = (urllib.parse.urlsplit(url).hostname or "").lower()
            if not (host == self.domain or host.endswith(f".{self.domain}")):
                raise ValueError(
                    f"entry host {host} is outside site domain {self.domain}"
                )
        return self


class IndexDocument(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    revision: int = Field(gt=0, le=2**63 - 1)
    generated_at: AwareDatetime
    sites: list[IndexSite] = Field(default_factory=list, max_length=MAX_SITES)

    @model_validator(mode="after")
    def check_uniqueness(self) -> IndexDocument:
        external_ids: set[str] = set()
        domains: set[str] = set()
        aliases: dict[str, str] = {}
        for site in self.sites:
            if site.external_id in external_ids:
                raise ValueError(f"duplicate external_id: {site.external_id}")
            external_ids.add(site.external_id)
            if site.domain in domains:
                raise ValueError(f"duplicate domain: {site.domain}")
            domains.add(site.domain)
            for alias in (site.school, *site.aliases):
                key = alias.lower()
                owner = aliases.get(key)
                if owner is not None and owner != site.school:
                    raise ValueError(
                        f"alias {alias} is used by both {owner} and {site.school}"
                    )
                aliases[key] = site.school
        return self


def fetch_document(url: str) -> IndexDocument:
    """Fetch and fully validate the central index document."""
    _check_source_url(url)
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": "OfferPilot/0.1"},
    )
    try:
        with urllib.request.urlopen(request, timeout=FETCH_TIMEOUT_SECONDS) as response:
            content_type = response.headers.get_content_type().lower()
            if content_type not in {"application/json", "text/json"} and not (
                content_type.endswith("+json")
            ):
                raise ApiError(
                    502,
                    "official_index_invalid",
                    "中心索引响应不是 JSON",
                    next_step="检查中心索引发布地址与内容类型",
                )
            raw = response.read(MAX_DOCUMENT_BYTES + 1)
    except ApiError:
        raise
    except urllib.error.HTTPError as error:
        raise ApiError(
            502,
            "official_index_unavailable",
            f"中心索引返回 HTTP {error.code}",
            next_step="检查中心索引发布地址或稍后重试",
        ) from error
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise ApiError(
            502,
            "official_index_unavailable",
            "中心索引暂时无法访问",
            next_step="检查网络或稍后重试",
        ) from error
    if len(raw) > MAX_DOCUMENT_BYTES:
        raise ApiError(
            502,
            "official_index_invalid",
            "中心索引超过大小限制",
            next_step="检查中心索引是否包含异常数据",
        )
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ApiError(
            502,
            "official_index_invalid",
            "中心索引不是有效 JSON",
            next_step="检查中心索引文件的编码与结构",
        ) from error
    try:
        return IndexDocument.model_validate(payload)
    except ValidationError as error:
        raise ApiError(
            502,
            "official_index_invalid",
            _validation_message(error),
            next_step="按中心索引约定修正数据后重新发布",
        ) from error


def sync_status(session: Session, *, url: str) -> dict[str, Any]:
    row = _state_row(session)
    return {
        "configured": bool(url),
        "source_url": url or None,
        "revision": row["revision"] if row else None,
        "synced_at": iso(row["synced_at"]) if row else None,
        "attempted_at": iso(row["attempted_at"]) if row else None,
        "site_count": row["site_count"] if row else 0,
        "error": row["error"] if row else None,
    }


def sync_official_index(session: Session, *, url: str, now: datetime) -> dict[str, Any]:
    """Fetch the index and apply it. Failures are recorded before re-raising."""
    if not url.strip():
        raise ApiError(
            409,
            "official_index_not_configured",
            "未配置中心索引地址",
            next_step="设置 OFFERPILOT_OFFICIAL_INDEX_URL 后重试",
        )
    try:
        document = fetch_document(url.strip())
    except ApiError as error:
        with session.begin():
            _record_error(session, url=url.strip(), now=now, error=error)
        raise
    try:
        return _apply_document(session, document, url=url.strip(), now=now)
    except ApiError as error:
        with session.begin():
            _record_error(session, url=url.strip(), now=now, error=error)
        raise
    except IntegrityError as error:
        logger.warning("中心索引写入冲突", exc_info=True)
        conflict = ApiError(
            409,
            "official_index_conflict",
            "中心索引写入与现有站点冲突",
            next_step="检查站点域名与中心索引记录后重试",
        )
        with session.begin():
            _record_error(session, url=url.strip(), now=now, error=conflict)
        raise conflict from error


def sync_if_due(
    session_factory: sessionmaker[Session], *, url: str, now: datetime
) -> dict[str, Any]:
    """Sync at most once per interval. Errors become a status, not an exception."""
    if not url.strip():
        return {"status": "not_configured"}
    with session_factory() as session:
        row = _state_row(session)
    attempted_at = row["attempted_at"] if row else None
    if attempted_at is not None and now - attempted_at < SYNC_INTERVAL:
        return {"status": "not_due"}
    with session_factory() as session:
        try:
            return sync_official_index(session, url=url, now=now)
        except ApiError as error:
            logger.warning("中心索引同步失败：%s %s", error.code, error.message)
            return {"status": "failed", "code": error.code}


def _apply_document(
    session: Session, document: IndexDocument, *, url: str, now: datetime
) -> dict[str, Any]:
    with session.begin():
        session.execute(
            select(func.pg_advisory_xact_lock(func.hashtextextended(_SYNC_LOCK_KEY, 0)))
        )
        state = _state_row(session)
        if (
            state is not None
            and state["revision"] is not None
            and document.revision <= state["revision"]
        ):
            session.execute(
                update(official_index_sync)
                .where(official_index_sync.c.singleton.is_(True))
                .values(
                    source_url=url,
                    attempted_at=now,
                    error=None,
                    updated_at=now,
                )
            )
            return {
                "status": "current",
                "revision": state["revision"],
                "inserted": 0,
                "updated": 0,
                "adopted": 0,
                "disabled": 0,
            }

        existing_rows = session.execute(select(official_site)).mappings().all()
        by_central: dict[str, Any] = {
            row["central_id"]: row
            for row in existing_rows
            if row["central_id"] is not None
        }
        by_domain: dict[str, Any] = {row["domain"]: row for row in existing_rows}
        seen_central_ids: set[str] = set()
        counts = {"inserted": 0, "updated": 0, "adopted": 0, "disabled": 0}

        for site in document.sites:
            seen_central_ids.add(site.external_id)
            existing = by_central.get(site.external_id)
            adopted = False
            same_domain = by_domain.get(site.domain)
            if same_domain is not None and (
                existing is None or same_domain["id"] != existing["id"]
            ):
                if same_domain["central_id"] is not None:
                    raise ApiError(
                        409,
                        "official_index_conflict",
                        f"域名 {site.domain} 已被中心索引记录占用",
                        next_step="在中心索引中为每所学校使用唯一域名",
                    )
                if existing is None:
                    existing = same_domain
                    adopted = True
                    counts["adopted"] += 1
                else:
                    raise ApiError(
                        409,
                        "official_index_conflict",
                        f"域名 {site.domain} 已被本地站点占用",
                        next_step="调整本地站点的域名后重新同步",
                    )

            if existing is None:
                site_id = uuid4()
                session.execute(
                    insert(official_site).values(
                        id=site_id,
                        school=site.school,
                        domain=site.domain,
                        enabled=True,
                        notes=None,
                        central_id=site.external_id,
                        aliases=list(site.aliases),
                        source="central",
                        local_enabled=None,
                        central_missing=False,
                        created_at=now,
                        updated_at=now,
                    )
                )
                counts["inserted"] += 1
            else:
                site_id = existing["id"]
                local_enabled = (
                    existing["enabled"] if adopted else existing["local_enabled"]
                )
                enabled = True if local_enabled is None else local_enabled
                session.execute(
                    update(official_site)
                    .where(official_site.c.id == site_id)
                    .values(
                        school=site.school,
                        domain=site.domain,
                        enabled=enabled,
                        local_enabled=local_enabled,
                        central_id=site.external_id,
                        aliases=list(site.aliases),
                        source="central",
                        central_missing=False,
                        updated_at=now,
                    )
                )
                if existing["central_id"] is not None:
                    counts["updated"] += 1

            session.execute(
                delete(official_site_entry).where(
                    official_site_entry.c.site_id == site_id
                )
            )
            for index, entry in enumerate(site.entries):
                session.execute(
                    insert(official_site_entry).values(
                        id=uuid4(),
                        site_id=site_id,
                        url=str(entry.url),
                        label=entry.label,
                        enabled=True,
                        purpose=entry.purpose,
                        created_at=now + timedelta(microseconds=index),
                        updated_at=now,
                    )
                )

        for row in existing_rows:
            central_id = row["central_id"]
            if central_id is None or central_id in seen_central_ids:
                continue
            if not row["central_missing"]:
                counts["disabled"] += 1
            session.execute(
                update(official_site)
                .where(official_site.c.id == row["id"])
                .values(enabled=False, central_missing=True, updated_at=now)
            )

        _write_success_state(
            session,
            url=url,
            now=now,
            revision=document.revision,
            site_count=len(document.sites),
        )
        return {
            "status": "applied",
            "revision": document.revision,
            **counts,
        }


def _state_row(session: Session) -> Any:
    return (
        session.execute(
            select(official_index_sync).where(official_index_sync.c.singleton.is_(True))
        )
        .mappings()
        .first()
    )


def _write_success_state(
    session: Session, *, url: str, now: datetime, revision: int, site_count: int
) -> None:
    values = {
        "revision": revision,
        "source_url": url,
        "synced_at": now,
        "attempted_at": now,
        "site_count": site_count,
        "error": None,
        "updated_at": now,
    }
    statement = pg_insert(official_index_sync).values(singleton=True, **values)
    session.execute(
        statement.on_conflict_do_update(
            index_elements=[official_index_sync.c.singleton],
            set_=values,
        )
    )


def _record_error(
    session: Session, *, url: str, now: datetime, error: ApiError
) -> None:
    payload = {
        "code": error.code,
        "message": error.message,
        "at": iso(now),
    }
    statement = pg_insert(official_index_sync).values(
        singleton=True,
        source_url=url or None,
        attempted_at=now,
        site_count=0,
        error=payload,
        updated_at=now,
    )
    session.execute(
        statement.on_conflict_do_update(
            index_elements=[official_index_sync.c.singleton],
            set_={
                "source_url": url or None,
                "attempted_at": now,
                "error": payload,
                "updated_at": now,
            },
        )
    )


def _check_source_url(url: str) -> None:
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port
    except ValueError as error:
        raise ApiError(
            502,
            "official_index_invalid",
            "中心索引地址无效",
            next_step="检查 OFFERPILOT_OFFICIAL_INDEX_URL",
        ) from error
    if (
        parts.scheme.lower() not in {"http", "https"}
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
        or (port is None and parts.netloc.endswith(":"))
    ):
        raise ApiError(
            502,
            "official_index_invalid",
            "中心索引地址无效",
            next_step="检查 OFFERPILOT_OFFICIAL_INDEX_URL",
        )


def _check_text(value: str, field: str) -> None:
    if not value:
        raise ValueError(f"{field} must not be empty")
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise ValueError(f"{field} must not contain control characters")


def _validation_message(error: ValidationError) -> str:
    issues = error.errors()
    if not issues:
        return "中心索引字段无效"
    first = issues[0]
    location = ".".join(str(part) for part in first.get("loc", ()))
    message = str(first.get("msg", "")).strip()
    if location:
        return f"中心索引字段无效：{location} {message}".strip()
    return f"中心索引字段无效：{message}".strip()
