"""Private matter materials: versions, block decisions, finalization, and exports."""

from __future__ import annotations

import hashlib
import logging
import threading
from collections.abc import Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import and_, func, insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from backend.agent.model_bridge import sanitize_public_scope_attrs
from backend.basis import canonical_json
from backend.errors import ApiError
from backend.fact_access import FACT_ACCESS_SCOPE_VERSION
from backend.fact_types import is_registered_fact_key, is_valid_fact_key
from backend.identity import CurrentUser
from backend.materials import (
    MaterialDraftBlock,
    MaterialDrafterPort,
    MaterialDraftError,
    MaterialDraftFact,
    MaterialDraftInput,
    MaterialDraftMatter,
    MaterialDraftRequirement,
    MaterialExportStorage,
    build_material_docx,
    export_filename,
)
from backend.schemas import (
    ManualMaterialVersionCreate,
    MaterialBlockUpdate,
    MaterialCreate,
    MaterialFinalizeRequest,
    MaterialVersionCreate,
)
from backend.services import fact_access as fact_access_service
from backend.services.common import (
    iso,
    lock_outbound_workspace_basis,
    require_matter,
    transaction,
    uuid_text,
)
from backend.tables import (
    fact as fact_table,
)
from backend.tables import (
    fact_version,
    material,
    material_export,
    material_operation,
    material_version,
    matter,
    model_fact_access_grant,
    requirement,
    snapshot,
    source,
    template_version,
)

logger = logging.getLogger(__name__)

_OPERATION_LOCKS: dict[tuple[str, str], threading.Lock] = {}
_OPERATION_LOCKS_GUARD = threading.Lock()


@dataclass(frozen=True)
class _KeyUsage:
    kind: str
    record_id: UUID
    material_id: UUID | None = None
    version_id: UUID | None = None


@dataclass(frozen=True)
class _FactAccess:
    mode: str
    consent_id: UUID | None = None
    grant_id: UUID | None = None


@dataclass(frozen=True)
class ExportDownload:
    data: bytes
    filename: str
    content_hash: str


def list_materials(
    session: Session,
    current_user: CurrentUser,
    matter_id: UUID,
) -> list[dict[str, Any]]:
    with transaction(session, current_user):
        require_matter(session, current_user, matter_id)
        rows = (
            session.execute(
                select(material)
                .join(matter, matter.c.id == material.c.matter_id)
                .where(
                    material.c.matter_id == matter_id,
                    matter.c.workspace_id == current_user.workspace_id,
                )
                .order_by(material.c.created_at, material.c.id)
            )
            .mappings()
            .all()
        )
        versions_by_material = _versions_by_material(
            session, [row["id"] for row in rows]
        )
        return [
            _serialize_material(
                session,
                current_user,
                row,
                versions_by_material.get(row["id"], []),
                include_versions=False,
            )
            for row in rows
        ]


def create_material(
    session: Session,
    current_user: CurrentUser,
    matter_id: UUID,
    body: MaterialCreate,
    *,
    now: datetime,
) -> dict[str, Any]:
    with transaction(session, current_user):
        matter_row = require_matter(session, current_user, matter_id)
        _require_declared_material_type(
            session, matter_row["template_version_id"], body.material_type
        )
        if body.requirement_id is not None:
            _require_requirement_in_matter(
                session, current_user, matter_id, body.requirement_id
            )
        material_id = uuid4()
        inserted = session.execute(
            pg_insert(material)
            .values(
                id=material_id,
                matter_id=matter_id,
                requirement_id=body.requirement_id,
                material_type=body.material_type,
                current_version_id=None,
                created_at=now,
            )
            .on_conflict_do_nothing(
                index_elements=["matter_id", "material_type", "requirement_id"]
            )
            .returning(material.c.id)
        ).scalar_one_or_none()
        if inserted is None:
            raise ApiError(
                409,
                "material_exists",
                "该事项中已有相同类型与关联要求的材料",
                next_step="读取现有材料后继续编辑",
            )
        row = _require_material(session, current_user, material_id)
        return _serialize_material(
            session, current_user, row, [], include_versions=True
        )


def get_material(
    session: Session,
    current_user: CurrentUser,
    material_id: UUID,
) -> dict[str, Any]:
    with transaction(session, current_user):
        row = _require_material(session, current_user, material_id)
        versions = _versions_for_material(session, material_id)
        return _serialize_material(
            session, current_user, row, versions, include_versions=True
        )


def create_model_version(
    session: Session,
    current_user: CurrentUser,
    material_id: UUID,
    body: MaterialVersionCreate,
    operation_id: UUID,
    drafter: MaterialDrafterPort,
    lock_engine: Engine,
    *,
    now: datetime,
) -> dict[str, Any]:
    with _db_operation_lock(lock_engine, current_user, operation_id):
        with transaction(session, current_user):
            usage = _operation_usage(
                session,
                current_user,
                operation_id,
                kind="version",
                material_id=material_id,
            )
            if usage is not None:
                row = _require_version(session, current_user, usage.record_id)
                if _version_operation_kind(row) != "model":
                    raise _operation_conflict()
                return _replayed_model_version(session, current_user, row)

            material_row = _require_material(session, current_user, material_id)
            matter_row = require_matter(
                session, current_user, material_row["matter_id"]
            )
            base_row, base_blocks, base_hash, selected_ids = _load_base(
                session, current_user, material_id, body
            )
            selected_facts = _load_selected_facts(session, current_user, body.fact_ids)
            _start_operation(session, current_user, material_id, operation_id, now)
            fact_access = _resolve_fact_access(
                session,
                current_user,
                matter_id=material_row["matter_id"],
                body=body,
                selected_facts=selected_facts,
                operation_id=operation_id,
                now=now,
            )
            payload = _draft_payload(
                session,
                material_row=material_row,
                matter_row=matter_row,
                body=body,
                selected_facts=selected_facts,
                base_blocks=base_blocks,
                selected_block_ids=selected_ids,
            )

        if _operation_cancel_requested(
            session, current_user, material_id, operation_id
        ):
            with transaction(session, current_user):
                material_state = _material_state(session, current_user, material_id)
            _release_temporary_grant(session, current_user, operation_id, fact_access)
            raise _cancelled_error(material_state)

        try:
            with _outbound_guard(
                lock_engine,
                current_user,
                fact_access=fact_access,
                selected_facts=selected_facts,
                operation_id=operation_id,
                now=now,
            ):
                output = drafter.draft(payload)
            prepared = _prepare_model_output(
                output,
                base_blocks=base_blocks,
                selected_block_ids=selected_ids,
                selected_facts=selected_facts,
            )
        except MaterialDraftError as exc:
            _abort_operation(
                session, current_user, material_id, operation_id, fact_access, now
            )
            raise _draft_failed(exc) from exc
        except ApiError:
            _abort_operation(
                session, current_user, material_id, operation_id, fact_access, now
            )
            raise
        except Exception:
            _abort_operation(
                session, current_user, material_id, operation_id, fact_access, now
            )
            raise

        try:
            with transaction(session, current_user):
                _require_material(session, current_user, material_id, for_update=True)
                operation_row = _lock_operation(
                    session, current_user, material_id, operation_id
                )
                if operation_row["status"] == "cancel_requested":
                    raise _cancelled_error(
                        _material_state(session, current_user, material_id)
                    )
                if base_row is not None:
                    current_base = _require_version(
                        session, current_user, base_row["id"], for_update=True
                    )
                    if _version_fingerprint(current_base) != base_hash:
                        raise ApiError(
                            409,
                            "material_version_conflict",
                            "草拟期间基线版本已被修改",
                            next_step="刷新材料后重新发起草拟",
                            details={"base_version_id": str(base_row["id"])},
                        )
                version_id = uuid4()
                version_no = _next_version_no(session, material_id)
                session.execute(
                    insert(material_version).values(
                        id=version_id,
                        material_id=material_id,
                        version_no=version_no,
                        content=prepared["content"],
                        diff=prepared["diff"],
                        accepted_patches=prepared["accepted_patches"],
                        missing_fact_keys=prepared["missing_fact_keys"],
                        basis={
                            "base_version_id": (
                                str(base_row["id"]) if base_row is not None else None
                            ),
                            "fact_access_mode": fact_access.mode,
                            "fact_refs": _basis_fact_refs(base_row, selected_facts),
                            "block_fact_refs": prepared["block_fact_refs"],
                        },
                        authors=None,
                        contributors=None,
                        contribution_confirmed=False,
                        status="draft",
                        operation_id=operation_id,
                        finalize_operation_id=None,
                        created_at=now,
                        finalized_at=None,
                    )
                )
                session.execute(
                    update(material)
                    .where(material.c.id == material_id)
                    .values(current_version_id=version_id)
                )
                _complete_operation(session, current_user, operation_id, now)
                row = _require_version(session, current_user, version_id)
                result = {
                    "version": _version_detail(session, current_user, row),
                    "fact_access_mode": fact_access.mode,
                    "replayed": False,
                }
        except ApiError as exc:
            if exc.code == "operation_cancelled":
                _release_temporary_grant(
                    session, current_user, operation_id, fact_access
                )
            else:
                _abort_operation(
                    session, current_user, material_id, operation_id, fact_access, now
                )
            raise
        except Exception:
            _abort_operation(
                session, current_user, material_id, operation_id, fact_access, now
            )
            raise
        return result


