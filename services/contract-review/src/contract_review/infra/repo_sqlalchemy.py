"""domain.ports 的 SQLAlchemy 实现。"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from adp_core.ids import uuid7
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from contract_review.domain.checklists import ChecklistSpec, parse_checklist
from contract_review.domain.findings import Finding, LawRef
from contract_review.domain.models import (
    TERMINAL_STATUSES,
    AuditEvent,
    Contract,
    ReviewTask,
    TaskStatus,
)
from contract_review.domain.ports import DuplicateContractError
from contract_review.domain.results import Feedback, StoredFinding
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
        parsed_ref=row.parsed_ref,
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

    async def list(
        self, tenant_id: UUID, *, page: int, page_size: int, keyword: str | None = None
    ) -> tuple[list[Contract], int]:
        """按上传时间倒序分页；``keyword`` 按标题包含匹配（不区分大小写）。"""
        cond = [orm.Contract.tenant_id == tenant_id]
        if keyword:
            escaped = keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            cond.append(orm.Contract.title.ilike(f"%{escaped}%", escape="\\"))
        total = (
            await self.session.scalar(select(func.count()).select_from(orm.Contract).where(*cond))
            or 0
        )
        rows = await self.session.scalars(
            select(orm.Contract)
            .where(*cond)
            .order_by(orm.Contract.created_at.desc(), orm.Contract.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = [_contract(r, await self._latest_task(r.id)) for r in rows.all()]
        return items, int(total)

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

    async def cancel(self, tenant_id: UUID, task_id: UUID) -> bool:
        """条件更新：只有未结束的任务会被置为 cancelled。"""
        result = await self.session.execute(
            update(orm.ReviewTask)
            .where(
                orm.ReviewTask.tenant_id == tenant_id,
                orm.ReviewTask.id == task_id,
                orm.ReviewTask.status.not_in(TERMINAL_STATUSES),
            )
            .values(status="cancelled", finished_at=func.now())
        )
        return bool(result.rowcount)  # type: ignore[attr-defined]

    async def fail(self, task_id: UUID, error_code: int, error_message: str) -> None:
        """标为失败。"""
        await self.session.execute(
            update(orm.ReviewTask)
            .where(orm.ReviewTask.id == task_id)
            .values(
                status="failed",
                error_code=error_code,
                error_message=error_message,
                finished_at=func.now(),
            )
        )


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


class SqlTaskStateStore:
    """worker 用的任务状态读写：每次调用一个短事务并立即提交，前端轮询能及时看到进度。"""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        """使用 worker 进程内的 session 工厂。"""
        self.session_factory = session_factory

    async def load(self, task_id: UUID) -> ReviewTask | None:
        """读取任务。"""
        async with self.session_factory() as session:
            row = await session.get(orm.ReviewTask, task_id)
            return None if row is None else _task(row)

    async def _update(self, task_id: UUID, **values: Any) -> None:
        # 已结束（含被用户取消）的任务不再被 worker 覆盖
        async with self.session_factory() as session:
            await session.execute(
                update(orm.ReviewTask)
                .where(
                    orm.ReviewTask.id == task_id,
                    orm.ReviewTask.status.not_in(TERMINAL_STATUSES),
                )
                .values(**values)
            )
            await session.commit()

    async def mark_started(self, task_id: UUID, status: TaskStatus, progress: int) -> None:
        """进入执行。"""
        await self._update(task_id, status=status, progress=progress, started_at=func.now())

    async def set_progress(self, task_id: UUID, status: TaskStatus, progress: int) -> None:
        """更新状态与进度。"""
        await self._update(task_id, status=status, progress=progress)

    async def mark_finished(
        self,
        task_id: UUID,
        status: TaskStatus,
        *,
        progress: int | None = None,
        stats: dict[str, Any] | None = None,
        error_code: int | None = None,
        error_message: str | None = None,
    ) -> None:
        """结束。"""
        values: dict[str, Any] = {
            "status": status,
            "finished_at": func.now(),
            "error_code": error_code,
            "error_message": error_message,
        }
        if progress is not None:
            values["progress"] = progress
        if stats is not None:
            values["stats"] = stats
        await self._update(task_id, **values)


class SqlReviewStore:
    """``ReviewStore`` 实现：worker 执行审查时读合同 / 清单、写解析结果与最终意见。"""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        """使用 worker 进程内的 session 工厂；每次调用一个短事务。"""
        self.session_factory = session_factory

    async def load_contract(self, tenant_id: UUID, contract_id: UUID) -> Contract | None:
        """读取合同（限定租户）。"""
        async with self.session_factory() as session:
            return await SqlContractRepo(session).get(tenant_id, contract_id)

    async def save_parse_result(self, task_id: UUID, parsed_ref: str, segment_quality: str) -> None:
        """写 parsed_ref 与切分质量。"""
        async with self.session_factory() as session:
            await session.execute(
                update(orm.ReviewTask)
                .where(orm.ReviewTask.id == task_id)
                .values(parsed_ref=parsed_ref, segment_quality=segment_quality)
            )
            await session.commit()

    async def load_checklist(
        self, tenant_id: UUID, contract_type: str, version: str | None
    ) -> ChecklistSpec | None:
        """指定版本或激活版本的清单。"""
        stmt = select(orm.Checklist).where(
            orm.Checklist.tenant_id == tenant_id, orm.Checklist.contract_type == contract_type
        )
        stmt = stmt.where(
            orm.Checklist.version == version if version else orm.Checklist.is_active.is_(True)
        )
        async with self.session_factory() as session:
            row = (await session.execute(stmt.limit(1))).scalar_one_or_none()
        return None if row is None else parse_checklist(row.source_yaml)

    async def replace_findings(
        self, tenant_id: UUID, task_id: UUID, findings: list[Finding]
    ) -> None:
        """先删后插，同一事务。"""
        async with self.session_factory() as session:
            await session.execute(delete(orm.Finding).where(orm.Finding.task_id == task_id))
            session.add_all(
                orm.Finding(
                    id=uuid7(),
                    tenant_id=tenant_id,
                    task_id=task_id,
                    source=f.source,
                    checklist_item_id=f.checklist_item_id,
                    verdict=f.verdict,
                    risk_level=f.risk_level,
                    title=f.title,
                    clause_ids=list(f.clause_ids),
                    quote=f.quote,
                    locator=f.locator,
                    reason=f.reason,
                    suggestion=f.suggestion,
                    law_refs=[r.model_dump() for r in f.law_refs],
                    citation_status=f.citation_status,
                    sort_order=n,
                )
                for n, f in enumerate(findings)
            )
            await session.commit()

    async def save_artifacts(
        self, tenant_id: UUID, task_id: UUID, annotated_docx_key: str, summary_json_key: str
    ) -> None:
        """按任务 upsert。"""
        stmt = pg_insert(orm.ReviewArtifact).values(
            task_id=task_id,
            tenant_id=tenant_id,
            annotated_docx_key=annotated_docx_key,
            summary_json_key=summary_json_key,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=[orm.ReviewArtifact.task_id],
            set_={
                "annotated_docx_key": annotated_docx_key,
                "summary_json_key": summary_json_key,
            },
        )
        async with self.session_factory() as session:
            await session.execute(stmt)
            await session.commit()


class SqlResultRepo:
    """``ResultRepo`` 实现（请求级 session，提交由调用方负责）。"""

    def __init__(self, session: AsyncSession) -> None:
        """使用调用方的 session。"""
        self.session = session

    async def annotated_key(self, tenant_id: UUID, task_id: UUID) -> str | None:
        """review_artifacts.annotated_docx_key。"""
        key: str | None = await self.session.scalar(
            select(orm.ReviewArtifact.annotated_docx_key).where(
                orm.ReviewArtifact.tenant_id == tenant_id, orm.ReviewArtifact.task_id == task_id
            )
        )
        return key

    async def list_findings(
        self, tenant_id: UUID, task_id: UUID, risk_level: str | None = None
    ) -> list[StoredFinding]:
        """按 sort_order；最近一次反馈用 DISTINCT ON 取。"""
        latest = (
            select(orm.FindingFeedback.finding_id, orm.FindingFeedback.action)
            .where(orm.FindingFeedback.tenant_id == tenant_id)
            .distinct(orm.FindingFeedback.finding_id)
            .order_by(
                orm.FindingFeedback.finding_id,
                orm.FindingFeedback.created_at.desc(),
                orm.FindingFeedback.id.desc(),
            )
            .subquery()
        )
        stmt = (
            select(orm.Finding, latest.c.action)
            .outerjoin(latest, latest.c.finding_id == orm.Finding.id)
            .where(orm.Finding.tenant_id == tenant_id, orm.Finding.task_id == task_id)
            .order_by(orm.Finding.sort_order)
        )
        if risk_level is not None:
            stmt = stmt.where(orm.Finding.risk_level == risk_level)
        rows = (await self.session.execute(stmt)).all()
        return [StoredFinding(row.id, _finding(row), action) for row, action in rows]

    async def finding_exists(self, tenant_id: UUID, finding_id: UUID) -> bool:
        """意见是否存在（限定租户）。"""
        found = await self.session.scalar(
            select(orm.Finding.id).where(
                orm.Finding.tenant_id == tenant_id, orm.Finding.id == finding_id
            )
        )
        return found is not None

    async def add_feedback(self, tenant_id: UUID, feedback: Feedback) -> None:
        """追加反馈。"""
        self.session.add(
            orm.FindingFeedback(
                id=feedback.id,
                tenant_id=tenant_id,
                finding_id=feedback.finding_id,
                action=feedback.action,
                edited_text=feedback.edited_text,
                reason=feedback.reason,
                user_id=feedback.user_id,
            )
        )
        await self.session.flush()


def _finding(row: orm.Finding) -> Finding:
    return Finding(
        source=row.source,
        checklist_item_id=row.checklist_item_id,
        verdict=row.verdict,
        risk_level=row.risk_level,
        title=row.title,
        clause_ids=list(row.clause_ids or []),
        quote=row.quote,
        locator=row.locator,
        reason=row.reason,
        suggestion=row.suggestion,
        law_refs=[LawRef.model_validate(r) for r in row.law_refs or []],
        citation_status=row.citation_status,
    )
