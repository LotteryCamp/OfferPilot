"""Unit tests for official-site crawler parsing helpers."""

from __future__ import annotations

from datetime import UTC, datetime

from backend.sources.discovery.crawler import (
    _decode,
    _is_pagination,
    _LinkParser,
    _matches_notice,
    _school_matches,
)
from backend.sources.discovery.queries import build_context
from backend.sources.reader import PublicDocument

CONTEXT = build_context(
    type_code="pre_recommend",
    scope_year=2026,
    goal="准备推免申请",
    scope_attrs={"school": "福州大学", "college": "数学与统计学院"},
)


def _document(body: bytes, content_type: str = "text/html; charset=utf-8"):
    return PublicDocument(
        body=body,
        final_url="https://math.fzu.edu.cn/",
        content_type=content_type,
        media_type=content_type.split(";", 1)[0],
        fetched_at=datetime(2026, 9, 9, tzinfo=UTC),
    )


def test_link_parser_collects_href_and_visible_text() -> None:
    parser = _LinkParser()
    parser.feed(
        """
        <a href="/info/1171/10393.htm"> 福州大学 2026 推免 通知 </a>
        <a href="https://math.fzu.edu.cn/list_2.htm">下一页</a>
        <a>没有链接</a>
        """
    )
    parser.close()
    assert parser.links == [
        ("/info/1171/10393.htm", "福州大学 2026 推免 通知"),
        ("https://math.fzu.edu.cn/list_2.htm", "下一页"),
    ]


def test_notice_matching_requires_type_term_and_school_or_year() -> None:
    assert _matches_notice("福州大学2026年推荐免试研究生通知", CONTEXT)
    assert _matches_notice("福州大学 2025 推免 工作安排", CONTEXT)
    assert not _matches_notice("福州大学举办秋季运动会", CONTEXT)
    assert not _matches_notice("", CONTEXT)


def test_pagination_detection_uses_text_and_url_hints() -> None:
    assert _is_pagination("下一页", "https://math.fzu.edu.cn/list.htm")
    assert _is_pagination("»", "https://math.fzu.edu.cn/list.htm")
    assert _is_pagination("更多", "https://math.fzu.edu.cn/list.htm?page=2")
    assert _is_pagination("更多", "https://math.fzu.edu.cn/list_2.htm")
    assert not _is_pagination("查看详情", "https://math.fzu.edu.cn/info/1.htm")


def test_school_matching_is_bidirectional_substring() -> None:
    assert _school_matches("福州大学", "福州大学数学与统计学院")
    assert _school_matches("福州大学数学与统计学院", "福州大学")
    assert not _school_matches("福州大学", "厦门大学")
    assert not _school_matches("", "福州大学")


def test_decode_uses_declared_charset_and_falls_back() -> None:
    text = "福州大学推免通知"
    assert (
        _decode(_document(text.encode("gb18030"), "text/html; charset=gb18030")) == text
    )
    assert _decode(_document(text.encode("utf-8"))) == text
    assert (
        _decode(_document(text.encode("gb18030"), "text/html; charset=utf-8")) == text
    )