def cancel_draft(
    session: Session,
    current_user: CurrentUser,
    material_id: UUID,
    operation_id: UUID,
    *,
    now: datetime,
) -> dict[str, Any]:
    with transaction(session, current_user):
        _require_material(session, current_user, material_id)
        row = (
            session.execute(
                select(material_operation)
                .where(
                    material_operation.c.owner_id == current_user.user_id,
                    material_operation.c.operation_id == operation_id,
                    material_operation.c.material_id == material_id,
                )
                .with_for_update()
            )
            .mappings()
            .first()
        )
        if row is None:
            raise _operation_not_found()
        if row["status"] == "running":
            session.execute(
                update(material_operation)
                .where(
                    material_operation.c.owner_id == current_user.user_id,
                    material_operation.c.operation_id == operation_id,
                )
                .values(status="cancel_requested", updated_at=now)
            )
            cancelled = True
        else:
            cancelled = row["status"] == "cancel_requested"
        return {
            "cancelled": cancelled,
            "material": _material_state(session, current_user, material_id),
        }


def create_manual_version(
    session: Session,
    current_user: CurrentUser,
    material_id: UUID,
    body: ManualMaterialVersionCreate,
    operation_id: UUID,
    *,
    now: datetime,
) -> dict[str, Any]:
    with (
        _operation_lock(current_user.user_id, operation_id),
        transaction(session, current_user),
    ):
        usage = _operation_usage(
            session,
            current_user,
            operation_id,
            kind="version",
            material_id=material_id,
        )
        if usage is not None:
            row = _require_version(session, current_user, usage.record_id)
            if _version_operation_kind(row) != "manual":
                raise _operation_conflict()
            return {
                "version": _version_detail(session, current_user, row),
                "replayed": True,
            }

        material_row = _require_material(
            session, current_user, material_id, for_update=True
        )
        version_id = uuid4()
        version_no = _next_version_no(session, material_id)
        session.execute(
            insert(material_version).values(
                id=version_id,
                material_id=material_id,
                version_no=version_no,
                content={
                    "blocks": [
                        {
                            "block_id": str(uuid4()),
                            "title": block.title,
                            "text": block.text,
                        }
                        for block in body.blocks
                    ]
                },
                diff={"blocks": {}},
                accepted_patches={"blocks": {}},
                missing_fact_keys=[],
                basis={
                    "base_version_id": None,
                    "fact_access_mode": "none",
                    "fact_refs": [],
                    "block_fact_refs": {},
                },
                authors=None,
                contributors=None,
                contribution_confirmed=False,
                status="draft",
                operation_id=operation_id,
                finalize_operation_id=None,
                created_at=now,
                finalized_at=None,
            )
        )
        session.execute(
            update(material)
            .where(material.c.id == material_row["id"])
            .values(current_version_id=version_id)
        )
        row = _require_version(session, current_user, version_id)
        return {
            "version": _version_detail(session, current_user, row),
            "replayed": False,
        }


def get_version(
    session: Session,
    current_user: CurrentUser,
    version_id: UUID,
) -> dict[str, Any]:
    with transaction(session, current_user):
        row = _require_version(session, current_user, version_id)
        return _version_detail(session, current_user, row)


def update_block(
    session: Session,
    current_user: CurrentUser,
    version_id: UUID,
    block_id: UUID,
    body: MaterialBlockUpdate,
    *,
    now: datetime,
) -> dict[str, Any]:
    with transaction(session, current_user):
        row = _require_version(session, current_user, version_id, for_update=True)
        if row["status"] != "draft":
            raise _version_not_draft()

        content = _content_blocks(row)
        block = next(
            (item for item in content if str(item.get("block_id")) == str(block_id)),
            None,
        )
        if block is None:
            raise ApiError(
                404,
                "material_block_not_found",
                "未找到该材料版本中的区块",
                next_step="刷新版本后重试",
            )

        suggestions = _diff_blocks(row)
        decisions = _decisions(row)
        block_key = str(block_id)
        suggestion = suggestions.get(block_key)

        if body.text is not None:
            unchanged = (
                block["text"] == body.text
                and decisions.get(block_key, {}).get("decision") == "edited"
            )
            block["text"] = body.text
            if suggestion is not None and not unchanged:
                decisions[block_key] = {
                    "decision": "edited",
                    "decided_at": iso(now),
                }
            elif suggestion is None:
                decisions.pop(block_key, None)
        else:
            if suggestion is None:
                raise ApiError(
                    422,
                    "material_block_has_no_suggestion",
                    "该区块没有可处理的草拟建议",
                    next_step="直接编辑区块文本后重试",
                )
            decision = body.decision
            assert decision is not None
            if decision == "accepted":
                target_text = str(suggestion.get("candidate_text") or "")
                decided_at: str | None = iso(now)
            elif decision == "rejected":
                target_text = str(suggestion.get("base_text") or "")
                decided_at = iso(now)
            else:
                target_text = str(suggestion.get("base_text") or "")
                decided_at = None
            block["text"] = target_text
            if decisions.get(block_key, {}).get("decision") != decision:
                decisions[block_key] = {
                    "decision": decision,
                    "decided_at": decided_at,
                }

        session.execute(
            update(material_version)
            .where(material_version.c.id == version_id)
            .values(
                content={"blocks": content},
                accepted_patches={"blocks": decisions},
            )
        )
        updated = _require_version(session, current_user, version_id)
        material_row = _require_material(session, current_user, updated["material_id"])
        stale = _stale_map(session, current_user.user_id, [updated]).get(version_id, [])
        return {
            "block": _block_object(
                content,
                str(block_id),
                suggestions,
                decisions,
                _block_fact_refs(updated),
            ),
            "version": _version_summary(
                updated, material_row["current_version_id"], stale
            ),
        }


