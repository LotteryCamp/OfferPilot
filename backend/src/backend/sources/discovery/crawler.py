"""Official-site listing crawler for discovered notice links."""

from __future__ import annotations

import time
import urllib.parse
import urllib.robotparser
from collections.abc import Iterable
from dataclasses import dataclass
from html.parser import HTMLParser
from threading import Lock

from backend.sources.discovery.ports import (
    DiscoveredCandidate,
    DiscoveryContext,
    DiscoveryError,
)
from backend.sources.discovery.queries import type_terms, year_terms
from backend.sources.discovery.scoring import (
    canonical_url,
    domain_matches,
    host_of,
    school_tokens,
)
from backend.sources.reader import (
    PublicDocument,
    SourceReadError,
    fetch_public_document,
)

_PAGINATION_TEXTS = frozenset({"下一页", "下页", "后一页", ">", "»", "›"})
_PAGINATION_HINTS = ("page=", "pageindex", "pageno", "pagenum", "/list_")
_MAX_PAGES = 3
_MAX_ENTRIES_PER_SITE = 5
_ROBOTS_TTL_SECONDS = 3600.0


@dataclass(frozen=True, slots=True)
class OfficialSite:
    school: str
    domain: str
    entries: tuple[str, ...]
    aliases: tuple[str, ...] = ()


class _LinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[str, str]] = []
        self._href: str | None = None
        self._text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "a":
            return
        self._href = dict(attrs).get("href") or ""
        self._text = []

    def handle_data(self, data: str) -> None:
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() != "a" or self._href is None:
            return
        text = " ".join("".join(self._text).split())
        if self._href.strip():
            self.links.append((self._href.strip(), text))
        self._href = None
        self._text = []


class _RateLimiter:
    def __init__(self, delay_seconds: float) -> None:
        self._delay = max(delay_seconds, 0.0)
        self._last: dict[str, float] = {}
        self._lock = Lock()

    def wait(self, host: str, deadline: float) -> None:
        if not host:
            return
        with self._lock:
            last = self._last.get(host, 0.0)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise DiscoveryError("crawl_timeout", "站点抓取已超过运行时限")
            wait_seconds = min(self._delay - (time.monotonic() - last), remaining)
            if wait_seconds > 0:
                time.sleep(wait_seconds)
            self._last[host] = time.monotonic()


class _RobotsCache:
    def __init__(self) -> None:
        self._cache: dict[
            str, tuple[float, urllib.robotparser.RobotFileParser | None]
        ] = {}
        self._lock = Lock()

    def allowed(self, url: str, deadline: float) -> bool:
        parts = urllib.parse.urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        with self._lock:
            cached = self._cache.get(origin)
            now = time.monotonic()
            if cached is not None and now - cached[0] < _ROBOTS_TTL_SECONDS:
                parser = cached[1]
            else:
                parser = None
                try:
                    document = fetch_public_document(
                        f"{origin}/robots.txt",
                        timeout_seconds=max(0.5, min(5.0, deadline - now)),
                        max_bytes=512 * 1024,
                        allow_text=True,
                    )
                    parsed = urllib.robotparser.RobotFileParser()
                    parsed.parse(
                        document.body.decode("utf-8", errors="replace").splitlines()
                    )
                    parser = parsed
                except (SourceReadError, DiscoveryError, ValueError, OSError):
                    parser = None
                self._cache[origin] = (now, parser)
        if parser is None:
            return True
        return parser.can_fetch("OfferPilot", url)


