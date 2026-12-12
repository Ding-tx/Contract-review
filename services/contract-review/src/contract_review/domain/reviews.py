"""审查任务用例：创建（入库 + 投递）、查询。"""

from __future__ import annotations

from uuid import UUID

from adp_core.errors import INTERNAL_ERROR, NOT_FOUND, STATE_CONFLICT, AppError
from adp_core.ids import uuid7
from adp_core.logging import get_logger, get_trace_id

from contract_review.domain.models import TERMINAL_STATUSES, Actor, AuditEvent, ReviewTask
from contract_review.domain.ports import AuditLog, ContractRepo, TaskQueue, TaskRepo, UnitOfWork

_log = get_logger(__name__)


class ReviewService:
    """审查任务用例。"""

    def __init__(
        self,
        contracts: ContractRepo,
        tasks: TaskRepo,
        queue: TaskQueue,
        audit: AuditLog,
        uow: UnitOfWork,
    ) -> None:
        """依赖由 api/deps.py 装配。"""
        self.contracts = contracts
        self.tasks = tasks
        self.queue = queue
        self.audit = audit
        self.uow = uow

    async def create(
        self,
        actor: Actor,
        contract_id: UUID,
        *,
        checklist_version: str | None = None,
        callback_url: str | None = None,
    ) -> ReviewTask:
        """创建 pending 任务并投递到 worker；合同不存在（或属于其他租户）返回 404。"""
        contract = await self.contracts.get(actor.tenant_id, contract_id)
        if contract is None:
            raise AppError(NOT_FOUND, "合同不存在")
        task = await self.tasks.add(
            ReviewTask(
                id=uuid7(),
                tenant_id=actor.tenant_id,
                contract_id=contract.id,
                created_by=actor.user_id,
                checklist_version=checklist_version,
                callback_url=callback_url,
            )
        )
        await self.audit.record(
            AuditEvent(
                tenant_id=actor.tenant_id,
                action="create_review",
                user_id=actor.user_id,
                target_id=task.id,
                ip=actor.ip,
            )
        )
        await self.uow.commit()  # 先提交再投递，worker 取到任务时一定能查到
        try:
            self.queue.enqueue(task.id, get_trace_id())
        except Exception as exc:
            _log.exception("review_enqueue_failed", task_id=str(task.id))
            await self.tasks.fail(task.id, INTERNAL_ERROR, "任务投递失败")
            await self.uow.commit()
            raise AppError(INTERNAL_ERROR, "任务投递失败，请稍后重试") from exc
        _log.info("review_created", task_id=str(task.id), contract_id=str(contract.id))
        return task

    async def get(self, actor: Actor, task_id: UUID) -> ReviewTask:
        """查询任务（限定租户）。"""
        task = await self.tasks.get(actor.tenant_id, task_id)
        if task is None:
            raise AppError(NOT_FOUND, "任务不存在")
        return task

    async def cancel(self, actor: Actor, task_id: UUID) -> ReviewTask:
        """取消未结束的任务（worker 在下一个节点边界停止）。

        已取消的再次取消直接返回（幂等）；已成功或失败的返回 409（10005）。
        """
        task = await self.get(actor, task_id)
        if task.status == "cancelled":
            return task
        if task.status in TERMINAL_STATUSES or not await self.tasks.cancel(
            actor.tenant_id, task_id
        ):
            current = await self.get(actor, task_id)
            if current.status == "cancelled":
                return current
            raise AppError(STATE_CONFLICT, "任务已结束，不能取消")
        await self.audit.record(
            AuditEvent(
                tenant_id=actor.tenant_id,
                action="cancel_review",
                user_id=actor.user_id,
                target_id=task_id,
                ip=actor.ip,
            )
        )
        await self.uow.commit()
        _log.info("review_cancelled", task_id=str(task_id))
        return await self.get(actor, task_id)
