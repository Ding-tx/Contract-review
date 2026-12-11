"""domain.ports 的 SQLAlchemy 实现。"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from contract_review.domain.models import AuditEvent, Contract, ReviewTask
from contract_review.domain.ports import DuplicateContractError
from contract_review.infra import orm


def _contract(row: orm.Contract, latest_task_id: UUID | None = None) -> Contract:
    return Contract(
        id=row.id,
        tenant_id=row.tenant_id,
        title=row.title,
        file_key=row.file_key,
        file_type=row.file_type,  # type: ignore[arg-type]  # CHECK 约束保证取值
        file_sha256=row.file_sha256,
        uploaded_by=row.uploaded_by,
        stance=row.stance,  # type: ignore[arg-type]
        contract_type=row.contract_type,
        page_count=row.page_count,
        created_at=row.created_at,
        latest_task_id=latest_task_id,
    )


def _task(row: orm.ReviewTask) -> ReviewTask:
    return ReviewTask(
        id=row.id,
        tenant_id=row.tenant_id,
        contract_id=row.contract_id,
        created_by=row.created_by,
        status=row.status,  # type: ignore[arg-type]
        progress=row.progress,
        checklist_version=row.checklist_version,
        callback_url=row.callback_url,
        stats=dict(row.stats or {}),
        error_code=row.error_code,
        error_message=row.error_message,
        created_at=row.created_at,
        started_at=row.started_at,
        finished_at=row.finished_at,
    )


class SqlContractRepo:
    """contracts 表。"""

    def __init__(self, session: AsyncSession) -> None:
        """使用请求级 session。"""
        self.session = session

    async def _latest_task(self, contract_id: UUID) -> UUID | None:
        latest: UUID | None = await self.session.scalar(
            select(orm.ReviewTask.id)
            .where(orm.ReviewTask.contract_id == contract_id)
            .order_by(orm.ReviewTask.created_at.desc(), orm.ReviewTask.id.desc())
            .limit(1)
        )
        return latest

    async def get(self, tenant_id: UUID, contract_id: UUID) -> Contract | None:
        """按 ID 查询。"""
        row = await self.session.scalar(
            select(orm.Contract).where(
                orm.Contract.tenant_id == tenant_id, orm.Contract.id == contract_id
            )
        )
        return None if row is None else _contract(row, await self._latest_task(row.id))

    async def find_by_sha256(self, tenant_id: UUID, sha256: str) -> Contract | None:
        """按文件哈希查询。"""
        row = await self.session.scalar(
            select(orm.Contract).where(
                orm.Contract.tenant_id == tenant_id, orm.Contract.file_sha256 == sha256
            )
        )
        return None if row is None else _contract(row, await self._latest_task(row.id))

    async def add(self, contract: Contract) -> Contract:
        """新增（flush 以触发唯一约束并取回 created_at）。"""
        row = orm.Contract(
            id=contract.id,
            tenant_id=contract.tenant_id,
            title=contract.title,
            file_key=contract.file_key,
            file_type=contract.file_type,
            file_sha256=contract.file_sha256,
            page_count=contract.page_count,
            contract_type=contract.contract_type,
            stance=contract.stance,
            uploaded_by=contract.uploaded_by,
        )
        self.session.add(row)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise DuplicateContractError from exc
        await self.session.refresh(row)
        return _contract(row)


class SqlTaskRepo:
    """review_tasks 表。"""

    def __init__(self, session: AsyncSession) -> None:
        """使用调用方的 session。"""
        self.session = session

    async def add(self, task: ReviewTask) -> ReviewTask:
        """新增任务。"""
        row = orm.ReviewTask(
            id=task.id,
            tenant_id=task.tenant_id,
            contract_id=task.contract_id,
            status=task.status,
            progress=task.progress,
            checklist_version=task.checklist_version,
            callback_url=task.callback_url,
            created_by=task.created_by,
        )
        self.session.add(row)
        await self.session.flush()
        await self.session.refresh(row)
        return _task(row)

    async def get(self, tenant_id: UUID, task_id: UUID) -> ReviewTask | None:
        """按 ID 查询。"""
        row = await self.session.scalar(
            select(orm.ReviewTask).where(
                orm.ReviewTask.tenant_id == tenant_id, orm.ReviewTask.id == task_id
            )
        )
        return None if row is None else _task(row)


class SqlAuditLog:
    """audit_logs 表（随业务事务一起提交）。"""

    def __init__(self, session: AsyncSession) -> None:
        """使用请求级 session。"""
        self.session = session

    async def record(self, event: AuditEvent) -> None:
        """写入审计记录。"""
        values: dict[str, Any] = {
            "tenant_id": event.tenant_id,
            "action": event.action,
            "user_id": event.user_id,
            "target_id": event.target_id,
            "ip": event.ip,
        }
        self.session.add(orm.AuditLog(**values))
        await self.session.flush()
