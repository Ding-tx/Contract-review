"""``ChecklistRepo`` 的 SQLAlchemy 实现（checklists / checklist_items）。"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from contract_review.domain.checklists import Checklist, parse_checklist
from contract_review.infra import orm


def _checklist(row: orm.Checklist) -> Checklist:
    # 清单内容以导入时的 YAML 为准（与 checklist_items 同源），读时重新解析
    return Checklist(
        id=row.id,
        tenant_id=row.tenant_id,
        contract_type=row.contract_type,
        version=row.version,
        is_active=row.is_active,
        spec=parse_checklist(row.source_yaml),
        created_at=row.created_at,
    )


class SqlChecklistRepo:
    """使用请求级（或 worker 级）session，提交由调用方负责。"""

    def __init__(self, session: AsyncSession) -> None:
        """``session`` 由调用方管理。"""
        self.session = session

    async def upsert(self, checklist: Checklist, source_yaml: str) -> Checklist:
        """按唯一键 (tenant, type, version) 插入或覆盖，再重写清单项。"""
        stmt = (
            insert(orm.Checklist)
            .values(
                id=checklist.id,
                tenant_id=checklist.tenant_id,
                contract_type=checklist.contract_type,
                version=checklist.version,
                source_yaml=source_yaml,
            )
            .on_conflict_do_update(
                constraint="uq_checklists_tenant_type_version",
                set_={"source_yaml": source_yaml},
            )
            .returning(orm.Checklist)
            .execution_options(populate_existing=True)
        )
        row = (await self.session.execute(stmt)).scalar_one()
        await self.session.execute(
            delete(orm.ChecklistItem).where(orm.ChecklistItem.checklist_id == row.id)
        )
        self.session.add_all(
            orm.ChecklistItem(
                checklist_id=row.id,
                item_code=item.id,
                name=item.name,
                description=item.description,
                locate_hints=item.locate_hints,
                stance_sensitive=item.stance_sensitive,
                critical=item.critical,
                needs_law=item.needs_law,
                risk_rules=item.risk_rules,
            )
            for item in checklist.spec.items
        )
        await self.session.flush()
        await self.session.refresh(row)
        return _checklist(row)

    async def activate(self, tenant_id: UUID, contract_type: str, checklist_id: UUID) -> None:
        """同类型其他版本取消激活，再激活本清单。"""
        base = update(orm.Checklist).where(
            orm.Checklist.tenant_id == tenant_id, orm.Checklist.contract_type == contract_type
        )
        await self.session.execute(base.values(is_active=orm.Checklist.id == checklist_id))
        await self.session.flush()

    async def list(self, tenant_id: UUID) -> list[Checklist]:
        """按类型、创建时间排序。"""
        rows = await self.session.scalars(
            select(orm.Checklist)
            .where(orm.Checklist.tenant_id == tenant_id)
            .order_by(orm.Checklist.contract_type, orm.Checklist.created_at)
        )
        return [_checklist(r) for r in rows]

    async def get_active(self, tenant_id: UUID, contract_type: str) -> Checklist | None:
        """当前激活版本。"""
        row = await self.session.scalar(
            select(orm.Checklist).where(
                orm.Checklist.tenant_id == tenant_id,
                orm.Checklist.contract_type == contract_type,
                orm.Checklist.is_active.is_(True),
            )
        )
        return _checklist(row) if row is not None else None