def finalize_version(
    session: Session,
    current_user: CurrentUser,
    version_id: UUID,
    body: MaterialFinalizeRequest,
    operation_id: UUID,
    *,
    now: datetime,
) -> dict[str, Any]:
    with (
        _operation_lock(current_user.user_id, operation_id),
        transaction(session, current_user),
    ):
        usage = _operation_usage(
            session,
            current_user,
            operation_id,
            kind="finalize",
            version_id=version_id,
        )
        if usage is not None:
            row = _require_version(session, current_user, usage.record_id)
            return {
                "version": _version_detail(session, current_user, row),
                "replayed": True,
            }

        row = _require_version(session, current_user, version_id, for_update=True)
        if row["status"] != "draft":
            raise _version_not_draft()

        suggestions = _diff_blocks(row)
        decisions = _decisions(row)
        pending = [
            block_id
            for block_id in suggestions
            if decisions.get(block_id, {}).get("decision", "pending") == "pending"
        ]
        if pending:
            raise ApiError(
                409,
                "material_pending_blocks",
                "仍有未处理的草拟建议",
                next_step="逐块接受、拒绝或编辑后再定稿",
                details={"block_ids": pending},
            )

        missing = [str(key) for key in (row["missing_fact_keys"] or [])]
        if missing:
            raise ApiError(
                409,
                "material_missing_facts",
                "材料仍有待补事实",
                next_step="补齐个人事实后重新草拟",
                details={"fact_keys": missing},
            )

        stale = _stale_map(session, current_user.user_id, [row]).get(version_id, [])
        if stale:
            raise ApiError(
                409,
                "material_basis_changed",
                "材料引用的事实版本已变化",
                next_step="刷新材料并重新生成版本后再定稿",
                details={"stale_facts": stale},
            )

        if not body.contribution_confirmed:
            raise ApiError(
                409,
                "contribution_unconfirmed",
                "定稿前须确认本人对材料的贡献",
                next_step="确认贡献后重新定稿",
            )

        authors = (
            body.authors if body.authors is not None else current_user.display_name
        )
        session.execute(
            update(material_version)
            .where(material_version.c.id == version_id)
            .values(
                status="final",
                authors=authors,
                contributors=body.contributors,
                contribution_confirmed=True,
                finalize_operation_id=operation_id,
                finalized_at=now,
            )
        )
        updated = _require_version(session, current_user, version_id)
        return {
            "version": _version_detail(session, current_user, updated),
            "replayed": False,
        }


def create_export(
    session: Session,
    current_user: CurrentUser,
    version_id: UUID,
    operation_id: UUID,
    storage: MaterialExportStorage,
    *,
    now: datetime,
) -> dict[str, Any]:
    with (
        _operation_lock(current_user.user_id, operation_id),
        transaction(session, current_user),
    ):
        usage = _operation_usage(
            session,
            current_user,
            operation_id,
            kind="export",
            version_id=version_id,
        )
        if usage is not None:
            row = _require_export(session, current_user, usage.record_id)
            version_row = _require_version(session, current_user, row["version_id"])
            return {
                "export": _export_object(row, version_row),
                "replayed": True,
            }

        version_row = _require_version(session, current_user, version_id)
        material_row = _require_material(
            session, current_user, version_row["material_id"]
        )
        stale = _stale_map(session, current_user.user_id, [version_row]).get(
            version_id, []
        )
        missing = [str(key) for key in (version_row["missing_fact_keys"] or [])]
        is_draft = version_row["status"] != "final"
        filename = export_filename(
            material_row["material_type"], version_row["version_no"], is_draft
        )
        try:
            data = build_material_docx(
                material_type=material_row["material_type"],
                version_no=version_row["version_no"],
                status=version_row["status"],
                blocks=_content_blocks(version_row),
                missing_fact_keys=missing,
                stale_facts=stale,
            )
        except Exception as exc:
            raise _export_failed() from exc

        export_id = uuid4()
        object_key = f"materials/{current_user.workspace_id}/{export_id}.docx"
        content_hash = hashlib.sha256(data).hexdigest()
        try:
            storage.write(object_key, data)
        except Exception as exc:
            raise _export_failed() from exc
        try:
            session.execute(
                insert(material_export).values(
                    id=export_id,
                    version_id=version_id,
                    workspace_id=current_user.workspace_id,
                    owner_id=current_user.user_id,
                    object_key=object_key,
                    content_hash=content_hash,
                    byte_size=len(data),
                    filename=filename,
                    is_draft=is_draft,
                    operation_id=operation_id,
                    created_at=now,
                )
            )
            row = _require_export(session, current_user, export_id)
        except Exception:
            try:
                storage.delete(object_key)
            except OSError:
                logger.warning("无法删除未登记的导出文件 %s", object_key)
            raise
        return {
            "export": _export_object(row, version_row),
            "replayed": False,
        }


def download_export(
    session: Session,
    current_user: CurrentUser,
    export_id: UUID,
    storage: MaterialExportStorage,
) -> ExportDownload:
    with transaction(session, current_user):
        row = _require_export(session, current_user, export_id)
        try:
            data = storage.read(row["object_key"])
        except Exception as exc:
            raise _export_failed() from exc
        return ExportDownload(
            data=data,
            filename=row["filename"],
            content_hash=row["content_hash"],
        )


@contextmanager
def _operation_lock(user_id: UUID, operation_id: UUID) -> Generator[None]:
    key = (str(user_id), str(operation_id))
    with _OPERATION_LOCKS_GUARD:
        lock = _OPERATION_LOCKS.setdefault(key, threading.Lock())
    with lock:
        yield


@contextmanager
def _db_operation_lock(
    lock_engine: Engine, current_user: CurrentUser, operation_id: UUID
) -> Generator[None]:
    """Serialize one idempotency key across processes for the whole draft."""
    key = f"offerpilot:material_op:{current_user.user_id}:{operation_id}"
    with lock_engine.connect() as connection:
        connection.execute(
            text("SELECT pg_advisory_lock(hashtextextended(:key, 0))"),
            {"key": key},
        )
        connection.commit()
        try:
            yield
        finally:
            connection.execute(
                text("SELECT pg_advisory_unlock(hashtextextended(:key, 0))"),
                {"key": key},
            )
            connection.commit()


def _start_operation(
    session: Session,
    current_user: CurrentUser,
    material_id: UUID,
    operation_id: UUID,
    now: datetime,
) -> None:
    row = (
        session.execute(
            select(material_operation)
            .where(
                material_operation.c.owner_id == current_user.user_id,
                material_operation.c.operation_id == operation_id,
            )
            .with_for_update()
        )
        .mappings()
        .first()
    )
    if row is not None:
        if row["material_id"] != material_id:
            raise _operation_conflict()
        session.execute(
            update(material_operation)
            .where(
                material_operation.c.owner_id == current_user.user_id,
                material_operation.c.operation_id == operation_id,
            )
            .values(status="running", updated_at=now)
        )
        return
    session.execute(
        insert(material_operation).values(
            operation_id=operation_id,
            workspace_id=current_user.workspace_id,
            owner_id=current_user.user_id,
            material_id=material_id,
            status="running",
            created_at=now,
            updated_at=now,
        )
    )


def _lock_operation(
    session: Session,
    current_user: CurrentUser,
    material_id: UUID,
    operation_id: UUID,
) -> Mapping[str, Any]:
    row = (
        session.execute(
            select(material_operation)
            .where(
                material_operation.c.owner_id == current_user.user_id,
                material_operation.c.operation_id == operation_id,
                material_operation.c.material_id == material_id,
            )
            .with_for_update()
        )
        .mappings()
        .first()
    )
    if row is None:
        raise ApiError(
            500,
            "internal_error",
            "材料草拟操作状态缺失",
            next_step="重新发起草拟",
        )
    return row


