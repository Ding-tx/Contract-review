"""API 入口：``uvicorn contract_review.main:create_app --factory``。"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager

from adp_core.auth import install_auth
from adp_core.db import create_engine, create_session_factory, db_readiness_check
from adp_core.fastapi import ReadinessCheck, create_base_app
from adp_core.logging import configure_logging
from adp_core.redis import redis_readiness_check
from adp_core.storage import S3Storage, Storage, storage_readiness_check
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine

from contract_review import __doc__ as _doc
from contract_review import errors as _errors  # noqa: F401  注册 3xxxx 错误码
from contract_review.api import (
    routes_checklists,
    routes_contracts,
    routes_feedback,
    routes_reviews,
)
from contract_review.api.deps import Container, get_user_store
from contract_review.domain.ports import TaskQueue
from contract_review.infra.queue_celery import CeleryTaskQueue, make_celery
from contract_review.settings import Settings

VERSION = "0.1.0"


def make_storage(settings: Settings) -> S3Storage:
    """按配置创建 MinIO / S3 存储。"""
    return S3Storage(
        endpoint=settings.s3_endpoint,
        access_key=settings.s3_access_key,
        secret_key=settings.s3_secret_key.get_secret_value(),
        bucket=settings.s3_bucket,
    )


def default_readiness_checks(
    settings: Settings, engine: AsyncEngine, storage: Storage
) -> list[ReadinessCheck]:
    """/readyz 检查 PostgreSQL、Redis、MinIO（部署规范 §4）。"""
    checks = [db_readiness_check(engine), redis_readiness_check(settings.redis_url)]
    if isinstance(storage, S3Storage):
        checks.append(storage_readiness_check(storage))
    return checks


def create_app(
    settings: Settings | None = None,
    *,
    engine: AsyncEngine | None = None,
    storage: Storage | None = None,
    readiness_checks: Sequence[ReadinessCheck] | None = None,
    queue: TaskQueue | None = None,
) -> FastAPI:
    """创建 API 应用；参数供测试注入，生产全部取默认值（不在创建时连接任何依赖）。"""
    settings = settings or Settings()
    configure_logging(settings.service, settings.log_level)
    engine = engine or create_engine(settings.database_url)
    storage = storage if storage is not None else make_storage(settings)
    checks = (
        list(readiness_checks)
        if readiness_checks is not None
        else default_readiness_checks(settings, engine, storage)
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        await engine.dispose()

    app = create_base_app(
        title="contract-review API",
        version=VERSION,
        readiness_checks=checks,
        description=_doc,
        lifespan=lifespan,
    )
    app.state.container = Container(
        settings=settings,
        engine=engine,
        session_factory=create_session_factory(engine),
        storage=storage,
        queue=queue or CeleryTaskQueue(make_celery(settings)),
    )
    install_auth(app, settings, get_user_store)
    for module in (routes_contracts, routes_reviews, routes_feedback, routes_checklists):
        app.include_router(module.router)
    return app