class SiteCrawler:
    name = "crawler"

    def __init__(
        self,
        sites: Iterable[OfficialSite],
        *,
        max_pages: int = _MAX_PAGES,
        per_host_delay_seconds: float = 1.0,
        max_candidates_per_site: int = 20,
    ) -> None:
        self._sites = tuple(sites)
        self._max_pages = max(1, min(max_pages, 10))
        self._limiter = _RateLimiter(per_host_delay_seconds)
        self._robots = _RobotsCache()
        self._max_candidates = max(1, min(max_candidates_per_site, 100))

    def crawl(
        self,
        context: DiscoveryContext,
        *,
        limit: int,
        deadline: float,
    ) -> list[DiscoveredCandidate]:
        school = _text(context.scope_attrs.get("school")).lower()
        if not school:
            return []
        matched = [
            site
            for site in self._sites
            if _school_matches(school, site.school, site.aliases)
        ]
        candidates: list[DiscoveredCandidate] = []
        seen: set[str] = set()
        for site in matched:
            for entry in site.entries[:_MAX_ENTRIES_PER_SITE]:
                if time.monotonic() >= deadline or len(candidates) >= limit:
                    break
                for url in self._crawl_entry(site, entry, context, deadline):
                    canonical = canonical_url(url)
                    if not canonical or canonical in seen:
                        continue
                    seen.add(canonical)
                    candidates.append(
                        DiscoveredCandidate(
                            provider="crawler",
                            rank=len(candidates) + 1,
                            url=canonical,
                            title="",
                            snippet="",
                            site_name=site.school,
                        )
                    )
                    if len(candidates) >= min(limit, self._max_candidates):
                        break
                if len(candidates) >= limit:
                    break
        return candidates[:limit]

    def _crawl_entry(
        self,
        site: OfficialSite,
        entry: str,
        context: DiscoveryContext,
        deadline: float,
    ) -> list[str]:
        entry_url = canonical_url(entry)
        if not entry_url or not domain_matches(host_of(entry_url), site.domain):
            return []
        queue = [entry_url]
        visited: set[str] = set()
        found: list[str] = []
        pages = 0
        while queue and pages < self._max_pages and time.monotonic() < deadline:
            page_url = queue.pop(0)
            if page_url in visited:
                continue
            visited.add(page_url)
            pages += 1
            if not self._robots.allowed(page_url, deadline):
                continue
            document = self._fetch(page_url, deadline)
            if document is None:
                continue
            parser = _LinkParser()
            parser.feed(_decode(document))
            parser.close()
            for href, text in parser.links:
                resolved = canonical_url(urllib.parse.urljoin(page_url, href))
                if not resolved:
                    continue
                host = host_of(resolved)
                if not domain_matches(host, site.domain):
                    continue
                if _is_pagination(text, resolved) and resolved not in visited:
                    queue.append(resolved)
                    continue
                if not _matches_notice(text, context):
                    continue
                if resolved == page_url:
                    continue
                found.append(resolved)
                if len(found) >= self._max_candidates:
                    return found
        return found

    def _fetch(self, url: str, deadline: float) -> PublicDocument | None:
        host = host_of(url)
        self._limiter.wait(host, deadline)
        try:
            return fetch_public_document(
                url,
                timeout_seconds=max(0.5, min(10.0, deadline - time.monotonic())),
                max_bytes=2 * 1024 * 1024,
            )
        except (SourceReadError, OSError, ValueError):
            return None


def _decode(document: PublicDocument) -> str:
    charset = ""
    content_type = document.content_type.lower()
    if "charset=" in content_type:
        charset = content_type.split("charset=", 1)[1].split(";", 1)[0].strip(" \"'")
    for encoding in dict.fromkeys([charset, "utf-8", "gb18030"]):
        if not encoding:
            continue
        try:
            return document.body.decode(encoding)
        except (LookupError, UnicodeDecodeError):
            continue
    return document.body.decode("utf-8", errors="replace")


def _school_matches(
    context_school: str, site_school: str, aliases: tuple[str, ...] = ()
) -> bool:
    left = " ".join(context_school.split()).lower()
    if not left:
        return False
    for candidate in (site_school, *aliases):
        right = " ".join(candidate.split()).lower()
        if right and (left == right or left in right or right in left):
            return True
    return False


def _matches_notice(text: str, context: DiscoveryContext) -> bool:
    if not text:
        return False
    lowered = text.lower()
    if not any(term.lower() in lowered for term in type_terms(context)):
        return False
    signals = (*year_terms(context), *school_tokens(context))
    return any(term and term.lower() in lowered for term in signals)


def _is_pagination(text: str, url: str) -> bool:
    if text in _PAGINATION_TEXTS:
        return True
    lowered = url.lower()
    return any(hint in lowered for hint in _PAGINATION_HINTS)


def _text(value: object) -> str:
    return " ".join(str(value).split()) if value is not None else ""
