"""Celery 应用工厂与 TaskQueue 的 Celery 实现。

API 只按任务名投递（``send_task``），不导入 worker 代码；worker 入口见 ``workers/celery_app.py``。
任务状态以 PostgreSQL 为准（docs/01-架构总览.md §5），因此不配置 result backend。
"""

from __future__ import annotations

from uuid import UUID

from celery import Celery

from contract_review.settings import Settings

RUN_REVIEW_TASK = "contract_review.run_review"


def make_celery(settings: Settings) -> Celery:
    """按配置创建 Celery 应用（broker 为 Redis）。"""
    celery = Celery(
        "contract_review",
        broker=settings.redis_url,
        include=["contract_review.workers.tasks"],
    )
    celery.conf.update(
        task_serializer="json",
        accept_content=["json"],
        task_ignore_result=True,
        task_acks_late=True,  # worker 崩溃时任务重新投递；已结束的任务 runner 会跳过
        task_reject_on_worker_lost=True,
        worker_prefetch_multiplier=1,
        broker_connection_retry_on_startup=True,
        timezone="UTC",
    )
    return celery


class CeleryTaskQueue:
    """``enqueue`` → ``send_task("contract_review.run_review", [task_id], {trace_id})``。"""

    def __init__(self, celery: Celery) -> None:
        """使用共享的 Celery 应用。"""
        self.celery = celery

    def enqueue(self, task_id: UUID, trace_id: str) -> None:
        """投递审查任务。"""
        self.celery.send_task(RUN_REVIEW_TASK, args=[str(task_id)], kwargs={"trace_id": trace_id})
