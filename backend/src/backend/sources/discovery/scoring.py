"""Deterministic relevance and official-identity checks for discovered sources."""

from __future__ import annotations

import re
import urllib.parse
from collections.abc import Iterable, Mapping
from collections.abc import Set as AbstractSet

from backend.sources.discovery.ports import (
    DiscoveredCandidate,
    DiscoveryContext,
)
from backend.sources.discovery.queries import type_terms, year_terms
from backend.sources.reader import PublicSourceResult

PRE_SCORE_THRESHOLD = 6

_REPOST_TERMS = (
    "转载",
    "转自",
    "来源网络",
    "百家号",
    "搜狐",
    "新浪",
    "知乎",
    "微信公众号",
    "自媒体",
)
_OFF_TOPIC_TERMS = (
    "招聘",
    "校招",
    "社招",
    "高考",
    "开放日",
    "讲座",
    "晚会",
    "运动会",
    "停电",
    "停水",
)
_LOGIN_TERMS = ("登录", "注册", "验证码", "报名系统", "统一身份认证")
_NOTICE_PATH_TERMS = (
    "tzgg",
    "notice",
    "notices",
    "announcement",
    "gonggao",
    "info",
    "content",
    "news",
    "detail",
    "article",
)
_DOMAIN_SUFFIXES = (".edu.cn", ".gov.cn", ".ac.cn")
_WHITESPACE_RE = re.compile(r"\s+")


def canonical_url(value: str) -> str:
    try:
        parts = urllib.parse.urlsplit(value.strip())
    except ValueError:
        return ""
    if parts.scheme.lower() not in {"http", "https"} or not parts.hostname:
        return ""
    host = parts.hostname.lower()
    if ":" in host:
        host = f"[{host}]"
    netloc = host
    if parts.port and parts.port not in (80, 443):
        netloc = f"{host}:{parts.port}"
    path = parts.path or "/"
    return urllib.parse.urlunsplit(
        (parts.scheme.lower(), netloc, path, parts.query, "")
    )


def host_of(url: str) -> str:
    try:
        return (urllib.parse.urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def domain_matches(host: str, domain: str) -> bool:
    normalized = domain.strip().lower().lstrip(".")
    return bool(normalized) and (host == normalized or host.endswith(f".{normalized}"))


def matches_registry(host: str, domains: Iterable[str]) -> bool:
    return any(domain_matches(host, domain) for domain in domains)


def is_education_domain(host: str) -> bool:
    return any(host.endswith(suffix) for suffix in _DOMAIN_SUFFIXES)


def score_candidate(
    candidate: DiscoveredCandidate,
    context: DiscoveryContext,
    official_domains: AbstractSet[str],
) -> int:
    host = host_of(candidate.url)
    path = urllib.parse.urlsplit(candidate.url).path.lower()
    text = _normalize(f"{candidate.title} {candidate.snippet} {candidate.site_name}")
    score = 0
    if matches_registry(host, official_domains):
        score += 4
    if is_education_domain(host):
        score += 2
    if _contains_any(text, type_terms(context)):
        score += 2
    if _contains_any(text, year_terms(context)):
        score += 2
    if _contains_any(text, school_tokens(context)):
        score += 1
    if any(term in path for term in _NOTICE_PATH_TERMS):
        score += 1
    if _contains_any(text, _REPOST_TERMS):
        score -= 4
    if _contains_any(text, _OFF_TOPIC_TERMS):
        score -= 3
    if _contains_any(text, _LOGIN_TERMS):
        score -= 5
    return score


def passes_prefilter(
    candidate: DiscoveredCandidate,
    context: DiscoveryContext,
    official_domains: AbstractSet[str],
    score: int,
) -> bool:
    if score < PRE_SCORE_THRESHOLD:
        return False
    host = host_of(candidate.url)
    if matches_registry(host, official_domains):
        return True
    if not is_education_domain(host):
        return False
    text = _normalize(f"{candidate.title} {candidate.snippet} {candidate.site_name}")
    return _contains_any(text, school_tokens(context))


def verify_document(
    result: PublicSourceResult,
    context: DiscoveryContext,
    official_domains: AbstractSet[str],
) -> tuple[bool, str | None, str | None]:
    """Return (accepted, rejection reason, auto_check_status)."""
    host = host_of(str(result.url))
    text = document_text(result)
    registry_match = matches_registry(host, official_domains)
    identity_match = _contains_any(text, school_tokens(context))
    scope_match = _contains_any(text, (*type_terms(context), *year_terms(context)))
    if not scope_match:
        return False, "out_of_scope", None
    if registry_match:
        if context.scope_attrs.get("school") and not identity_match:
            return False, "official_identity_unclear", None
        return True, None, "passed"
    if is_education_domain(host) and identity_match:
        return True, None, "pending"
    return False, "official_identity_unclear", None


def document_text(result: PublicSourceResult) -> str:
    parts = [result.title]
    parts.extend(fragment.quote for fragment in result.fragments[:20])
    return _normalize(" ".join(parts))


def school_tokens(context: DiscoveryContext) -> tuple[str, ...]:
    tokens: list[str] = []
    for key in (
        "school",
        "college",
        "department",
        "program",
        "major",
        "competition",
        "organizer",
    ):
        value = context.scope_attrs.get(key)
        if isinstance(value, str) and value.strip():
            tokens.append(value.strip())
    return tuple(dict.fromkeys(tokens))


def _normalize(value: str) -> str:
    return _WHITESPACE_RE.sub(" ", value).strip().lower()


def _contains_any(text: str, terms: Iterable[str]) -> bool:
    return any(term and term.lower() in text for term in terms)


def rejection_reason_for_prefix(
    candidate: DiscoveredCandidate,
    context: DiscoveryContext,
    official_domains: AbstractSet[str],
    score: int,
) -> str:
    host = host_of(candidate.url)
    if score < PRE_SCORE_THRESHOLD:
        return "low_relevance"
    if matches_registry(host, official_domains):
        return "low_relevance"
    if not is_education_domain(host):
        return "unofficial_domain"
    return "official_identity_unclear"


def scope_attrs_text(attrs: Mapping[str, object]) -> str:
    return " ".join(str(value) for value in attrs.values() if isinstance(value, str))
