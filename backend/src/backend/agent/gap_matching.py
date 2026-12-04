"""Shared matching rules for requirement gaps."""

from __future__ import annotations

import re

from backend.agent.schemas import (
    EvaluationStatus,
    ExtractedRequirement,
    RequirementEvaluation,
)


def normalize_locator(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def description_mentions_requirement_id(description: str, requirement_id: str) -> bool:
    if not description or not requirement_id:
        return False
    pattern = re.compile(
        rf"(?<![A-Za-z0-9_-]){re.escape(requirement_id)}(?![A-Za-z0-9_-])"
    )
    return pattern.search(description) is not None


def is_deterministic_requirement(
    requirement: ExtractedRequirement,
    evaluation: RequirementEvaluation,
) -> bool:
    return (
        not requirement.is_ambiguous
        and evaluation.status != EvaluationStatus.NEEDS_USER_REVIEW
    )
