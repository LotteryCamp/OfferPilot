"""Agent source reader that performs one keyword discovery and one supplement."""

from __future__ import annotations

import logging
from typing import Any

from backend.agent.ports import SourceReaderPort
from backend.agent.schemas import SourceDocument, SourceGap
from backend.agent.source_bridge import SourceReadUnavailableError
from backend.identity import CurrentUser
from backend.sources.discovery.ports import DiscoveryContext
from backend.sources.discovery.queries import build_context, type_terms, year_terms
from backend.sources.discovery.scoring import canonical_url
from backend.sources.discovery.service import DiscoveryService

logger = logging.getLogger(__name__)

_AGENT_DISCOVERY_BUDGET_SECONDS = 90.0
_COVERAGE_TEXT_LIMIT = 4000


class DiscoveringSourceReader:
    """Read manual URLs, discover official notices, and record a coverage gap."""

    def __init__(
        self,
        base: SourceReaderPort,
        discovery: DiscoveryService,
        current_user: CurrentUser,
        matter_row: Any,
        *,
        keywords: list[str],
        run_id: str,
    ) -> None:
        self._base = base
        self._discovery = discovery
        self._current_user = current_user
        self._matter_row = matter_row
        self._keywords = keywords
        self._run_id = run_id
        self.gap: SourceGap | None = None

    def fetch_sources(
        self,
        urls: list[str],
        goal: str,
        *,
        scope_year: int | None = None,
    ) -> list[SourceDocument]:
        documents = self._base.fetch_sources(urls, goal, scope_year=scope_year)
        context = build_context(
            type_code=str(self._matter_row["type_code"]),
            scope_year=int(self._matter_row["scope_year"]),
            goal=str(self._matter_row["goal"]),
            scope_attrs=dict(self._matter_row["scope_attrs"] or {}),
            extra_keywords=self._keywords,
        )
        tried = {
            canonical for canonical in (canonical_url(url) for url in urls) if canonical
        }
        for suffix in ("discovery", "supplement"):
            if suffix == "supplement" and _covered(documents, context):
                break
            try:
                outcome = self._discovery.run_for_agent(
                    self._matter_row["id"],
                    self._current_user,
                    keywords=self._keywords,
                    operation_id=f"{self._run_id}:{suffix}",
                    exclude_urls=frozenset(tried),
                    budget_seconds=_AGENT_DISCOVERY_BUDGET_SECONDS,
                )
            except Exception:
                logger.warning("Agent 运行来源发现失败", exc_info=True)
                continue
            new_urls = [
                url
                for url in outcome.registered_urls
                if canonical_url(url) not in tried
            ]
            for url in new_urls:
                try:
                    found = self._base.fetch_sources([url], goal, scope_year=scope_year)
                except SourceReadUnavailableError:
                    logger.info("发现的来源无法读取：%s", url)
                    continue
                documents = _merge_documents(documents, found)
                canonical = canonical_url(url)
                if canonical:
                    tried.add(canonical)
        if not _covered(documents, context):
            self.gap = SourceGap(
                gap_type="missing_basis",
                description="自动来源发现未找到覆盖事项类型与适用年度的官方通知",
            )
        return documents


def _covered(documents: list[SourceDocument], context: DiscoveryContext) -> bool:
    types = [term.lower() for term in type_terms(context)]
    years = [term.lower() for term in year_terms(context)]
    for document in documents:
        text = f"{document.title} {document.content[:_COVERAGE_TEXT_LIMIT]}".lower()
        if any(term in text for term in types) and any(term in text for term in years):
            return True
    return False


def _merge_documents(
    existing: list[SourceDocument], added: list[SourceDocument]
) -> list[SourceDocument]:
    seen = {document.source_version_id for document in existing}
    merged = list(existing)
    for document in added:
        if document.source_version_id in seen:
            continue
        seen.add(document.source_version_id)
        merged.append(document)
    return merged
