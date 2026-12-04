"""Unit tests for deterministic discovery scoring and official verification."""

from __future__ import annotations

from datetime import datetime

from backend.sources import parse_public_html
from backend.sources.discovery.ports import DiscoveredCandidate
from backend.sources.discovery.queries import build_context
from backend.sources.discovery.scoring import (
    PRE_SCORE_THRESHOLD,
    canonical_url,
    passes_prefilter,
    rejection_reason_for_prefix,
    score_candidate,
    verify_document,
)

CONTEXT = build_context(
    type_code="pre_recommend",
    scope_year=2026,
    goal="准备推免申请",
    scope_attrs={"school": "福州大学", "college": "数学与统计学院"},
)


def _candidate(url: str, title: str = "", snippet: str = "", site_name: str = ""):
    return DiscoveredCandidate(
        provider="bocha",
        rank=1,
        url=url,
        title=title,
        snippet=snippet,
        site_name=site_name,
    )


def _document(url: str, title: str, quotes: tuple[str, ...] = ()):
    body = "".join(f"<p>{quote}</p>" for quote in quotes)
    return parse_public_html(
        f"<html><head><title>{title}</title></head><body>{body}</body></html>".encode(),
        content_type="text/html; charset=utf-8",
        final_url=url,
        request={"url": url, "publisher": "测试发布", "scope_year": 2026},
        fetched_at=datetime.fromisoformat("2026-09-09T01:00:00+00:00"),
    )


def test_registry_domain_and_notice_signals_pass_threshold() -> None:
    candidate = _candidate(
        "https://math.fzu.edu.cn/tzgg/2026/notice.html",
        title="福州大学数学与统计学院2026年推免通知",
        snippet="推荐免试研究生工作安排",
        site_name="福州大学",
    )
    score = score_candidate(candidate, CONTEXT, {"fzu.edu.cn"})
    assert score >= PRE_SCORE_THRESHOLD
    assert passes_prefilter(candidate, CONTEXT, {"fzu.edu.cn"}, score)


def test_repost_and_login_terms_reduce_score_below_threshold() -> None:
    candidate = _candidate(
        "https://example.com/notice",
        title="转载：福州大学2026年推免通知",
        snippet="来源网络 登录 验证码",
    )
    assert score_candidate(candidate, CONTEXT, set()) < PRE_SCORE_THRESHOLD
    assert not passes_prefilter(candidate, CONTEXT, set(), 0)
    assert rejection_reason_for_prefix(candidate, CONTEXT, set(), 0) == "low_relevance"


def test_education_domain_requires_school_identity_without_registry() -> None:
    unidentified = _candidate(
        "https://other.edu.cn/notice.html",
        title="2026年推免通知",
        snippet="推荐免试研究生工作安排",
    )
    score = score_candidate(unidentified, CONTEXT, set())
    assert score >= PRE_SCORE_THRESHOLD
    assert not passes_prefilter(unidentified, CONTEXT, set(), score)
    assert (
        rejection_reason_for_prefix(unidentified, CONTEXT, set(), score)
        == "official_identity_unclear"
    )

    commercial = _candidate(
        "https://example.com/notice.html",
        title="福州大学2026年推免通知",
        snippet="推荐免试研究生工作安排",
    )
    assert not passes_prefilter(commercial, CONTEXT, set(), 10)
    assert (
        rejection_reason_for_prefix(commercial, CONTEXT, set(), 10)
        == "unofficial_domain"
    )


def test_verify_document_accepts_registry_page_with_school_identity() -> None:
    document = _document(
        "https://math.fzu.edu.cn/info/1171/10393.htm",
        "福州大学数学与统计学院2026年推免工作方案",
        ("推荐优秀应届本科毕业生免试攻读研究生",),
    )
    accepted, reason, status = verify_document(document, CONTEXT, {"fzu.edu.cn"})
    assert accepted
    assert reason is None
    assert status == "passed"


def test_verify_document_marks_unregistered_education_page_pending() -> None:
    document = _document(
        "https://math.fzu.edu.cn/info/1171/10393.htm",
        "福州大学数学与统计学院2026年推免工作方案",
        ("推荐优秀应届本科毕业生免试攻读研究生",),
    )
    accepted, reason, status = verify_document(document, CONTEXT, set())
    assert accepted
    assert reason is None
    assert status == "pending"


def test_verify_document_rejects_missing_scope_and_unknown_identity() -> None:
    unrelated = _document(
        "https://math.fzu.edu.cn/info/1.html",
        "福州大学数学与统计学院举办运动会",
        ("运动会报名",),
    )
    assert verify_document(unrelated, CONTEXT, {"fzu.edu.cn"}) == (
        False,
        "out_of_scope",
        None,
    )

    unverified = _document(
        "https://other.edu.cn/info/1.html",
        "2026年推免工作方案",
        ("推荐优秀应届本科毕业生免试攻读研究生",),
    )
    assert verify_document(unverified, CONTEXT, set()) == (
        False,
        "official_identity_unclear",
        None,
    )


def test_registry_page_without_school_identity_is_rejected() -> None:
    document = _document(
        "https://news.fzu.edu.cn/info/1.html",
        "2026年推免工作方案",
        ("推荐优秀应届本科毕业生免试攻读研究生",),
    )
    assert verify_document(document, CONTEXT, {"fzu.edu.cn"}) == (
        False,
        "official_identity_unclear",
        None,
    )


def test_canonical_url_normalizes_host_port_and_fragment() -> None:
    assert (
        canonical_url("HTTPS://Math.FZU.EDU.CN:443/info/1.html#top")
        == "https://math.fzu.edu.cn/info/1.html"
    )
    assert canonical_url("https://math.fzu.edu.cn") == "https://math.fzu.edu.cn/"
    assert canonical_url("ftp://math.fzu.edu.cn/file") == ""
    assert canonical_url("not a url") == ""
