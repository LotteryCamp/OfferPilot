"""Ports and value types for keyword-driven public source discovery."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal, Protocol

ProviderName = Literal["bocha", "serper", "crawler"]
QuerySource = Literal["structured", "extracted", "model", "keyword"]


@dataclass(frozen=True, slots=True)
class DiscoveryContext:
    """Public matter description used to build queries and filter candidates."""

    type_code: str
    scope_year: int
    goal: str
    scope_attrs: Mapping[str, object]
    keywords: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class DiscoveryQuery:
    text: str
    source: QuerySource


@dataclass(frozen=True, slots=True)
class DiscoveredCandidate:
    provider: ProviderName
    rank: int
    url: str
    title: str = ""
    snippet: str = ""
    site_name: str = ""


class DiscoveryError(ValueError):
    """A structured discovery failure that never includes provider secrets."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


class SearchProvider(Protocol):
    name: str

    def search(
        self,
        query: DiscoveryQuery,
        *,
        limit: int,
        deadline: float,
    ) -> list[DiscoveredCandidate]: ...


class CrawlerProvider(Protocol):
    name: str

    def crawl(
        self,
        context: DiscoveryContext,
        *,
        limit: int,
        deadline: float,
    ) -> list[DiscoveredCandidate]: ...
