"""User-level personal fact persistence, versioning, and basis-state helpers."""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import func, insert, select, update
from sqlalchemy.orm import Session

from backend.basis import canonical_json, fact_basis_entry
from backend.errors import ApiError
from backend.fact_types import (
    ACADEMIC,
    BASIC,
    CERTIFICATE,
    COMPETITION,
    EXPERIENCE,
    EXPERIENCE_KINDS,
    LANGUAGE,
    LEGACY_COURSE_COUNT_KEYS,
    MAKEUP_OR_REPEAT_KEY,
    NON_GRADUATION_YEAR_CREDITS_KEY,
    OTHER,
    RECOMMENDATION,
    FactKeyError,
    FactTitleError,
    FactValueError,
    expand_fact_keys,
    get_category_spec,
    is_registered_fact_key,
    normalize_title,
    resolve_fact_spec,
    supported_categories,
)
from backend.fact_types import (
    stored_fact_keys as persistable_fact_keys,
)
from backend.identity import CurrentUser
from backend.schemas import FactWriteRequest
from backend.services.common import iso, lock_workspace_basis, transaction, uuid_text
from backend.tables import (
    candidate_plan,
    matter,
    requirement,
    requirement_self_check,
    workspace,
)
from backend.tables import (
    fact as fact_table,
)
from backend.tables import (
    fact_document as document_table,
)
from backend.tables import (
    fact_version as version_table,
)


def create_fact(
    session: Session,
    current_user: CurrentUser,
    body: FactWriteRequest,
    *,
    now: datetime,
    timezone: ZoneInfo,
) -> dict[str, Any]:
    with transaction(session, current_user):
        lock_workspace_basis(session, current_user)
        owner_id = current_user.user_id
        normalized = _normalize_request(
            session,
            owner_id,
            body,
            today=now.astimezone(timezone).date(),
        )
        if _single_value_category(normalized["category"]):
            occupied = session.execute(
                select(fact_table.c.fact_id).where(
                    fact_table.c.owner_id == owner_id,
                    fact_table.c.category == normalized["category"],
                    fact_table.c.fact_key == normalized["fact_key"],
                    fact_table.c.status == "active",
                )
            ).first()
            if occupied is not None:
                raise ApiError(
                    409,
                    "fact_key_occupied",
                    "该类别下同一事实键已有当前记录",
                    next_step="修改已有事实，或停用后再新建",
                )
        fact_id = uuid4()
        session.execute(
            insert(fact_table).values(
                fact_id=fact_id,
                owner_id=owner_id,
                category=normalized["category"],
                fact_key=normalized["fact_key"],
                title=normalized["title"],
                status="active",
                created_at=now,
                revoked_at=None,
            )
        )
        _insert_version(
            session,
            fact_id=fact_id,
            version_no=1,
            normalized=normalized,
            now=now,
        )
        session.flush()
        current = _load_current(session, fact_id)
        assert current is not None
        return _result(
            session,
            owner_id,
            current,
            created=True,
            changed_fact_key=normalized["fact_key"],
        )


