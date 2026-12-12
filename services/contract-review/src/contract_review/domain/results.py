"""审查结果用例：批注版下载、意见列表、意见反馈（限定租户）。"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from adp_core.errors import INVALID_ARGUMENT, NOT_FOUND, AppError
from adp_core.ids import uuid7
from adp_core.logging import get_logger

from contract_review.domain.findings import Finding
from contract_review.domain.models import Actor, AuditEvent
from contract_review.domain.ports import AuditLog, FileStore, ResultRepo, TaskRepo, UnitOfWork
from contract_review.errors import TASK_NOT_FINISHED

_log = get_logger(__name__)
FeedbackAction = Literal["accept", "reject", "edit"]


@dataclass(frozen=True)
class StoredFinding:
    """已入库的意见。``feedback`` 为最近一次反馈的动作。"""

    id: UUID
    finding: Finding
    feedback: FeedbackAction | None = None


@dataclass(frozen=True)
class Feedback:
    """一条反馈。"""

    id: UUID
    finding_id: UUID
    user_id: UUID
    action: FeedbackAction
    edited_text: str | None = None
    reason: str | None = None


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

    async def document(self, actor: Actor, task_id: UUID) -> dict[str, Any]:
        """解析后的原文（blocks + clauses）；解析前 409（30006）。写审计 ``view_document``。"""
        task = await self.tasks.get(actor.tenant_id, task_id)
        if task is None:
            raise AppError(NOT_FOUND, "任务不存在")
        if not task.parsed_ref:
            raise AppError(TASK_NOT_FINISHED, "合同尚未解析完成")
        data: dict[str, Any] = json.loads(await self.files.get(task.parsed_ref))
        await self._audit(actor, "view_document", task_id)
        await self.uow.commit()
        return data

    async def list_findings(
        self, actor: Actor, task_id: UUID, risk_level: str | None = None
    ) -> list[StoredFinding]:
        """意见列表（可按风险等级过滤）；任务不存在 404。写审计 ``view_findings``（谁看过）。"""
        if await self.tasks.get(actor.tenant_id, task_id) is None:
            raise AppError(NOT_FOUND, "任务不存在")
        items = await self.results.list_findings(actor.tenant_id, task_id, risk_level)
        await self._audit(actor, "view_findings", task_id)
        await self.uow.commit()
        return items

    async def feedback(
        self,
        actor: Actor,
        finding_id: UUID,
        action: FeedbackAction,
        *,
        edited_text: str | None = None,
        reason: str | None = None,
    ) -> None:
        """记录反馈；同一意见可多次反馈，以最近一次为准。edit 必须带修改后的文本。"""
        text = (edited_text or "").strip() or None
        if action == "edit" and text is None:
            raise AppError(INVALID_ARGUMENT, "修改意见时 edited_text 不能为空")
        if not await self.results.finding_exists(actor.tenant_id, finding_id):
            raise AppError(NOT_FOUND, "意见不存在")
        await self.results.add_feedback(
            actor.tenant_id,
            Feedback(
                id=uuid7(),
                finding_id=finding_id,
                user_id=actor.user_id,
                action=action,
                edited_text=text if action == "edit" else None,
                reason=(reason or "").strip() or None,
            ),
        )
        await self._audit(actor, f"feedback_{action}", finding_id)
        await self.uow.commit()
        _log.info("finding_feedback", finding_id=str(finding_id), action=action)
