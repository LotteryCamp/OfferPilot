"""Keyword discovery orchestration: queries, channels, scoring, and registration."""

from __future__ import annotations

import importlib
import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel
from sqlalchemy import func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session, sessionmaker

from backend.clock import Clock
from backend.db import workspace_transaction
from backend.errors import ApiError
from backend.identity import CurrentUser
from backend.runtime_config import RuntimeConfig
from backend.schemas import SourceCreate, SourceDiscoveryCreate
from backend.services.common import iso, json_object, require_matter, transaction
from backend.services.sources import register_source
from backend.sources import (
    PublicSourceResult,
    read_public_source,
    source_registration_payload,
)
from backend.sources.discovery.crawler import (
    OfficialSite,
    SiteCrawler,
    _school_matches,
)
from backend.sources.discovery.ports import (
    DiscoveredCandidate,
    DiscoveryContext,
    DiscoveryError,
    DiscoveryQuery,
)
from backend.sources.discovery.queries import (
    build_context,
    build_queries,
    expand_queries_with_model,
)
from backend.sources.discovery.scoring import (
    canonical_url,
    host_of,
    passes_prefilter,
    rejection_reason_for_prefix,
    score_candidate,
    verify_document,
)
from backend.sources.discovery.search_api import build_search_provider
from backend.sources.reader import SourceReadError
from backend.tables import (
    matter,
    matter_source,
    official_site,
    official_site_entry,
    retrieval_item,
    retrieval_run,
    snapshot,
    source,
    workspace,
)

logger = logging.getLogger(__name__)

CHANNEL_LIMIT = 10
AUTO_READ_LIMIT = 5
RUN_BUDGET_SECONDS = 120.0
USER_RATE_WINDOW = timedelta(minutes=5)
USER_RATE_LIMIT = 3
MAX_KEYWORDS = 8
MAX_KEYWORD_LENGTH = 40
_ACTIVE_STATUSES = ("queued", "running")
_PRE_FILTER_REASON = "low_relevance"
_MAX_ERROR_CODE = 64

SourceReader = Callable[[dict[str, Any]], PublicSourceResult]
ModelCall = Callable[[str, str, type[BaseModel]], BaseModel]


@dataclass(frozen=True, slots=True)
class DiscoveryOutcome:
    run_id: UUID
    status: str
    registered_source_ids: tuple[UUID, ...]
    registered_urls: tuple[str, ...]
    stats: dict[str, int]


