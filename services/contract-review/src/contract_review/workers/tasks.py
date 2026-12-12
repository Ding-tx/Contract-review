"""Celery 任务（薄壳：恢复 trace_id，装配依赖，调用 domain 的 ReviewRunner）。"""

from __future__ import annotations

import asyncio
from uuid import UUID

from adp_core.db import create_engine, create_session_factory
from adp_core.logging import reset_trace_id, set_trace_id
from adp_core.storage import Storage
from adp_llm import Gateway
from sqlalchemy.pool import NullPool

from contract_review.domain.ports import CallbackNotifier, LawTools, Parser
from contract_review.domain.review.nodes import ReviewDeps, ReviewNodes
from contract_review.domain.review.runner import ReviewRunner
from contract_review.domain.review.workflow import build_review_graph
from contract_review.infra.callback import HttpCallbackNotifier
from contract_review.infra.checkpoint import postgres_checkpointer
from contract_review.infra.docx_content import read_paragraphs
from contract_review.infra.llm import GatewayLLM, prompt_registry
from contract_review.infra.mcp_law_client import McpLawClient
from contract_review.infra.mineru_client import make_parser
from contract_review.infra.queue_celery import RUN_REVIEW_TASK
from contract_review.infra.repo_sqlalchemy import SqlReviewStore, SqlTaskStateStore
from contract_review.main import make_storage
from contract_review.settings import Settings
from contract_review.workers.celery_app import app


async def run_review_async(
    task_id: str,
    settings: Settings,
    *,
    storage: Storage | None = None,
    gateway: Gateway | None = None,
    law: LawTools | None = None,
    parser: Parser | None = None,
    notifier: CallbackNotifier | None = None,
) -> str:
    """在新事件循环中执行一个任务（每次独立 engine 与检查点连接，避免跨事件循环复用）。

    关键字参数供集成测试注入（FakeLLM、fake MCP 等），缺省按 Settings 创建。
    """
    engine = create_engine(settings.database_url, poolclass=NullPool)
    try:
        factory = create_session_factory(engine)
        deps = ReviewDeps(
            store=SqlReviewStore(factory),
            files=storage or make_storage(settings),
            parser=parser
            or make_parser(settings.mineru_mode, settings.mineru_url, settings.mineru_timeout_s),
            read_paragraphs=read_paragraphs,
            llm=GatewayLLM(gateway or Gateway(settings)),
            prompts=prompt_registry(),
            law=law or McpLawClient.from_settings(settings),
            prompt_versions=settings.prompt_versions,
            agent_max_steps=settings.agent_max_steps,
            agent_max_items=settings.agent_max_items,
        )
        async with postgres_checkpointer(settings.database_url) as saver:
            graph = build_review_graph(ReviewNodes(deps).as_dict(), checkpointer=saver)
            callbacks = notifier or HttpCallbackNotifier(
                settings.callback_secret.get_secret_value()
            )
            runner = ReviewRunner(SqlTaskStateStore(factory), graph, callbacks)
            return await runner.run(UUID(task_id))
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