def update_fact(
    session: Session,
    current_user: CurrentUser,
    fact_id: UUID,
    body: FactWriteRequest,
    *,
    now: datetime,
    timezone: ZoneInfo,
) -> dict[str, Any]:
    with transaction(session, current_user):
        lock_workspace_basis(session, current_user)
        owner_id = current_user.user_id
        instance = _require_instance(session, owner_id, fact_id, for_update=True)
        if instance["status"] == "revoked":
            raise ApiError(
                409,
                "fact_revoked",
                "该事实已停用",
                next_step="新建事实实例后重新录入",
            )
        if (
            body.category != instance["category"]
            or body.fact_key != instance["fact_key"]
        ):
            raise ApiError(
                422,
                "fact_identity_mismatch",
                "替换事实时不得修改类别或事实键",
                next_step="新建事实实例后重新录入",
            )
        normalized = _normalize_request(
            session,
            owner_id,
            body,
            today=now.astimezone(timezone).date(),
        )
        current = _load_current(session, fact_id, for_update=True)
        if current is not None and _same_content(session, current, normalized):
            return _result(
                session,
                owner_id,
                current,
                created=False,
                changed_fact_key=instance["fact_key"],
            )
        next_version = (
            session.execute(
                select(func.max(version_table.c.version_no)).where(
                    version_table.c.fact_id == fact_id
                )
            ).scalar_one_or_none()
            or 0
        ) + 1
        if current is not None:
            session.execute(
                update(version_table)
                .where(version_table.c.id == current["version_id"])
                .values(confirm_status="superseded", superseded_at=now)
            )
        if instance["title"] != normalized["title"]:
            session.execute(
                update(fact_table)
                .where(fact_table.c.fact_id == fact_id)
                .values(title=normalized["title"])
            )
        _insert_version(
            session,
            fact_id=fact_id,
            version_no=next_version,
            normalized=normalized,
            now=now,
        )
        session.flush()
        created = _load_current(session, fact_id)
        assert created is not None
        return _result(
            session,
            owner_id,
            created,
            created=True,
            changed_fact_key=instance["fact_key"],
        )


def revoke_fact(
    session: Session,
    current_user: CurrentUser,
    fact_id: UUID,
    *,
    now: datetime,
) -> dict[str, Any]:
    with transaction(session, current_user):
        lock_workspace_basis(session, current_user)
        owner_id = current_user.user_id
        instance = _require_instance(session, owner_id, fact_id, for_update=True)
        if instance["status"] == "active":
            session.execute(
                update(fact_table)
                .where(fact_table.c.fact_id == fact_id)
                .values(status="revoked", revoked_at=now)
            )
            session.flush()
        current = _load_current(session, fact_id)
        return _result(
            session,
            owner_id,
            current,
            created=False,
            changed_fact_key=instance["fact_key"],
            revoked=True,
        )


def list_facts(
    session: Session,
    current_user: CurrentUser,
    category: str | None = None,
) -> dict[str, Any]:
    with transaction(session, current_user):
        if category is not None and get_category_spec(category) is None:
            raise ApiError(
                422,
                "unsupported_fact_category",
                "事实类别未注册",
                next_step="使用当前支持的事实类别",
                details={"supported_categories": supported_categories()},
            )
        rows = _current_rows(
            session,
            current_user.user_id,
            category=category,
        )
        return {"facts": [_serialize_fact(row) for row in rows]}


def get_fact(
    session: Session,
    current_user: CurrentUser,
    fact_id: UUID,
) -> dict[str, Any]:
    with transaction(session, current_user):
        instance = _require_instance(session, current_user.user_id, fact_id)
        current = _load_current(session, fact_id)
        versions = (
            session.execute(
                select(
                    fact_table.c.fact_id,
                    fact_table.c.category,
                    fact_table.c.fact_key,
                    fact_table.c.title,
                    fact_table.c.status.label("fact_status"),
                    fact_table.c.revoked_at,
                    version_table.c.id.label("version_id"),
                    version_table.c.version_no,
                    version_table.c.value_text,
                    version_table.c.value_json,
                    version_table.c.value_hash,
                    version_table.c.trust_level,
                    version_table.c.confirm_status,
                    version_table.c.confirmed_at,
                    version_table.c.superseded_at,
                    version_table.c.created_at.label("version_created_at"),
                )
                .join(version_table, version_table.c.fact_id == fact_table.c.fact_id)
                .where(
                    fact_table.c.owner_id == current_user.user_id,
                    fact_table.c.fact_id == fact_id,
                )
                .order_by(version_table.c.version_no.desc())
            )
            .mappings()
            .all()
        )
        return {
            "fact": _serialize_fact(current) if current is not None else None,
            "instance": {
                "fact_id": uuid_text(instance["fact_id"]),
                "category": instance["category"],
                "fact_key": instance["fact_key"],
                "title": instance["title"],
                "status": instance["status"],
                "revoked_at": iso(instance["revoked_at"]),
            },
            "versions": [_serialize_fact(row) for row in versions],
        }


