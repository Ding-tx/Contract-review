"""审查结果用例：批注版下载、意见列表、意见反馈（限定租户）。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from adp_core.errors import NOT_FOUND, AppError
from adp_core.logging import get_logger

from contract_review.domain.models import Actor, AuditEvent
from contract_review.domain.ports import AuditLog, FileStore, ResultRepo, TaskRepo, UnitOfWork
from contract_review.errors import TASK_NOT_FINISHED

_log = get_logger(__name__)
FeedbackAction = Literal["accept", "reject", "edit"]


@dataclass(frozen=True)
class AnnotatedFile:
    """批注版文件。"""

    data: bytes
    filename: str


class ResultService:
    """审查结果用例。"""

    def __init__(
        self,
        tasks: TaskRepo,
        results: ResultRepo,
        files: FileStore,
        audit: AuditLog,
        uow: UnitOfWork,
    ) -> None:
        """依赖由 api/deps.py 装配。"""
        self.tasks = tasks
        self.results = results
        self.files = files
        self.audit = audit
        self.uow = uow

    async def _audit(self, actor: Actor, action: str, target: UUID) -> None:
        await self.audit.record(
            AuditEvent(
                tenant_id=actor.tenant_id,
                action=action,
                user_id=actor.user_id,
                target_id=target,
                ip=actor.ip,
            )
        )

    async def download_annotated(self, actor: Actor, task_id: UUID) -> AnnotatedFile:
        """批注版 docx；任务不存在 404，未成功结束或没有产物 409（30006）。"""
        task = await self.tasks.get(actor.tenant_id, task_id)
        if task is None:
            raise AppError(NOT_FOUND, "任务不存在")
        key = (
            await self.results.annotated_key(actor.tenant_id, task_id)
            if task.status == "succeeded"
            else None
        )
        if key is None:
            raise AppError(TASK_NOT_FINISHED)
        data = await self.files.get(key)
        await self._audit(actor, "download_annotated", task_id)
        await self.uow.commit()
        _log.info("annotated_downloaded", task_id=str(task_id))
        return AnnotatedFile(data, f"批注版-{task_id}.docx")
