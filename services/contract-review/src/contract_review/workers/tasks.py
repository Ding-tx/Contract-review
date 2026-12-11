"""Celery 任务（薄壳：恢复 trace_id，调用 domain 的 ReviewRunner）。"""

from __future__ import annotations

import asyncio
from uuid import UUID

from adp_core.db import create_engine, create_session_factory
from adp_core.logging import reset_trace_id, set_trace_id
from sqlalchemy.pool import NullPool

from contract_review.domain.review.runner import ReviewRunner
from contract_review.domain.review.workflow import build_review_graph
from contract_review.infra.queue_celery import RUN_REVIEW_TASK
from contract_review.infra.repo_sqlalchemy import SqlTaskStateStore
from contract_review.settings import Settings
from contract_review.workers.celery_app import app


async def run_review_async(task_id: str, settings: Settings) -> str:
    """在新事件循环中执行一个任务（每次独立 engine，避免跨事件循环复用连接）。"""
    engine = create_engine(settings.database_url, poolclass=NullPool)
    try:
        store = SqlTaskStateStore(create_session_factory(engine))
        return await ReviewRunner(store, build_review_graph()).run(UUID(task_id))
    finally:
        await engine.dispose()


@app.task(name=RUN_REVIEW_TASK)  # type: ignore[untyped-decorator]  # celery 无类型标注
def run_review(task_id: str, trace_id: str = "") -> str:
    """执行审查任务。"""
    token = set_trace_id(trace_id) if trace_id else None
    try:
        return asyncio.run(run_review_async(task_id, Settings()))
    finally:
        if token is not None:
            reset_trace_id(token)