class DiscoveryService:
    """Queue, execute, and read keyword discovery runs for matters."""

    def __init__(
        self,
        config: RuntimeConfig,
        session_factory: sessionmaker[Session],
        clock: Clock,
        *,
        reader: SourceReader = read_public_source,
        call_model: ModelCall | None = None,
    ) -> None:
        self._config = config
        self._session_factory = session_factory
        self._clock = clock
        self._reader = reader
        self._call_model = call_model

    def request(
        self,
        session: Session,
        current_user: CurrentUser,
        matter_id: UUID,
        body: SourceDiscoveryCreate,
        *,
        trigger: str = "user",
    ) -> dict[str, Any]:
        with transaction(session, current_user):
            matter_row = require_matter(session, current_user, matter_id)
            if trigger == "user":
                _check_user_rate_limit(session, current_user, self._clock.now())
            row = self.create_queued_run(
                session,
                current_user,
                matter_row,
                trigger=trigger,
                operation_id=body.operation_id,
                keywords=body.keywords,
                now=self._clock.now(),
            )
        return serialize_run(row)

    def run_for_agent(
        self,
        matter_id: UUID,
        current_user: CurrentUser,
        *,
        keywords: list[str] | tuple[str, ...],
        operation_id: str,
        exclude_urls: frozenset[str],
        budget_seconds: float = 90.0,
    ) -> DiscoveryOutcome:
        with self._session_factory() as session, transaction(session, current_user):
            matter_row = require_matter(session, current_user, matter_id)
            run = self.create_queued_run(
                session,
                current_user,
                matter_row,
                trigger="agent_run",
                operation_id=operation_id,
                keywords=keywords,
                now=self._clock.now(),
            )
        return self.execute(
            run["id"],
            current_user,
            budget_seconds=budget_seconds,
            exclude_urls=exclude_urls,
        )

    def fail(
        self,
        run_id: UUID,
        current_user: CurrentUser,
        *,
        code: str,
        message: str,
    ) -> None:
        with self._session_factory() as session, transaction(session, current_user):
            session.execute(
                update(retrieval_run)
                .where(
                    retrieval_run.c.id == run_id,
                    retrieval_run.c.status.in_(_ACTIVE_STATUSES),
                )
                .values(
                    status="failed",
                    error={"code": code, "message": message},
                    finished_at=self._clock.now(),
                )
            )

    def set_patrol(
        self,
        session: Session,
        current_user: CurrentUser,
        matter_id: UUID,
        enabled: bool,
    ) -> dict[str, Any]:
        with transaction(session, current_user):
            require_matter(session, current_user, matter_id, for_update=True)
            session.execute(
                update(matter)
                .where(matter.c.id == matter_id)
                .values(patrol_enabled=enabled)
            )
        return {"enabled": enabled}

    def mark_interrupted_runs(self) -> None:
        """Mark discovery runs left executing by a previous worker as interrupted."""
        now = self._clock.now()
        cutoff = now - timedelta(seconds=RUN_BUDGET_SECONDS + 300)
        with self._session_factory() as session:
            workspace_ids = session.execute(select(workspace.c.id)).scalars().all()
        for workspace_id in workspace_ids:
            with (
                self._session_factory() as session,
                workspace_transaction(session, workspace_id),
            ):
                session.execute(
                    update(retrieval_run)
                    .where(
                        retrieval_run.c.status == "running",
                        retrieval_run.c.started_at <= cutoff,
                    )
                    .values(status="interrupted", finished_at=now)
                )

    def create_queued_run(
        self,
        session: Session,
        current_user: CurrentUser,
        matter_row: Mapping[str, Any],
        *,
        trigger: str,
        operation_id: str | None,
        keywords: list[str] | tuple[str, ...],
        now: datetime,
    ) -> Mapping[str, Any]:
        """Create a queued run inside the caller's workspace transaction."""
        matter_id = matter_row["id"]
        session.execute(
            select(
                func.pg_advisory_xact_lock(
                    func.hashtextextended(f"offerpilot:discovery:{matter_id}", 0)
                )
            )
        )
        if operation_id is not None:
            existing = (
                session.execute(
                    select(retrieval_run).where(
                        retrieval_run.c.matter_id == matter_id,
                        retrieval_run.c.operation_id == operation_id,
                    )
                )
                .mappings()
                .first()
            )
            if existing is not None:
                return existing
        active = session.execute(
            select(retrieval_run.c.id).where(
                retrieval_run.c.matter_id == matter_id,
                retrieval_run.c.status.in_(_ACTIVE_STATUSES),
            )
        ).first()
        if active is not None:
            raise ApiError(
                409,
                "discovery_already_running",
                "该事项已有排队或运行中的来源发现",
                next_step="等待当前发现运行结束后重试",
            )
        cleaned_keywords = sanitize_keywords(keywords)
        context = build_context(
            type_code=str(matter_row["type_code"]),
            scope_year=int(matter_row["scope_year"]),
            goal=str(matter_row["goal"]),
            scope_attrs=dict(matter_row["scope_attrs"] or {}),
            extra_keywords=cleaned_keywords,
        )
        queries = build_queries(context)
        settings = self._config.current().source_discovery
        run_id = uuid4()
        session.execute(
            insert(retrieval_run).values(
                id=run_id,
                workspace_id=current_user.workspace_id,
                user_id=current_user.user_id,
                matter_id=matter_id,
                trigger=trigger,
                status="queued",
                queries=[_query_payload(query) for query in queries],
                provider=_initial_provider(settings),
                stats={"keywords": cleaned_keywords},
                operation_id=operation_id,
                created_at=now,
            )
        )
        return (
            session.execute(select(retrieval_run).where(retrieval_run.c.id == run_id))
            .mappings()
            .one()
        )

    def execute(
        self,
        run_id: UUID,
        current_user: CurrentUser,
        *,
        budget_seconds: float = RUN_BUDGET_SECONDS,
        exclude_urls: frozenset[str] = frozenset(),
    ) -> DiscoveryOutcome:
        """Execute one queued run; terminal runs are returned unchanged."""
        run_row, matter_row = self._claim_run(run_id, current_user)
        if run_row["status"] != "running":
            return self._outcome_from_row(run_row)
        settings = self._config.current().source_discovery
        stored_stats = json_object(run_row["stats"]) or {}
        stored_keywords = [
            str(item)
            for item in stored_stats.get("keywords", [])
            if isinstance(item, str)
        ]
        context = build_context(
            type_code=str(matter_row["type_code"]),
            scope_year=int(matter_row["scope_year"]),
            goal=str(matter_row["goal"]),
            scope_attrs=dict(matter_row["scope_attrs"] or {}),
            extra_keywords=stored_keywords,
        )
        queries = _stored_queries(run_row)
        errors: dict[str, str] = {}
        if self._call_model is not None:
            try:
                queries.extend(
                    expand_queries_with_model(context, queries, self._call_model)
                )
            except Exception:
                logger.warning("来源发现查询扩展失败", exc_info=True)
                errors["model"] = "query_expansion_failed"
        queries = _dedupe_queries(queries)
        self._save_queries(run_id, current_user, queries)

        sites, official_domains = self._load_official_sites(current_user, context)
        deadline = time.monotonic() + budget_seconds
        candidates: list[DiscoveredCandidate] = []
        channels: list[str] = []

        provider = build_search_provider(settings)
        if provider is not None:
            channel_failed = False
            for query in queries:
                if time.monotonic() >= deadline:
                    channel_failed = True
                    errors["search"] = "search_timeout"
                    break
                try:
                    candidates.extend(
                        provider.search(query, limit=CHANNEL_LIMIT, deadline=deadline)
                    )
                except DiscoveryError as error:
                    logger.info("搜索服务查询失败：%s", error.code)
                    channel_failed = True
                    errors["search"] = error.code
                except Exception:
                    logger.warning("搜索服务查询异常", exc_info=True)
                    channel_failed = True
                    errors["search"] = "search_failed"
            if not channel_failed:
                channels.append(provider.name)

        if settings.crawler_enabled and sites:
            crawler = SiteCrawler(
                sites,
                max_pages=settings.crawler_max_pages,
                per_host_delay_seconds=settings.crawler_per_host_delay_seconds,
                max_candidates_per_site=settings.crawler_max_candidates_per_site,
            )
            try:
                crawled = crawler.crawl(context, limit=CHANNEL_LIMIT, deadline=deadline)
                candidates.extend(crawled)
                channels.append("crawler")
            except DiscoveryError as error:
                logger.info("官方站点抓取失败：%s", error.code)
                errors["crawler"] = error.code
            except Exception:
                logger.warning("官方站点抓取异常", exc_info=True)
                errors["crawler"] = "crawler_failed"

        if provider is None and not sites:
            errors["channel"] = "no_discovery_channel"
        if errors and not channels:
            error = {
                "code": "discovery_channels_failed",
                "message": "所有发现通道均失败",
                "channels": errors,
            }
            self._finish(
                run_id,
                current_user,
                status="failed",
                provider="mixed",
                stats=_empty_stats(len(queries)),
                error=error,
            )
            return DiscoveryOutcome(
                run_id, "failed", (), (), _empty_stats(len(queries))
            )

        ranked = _rank_candidates(candidates, context, official_domains)
        stats = _empty_stats(len(queries))
        stats["candidates"] = len(ranked)
        registered: list[UUID] = []
        registered_urls: list[str] = []
        read_budget = AUTO_READ_LIMIT
        now = self._clock.now()
        for candidate, canonical, score in ranked:
            if canonical in exclude_urls:
                continue
            existing = self._existing_source(canonical)
            if existing is not None:
                source_id, snapshot_id = existing
                _link_matter_snapshot(
                    self._session_factory,
                    current_user,
                    matter_row["id"],
                    snapshot_id,
                    now,
                )
                self._record_item(
                    current_user,
                    run_id,
                    candidate,
                    canonical,
                    score,
                    decision="duplicate",
                    source_id=source_id,
                    snapshot_id=snapshot_id,
                    now=now,
                )
                stats["duplicate"] = stats.get("duplicate", 0) + 1
                continue
            if not passes_prefilter(candidate, context, official_domains, score):
                reason = rejection_reason_for_prefix(
                    candidate, context, official_domains, score
                )
                self._record_item(
                    current_user,
                    run_id,
                    candidate,
                    canonical,
                    score,
                    decision="rejected",
                    reason=reason or _PRE_FILTER_REASON,
                    now=now,
                )
                stats["rejected"] += 1
                continue
            if read_budget <= 0:
                self._record_item(
                    current_user,
                    run_id,
                    candidate,
                    canonical,
                    score,
                    decision="skipped",
                    reason="read_limit",
                    now=now,
                )
                stats["skipped"] += 1
                continue
            read_budget -= 1
            self._read_and_register(
                current_user,
                matter_row,
                run_id,
                candidate,
                canonical,
                score,
                stats,
                registered,
                registered_urls,
                official_domains,
            )

        status = "partial" if errors else "succeeded"
        if status == "succeeded" and not channels:
            status = "partial"
        provider_name = _provider_label(channels)
        error = (
            {
                "code": "partial_failure",
                "message": "部分发现通道失败",
                "channels": errors,
            }
            if errors
            else None
        )
        self._finish(
            run_id,
            current_user,
            status=status,
            provider=provider_name,
            stats=stats,
            error=error,
        )
        return DiscoveryOutcome(
            run_id, status, tuple(registered), tuple(registered_urls), stats
        )

    def detail(
        self,
        run_id: UUID,
        current_user: CurrentUser,
        *,
        matter_id: UUID | None = None,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        with self._session_factory() as session, transaction(session, current_user):
            query = select(retrieval_run).where(retrieval_run.c.id == run_id)
            if matter_id is not None:
                query = query.where(retrieval_run.c.matter_id == matter_id)
            run_row = session.execute(query).mappings().first()
            if run_row is None:
                raise _run_not_found()
            item_rows = (
                session.execute(
                    select(retrieval_item)
                    .where(retrieval_item.c.run_id == run_id)
                    .order_by(retrieval_item.c.created_at, retrieval_item.c.rank)
                )
                .mappings()
                .all()
            )
        return (
            serialize_run(run_row),
            [serialize_item(row) for row in item_rows],
        )

    def list_runs(
        self, matter_id: UUID, current_user: CurrentUser, *, limit: int = 10
    ) -> list[dict[str, Any]]:
        with self._session_factory() as session, transaction(session, current_user):
            require_matter(session, current_user, matter_id)
            rows = (
                session.execute(
                    select(retrieval_run)
                    .where(retrieval_run.c.matter_id == matter_id)
                    .order_by(retrieval_run.c.created_at.desc())
                    .limit(limit)
                )
                .mappings()
                .all()
            )
        return [serialize_run(row) for row in rows]

    def latest(
        self, matter_id: UUID, current_user: CurrentUser
    ) -> dict[str, Any] | None:
        runs = self.list_runs(matter_id, current_user, limit=1)
        return runs[0] if runs else None

    def _claim_run(
        self, run_id: UUID, current_user: CurrentUser
    ) -> tuple[Mapping[str, Any], Mapping[str, Any]]:
        with self._session_factory() as session, transaction(session, current_user):
            row = (
                session.execute(
                    select(retrieval_run)
                    .where(retrieval_run.c.id == run_id)
                    .with_for_update()
                )
                .mappings()
                .first()
            )
            if row is None:
                raise _run_not_found()
            if row["status"] == "queued":
                session.execute(
                    update(retrieval_run)
                    .where(retrieval_run.c.id == run_id)
                    .values(
                        status="running",
                        started_at=row["started_at"] or self._clock.now(),
                    )
                )
                row = {**row, "status": "running"}
            matter_row = (
                session.execute(select(matter).where(matter.c.id == row["matter_id"]))
                .mappings()
                .one()
            )
        return row, matter_row

    def _save_queries(
        self, run_id: UUID, current_user: CurrentUser, queries: list[DiscoveryQuery]
    ) -> None:
        with self._session_factory() as session, transaction(session, current_user):
            session.execute(
                update(retrieval_run)
                .where(retrieval_run.c.id == run_id)
                .values(queries=[_query_payload(query) for query in queries])
            )

    def _load_official_sites(
        self, current_user: CurrentUser, context: DiscoveryContext
    ) -> tuple[list[OfficialSite], set[str]]:
        school = " ".join(str(context.scope_attrs.get("school") or "").split())
        if not school:
            return [], set()
        purpose = context.scope_attrs.get("purpose")
        with self._session_factory() as session, transaction(session, current_user):
            site_rows = (
                session.execute(
                    select(
                        official_site.c.id,
                        official_site.c.school,
                        official_site.c.domain,
                        official_site.c.aliases,
                    )
                    .where(official_site.c.enabled.is_(True))
                    .order_by(official_site.c.school, official_site.c.domain)
                )
                .mappings()
                .all()
            )
            matched = [
                row
                for row in site_rows
                if _school_matches(school, row["school"], tuple(row["aliases"] or ()))
            ]
            if not matched:
                return [], set()
            entry_statement = (
                select(
                    official_site_entry.c.site_id,
                    official_site_entry.c.url,
                )
                .where(
                    official_site_entry.c.site_id.in_([row["id"] for row in matched]),
                    official_site_entry.c.enabled.is_(True),
                )
                .order_by(
                    official_site_entry.c.site_id,
                    official_site_entry.c.created_at,
                )
            )
            if purpose in {"recommendation", "admission"}:
                entry_statement = entry_statement.where(
                    official_site_entry.c.purpose.in_((purpose, "both"))
                )
            entry_rows = session.execute(entry_statement).all()
        entries: dict[UUID, list[str]] = {}
        for site_id, url in entry_rows:
            entries.setdefault(site_id, []).append(url)
        sites = [
            OfficialSite(
                school=row["school"],
                domain=row["domain"],
                entries=tuple(entries.get(row["id"], ())),
                aliases=tuple(row["aliases"] or ()),
            )
            for row in matched
        ]
        return sites, {row["domain"] for row in matched}

    def _existing_source(self, url: str) -> tuple[UUID, UUID] | None:
        with self._session_factory() as session:
            source_row = (
                session.execute(
                    select(source.c.id, source.c.url).where(source.c.url == url)
                )
                .mappings()
                .first()
            )
            if source_row is None:
                return None
            snapshot_row = session.execute(
                select(snapshot.c.id)
                .where(snapshot.c.source_id == source_row["id"])
                .order_by(snapshot.c.is_current.desc(), snapshot.c.version_no.desc())
                .limit(1)
            ).first()
        if snapshot_row is None:
            return None
        return source_row["id"], snapshot_row[0]

    def _read_and_register(
        self,
        current_user: CurrentUser,
        matter_row: Mapping[str, Any],
        run_id: UUID,
        candidate: DiscoveredCandidate,
        canonical: str,
        score: int,
        stats: dict[str, int],
        registered: list[UUID],
        registered_urls: list[str],
        official_domains: set[str],
    ) -> None:
        publisher = _publisher(candidate, matter_row)
        try:
            result = self._reader(
                {
                    "url": candidate.url,
                    "publisher": publisher,
                    "scope_year": int(matter_row["scope_year"]),
                    "scope": _scope(candidate, matter_row),
                    "title": candidate.title or None,
                    "matter_id": matter_row["id"],
                }
            )
        except SourceReadError as error:
            self._record_item(
                current_user,
                run_id,
                candidate,
                canonical,
                score,
                decision="read_failed",
                read_error_code=error.code[:_MAX_ERROR_CODE],
                now=self._clock.now(),
            )
            stats["read_failed"] += 1
            return
        except Exception:
            logger.warning("候选页面读取异常：%s", candidate.url, exc_info=True)
            self._record_item(
                current_user,
                run_id,
                candidate,
                canonical,
                score,
                decision="read_failed",
                read_error_code="reader_error",
                now=self._clock.now(),
            )
            stats["read_failed"] += 1
            return

        context = _candidate_context(matter_row)
        accepted, reason, auto_check_status = verify_document(
            result, context, official_domains
        )
        if not accepted:
            self._record_item(
                current_user,
                run_id,
                candidate,
                canonical,
                score,
                decision="rejected",
                reason=reason,
                now=self._clock.now(),
            )
            stats["rejected"] += 1
            return

        payload = {
            **source_registration_payload(result),
            "origin": _origin_for(candidate.provider),
            "auto_check_status": auto_check_status or "pending",
        }
        try:
            with self._session_factory() as session:
                registration = register_source(
                    session,
                    current_user,
                    matter_row["id"],
                    SourceCreate.model_validate(payload),
                    now=self._clock.now(),
                )
        except ApiError as error:
            self._record_item(
                current_user,
                run_id,
                candidate,
                canonical,
                score,
                decision="rejected",
                reason=error.code,
                now=self._clock.now(),
            )
            stats["rejected"] += 1
            return
        source_id = UUID(registration["source"]["id"])
        snapshot_id = UUID(registration["snapshot"]["id"])
        registered.append(source_id)
        registered_urls.append(str(result.url))
        stats["registered"] += 1
        self._record_item(
            current_user,
            run_id,
            candidate,
            canonical,
            score,
            decision="registered",
            source_id=source_id,
            snapshot_id=snapshot_id,
            now=self._clock.now(),
        )

    def _record_item(
        self,
        current_user: CurrentUser,
        run_id: UUID,
        candidate: DiscoveredCandidate,
        canonical: str,
        score: int,
        *,
        decision: str,
        reason: str | None = None,
        source_id: UUID | None = None,
        snapshot_id: UUID | None = None,
        read_error_code: str | None = None,
        now: datetime,
    ) -> None:
        with self._session_factory() as session, transaction(session, current_user):
            session.execute(
                insert(retrieval_item).values(
                    id=uuid4(),
                    run_id=run_id,
                    provider=candidate.provider,
                    rank=candidate.rank,
                    url=candidate.url[:500],
                    canonical_url=canonical[:500],
                    title=candidate.title[:500] if candidate.title else None,
                    snippet=candidate.snippet or None,
                    score=score,
                    decision=decision,
                    reason=reason[:64] if reason else None,
                    source_id=source_id,
                    snapshot_id=snapshot_id,
                    read_error_code=read_error_code,
                    created_at=now,
                )
            )

    def _finish(
        self,
        run_id: UUID,
        current_user: CurrentUser,
        *,
        status: str,
        provider: str,
        stats: dict[str, int],
        error: dict[str, Any] | None,
    ) -> None:
        with self._session_factory() as session, transaction(session, current_user):
            session.execute(
                update(retrieval_run)
                .where(retrieval_run.c.id == run_id)
                .values(
                    status=status,
                    provider=provider,
                    stats=stats,
                    error=error,
                    finished_at=self._clock.now(),
                )
            )

    def _outcome_from_row(self, row: Mapping[str, Any]) -> DiscoveryOutcome:
        return DiscoveryOutcome(
            row["id"],
            row["status"],
            (),
            (),
            dict(json_object(row["stats"]) or {}),
        )


def sanitize_keywords(values: list[str] | tuple[str, ...]) -> list[str]:
    if len(values) > MAX_KEYWORDS:
        raise _invalid_keywords("关键词最多 8 项")
    cleaned: list[str] = []
    for value in values:
        text = " ".join(str(value).split())
        if not text or len(text) > MAX_KEYWORD_LENGTH:
            raise _invalid_keywords("关键词长度须为 1 到 40 字符")
        if any(ord(char) < 32 or ord(char) == 127 for char in text):
            raise _invalid_keywords("关键词不能包含控制字符")
        if text not in cleaned:
            cleaned.append(text)
    return cleaned


def build_query_expander(
    config: RuntimeConfig,
) -> ModelCall | None:
    """Build a model call for query expansion, or None when unavailable."""
    try:
        module = importlib.import_module("backend.model_adapter")
    except ImportError:
        return None

    def call_model(
        instruction: str, text: str, response_model: type[BaseModel]
    ) -> BaseModel:
        return module.call_model(
            instruction, text, response_model, settings=config.current()
        )

    return call_model


def serialize_run(row: Mapping[str, Any]) -> dict[str, Any]:
    queries = row["queries"] if isinstance(row["queries"], list) else []
    return {
        "id": str(row["id"]),
        "matter_id": str(row["matter_id"]),
        "trigger": row["trigger"],
        "status": row["status"],
        "queries": [
            {"text": str(item.get("text", "")), "source": str(item.get("source", ""))}
            for item in queries
            if isinstance(item, dict)
        ],
        "provider": row["provider"],
        "stats": json_object(row["stats"]) or {},
        "error": json_object(row["error"]),
        "created_at": iso(row["created_at"]),
        "started_at": iso(row["started_at"]),
        "finished_at": iso(row["finished_at"]),
    }


def serialize_item(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "provider": row["provider"],
        "rank": row["rank"],
        "url": row["url"],
        "title": row["title"],
        "snippet": row["snippet"],
        "score": row["score"],
        "decision": row["decision"],
        "reason": row["reason"],
        "source_id": str(row["source_id"]) if row["source_id"] else None,
        "snapshot_id": str(row["snapshot_id"]) if row["snapshot_id"] else None,
        "read_error_code": row["read_error_code"],
        "created_at": iso(row["created_at"]),
    }


def _rank_candidates(
    candidates: list[DiscoveredCandidate],
    context: DiscoveryContext,
    official_domains: set[str],
) -> list[tuple[DiscoveredCandidate, str, int]]:
    best: dict[str, tuple[DiscoveredCandidate, str, int]] = {}
    for candidate in candidates:
        canonical = canonical_url(candidate.url)
        if not canonical:
            continue
        score = score_candidate(candidate, context, official_domains)
        current = best.get(canonical)
        if current is None or score > current[2]:
            best[canonical] = (candidate, canonical, score)
    return list(best.values())


def _dedupe_queries(queries: list[DiscoveryQuery]) -> list[DiscoveryQuery]:
    seen: set[str] = set()
    result: list[DiscoveryQuery] = []
    for query in queries:
        if query.text in seen:
            continue
        seen.add(query.text)
        result.append(query)
    return result


def _query_payload(query: DiscoveryQuery) -> dict[str, str]:
    return {"text": query.text, "source": query.source}


def _stored_queries(row: Mapping[str, Any]) -> list[DiscoveryQuery]:
    raw = row["queries"] if isinstance(row["queries"], list) else []
    queries: list[DiscoveryQuery] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text", "")).strip()
        source = str(item.get("source", "structured"))
        if text and source in {"structured", "extracted", "model", "keyword"}:
            queries.append(DiscoveryQuery(text=text, source=source))
    return queries


def _empty_stats(query_count: int) -> dict[str, int]:
    return {
        "queries": query_count,
        "candidates": 0,
        "registered": 0,
        "rejected": 0,
        "read_failed": 0,
        "duplicate": 0,
        "skipped": 0,
    }


def _initial_provider(settings: Any) -> str:
    configured = (settings.search_provider == "bocha" and settings.bocha_api_key) or (
        settings.search_provider == "serper" and settings.serper_api_key
    )
    if settings.search_provider in {"bocha", "serper"} and configured:
        return str(settings.search_provider)
    if settings.crawler_enabled:
        return "crawler"
    return "mixed"


def _provider_label(channels: list[str]) -> str:
    if not channels:
        return "mixed"
    if len(channels) == 1:
        return channels[0]
    return "mixed"


def _check_user_rate_limit(
    session: Session, current_user: CurrentUser, now: datetime
) -> None:
    since = now - USER_RATE_WINDOW
    count = session.execute(
        select(func.count())
        .select_from(retrieval_run)
        .where(
            retrieval_run.c.user_id == current_user.user_id,
            retrieval_run.c.trigger == "user",
            retrieval_run.c.created_at >= since,
        )
    ).scalar_one()
    if count >= USER_RATE_LIMIT:
        raise ApiError(
            429,
            "discovery_rate_limited",
            "来源发现发起过于频繁",
            next_step="等待几分钟后重试",
            headers={"Retry-After": "300"},
        )


def _candidate_context(matter_row: Mapping[str, Any]) -> DiscoveryContext:
    return build_context(
        type_code=str(matter_row["type_code"]),
        scope_year=int(matter_row["scope_year"]),
        goal=str(matter_row["goal"]),
        scope_attrs=dict(matter_row["scope_attrs"] or {}),
    )


def _publisher(candidate: DiscoveredCandidate, matter_row: Mapping[str, Any]) -> str:
    school = (matter_row["scope_attrs"] or {}).get("school")
    if isinstance(school, str) and school.strip():
        return school.strip()[:160]
    if candidate.site_name:
        return candidate.site_name[:160]
    return (host_of(candidate.url) or "公开来源")[:160]


def _scope(candidate: DiscoveredCandidate, matter_row: Mapping[str, Any]) -> str | None:
    attrs = matter_row["scope_attrs"] or {}
    for key in ("college", "department", "program", "major", "competition"):
        value = attrs.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:200]
    return candidate.site_name[:200] if candidate.site_name else None


def _origin_for(provider: str) -> str:
    return "site_crawler" if provider == "crawler" else "search_api"


def _link_matter_snapshot(
    session_factory: sessionmaker[Session],
    current_user: CurrentUser,
    matter_id: UUID,
    snapshot_id: UUID,
    now: datetime,
) -> None:
    with session_factory() as session, transaction(session, current_user):
        session.execute(
            pg_insert(matter_source)
            .values(matter_id=matter_id, snapshot_id=snapshot_id, linked_at=now)
            .on_conflict_do_nothing(index_elements=["matter_id", "snapshot_id"])
        )


def _invalid_keywords(message: str) -> ApiError:
    return ApiError(
        422,
        "invalid_keywords",
        message,
        next_step="调整关键词后重试",
        details={"max_keywords": MAX_KEYWORDS, "max_length": MAX_KEYWORD_LENGTH},
    )


def _run_not_found() -> ApiError:
    return ApiError(
        404,
        "discovery_run_not_found",
        "未找到该事项的来源发现运行",
        next_step="刷新运行列表后重试",
    )