def _operation_cancel_requested(
    session: Session,
    current_user: CurrentUser,
    material_id: UUID,
    operation_id: UUID,
) -> bool:
    with transaction(session, current_user):
        row = (
            session.execute(
                select(material_operation.c.status).where(
                    material_operation.c.owner_id == current_user.user_id,
                    material_operation.c.operation_id == operation_id,
                    material_operation.c.material_id == material_id,
                )
            )
            .mappings()
            .first()
        )
        return row is not None and row["status"] == "cancel_requested"


def _complete_operation(
    session: Session,
    current_user: CurrentUser,
    operation_id: UUID,
    now: datetime,
) -> None:
    session.execute(
        update(material_operation)
        .where(
            material_operation.c.owner_id == current_user.user_id,
            material_operation.c.operation_id == operation_id,
            material_operation.c.status == "running",
        )
        .values(status="completed", updated_at=now)
    )


def _abort_operation(
    session: Session,
    current_user: CurrentUser,
    material_id: UUID,
    operation_id: UUID,
    fact_access: _FactAccess,
    now: datetime,
) -> None:
    with transaction(session, current_user):
        session.execute(
            update(material_operation)
            .where(
                material_operation.c.owner_id == current_user.user_id,
                material_operation.c.operation_id == operation_id,
                material_operation.c.material_id == material_id,
                material_operation.c.status == "running",
            )
            .values(status="failed", updated_at=now)
        )
        _clear_grant(session, current_user, operation_id, fact_access)


def _release_temporary_grant(
    session: Session,
    current_user: CurrentUser,
    operation_id: UUID,
    fact_access: _FactAccess,
) -> None:
    with transaction(session, current_user):
        _clear_grant(session, current_user, operation_id, fact_access)


def _clear_grant(
    session: Session,
    current_user: CurrentUser,
    operation_id: UUID,
    fact_access: _FactAccess,
) -> None:
    if fact_access.mode != "temporary" or fact_access.grant_id is None:
        return
    session.execute(
        update(model_fact_access_grant)
        .where(
            model_fact_access_grant.c.id == fact_access.grant_id,
            model_fact_access_grant.c.owner_id == current_user.user_id,
            model_fact_access_grant.c.workspace_id == current_user.workspace_id,
            model_fact_access_grant.c.status == "used",
            model_fact_access_grant.c.bound_operation_id == str(operation_id),
        )
        .values(status="expired", bound_operation_id=None, used_at=None)
    )


@contextmanager
def _outbound_guard(
    lock_engine: Engine,
    current_user: CurrentUser,
    *,
    fact_access: _FactAccess,
    selected_facts: Sequence[Mapping[str, Any]],
    operation_id: UUID,
    now: datetime,
) -> Generator[None]:
    """Hold shared authorization and basis locks while personal facts are sent."""
    with lock_engine.connect() as connection:
        fact_access_service.lock_outbound_fact_access(connection, current_user)
        lock_outbound_workspace_basis(connection, current_user)
        connection.commit()
        with (
            Session(connection) as check_session,
            transaction(check_session, current_user),
        ):
            _assert_outbound_authorization(
                check_session, current_user, fact_access, operation_id, now
            )
            _assert_outbound_facts(check_session, current_user.user_id, selected_facts)
        yield


def _assert_outbound_authorization(
    session: Session,
    current_user: CurrentUser,
    fact_access: _FactAccess,
    operation_id: UUID,
    now: datetime,
) -> None:
    if fact_access.mode == "standing":
        active = fact_access_service.active_consent(session, current_user)
        if active is None or active["id"] != fact_access.consent_id:
            raise ApiError(
                422,
                "fact_access_required",
                "事实访问授权已撤回，未发起草拟",
                next_step="重新开启常驻授权或申请临时同意后重试",
            )
        return
    assert fact_access.grant_id is not None
    grant = (
        session.execute(
            select(model_fact_access_grant).where(
                model_fact_access_grant.c.id == fact_access.grant_id,
                model_fact_access_grant.c.owner_id == current_user.user_id,
                model_fact_access_grant.c.workspace_id == current_user.workspace_id,
            )
        )
        .mappings()
        .first()
    )
    if (
        grant is None
        or grant["status"] != "used"
        or grant["bound_operation_id"] != str(operation_id)
        or grant["scope_version"] != FACT_ACCESS_SCOPE_VERSION
        or grant["expires_at"] <= now
    ):
        raise ApiError(
            422,
            "fact_access_grant_invalid",
            "临时同意已失效或与本次草拟不匹配，未发起草拟",
            next_step="重新申请临时同意后重试",
        )


def _assert_outbound_facts(
    session: Session,
    owner_id: UUID,
    selected_facts: Sequence[Mapping[str, Any]],
) -> None:
    expected = {row["fact_id"]: row for row in selected_facts}
    current = _fact_states(session, owner_id, set(expected))
    stale: list[dict[str, Any]] = []
    for fact_id, stored in expected.items():
        row = current.get(fact_id)
        if row is None or row["status"] != "active":
            stale.append(
                {
                    "fact_key": stored["fact_key"],
                    "fact_id": str(fact_id),
                    "title": row["title"] if row is not None else stored["title"],
                    "change": "removed",
                    "stored_version_no": stored["version_no"],
                    "current_version_no": None,
                    "current_fact_id": None,
                }
            )
            continue
        if (
            row["version_no"] != stored["version_no"]
            or row["value_hash"] != stored["value_hash"]
        ):
            stale.append(
                {
                    "fact_key": stored["fact_key"],
                    "fact_id": str(fact_id),
                    "title": row["title"],
                    "change": "version_changed",
                    "stored_version_no": stored["version_no"],
                    "current_version_no": row["version_no"],
                    "current_fact_id": str(fact_id),
                }
            )
    if not stale:
        return
    stale.sort(key=lambda item: (item["fact_key"] or "", item["fact_id"]))
    raise ApiError(
        409,
        "material_basis_changed",
        "草拟期间事实版本已变化，未发起草拟",
        next_step="刷新个人事实后重新发起草拟",
        details={"stale_facts": stale},
    )


def _material_state(
    session: Session,
    current_user: CurrentUser,
    material_id: UUID,
) -> dict[str, Any]:
    row = _require_material(session, current_user, material_id)
    versions = _versions_for_material(session, material_id)
    return _serialize_material(
        session, current_user, row, versions, include_versions=False
    )


def _cancelled_error(material: dict[str, Any]) -> ApiError:
    return ApiError(
        409,
        "operation_cancelled",
        "材料草拟已取消",
        next_step="从当前材料版本继续编辑或重新发起草拟",
        details={"material": material},
    )


def _operation_not_found() -> ApiError:
    return ApiError(
        404,
        "material_operation_not_found",
        "未找到该材料草拟操作",
        next_step="刷新材料后重试",
    )