def relevant_fact_keys(session: Session, matter_id: UUID) -> list[str]:
    field_keys = (
        session.execute(
            select(requirement.c.field_key).where(
                requirement.c.matter_id == matter_id,
                requirement.c.extract_status != "rejected",
            )
        )
        .scalars()
        .all()
    )
    missing_fields = session.execute(
        select(requirement_self_check.c.missing_fields)
        .join(
            requirement,
            requirement.c.id == requirement_self_check.c.requirement_id,
        )
        .where(
            requirement.c.matter_id == matter_id,
            requirement.c.extract_status != "rejected",
        )
    ).scalars()
    keys = {str(key) for key in field_keys if key}
    for fields in missing_fields:
        for key in fields or []:
            if key:
                keys.add(str(key))
    return _basis_relevant_fact_keys(keys)


def current_fact_entries(
    session: Session,
    owner_id: UUID,
    fact_keys: Iterable[str],
    *,
    missing_keys: Iterable[str] = (),
) -> list[dict[str, Any]]:
    keys = persistable_fact_keys(fact_keys)
    entries = [_entry(row) for row in _current_rows(session, owner_id, fact_keys=keys)]
    present = {entry["fact_key"] for entry in entries}
    entries.extend(fact_basis_entry(key) for key in sorted(set(missing_keys) - present))
    return entries


def registered_basis_keys(fact_keys: Iterable[str]) -> list[str]:
    return [
        key for key in persistable_fact_keys(fact_keys) if is_registered_fact_key(key)
    ]


def fact_catalog(
    session: Session,
    owner_id: UUID,
) -> list[dict[str, Any]]:
    """Return active fact keys and types, with titles only for single-value categories."""
    rows = _current_rows(session, owner_id)
    catalog: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for row in rows:
        identity = (row["category"], row["fact_key"])
        if identity in seen:
            continue
        seen.add(identity)
        catalog.append(
            {
                "category": row["category"],
                "fact_key": row["fact_key"],
                "title": row["title"]
                if _single_value_category(row["category"])
                else None,
                "value_type": _catalog_value_type(
                    row["category"], row["fact_key"], row["value_json"]
                ),
            }
        )
    return catalog


def agent_fact_values(
    session: Session,
    owner_id: UUID,
    fact_keys: Iterable[str],
) -> dict[str, list[dict[str, Any]]]:
    requested = set(fact_keys)
    keys = persistable_fact_keys(requested)
    rows = _current_rows(session, owner_id, fact_keys=keys)
    values: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        try:
            spec = resolve_fact_spec(
                row["category"], row["fact_key"], row["value_json"]
            )
        except FactKeyError:
            continue
        rendered = spec.render(row["value_json"])
        if rendered.agent_value is None:
            continue
        values.setdefault(row["fact_key"], []).append(
            {
                "fact_id": uuid_text(row["fact_id"]),
                "category": row["category"],
                "title": row["title"],
                "value": rendered.agent_value,
                "value_text": row["value_text"],
            }
        )

    experiences = values.get("experience", [])
    for kind in EXPERIENCE_KINDS:
        key = f"experience.{kind}"
        if key not in requested:
            continue
        filtered = [
            candidate
            for candidate in experiences
            if isinstance(candidate["value"], dict)
            and candidate["value"].get("kind") == kind
        ]
        if filtered:
            values[key] = filtered
    return values


def expected_fact_entries(session: Session, owner_id: UUID) -> list[dict[str, Any]]:
    return [_entry(row) for row in _current_rows(session, owner_id)]


