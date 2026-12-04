"""Unit tests for deterministic and model-assisted discovery query planning."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from backend.sources.discovery.queries import (
    MAX_QUERIES,
    build_context,
    build_queries,
    expand_queries_with_model,
    public_description,
)


def _context(attrs: dict[str, Any] | None = None, keywords: list[str] | None = None):
    return build_context(
        type_code="pre_recommend",
        scope_year=2026,
        goal="准备推免申请",
        scope_attrs=attrs or {"school": "福州大学", "college": "数学与统计学院"},
        extra_keywords=keywords or [],
    )


def test_context_keeps_only_public_scope_fields() -> None:
    context = _context(
        {
            "school": "福州大学",
            "email": "student@example.com",
            "phone": "1" + "3800000000",
            "notes": "私人备注",
            "keywords": ["计算机学院"],
        }
    )
    assert context.scope_attrs == {
        "school": "福州大学",
        "keywords": ["计算机学院"],
    }
    assert context.keywords == ("计算机学院",)


def test_structured_queries_include_school_college_year_and_type() -> None:
    queries = build_queries(_context())
    assert 0 < len(queries) <= MAX_QUERIES
    assert len({query.text for query in queries}) == len(queries)
    texts = [query.text for query in queries]
    assert any(
        "福州大学" in text
        and "数学与统计学院" in text
        and "2026" in text
        and "推免" in text
        for text in texts
    )
    assert all(query.source == "structured" for query in queries)


def test_queries_cover_previous_year_and_goal_extraction() -> None:
    context = build_context(
        type_code="pre_recommend",
        scope_year=2026,
        goal="查找夏令营报名通知并准备材料",
        scope_attrs={"school": "福州大学"},
    )
    texts = [query.text for query in build_queries(context)]
    assert any("2025" in text for text in texts)
    assert any("夏令营" in text for text in texts)


def test_competition_queries_use_competition_terms() -> None:
    context = build_context(
        type_code="competition",
        scope_year=2026,
        goal="报名挑战杯",
        scope_attrs={"school": "福州大学", "competition": "挑战杯"},
    )
    texts = [query.text for query in build_queries(context)]
    assert any("挑战杯" in text and "竞赛" in text for text in texts)
    assert any("报名" in text for text in texts)


def test_keyword_queries_are_limited_and_deduplicated() -> None:
    context = _context(keywords=["计算机学院", "计算机学院", "软件工程"])
    keyword_queries = [
        query for query in build_queries(context) if query.source == "keyword"
    ]
    assert [query.text for query in keyword_queries] == [
        "福州大学 计算机学院 2026",
        "福州大学 软件工程 2026",
    ]


def test_public_description_excludes_private_fields_and_goal() -> None:
    context = _context(
        {
            "school": "福州大学",
            "college": "数学与统计学院",
            "email": "student@example.com",
        }
    )
    description = public_description(context)
    assert description["school"] == "福州大学"
    assert "email" not in description
    assert "goal" not in description


def test_model_expansion_accepts_only_public_queries_with_signals() -> None:
    context = _context()
    base = build_queries(context)

    def call_model[T: BaseModel](
        instruction: str, text: str, response_model: type[T]
    ) -> T:
        assert "姓名" in instruction
        assert "福州大学" in text
        return response_model.model_validate(
            {
                "queries": [
                    "福州大学 2026 推免 补充通知",
                    "联系 " + "13" + "900000000" + " 咨询推免",
                    "今天天气不错",
                    "福州大学 2026 推免 " + "长" * 90,
                    "福州大学 2026 推免 学院细则",
                ]
            }
        )

    expanded = expand_queries_with_model(context, base, call_model)
    assert [query.text for query in expanded] == [
        "福州大学 2026 推免 补充通知",
        "福州大学 2026 推免 学院细则",
    ]
    assert all(query.source == "model" for query in expanded)