def _key_usage(
    session: Session, current_user: CurrentUser, operation_id: UUID
) -> _KeyUsage | None:
    version_row = (
        session.execute(
            select(material_version.c.id, material_version.c.material_id)
            .join(material, material.c.id == material_version.c.material_id)
            .join(matter, matter.c.id == material.c.matter_id)
            .where(
                matter.c.workspace_id == current_user.workspace_id,
                material_version.c.operation_id == operation_id,
            )
            .limit(1)
        )
        .mappings()
        .first()
    )
    if version_row is not None:
        return _KeyUsage(
            "version",
            version_row["id"],
            material_id=version_row["material_id"],
            version_id=version_row["id"],
        )
    finalize_row = (
        session.execute(
            select(material_version.c.id, material_version.c.material_id)
            .join(material, material.c.id == material_version.c.material_id)
            .join(matter, matter.c.id == material.c.matter_id)
            .where(
                matter.c.workspace_id == current_user.workspace_id,
                material_version.c.finalize_operation_id == operation_id,
            )
            .limit(1)
        )
        .mappings()
        .first()
    )
    if finalize_row is not None:
        return _KeyUsage(
            "finalize",
            finalize_row["id"],
            material_id=finalize_row["material_id"],
            version_id=finalize_row["id"],
        )
    export_row = (
        session.execute(
            select(material_export.c.id, material_export.c.version_id)
            .where(
                material_export.c.workspace_id == current_user.workspace_id,
                material_export.c.owner_id == current_user.user_id,
                material_export.c.operation_id == operation_id,
            )
            .limit(1)
        )
        .mappings()
        .first()
    )
    if export_row is not None:
        return _KeyUsage(
            "export",
            export_row["id"],
            version_id=export_row["version_id"],
        )
    return None


def _operation_usage(
    session: Session,
    current_user: CurrentUser,
    operation_id: UUID,
    *,
    kind: str,
    material_id: UUID | None = None,
    version_id: UUID | None = None,
) -> _KeyUsage | None:
    """Return the record already produced for this key when it matches the caller."""
    usage = _key_usage(session, current_user, operation_id)
    if usage is not None and (
        usage.kind != kind
        or (material_id is not None and usage.material_id != material_id)
        or (version_id is not None and usage.version_id != version_id)
    ):
        raise _operation_conflict()
    return usage


def _operation_conflict() -> ApiError:
    return ApiError(
        409,
        "operation_conflict",
        "该幂等键已用于其他材料或操作",
        next_step="为当前操作生成新的 Idempotency-Key 后重试",
    )


def _require_material(
    session: Session,
    current_user: CurrentUser,
    material_id: UUID,
    *,
    for_update: bool = False,
) -> Mapping[str, Any]:
    statement = (
        select(material)
        .join(matter, matter.c.id == material.c.matter_id)
        .where(
            material.c.id == material_id,
            matter.c.workspace_id == current_user.workspace_id,
        )
    )
    if for_update:
        statement = statement.with_for_update(of=material)
    row = session.execute(statement).mappings().first()
    if row is None:
        raise ApiError(
            404,
            "material_not_found",
            "未找到当前工作区中的材料",
            next_step="刷新材料列表后重试",
        )
    return row


def _require_version(
    session: Session,
    current_user: CurrentUser,
    version_id: UUID,
    *,
    for_update: bool = False,
) -> Mapping[str, Any]:
    statement = (
        select(material_version)
        .join(material, material.c.id == material_version.c.material_id)
        .join(matter, matter.c.id == material.c.matter_id)
        .where(
            material_version.c.id == version_id,
            matter.c.workspace_id == current_user.workspace_id,
        )
    )
    if for_update:
        statement = statement.with_for_update(of=material_version)
    row = session.execute(statement).mappings().first()
    if row is None:
        raise ApiError(
            404,
            "material_version_not_found",
            "未找到该材料版本",
            next_step="刷新材料后重试",
        )
    return row


def _require_version_in_material(
    session: Session,
    current_user: CurrentUser,
    version_id: UUID,
    material_id: UUID,
) -> Mapping[str, Any]:
    row = _require_version(session, current_user, version_id)
    if row["material_id"] != material_id:
        raise ApiError(
            404,
            "material_version_not_found",
            "未找到该材料版本",
            next_step="刷新材料后重试",
        )
    return row


