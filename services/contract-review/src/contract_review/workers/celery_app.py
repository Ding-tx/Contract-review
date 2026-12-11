"""Celery 应用：``celery -A contract_review.workers.celery_app worker``（broker 为 Redis）。

任务状态以 PostgreSQL 为准（docs/01-架构总览.md §5），因此不配置 result backend。
"""

from __future__ import annotations

from typing import Any

from adp_core.logging import configure_logging
from celery import Celery
from celery.signals import setup_logging

from contract_review.settings import Settings


def make_celery(settings: Settings) -> Celery:
    """按配置创建 Celery 应用。"""
    celery = Celery("contract_review", broker=settings.redis_url)
    celery.conf.update(
        task_serializer="json",
        accept_content=["json"],
        task_ignore_result=True,
        task_acks_late=True,  # worker 崩溃时任务重新投递；workflow 靠检查点续跑
        task_reject_on_worker_lost=True,
        worker_prefetch_multiplier=1,
        broker_connection_retry_on_startup=True,
        timezone="UTC",
    )
    return celery


_settings = Settings()
app = make_celery(_settings)


@setup_logging.connect  # type: ignore[untyped-decorator]  # celery 无类型标注
def _configure_logging(**_: Any) -> None:
    """用 adp_core 的 JSON 日志替换 Celery 默认日志配置。"""
    configure_logging(_settings.service, _settings.log_level)
