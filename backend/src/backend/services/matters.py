"""Matter creation, reads and deletion."""

from __future__ import annotations

import logging
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import delete, insert, select
from sqlalchemy.orm import Session

from backend.errors import ApiError
from backend.identity import CurrentUser
from backend.materials.storage import MaterialExportStorage
from backend.schemas import MatterCreate
from backend.services import plans as plan_service
from backend.services.common import (
    require_matter,
    serialize_matter_overview,
    transaction,
)
from backend.sources.discovery.service import DiscoveryService
from backend.tables import (
    material,
    material_export,
    material_version,
    matter,
    matter_type,
    task,
    template_version,
    v_matter_overview,
)

logger = logging.getLogger(__name__)


def create_matter(
    session: Session,
    current_user: CurrentUser,
    body: MatterCreate,
    *,
    now: datetime,
    discovery: DiscoveryService | None = None,
) -> tuple[dict, UUID | None]:
    with transaction(session, current_user):
        type_row = session.execute(
            select(matter_type.c.id).where(
                matter_type.c.type_code == body.type_code,
                matter_type.c.enabled.is_(True),
            )
        ).first()
        if type_row is None:
            raise ApiError(
                422,
                "unknown_matter_type",
                "事项类型不存在或未启用",
                next_step="检查 type_code 后重试",
            )

        template_row = session.execute(
            select(template_version.c.id)
            .where(
                template_version.c.type_code == body.type_code,
                template_version.c.status == "published",
            )
            .order_by(
                template_version.c.published_at.desc().nulls_last(),
                template_version.c.created_at.desc(),
            )
            .limit(1)
        ).scalar_one_or_none()
        if template_row is None:
            raise ApiError(
                409,
                "template_version_missing",
                "事项类型没有已发布的模板版本",
                next_step="检查模板版本数据后重试",
            )

        matter_id = uuid4()
        session.execute(
            insert(matter).values(
                id=matter_id,
                workspace_id=current_user.workspace_id,
                type_code=body.type_code,
                template_version_id=template_row,
                goal=body.goal,
                status="draft",
                scope_year=body.scope_year,
                scope_attrs=body.scope_attrs,
                created_at=now,
                updated_at=now,
            )
        )
        run_id: UUID | None = None
        if discovery is not None:
            run = discovery.create_queued_run(
                session,
                current_user,
                {
                    "id": matter_id,
                    "type_code": body.type_code,
                    "scope_year": body.scope_year,
                    "goal": body.goal,
                    "scope_attrs": body.scope_attrs,
                },
                trigger="matter_created",
                operation_id=None,
                keywords=(),
                now=now,
            )
            run_id = run["id"]
        return _read_overview(session, current_user, matter_id), run_id


def list_matters(session: Session, current_user: CurrentUser) -> list[dict]:
    with transaction(session, current_user):
        rows = (
            session.execute(
                select(v_matter_overview)
                .where(v_matter_overview.c.workspace_id == current_user.workspace_id)
                .order_by(v_matter_overview.c.updated_at.desc())
            )
            .mappings()
            .all()
        )
        latest_plan_ids = {
            row["latest_plan_id"] for row in rows if row["latest_plan_id"] is not None
        }
        states = plan_service.basis_states_for_plan_ids(
            session, current_user, latest_plan_ids
        )
        return [_serialize_with_plan_state(row, states) for row in rows]


def get_matter(session: Session, current_user: CurrentUser, matter_id: UUID) -> dict:
    with transaction(session, current_user):
        require_matter(session, current_user, matter_id)
        return _read_overview(session, current_user, matter_id)


def delete_matter(
    session: Session,
    current_user: CurrentUser,
    matter_id: UUID,
    storage: MaterialExportStorage,
) -> None:
    with transaction(session, current_user):
        require_matter(session, current_user, matter_id, for_update=True)
        material_ids = session.scalars(
            select(material.c.id)
            .where(material.c.matter_id == matter_id)
            .with_for_update()
        ).all()
        version_ids = session.scalars(
            select(material_version.c.id)
            .where(material_version.c.material_id.in_(material_ids))
            .with_for_update()
        ).all()
        export_keys = session.scalars(
            select(material_export.c.object_key).where(
                material_export.c.version_id.in_(version_ids)
            )
        ).all()
        session.execute(delete(task).where(task.c.matter_id == matter_id))
        session.execute(delete(matter).where(matter.c.id == matter_id))

    for key in export_keys:
        try:
            storage.delete(key)
        except (OSError, ValueError):
            logger.warning("无法清理事项 %s 的材料导出文件", matter_id, exc_info=True)


def _read_overview(
    session: Session, current_user: CurrentUser, matter_id: UUID
) -> dict:
    row = (
        session.execute(
            select(v_matter_overview).where(
                v_matter_overview.c.id == matter_id,
                v_matter_overview.c.workspace_id == current_user.workspace_id,
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise ApiError(
            404,
            "matter_not_found",
            "未找到当前工作区中的事项",
            next_step="刷新事项列表后重试",
        )
    latest_plan_id = row["latest_plan_id"]
    states = plan_service.basis_states_for_plan_ids(
        session,
        current_user,
        {latest_plan_id} if latest_plan_id is not None else set(),
    )
    return _serialize_with_plan_state(row, states)


def _serialize_with_plan_state(
    row: dict,
    states: dict,
) -> dict:
    latest_plan_id = row["latest_plan_id"]
    basis_status, stale_facts = states.get(latest_plan_id, ("not_applicable", []))
    return serialize_matter_overview(
        row,
        basis_status=basis_status,
        stale_facts=stale_facts,
    )