def _require_export(
    session: Session,
    current_user: CurrentUser,
    export_id: UUID,
) -> Mapping[str, Any]:
    row = (
        session.execute(
            select(material_export).where(
                material_export.c.id == export_id,
                material_export.c.workspace_id == current_user.workspace_id,
                material_export.c.owner_id == current_user.user_id,
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise ApiError(
            404,
            "material_export_not_found",
            "未找到该导出件",
            next_step="重新生成导出件后重试",
        )
    return row


def _require_requirement_in_matter(
    session: Session,
    current_user: CurrentUser,
    matter_id: UUID,
    requirement_id: UUID,
) -> Mapping[str, Any]:
    row = (
        session.execute(
            select(requirement.c.id)
            .join(matter, matter.c.id == requirement.c.matter_id)
            .where(
                requirement.c.id == requirement_id,
                requirement.c.matter_id == matter_id,
                matter.c.workspace_id == current_user.workspace_id,
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise ApiError(
            422,
            "unknown_requirement",
            "关联要求不属于当前事项",
            next_step="刷新事项要求后重新选择",
        )
    return row


def _require_declared_material_type(
    session: Session,
    template_version_id: UUID,
    material_type: str,
) -> None:
    declared = _declared_material_types(
        session.execute(
            select(template_version.c.material_types).where(
                template_version.c.id == template_version_id
            )
        ).scalar_one_or_none()
    )
    if declared and material_type not in declared:
        raise ApiError(
            422,
            "material_type_not_declared",
            "材料类型未在事项模板中声明",
            next_step="选择模板声明的材料类型后重试",
            details={"material_type": material_type, "declared_types": declared},
        )


def _declared_material_types(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    names: list[str] = []
    for item in value:
        if isinstance(item, str):
            name = item.strip()
        elif isinstance(item, dict) and isinstance(item.get("name"), str):
            name = item["name"].strip()
        else:
            continue
        if name and name not in names:
            names.append(name)
    return names


def _load_base(
    session: Session,
    current_user: CurrentUser,
    material_id: UUID,
    body: MaterialVersionCreate,
) -> tuple[
    Mapping[str, Any] | None,
    list[dict[str, Any]],
    str | None,
    list[UUID],
]:
    if body.base_version_id is None:
        return None, [], None, []
    base = _require_version_in_material(
        session, current_user, body.base_version_id, material_id
    )
    base_blocks = _content_blocks(base)
    known_ids = [UUID(str(block["block_id"])) for block in base_blocks]
    if body.block_ids is None:
        selected_ids = known_ids
    else:
        known = set(known_ids)
        missing = [
            str(block_id) for block_id in body.block_ids if block_id not in known
        ]
        if missing:
            raise ApiError(
                404,
                "material_block_not_found",
                "未找到基线版本中的指定区块",
                next_step="刷新版本后重新选择区块",
            )
        selected = set(body.block_ids)
        selected_ids = [block_id for block_id in known_ids if block_id in selected]
    return base, base_blocks, _version_fingerprint(base), selected_ids


def _load_selected_facts(
    session: Session,
    current_user: CurrentUser,
    fact_ids: Sequence[UUID],
) -> list[Mapping[str, Any]]:
    selected = list(dict.fromkeys(fact_ids))
    rows = (
        session.execute(
            select(
                fact_table.c.fact_id,
                fact_table.c.fact_key,
                fact_table.c.title,
                fact_table.c.category,
                fact_version.c.version_no,
                fact_version.c.value_text,
                fact_version.c.value_json,
                fact_version.c.value_hash,
            )
            .join(
                fact_version,
                and_(
                    fact_version.c.fact_id == fact_table.c.fact_id,
                    fact_version.c.confirm_status == "confirmed",
                ),
            )
            .where(
                fact_table.c.owner_id == current_user.user_id,
                fact_table.c.status == "active",
                fact_table.c.fact_id.in_(selected),
            )
        )
        .mappings()
        .all()
    )
    found = {row["fact_id"]: row for row in rows}
    missing = [str(fact_id) for fact_id in selected if fact_id not in found]
    if missing:
        raise ApiError(
            422,
            "fact_selection_invalid",
            "所选事实不存在、已停用或未确认",
            next_step="刷新个人事实库后重新选择",
            details={"fact_ids": missing},
        )
    return [found[fact_id] for fact_id in selected]


def _resolve_fact_access(
    session: Session,
    current_user: CurrentUser,
    *,
    matter_id: UUID,
    body: MaterialVersionCreate,
    selected_facts: Sequence[Mapping[str, Any]],
    operation_id: UUID,
    now: datetime,
) -> _FactAccess:
    standing = fact_access_service.active_consent(session, current_user)
    if standing is not None:
        access = _FactAccess("standing", consent_id=standing["id"])
    elif body.fact_access_grant_id is not None:
        access = _FactAccess("temporary", grant_id=body.fact_access_grant_id)
    else:
        raise ApiError(
            422,
            "fact_access_required",
            "没有可用于模型草拟的事实访问授权",
            next_step="开启常驻授权或为本次草拟申请临时同意后重试",
        )

    if (
        body.expected_fact_access_mode is not None
        and body.expected_fact_access_mode != access.mode
    ):
        raise ApiError(
            409,
            "fact_access_mode_changed",
            "事实访问授权模式已变化",
            next_step="刷新授权状态后重新发起草拟",
        )

    if access.mode == "temporary":
        assert access.grant_id is not None
        grant = fact_access_service.consume_grant(
            session,
            current_user,
            access.grant_id,
            operation_type="material_draft",
            operation_ref=matter_id,
            run_id=str(operation_id),
            now=now,
        )
        scope_ids = _uuid_set((grant["fact_scope"] or {}).get("fact_ids", []))
        selected_ids = {row["fact_id"] for row in selected_facts}
        if not selected_ids.issubset(scope_ids):
            raise ApiError(
                422,
                "fact_access_grant_invalid",
                "临时同意未覆盖本次选择的全部事实",
                next_step="重新申请覆盖全部所选事实的临时同意",
                details={
                    "fact_ids": [
                        str(fact_id)
                        for fact_id in selected_ids
                        if fact_id not in scope_ids
                    ]
                },
            )
    return access


def _draft_payload(
    session: Session,
    *,
    material_row: Mapping[str, Any],
    matter_row: Mapping[str, Any],
    body: MaterialVersionCreate,
    selected_facts: Sequence[Mapping[str, Any]],
    base_blocks: list[dict[str, Any]],
    selected_block_ids: list[UUID],
) -> MaterialDraftInput:
    return MaterialDraftInput(
        mode="revision" if body.base_version_id is not None else "draft",
        material_type=material_row["material_type"],
        instruction=body.instruction,
        matter=MaterialDraftMatter(
            goal=matter_row["goal"],
            type_code=matter_row["type_code"],
            scope_year=matter_row["scope_year"],
            scope_attrs=sanitize_public_scope_attrs(matter_row["scope_attrs"] or {}),
        ),
        requirement=_requirement_payload(session, material_row["requirement_id"]),
        facts=[
            MaterialDraftFact(
                fact_id=row["fact_id"],
                fact_key=row["fact_key"],
                title=row["title"],
                value_text=row["value_text"],
                value_json=dict(row["value_json"] or {}),
                version_no=row["version_no"],
                value_hash=row["value_hash"],
            )
            for row in selected_facts
        ],
        base_blocks=[
            MaterialDraftBlock(
                block_id=UUID(str(block["block_id"])),
                title=block.get("title"),
                text=str(block.get("text") or ""),
            )
            for block in base_blocks
        ],
        selected_block_ids=selected_block_ids,
    )


def _requirement_payload(
    session: Session, requirement_id: UUID | None
) -> MaterialDraftRequirement | None:
    if requirement_id is None:
        return None
    row = (
        session.execute(
            select(
                requirement.c.id,
                requirement.c.label,
                requirement.c.obligation_nature,
                requirement.c.value_text,
                requirement.c.scope,
                source.c.url.label("source_url"),
                source.c.publisher,
            )
            .outerjoin(snapshot, snapshot.c.id == requirement.c.snapshot_id)
            .outerjoin(source, source.c.id == snapshot.c.source_id)
            .where(requirement.c.id == requirement_id)
        )
        .mappings()
        .first()
    )
    if row is None:
        return None
    return MaterialDraftRequirement(
        requirement_id=row["id"],
        label=row["label"],
        obligation_nature=row["obligation_nature"],
        value_text=row["value_text"],
        scope=row["scope"],
        source_url=row["source_url"],
        publisher=row["publisher"],
    )


def _prepare_model_output(
    output: Any,
    *,
    base_blocks: list[dict[str, Any]],
    selected_block_ids: list[UUID],
    selected_facts: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    fact_by_id = {row["fact_id"]: row for row in selected_facts}
    missing_fact_keys = _validate_missing_keys(output.missing_fact_keys)

    if not selected_block_ids:
        blocks: list[dict[str, Any]] = []
        block_fact_refs: dict[str, list[dict[str, Any]]] = {}
        for item in output.blocks:
            refs = _validated_fact_refs(item.fact_refs, fact_by_id)
            block_id = str(uuid4())
            blocks.append(
                {
                    "block_id": block_id,
                    "title": item.title,
                    "text": item.candidate_text,
                }
            )
            if refs:
                block_fact_refs[block_id] = refs
        return {
            "content": {"blocks": blocks},
            "diff": {"blocks": {}},
            "accepted_patches": {"blocks": {}},
            "missing_fact_keys": missing_fact_keys,
            "block_fact_refs": block_fact_refs,
        }

    selected = set(selected_block_ids)
    results: dict[UUID, Any] = {}
    for item in output.blocks:
        if item.block_id is None:
            raise _draft_validation("修订输出缺少 block_id")
        if item.block_id not in selected:
            raise _draft_validation("修订输出包含未选中的区块")
        if item.block_id in results:
            raise _draft_validation("修订输出包含重复区块")
        results[item.block_id] = item
    if set(results) != selected:
        raise _draft_validation("修订输出未覆盖全部选中区块")

    content: list[dict[str, Any]] = []
    suggestions: dict[str, Any] = {}
    decisions: dict[str, Any] = {}
    for block in base_blocks:
        block_id = UUID(str(block["block_id"]))
        base_text = str(block.get("text") or "")
        if block_id not in selected:
            content.append(
                {
                    "block_id": str(block_id),
                    "title": block.get("title"),
                    "text": base_text,
                }
            )
            continue
        item = results[block_id]
        title = item.title if item.title is not None else block.get("title")
        if item.candidate_text == base_text:
            content.append(
                {"block_id": str(block_id), "title": title, "text": base_text}
            )
            continue
        reason = (item.reason or "").strip()
        if not reason:
            raise _draft_validation("区块建议缺少修改理由")
        refs = _validated_fact_refs(item.fact_refs, fact_by_id)
        suggestions[str(block_id)] = {
            "base_text": base_text,
            "candidate_text": item.candidate_text,
            "reason": reason,
            "fact_refs": refs,
        }
        decisions[str(block_id)] = {"decision": "pending", "decided_at": None}
        content.append({"block_id": str(block_id), "title": title, "text": base_text})

    return {
        "content": {"blocks": content},
        "diff": {"blocks": suggestions},
        "accepted_patches": {"blocks": decisions},
        "missing_fact_keys": missing_fact_keys,
        "block_fact_refs": {
            block_id: suggestion["fact_refs"]
            for block_id, suggestion in suggestions.items()
        },
    }


def _validated_fact_refs(
    fact_refs: Sequence[UUID],
    fact_by_id: Mapping[UUID, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    refs: list[dict[str, Any]] = []
    seen: set[UUID] = set()
    for fact_id in fact_refs:
        if fact_id in seen:
            continue
        row = fact_by_id.get(fact_id)
        if row is None:
            raise _draft_validation("区块建议引用了未选择的事实")
        seen.add(fact_id)
        refs.append(_fact_ref(row))
    return refs


def _validate_missing_keys(keys: Sequence[str]) -> list[str]:
    result: list[str] = []
    for key in keys:
        if not (is_registered_fact_key(key) or is_valid_fact_key(key)):
            raise _draft_validation("待补事实键格式无效")
        if key not in result:
            result.append(key)
    return sorted(result)


def _draft_validation(message: str) -> MaterialDraftError:
    return MaterialDraftError("validation_failed", True, message)


def _draft_failed(exc: MaterialDraftError) -> ApiError:
    return ApiError(
        502,
        "material_draft_failed",
        "材料草拟未完成",
        next_step="稍后重试；若持续失败请联系维护者",
        details={"code": exc.code, "retryable": exc.retryable},
    )


def _export_failed() -> ApiError:
    return ApiError(
        500,
        "material_export_failed",
        "DOCX 导出未完成",
        next_step="稍后重试；若持续失败请联系维护者",
        details={"retryable": True},
    )


def _version_not_draft() -> ApiError:
    return ApiError(
        409,
        "material_version_not_draft",
        "该版本不是草稿，不能编辑或定稿",
        next_step="基于当前版本创建新版本后重试",
    )


def _replayed_model_version(
    session: Session,
    current_user: CurrentUser,
    row: Mapping[str, Any],
) -> dict[str, Any]:
    basis = row.get("basis") or {}
    mode = basis.get("fact_access_mode") if isinstance(basis, dict) else None
    return {
        "version": _version_detail(session, current_user, row),
        "fact_access_mode": mode or "none",
        "replayed": True,
    }


def _basis_fact_refs(
    base_row: Mapping[str, Any] | None,
    selected_facts: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    merged: dict[UUID, dict[str, Any]] = {}
    if base_row is not None:
        basis = base_row.get("basis")
        refs = basis.get("fact_refs") if isinstance(basis, dict) else None
        for ref in refs or []:
            if not isinstance(ref, dict):
                continue
            fact_id = _as_uuid(ref.get("fact_id"))
            if fact_id is not None:
                merged[fact_id] = ref
    for row in selected_facts:
        merged[row["fact_id"]] = _fact_ref(row)
    return sorted(
        merged.values(),
        key=lambda item: (item.get("fact_key") or "", item.get("fact_id") or ""),
    )


def _version_operation_kind(row: Mapping[str, Any]) -> str:
    basis = row.get("basis")
    mode = basis.get("fact_access_mode") if isinstance(basis, dict) else None
    return "model" if mode in ("standing", "temporary") else "manual"


def _version_fingerprint(row: Mapping[str, Any]) -> str:
    payload = {
        "content": row["content"],
        "diff": row["diff"],
        "accepted_patches": row["accepted_patches"],
        "status": row["status"],
    }
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def _next_version_no(session: Session, material_id: UUID) -> int:
    current = session.execute(
        select(func.coalesce(func.max(material_version.c.version_no), 0)).where(
            material_version.c.material_id == material_id
        )
    ).scalar_one()
    return int(current) + 1


def _versions_for_material(
    session: Session, material_id: UUID
) -> Sequence[Mapping[str, Any]]:
    return (
        session.execute(
            select(material_version)
            .where(material_version.c.material_id == material_id)
            .order_by(material_version.c.version_no.desc())
        )
        .mappings()
        .all()
    )


def _versions_by_material(
    session: Session, material_ids: Sequence[UUID]
) -> dict[UUID, list[Mapping[str, Any]]]:
    if not material_ids:
        return {}
    rows = (
        session.execute(
            select(material_version)
            .where(material_version.c.material_id.in_(material_ids))
            .order_by(
                material_version.c.material_id,
                material_version.c.version_no.desc(),
            )
        )
        .mappings()
        .all()
    )
    grouped: dict[UUID, list[Mapping[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(row["material_id"], []).append(row)
    return grouped


def _serialize_material(
    session: Session,
    current_user: CurrentUser,
    row: Mapping[str, Any],
    versions: Sequence[Mapping[str, Any]],
    *,
    include_versions: bool,
) -> dict[str, Any]:
    current_id = row["current_version_id"]
    current_row = next((item for item in versions if item["id"] == current_id), None)
    final_row = next((item for item in versions if item["status"] == "final"), None)
    stale_rows = [item for item in (current_row, final_row) if item is not None]
    stale = _stale_map(session, current_user.user_id, stale_rows)
    requirement_summary = _requirement_summary(session, row["requirement_id"])
    return {
        "material_id": uuid_text(row["id"]),
        "matter_id": uuid_text(row["matter_id"]),
        "material_type": row["material_type"],
        "requirement": requirement_summary,
        "current_version": (
            _version_summary(current_row, current_id, stale.get(current_row["id"], []))
            if current_row is not None
            else None
        ),
        "latest_final_version": (
            _version_summary(final_row, current_id, stale.get(final_row["id"], []))
            if final_row is not None
            else None
        ),
        "versions": (
            [
                _version_summary(item, current_id, stale.get(item["id"], []))
                for item in versions
            ]
            if include_versions
            else []
        ),
        "created_at": iso(row["created_at"]),
    }


def _requirement_summary(
    session: Session, requirement_id: UUID | None
) -> dict[str, Any] | None:
    if requirement_id is None:
        return None
    row = (
        session.execute(
            select(
                requirement.c.id,
                requirement.c.label,
                requirement.c.obligation_nature,
            ).where(requirement.c.id == requirement_id)
        )
        .mappings()
        .first()
    )
    if row is None:
        return None
    return {
        "requirement_id": uuid_text(row["id"]),
        "label": row["label"],
        "obligation_nature": row["obligation_nature"],
    }


def _version_summary(
    row: Mapping[str, Any], current_version_id: UUID | None, stale: list[dict]
) -> dict[str, Any]:
    blocks = _content_blocks(row)
    suggestions = _diff_blocks(row)
    decisions = _decisions(row)
    pending = 0
    for block in blocks:
        block_id = str(block.get("block_id"))
        if block_id not in suggestions:
            continue
        if decisions.get(block_id, {}).get("decision", "pending") == "pending":
            pending += 1
    return {
        "version_id": uuid_text(row["id"]),
        "version_no": row["version_no"],
        "status": row["status"],
        "is_current": row["id"] == current_version_id,
        "block_count": len(blocks),
        "pending_block_count": pending,
        "missing_fact_keys": list(row["missing_fact_keys"] or []),
        "stale_facts": stale,
        "created_at": iso(row["created_at"]),
        "finalized_at": iso(row["finalized_at"]),
    }


def _version_detail(
    session: Session, current_user: CurrentUser, row: Mapping[str, Any]
) -> dict[str, Any]:
    material_row = _require_material(session, current_user, row["material_id"])
    stale = _stale_map(session, current_user.user_id, [row]).get(row["id"], [])
    blocks = _content_blocks(row)
    suggestions = _diff_blocks(row)
    decisions = _decisions(row)
    basis = row.get("basis") or {}
    return {
        **_version_summary(row, material_row["current_version_id"], stale),
        "material_id": uuid_text(row["material_id"]),
        "base_version_id": (
            basis.get("base_version_id") if isinstance(basis, dict) else None
        ),
        "fact_access_mode": (
            basis.get("fact_access_mode") if isinstance(basis, dict) else None
        )
        or "none",
        "fact_refs": _version_fact_refs(row),
        "blocks": [
            _block_object(
                blocks,
                str(block.get("block_id")),
                suggestions,
                decisions,
                _block_fact_refs(row),
            )
            for block in blocks
        ],
        "authors": row["authors"],
        "contributors": row["contributors"],
        "contribution_confirmed": row["contribution_confirmed"],
    }


def _block_object(
    blocks: Sequence[Mapping[str, Any]],
    block_id: str,
    suggestions: Mapping[str, Any],
    decisions: Mapping[str, Any],
    block_fact_refs: Mapping[str, Any],
) -> dict[str, Any]:
    block = next(
        (item for item in blocks if str(item.get("block_id")) == block_id), None
    )
    if block is None:
        raise ApiError(
            404,
            "material_block_not_found",
            "未找到该材料版本中的区块",
            next_step="刷新版本后重试",
        )
    suggestion = suggestions.get(block_id)
    decision_info = decisions.get(block_id) if suggestion is not None else None
    decision = (
        (decision_info or {}).get("decision", "pending")
        if suggestion is not None
        else None
    )
    return {
        "block_id": block_id,
        "title": block.get("title"),
        "text": str(block.get("text") or ""),
        "decision": decision,
        "decided_at": (decision_info or {}).get("decided_at"),
        "fact_refs": (
            list(suggestion.get("fact_refs") or [])
            if suggestion is not None
            else list(block_fact_refs.get(block_id, []))
        ),
        "suggestion": suggestion,
    }


def _content_blocks(row: Mapping[str, Any]) -> list[dict[str, Any]]:
    content = row.get("content")
    if not isinstance(content, dict):
        return []
    blocks = content.get("blocks")
    if not isinstance(blocks, list):
        return []
    return [dict(block) for block in blocks if isinstance(block, dict)]


def _diff_blocks(row: Mapping[str, Any]) -> dict[str, Any]:
    diff = row.get("diff")
    if not isinstance(diff, dict):
        return {}
    blocks = diff.get("blocks")
    if not isinstance(blocks, dict):
        return {}
    return {str(key): value for key, value in blocks.items() if isinstance(value, dict)}


def _decisions(row: Mapping[str, Any]) -> dict[str, Any]:
    patches = row.get("accepted_patches")
    if not isinstance(patches, dict):
        return {}
    blocks = patches.get("blocks")
    if not isinstance(blocks, dict):
        return {}
    return {str(key): value for key, value in blocks.items() if isinstance(value, dict)}


def _version_fact_refs(row: Mapping[str, Any]) -> list[Any]:
    basis = row.get("basis")
    refs = basis.get("fact_refs") if isinstance(basis, dict) else None
    return list(refs) if isinstance(refs, list) else []


def _block_fact_refs(row: Mapping[str, Any]) -> dict[str, Any]:
    basis = row.get("basis")
    refs = basis.get("block_fact_refs") if isinstance(basis, dict) else None
    return refs if isinstance(refs, dict) else {}


def _stale_map(
    session: Session,
    owner_id: UUID,
    rows: Sequence[Mapping[str, Any]],
) -> dict[UUID, list[dict[str, Any]]]:
    if not rows:
        return {}
    refs_by_version: dict[UUID, list[dict[str, Any]]] = {}
    fact_ids: set[UUID] = set()
    for row in rows:
        basis = row.get("basis")
        refs = basis.get("fact_refs") if isinstance(basis, dict) else None
        if not isinstance(refs, list):
            refs = []
        clean: list[dict[str, Any]] = []
        for ref in refs:
            if not isinstance(ref, dict):
                continue
            fact_id = _as_uuid(ref.get("fact_id"))
            if fact_id is None:
                continue
            clean.append(ref)
            fact_ids.add(fact_id)
        refs_by_version[row["id"]] = clean

    current = _fact_states(session, owner_id, fact_ids)
    result: dict[UUID, list[dict[str, Any]]] = {}
    for version_id, refs in refs_by_version.items():
        stale: list[dict[str, Any]] = []
        for ref in refs:
            fact_id = _as_uuid(ref.get("fact_id"))
            assert fact_id is not None
            row = current.get(fact_id)
            if row is None or row["status"] != "active":
                stale.append(
                    {
                        "fact_key": ref.get("fact_key"),
                        "fact_id": str(fact_id),
                        "title": row["title"] if row is not None else None,
                        "change": "removed",
                        "stored_version_no": ref.get("version_no"),
                        "current_version_no": None,
                        "current_fact_id": None,
                    }
                )
                continue
            if row["version_no"] != ref.get("version_no") or row[
                "value_hash"
            ] != ref.get("value_hash"):
                stale.append(
                    {
                        "fact_key": ref.get("fact_key"),
                        "fact_id": str(fact_id),
                        "title": row["title"],
                        "change": "version_changed",
                        "stored_version_no": ref.get("version_no"),
                        "current_version_no": row["version_no"],
                        "current_fact_id": str(fact_id),
                    }
                )
        stale.sort(key=lambda item: (item["fact_key"] or "", item["fact_id"]))
        result[version_id] = stale
    return result


def _fact_states(
    session: Session, owner_id: UUID, fact_ids: set[UUID]
) -> dict[UUID, Mapping[str, Any]]:
    if not fact_ids:
        return {}
    rows = (
        session.execute(
            select(
                fact_table.c.fact_id,
                fact_table.c.fact_key,
                fact_table.c.title,
                fact_table.c.status,
                fact_version.c.version_no,
                fact_version.c.value_hash,
            )
            .outerjoin(
                fact_version,
                and_(
                    fact_version.c.fact_id == fact_table.c.fact_id,
                    fact_version.c.confirm_status == "confirmed",
                ),
            )
            .where(
                fact_table.c.owner_id == owner_id,
                fact_table.c.fact_id.in_(fact_ids),
            )
        )
        .mappings()
        .all()
    )
    return {row["fact_id"]: row for row in rows}


def _fact_ref(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "fact_id": uuid_text(row["fact_id"]),
        "fact_key": row["fact_key"],
        "version_no": row["version_no"],
        "value_hash": row["value_hash"],
    }


def _export_object(
    row: Mapping[str, Any], version_row: Mapping[str, Any]
) -> dict[str, Any]:
    return {
        "export_id": uuid_text(row["id"]),
        "version_id": uuid_text(row["version_id"]),
        "material_id": uuid_text(version_row["material_id"]),
        "version_no": version_row["version_no"],
        "is_draft": row["is_draft"],
        "filename": row["filename"],
        "content_hash": row["content_hash"],
        "byte_size": row["byte_size"],
        "created_at": iso(row["created_at"]),
        "download_path": f"/api/v1/material-exports/{row['id']}",
    }


def _uuid_set(values: Sequence[Any]) -> set[UUID]:
    result: set[UUID] = set()
    for value in values:
        parsed = _as_uuid(value)
        if parsed is not None:
            result.add(parsed)
    return result


def _as_uuid(value: Any) -> UUID | None:
    if isinstance(value, UUID):
        return value
    if value is None:
        return None
    try:
        return UUID(str(value))
    except (ValueError, TypeError):
        return None
