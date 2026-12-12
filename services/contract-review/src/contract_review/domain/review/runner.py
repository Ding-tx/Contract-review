"""执行一个审查任务：加载任务 → 跑状态图 → 按节点更新进度 → 写结束状态。

图带检查点时（worker 用 PostgresSaver），thread_id = task_id：
已有未跑完的检查点就从最近完成的节点续跑（Celery acks_late，worker 被杀后任务重新投递），
不重复执行已完成的节点（UC7）。
"""

from __future__ import annotations

import time
from typing import Any
from uuid import UUID

from adp_core.errors import INTERNAL_ERROR, AppError
from adp_core.logging import get_logger
from langchain_core.runnables import RunnableConfig
from langgraph.graph.state import CompiledStateGraph

from contract_review.domain.models import TERMINAL_STATUSES, ReviewTask
from contract_review.domain.ports import CallbackNotifier, TaskStateStore
from contract_review.domain.review.workflow import NODE_PROGRESS, ReviewState

_log = get_logger(__name__)


class ReviewRunner:
    """worker 调用的审查执行器（与 Celery 无关，便于单测）。"""

    def __init__(
        self,
        store: TaskStateStore,
        graph: CompiledStateGraph[Any],
        notifier: CallbackNotifier | None = None,
    ) -> None:
        """``graph`` 由 ``build_review_graph`` 创建；``notifier`` 为空时不回调。"""
        self.store = store
        self.graph = graph
        self.notifier = notifier

    async def run(self, task_id: UUID) -> str:
        """执行任务并在结束（含取消）后回调一次。"""
        task = await self.store.load(task_id)
        if task is None:
            _log.warning("review_task_missing", task_id=str(task_id))
            return "missing"
        if task.status in TERMINAL_STATUSES:  # 重复投递：幂等跳过，也不再回调
            _log.info("review_task_already_finished", task_id=str(task_id), status=task.status)
            if task.status == "cancelled" and task.started_at is None:
                await self._notify(task_id)  # 排队中即被取消：worker 首次取到时回调
            return task.status
        status = await self._execute(task)
        await self._notify(task_id)
        return status

    async def _notify(self, task_id: UUID) -> None:
        """按库中最新状态回调（至少一次；接收方按 task_id 幂等）。"""
        if self.notifier is None:
            return
        task = await self.store.load(task_id)
        if task is not None and task.callback_url and task.status in TERMINAL_STATUSES:
            await self.notifier.notify(task)

    async def _cancelled(self, task_id: UUID) -> bool:
        task = await self.store.load(task_id)
        return task is not None and task.status == "cancelled"

    async def _execute(self, task: ReviewTask) -> str:
        """跑状态图并写结束状态，返回 succeeded / failed / cancelled。"""
        task_id = task.id
        started = time.monotonic()
        config: RunnableConfig = {"configurable": {"thread_id": str(task_id)}}
        resume = False
        if self.graph.checkpointer is not None:
            snapshot = await self.graph.aget_state(config)
            resume = bool(snapshot.values)
        state: ReviewState | None = None
        if resume:
            _log.info("review_resumed", task_id=str(task_id), status=task.status)
        else:
            await self.store.mark_started(task_id, "parsing", 0)
            _log.info("review_started", task_id=str(task_id))
            state = {
                "task_id": str(task.id),
                "tenant_id": str(task.tenant_id),
                "contract_id": str(task.contract_id),
                "checklist_version": task.checklist_version or "",
                "errors": [],
            }
        stats: dict[str, Any] = {}
        try:
            async for update in self.graph.astream(state, config, stream_mode="updates"):
                for node, delta in update.items():
                    if isinstance(delta, dict) and "stats" in delta:
                        stats = dict(delta["stats"])
                    if node in NODE_PROGRESS:
                        status, progress = NODE_PROGRESS[node]
                        await self.store.set_progress(task_id, status, progress)
                if await self._cancelled(task_id):  # 节点边界检查取消
                    _log.info("review_stopped_cancelled", task_id=str(task_id))
                    await self._drop_checkpoints(task_id)
                    return "cancelled"
            if self.graph.checkpointer is not None:  # 续跑时 stats 可能在之前的执行中产生
                final = await self.graph.aget_state(config)
                stats = dict(final.values.get("stats") or stats)
                errors = final.values.get("errors") or []
                if errors:
                    _log.warning("review_partial_errors", task_id=str(task_id), errors=errors)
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
            await self._drop_checkpoints(task_id)
            return "failed"
        duration_ms = int((time.monotonic() - started) * 1000)
        await self.store.mark_finished(
            task_id, "succeeded", progress=100, stats={**stats, "duration_ms": duration_ms}
        )
        await self._drop_checkpoints(task_id)
        _log.info("review_succeeded", task_id=str(task_id), duration_ms=duration_ms)
        return "succeeded"

    async def _drop_checkpoints(self, task_id: UUID) -> None:
        """任务结束后删除检查点：其中含条款原文与意见，结束后不再需要（结果以 findings 表为准）。"""
        saver = self.graph.checkpointer
        if saver is not None and not isinstance(saver, bool):
            await saver.adelete_thread(str(task_id))
