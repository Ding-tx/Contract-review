"""执行一个审查任务：加载任务 → 跑状态图 → 按节点更新进度 → 写结束状态。"""

from __future__ import annotations

import time
from typing import Any
from uuid import UUID

from adp_core.errors import INTERNAL_ERROR, AppError
from adp_core.logging import get_logger
from langgraph.graph.state import CompiledStateGraph

from contract_review.domain.models import TERMINAL_STATUSES
from contract_review.domain.ports import TaskStateStore
from contract_review.domain.review.workflow import NODE_PROGRESS, ReviewState

_log = get_logger(__name__)


class ReviewRunner:
    """worker 调用的审查执行器（与 Celery 无关，便于单测）。"""

    def __init__(self, store: TaskStateStore, graph: CompiledStateGraph[Any]) -> None:
        """``graph`` 由 ``build_review_graph`` 创建。"""
        self.store = store
        self.graph = graph

    async def run(self, task_id: UUID) -> str:
        """执行任务，返回最终状态；已结束或不存在的任务直接跳过（重复投递时幂等）。"""
        task = await self.store.load(task_id)
        if task is None:
            _log.warning("review_task_missing", task_id=str(task_id))
            return "missing"
        if task.status in TERMINAL_STATUSES:
            _log.info("review_task_already_finished", task_id=str(task_id), status=task.status)
            return task.status
        started = time.monotonic()
        await self.store.mark_started(task_id, "parsing", 0)
        _log.info("review_started", task_id=str(task_id))
        state: ReviewState = {
            "task_id": str(task.id),
            "tenant_id": str(task.tenant_id),
            "contract_id": str(task.contract_id),
            "checklist_version": task.checklist_version or "",
            "findings": [],
            "errors": [],
        }
        try:
            async for update in self.graph.astream(state, stream_mode="updates"):
                for node in update:
                    if node in NODE_PROGRESS:
                        status, progress = NODE_PROGRESS[node]
                        await self.store.set_progress(task_id, status, progress)
        except Exception as exc:
            code = exc.code if isinstance(exc, AppError) else INTERNAL_ERROR
            message = exc.message if isinstance(exc, AppError) else "审查执行失败"
            _log.exception("review_failed", task_id=str(task_id), error_code=code)
            await self.store.mark_finished(
                task_id,
                "failed",
                stats={"duration_ms": int((time.monotonic() - started) * 1000)},
                error_code=code,
                error_message=message,
            )
            return "failed"
        duration_ms = int((time.monotonic() - started) * 1000)
        await self.store.mark_finished(
            task_id, "succeeded", progress=100, stats={"duration_ms": duration_ms}
        )
        _log.info("review_succeeded", task_id=str(task_id), duration_ms=duration_ms)
        return "succeeded"
