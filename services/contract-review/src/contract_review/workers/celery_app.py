"""Celery worker 入口：``celery -A contract_review.workers.celery_app worker``。"""

from __future__ import annotations

from typing import Any

from adp_core.logging import configure_logging
from celery.signals import setup_logging

from contract_review import errors as _errors  # noqa: F401  注册 3xxxx 错误码
from contract_review.infra.queue_celery import make_celery
from contract_review.settings import Settings

_settings = Settings()
app = make_celery(_settings)


@setup_logging.connect  # type: ignore[untyped-decorator]  # celery 无类型标注
def _configure_logging(**_: Any) -> None:
    """用 adp_core 的 JSON 日志替换 Celery 默认日志配置。"""
    configure_logging(_settings.service, _settings.log_level)