def assert_fact_versions(
    session: Session,
    owner_id: UUID,
    expected: list[dict[str, Any]] | None,
) -> None:
    if expected is None:
        return
    current = expected_fact_entries(session, owner_id)
    stale = _entry_diffs(expected, current)
    if not stale:
        return
    raise ApiError(
        409,
        "version_conflict",
        "运行依赖的事实版本已变化",
        next_step="重新发起运行，使用最新确认事实生成候选",
        details={"stale_facts": stale},
    )


def basis_fact_keys(basis_input: Any) -> set[str]:
    return _entry_fact_keys(_stored_fact_entries(basis_input))


def _entry_fact_keys(entries: Iterable[Mapping[str, Any]]) -> set[str]:
    return set(_basis_relevant_fact_keys(entry["fact_key"] for entry in entries))


def _basis_relevant_fact_keys(keys: Iterable[str]) -> list[str]:
    relevant = set(keys)
    if relevant & LEGACY_COURSE_COUNT_KEYS:
        relevant.add(MAKEUP_OR_REPEAT_KEY)
    return expand_fact_keys(relevant)


def missing_basis_fact_keys(basis_input: Any) -> set[str]:
    return {
        entry["fact_key"]
        for entry in _stored_fact_entries(basis_input)
        if entry["fact_id"] is None
    }


def plan_basis_state(
    session: Session,
    owner_id: UUID,
    plan_row: Mapping[str, Any],
) -> tuple[str, list[dict[str, Any]]]:
    matter_id = plan_row["matter_id"]
    stored = _stored_fact_entries(plan_row.get("basis_input"))
    relevant = set(relevant_fact_keys(session, matter_id))
    relevant.update(_entry_fact_keys(stored))
    current = current_fact_entries(session, owner_id, relevant)
    titles = _fact_titles(session, owner_id, [*stored, *current])
    return _basis_state(plan_row, relevant, current, stored, titles)


def plan_basis_states(
    session: Session,
    owner_id: UUID,
    plans: Iterable[Mapping[str, Any]],
) -> dict[UUID, tuple[str, list[dict[str, Any]]]]:
    plan_list = list(plans)
    states: dict[UUID, tuple[str, list[dict[str, Any]]]] = {}
    relevant_by_matter: dict[UUID, set[str]] = {}
    keys_by_matter: dict[UUID, set[str]] = {}
    for plan in plan_list:
        matter_id = plan["matter_id"]
        if matter_id not in relevant_by_matter:
            relevant_by_matter[matter_id] = set(relevant_fact_keys(session, matter_id))
            keys_by_matter[matter_id] = set(relevant_by_matter[matter_id])
        keys_by_matter[matter_id].update(basis_fact_keys(plan.get("basis_input")))
    current_by_matter: dict[UUID, list[dict[str, Any]]] = {
        matter_id: current_fact_entries(session, owner_id, keys)
        for matter_id, keys in keys_by_matter.items()
    }
    for plan in plan_list:
        matter_id = plan["matter_id"]
        stored = _stored_fact_entries(plan.get("basis_input"))
        relevant = relevant_by_matter[matter_id] | _entry_fact_keys(stored)
        current = [
            entry
            for entry in current_by_matter[matter_id]
            if entry["fact_key"] in relevant
        ]
        titles = _fact_titles(session, owner_id, [*stored, *current])
        states[plan["id"]] = _basis_state(plan, relevant, current, stored, titles)
    return states


def stale_facts_for_plan(
    session: Session,
    owner_id: UUID,
    plan_row: Mapping[str, Any],
) -> list[dict[str, Any]]:
    return plan_basis_state(session, owner_id, plan_row)[1]


def _basis_state(
    plan_row: Mapping[str, Any],
    relevant: set[str],
    current: list[dict[str, Any]],
    stored: list[dict[str, Any]],
    titles: Mapping[str, str | None],
) -> tuple[str, list[dict[str, Any]]]:
    if plan_row["status"] != "pending" or not relevant:
        return "not_applicable", []
    diffs = _entry_diffs(stored, current)
    result: list[dict[str, Any]] = []
    for diff in diffs:
        fact_key = diff["fact_key"]
        fact_id = diff.get("fact_id")
        current_fact_id = diff.get("current_fact_id")
        title = titles.get(fact_id or "") or (
            titles.get(current_fact_id) if current_fact_id else None
        )
        result.append(
            {
                "fact_key": fact_key,
                "fact_id": fact_id,
                "title": title,
                "change": diff["change"],
                "stored_version_no": diff.get("stored_version_no"),
                "current_version_no": diff.get("current_version_no"),
                "current_fact_id": current_fact_id,
            }
        )
    return ("stale" if result else "current"), result


def _entry_diffs(
    stored: list[dict[str, Any]],
    current: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    stored_map = {
        (entry["fact_key"], entry["fact_id"]): entry
        for entry in stored
        if entry.get("fact_id") is not None
    }
    current_map = {
        (entry["fact_key"], entry["fact_id"]): entry
        for entry in current
        if entry.get("fact_id") is not None
    }
    diffs: list[dict[str, Any]] = []
    for key in sorted(set(stored_map) | set(current_map)):
        fact_key, fact_id = key
        before = stored_map.get(key)
        after = current_map.get(key)
        if after is None:
            diffs.append(
                {
                    "fact_key": fact_key,
                    "fact_id": fact_id,
                    "change": "removed",
                    "stored_version_no": before.get("version_no") if before else None,
                    "current_version_no": None,
                    "current_fact_id": None,
                }
            )
            continue
        if before is None:
            diffs.append(
                {
                    "fact_key": fact_key,
                    "fact_id": after["fact_id"],
                    "change": "added",
                    "stored_version_no": None,
                    "current_version_no": after["version_no"],
                    "current_fact_id": after["fact_id"],
                }
            )
            continue
        if (
            before.get("version_no") != after["version_no"]
            or before.get("value_hash") != after["value_hash"]
        ):
            diffs.append(
                {
                    "fact_key": fact_key,
                    "fact_id": after["fact_id"],
                    "change": "version_changed",
                    "stored_version_no": before.get("version_no"),
                    "current_version_no": after["version_no"],
                    "current_fact_id": after["fact_id"],
                }
            )
    return diffs


def _entry(row: Mapping[str, Any]) -> dict[str, Any]:
    return fact_basis_entry(
        row["fact_key"], row["fact_id"], row["version_no"], row["value_hash"]
    )


def _catalog_value_type(
    category: str,
    fact_key: str,
    value: Mapping[str, Any],
) -> str:
    if category == BASIC:
        if fact_key == "birth_date":
            return "date"
        if fact_key in ("enrollment_year", "graduation_year"):
            return "number"
        if fact_key in ("gender", "political_status"):
            return "enum"
        return "text"
    if category == ACADEMIC and fact_key == NON_GRADUATION_YEAR_CREDITS_KEY:
        return "boolean"
    if category in (ACADEMIC, LANGUAGE):
        return "number"
    if category in (CERTIFICATE, COMPETITION):
        return "text"
    if category in (EXPERIENCE, RECOMMENDATION):
        return "object"
    if category == OTHER:
        raw = value.get("value")
        if isinstance(raw, bool):
            return "boolean"
        if isinstance(raw, (int, float)):
            return "number"
    return "text"


def _stored_fact_entries(basis_input: Any) -> list[dict[str, Any]]:
    if not isinstance(basis_input, dict):
        return []
    raw = basis_input.get("confirmed_facts")
    if not isinstance(raw, list):
        return []
    entries: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        fact_key = item.get("fact_key") or item.get("fact_type")
        if not isinstance(fact_key, str) or not fact_key:
            continue
        fact_id = item.get("fact_id")
        entries.append(
            fact_basis_entry(
                fact_key,
                fact_id if isinstance(fact_id, str) else None,
                item.get("version_no"),
                item.get("value_hash"),
            )
        )
    return entries


def _fact_titles(
    session: Session,
    owner_id: UUID,
    entries: Iterable[Mapping[str, Any]],
) -> dict[str, str | None]:
    fact_ids = {
        entry.get("fact_id")
        for entry in entries
        if isinstance(entry.get("fact_id"), str)
    }
    if not fact_ids:
        return {}
    rows = (
        session.execute(
            select(fact_table.c.fact_id, fact_table.c.title).where(
                fact_table.c.owner_id == owner_id,
                fact_table.c.fact_id.in_([UUID(value) for value in fact_ids]),
            )
        )
        .mappings()
        .all()
    )
    return {str(row["fact_id"]): row["title"] for row in rows}


def _current_rows(
    session: Session,
    owner_id: UUID,
    *,
    fact_keys: Iterable[str] | None = None,
    category: str | None = None,
) -> Sequence[Mapping[str, Any]]:
    statement = (
        select(
            fact_table.c.fact_id,
            fact_table.c.category,
            fact_table.c.fact_key,
            fact_table.c.title,
            fact_table.c.status.label("fact_status"),
            fact_table.c.revoked_at,
            version_table.c.id.label("version_id"),
            version_table.c.version_no,
            version_table.c.value_text,
            version_table.c.value_json,
            version_table.c.value_hash,
            version_table.c.trust_level,
            version_table.c.confirm_status,
            version_table.c.confirmed_at,
            version_table.c.superseded_at,
            version_table.c.created_at.label("version_created_at"),
        )
        .join(version_table, version_table.c.fact_id == fact_table.c.fact_id)
        .where(
            fact_table.c.owner_id == owner_id,
            fact_table.c.status == "active",
            version_table.c.confirm_status == "confirmed",
        )
        .order_by(fact_table.c.fact_key, fact_table.c.fact_id)
    )
    if category is not None:
        statement = statement.where(fact_table.c.category == category)
    if fact_keys is not None:
        keys = sorted(set(fact_keys))
        if not keys:
            return []
        statement = statement.where(fact_table.c.fact_key.in_(keys))
    return session.execute(statement).mappings().all()


def _load_current(
    session: Session,
    fact_id: UUID,
    *,
    for_update: bool = False,
) -> Mapping[str, Any] | None:
    statement = (
        select(
            fact_table.c.fact_id,
            fact_table.c.category,
            fact_table.c.fact_key,
            fact_table.c.title,
            fact_table.c.status.label("fact_status"),
            fact_table.c.revoked_at,
            version_table.c.id.label("version_id"),
            version_table.c.version_no,
            version_table.c.value_text,
            version_table.c.value_json,
            version_table.c.value_hash,
            version_table.c.trust_level,
            version_table.c.confirm_status,
            version_table.c.confirmed_at,
            version_table.c.superseded_at,
            version_table.c.created_at.label("version_created_at"),
        )
        .join(version_table, version_table.c.fact_id == fact_table.c.fact_id)
        .where(
            fact_table.c.fact_id == fact_id,
            version_table.c.confirm_status == "confirmed",
        )
    )
    if for_update:
        statement = statement.with_for_update()
    return session.execute(statement).mappings().first()


def _require_instance(
    session: Session,
    owner_id: UUID,
    fact_id: UUID,
    *,
    for_update: bool = False,
) -> Mapping[str, Any]:
    statement = select(fact_table).where(
        fact_table.c.owner_id == owner_id,
        fact_table.c.fact_id == fact_id,
    )
    if for_update:
        statement = statement.with_for_update()
    row = session.execute(statement).mappings().first()
    if row is None:
        raise ApiError(
            404,
            "fact_not_found",
            "未找到该事实",
            next_step="刷新个人资料后重试",
        )
    return row


def _normalize_request(
    session: Session,
    owner_id: UUID,
    body: FactWriteRequest,
    *,
    today: date,
) -> dict[str, Any]:
    category_spec = get_category_spec(body.category)
    if category_spec is None:
        raise ApiError(
            422,
            "unsupported_fact_category",
            "事实类别未注册",
            next_step="使用当前支持的事实类别",
            details={"supported_categories": supported_categories()},
        )
    try:
        spec = resolve_fact_spec(body.category, body.fact_key, body.value)
    except FactKeyError as exc:
        raise ApiError(
            422,
            exc.code,
            str(exc),
            next_step="核对事实类别与事实键",
        ) from exc
    try:
        title = normalize_title(body.category, body.title)
    except FactTitleError as exc:
        raise ApiError(
            422,
            "invalid_fact_title",
            str(exc),
            next_step="按类别规则填写标题",
        ) from exc
    try:
        value_json = spec.normalize(body.value)
        if spec.category == RECOMMENDATION:
            value_json = _canonicalize_document(session, owner_id, value_json)
        if (
            spec.category == BASIC
            and spec.fact_key == "birth_date"
            and value_json["date"] > today.isoformat()
        ):
            raise FactValueError(
                [
                    {
                        "path": "value.date",
                        "code": "date_out_of_range",
                        "message": "出生日期不得晚于今天",
                    }
                ]
            )
    except FactValueError as exc:
        raise ApiError(
            422,
            "invalid_fact_value",
            "事实值不合法",
            next_step="按 issues 修正事实值后重试",
            details={"issues": exc.issues},
        ) from exc
    rendered = spec.render(value_json)
    document_id = (
        UUID(value_json["document"]["document_id"])
        if spec.category == RECOMMENDATION
        else None
    )
    return {
        "category": body.category,
        "fact_key": spec.fact_key,
        "title": title,
        "value_json": value_json,
        "document_id": document_id,
        "value_text": rendered.value_text,
        "value_hash": _value_hash(
            category=body.category,
            fact_key=spec.fact_key,
            title=title,
            value_json=value_json,
            value_text=rendered.value_text,
        ),
    }


def _canonicalize_document(
    session: Session,
    owner_id: UUID,
    value: Mapping[str, Any],
) -> dict[str, Any]:
    document_id = UUID(value["document"]["document_id"])
    row = (
        session.execute(
            select(
                document_table.c.document_id,
                document_table.c.filename,
                document_table.c.content_type,
                document_table.c.byte_size,
                document_table.c.content_hash,
            ).where(
                document_table.c.owner_id == owner_id,
                document_table.c.document_id == document_id,
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise FactValueError(
            [
                {
                    "path": "value.document.document_id",
                    "code": "document_not_found",
                    "message": "电子文档不存在或不属于当前用户",
                }
            ]
        )
    return {
        **value,
        "document": {
            "document_id": uuid_text(row["document_id"]),
            "filename": row["filename"],
            "content_type": row["content_type"],
            "byte_size": row["byte_size"],
            "content_hash": row["content_hash"],
        },
    }


def _insert_version(
    session: Session,
    *,
    fact_id: UUID,
    version_no: int,
    normalized: Mapping[str, Any],
    now: datetime,
) -> None:
    session.execute(
        insert(version_table).values(
            id=uuid4(),
            fact_id=fact_id,
            version_no=version_no,
            value_text=normalized["value_text"],
            value_json=normalized["value_json"],
            value_hash=normalized["value_hash"],
            document_id=normalized.get("document_id"),
            trust_level="self",
            confirm_status="confirmed",
            confirmed_at=now,
            superseded_at=None,
            created_at=now,
        )
    )


def _same_content(
    session: Session, current: Mapping[str, Any], normalized: Mapping[str, Any]
) -> bool:
    if current["title"] != normalized["title"]:
        return False
    # JSONB equality preserves JSON types and compares numbers by value across hash formats.
    return session.execute(
        select(version_table.c.value_json == normalized["value_json"]).where(
            version_table.c.id == current["version_id"]
        )
    ).scalar_one()


def _result(
    session: Session,
    owner_id: UUID,
    current: Mapping[str, Any] | None,
    *,
    created: bool,
    changed_fact_key: str,
    revoked: bool = False,
) -> dict[str, Any]:
    affected = _affected_plans(
        session,
        owner_id,
        fact_key=changed_fact_key,
        fact_id=uuid_text(current["fact_id"]) if current is not None else None,
        version_no=current["version_no"] if current is not None else None,
        revoked=revoked,
    )
    return {
        "fact": _serialize_fact(current) if current is not None else None,
        "created": created,
        "affected_plans": affected["plans"],
        "affected_matters": affected["matters"],
    }


def _affected_plans(
    session: Session,
    owner_id: UUID,
    *,
    fact_key: str,
    fact_id: str | None,
    version_no: int | None,
    revoked: bool,
) -> dict[str, list[dict[str, Any]]]:
    rows = (
        session.execute(
            select(
                candidate_plan.c.id,
                candidate_plan.c.matter_id,
                candidate_plan.c.version_no,
                candidate_plan.c.basis_input,
                matter.c.goal,
            )
            .join(matter, matter.c.id == candidate_plan.c.matter_id)
            .join(workspace, workspace.c.id == matter.c.workspace_id)
            .where(
                workspace.c.owner_id == owner_id,
                candidate_plan.c.status == "pending",
            )
            .order_by(candidate_plan.c.version_no.desc())
        )
        .mappings()
        .all()
    )
    relevant: dict[UUID, set[str]] = {}
    plans: list[dict[str, Any]] = []
    matters: dict[UUID, dict[str, Any]] = {}
    for plan in rows:
        if fact_id is None:
            continue
        stored = _stored_fact_entries(plan["basis_input"])
        matching = next(
            (
                entry
                for entry in stored
                if entry["fact_key"] == fact_key and entry["fact_id"] == fact_id
            ),
            None,
        )
        if matching is not None:
            if not revoked and matching["version_no"] == version_no:
                continue
        elif revoked:
            continue
        elif fact_key not in _entry_fact_keys(stored):
            matter_id = plan["matter_id"]
            if matter_id not in relevant:
                relevant[matter_id] = set(relevant_fact_keys(session, matter_id))
            if fact_key not in relevant[matter_id]:
                continue
        plans.append(
            {
                "plan_id": uuid_text(plan["id"]),
                "matter_id": uuid_text(plan["matter_id"]),
                "matter_goal": plan["goal"],
                "version_no": plan["version_no"],
                "changed_fact_keys": [fact_key],
            }
        )
        matters.setdefault(
            plan["matter_id"],
            {
                "matter_id": uuid_text(plan["matter_id"]),
                "goal": plan["goal"],
                "plan_count": 0,
            },
        )
        matters[plan["matter_id"]]["plan_count"] += 1
    return {"plans": plans, "matters": list(matters.values())}


def _single_value_category(category: str) -> bool:
    spec = get_category_spec(category)
    return bool(spec and spec.single_value)


def _value_hash(
    *,
    category: str,
    fact_key: str,
    title: str | None,
    value_json: Mapping[str, Any],
    value_text: str,
) -> str:
    payload = {
        "category": category,
        "fact_key": fact_key,
        "title": title,
        "value_json": dict(value_json),
        "value_text": value_text,
    }
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def _serialize_fact(row: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "fact_id": uuid_text(row["fact_id"]),
        "version_id": uuid_text(row["version_id"]),
        "category": row["category"],
        "fact_key": row["fact_key"],
        "title": row["title"],
        "value": row["value_json"],
        "value_text": row["value_text"],
        "trust_level": row["trust_level"],
        "status": row["fact_status"],
        "version_status": row["confirm_status"],
        "version_no": row["version_no"],
        "value_hash": row["value_hash"],
        "confirmed_at": iso(row["confirmed_at"]),
        "superseded_at": iso(row["superseded_at"]),
        "revoked_at": iso(row["revoked_at"]),
        "created_at": iso(row["version_created_at"]),
    }
