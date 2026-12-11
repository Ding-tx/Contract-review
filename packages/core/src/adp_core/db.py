"""异步数据库：engine、session 依赖、按 schema 的 DeclarativeBase 工厂。

参考 docs/03-部署规范.md §5。
"""

from __future__ import annotations

from collections.abc import AsyncGenerator, Callable
from typing import Any

from sqlalchemy import MetaData, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from adp_core.fastapi.app import ReadinessCheck

NAMING_CONVENTION: dict[str, str] = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}
"""约束命名规则，保证 Alembic 自动生成的迁移可稳定 downgrade。"""


def create_engine(url: str, **kwargs: Any) -> AsyncEngine:
    """创建异步 engine（默认 ``pool_pre_ping=True``）。"""
    kwargs.setdefault("pool_pre_ping", True)
    return create_async_engine(url, **kwargs)


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """创建 session 工厂（``expire_on_commit=False``，便于提交后继续读取对象）。"""
    return async_sessionmaker(engine, expire_on_commit=False)


def make_session_dependency(
    factory: async_sessionmaker[AsyncSession],
) -> Callable[[], AsyncGenerator[AsyncSession]]:
    """返回 FastAPI 依赖：每个请求一个 session，异常时回滚；提交由业务代码显式调用。"""

    async def get_session() -> AsyncGenerator[AsyncSession]:
        async with factory() as session:
            try:
                yield session
            except Exception:
                await session.rollback()
                raise

    return get_session


def schema_metadata(schema: str) -> MetaData:
    """为一个 schema 创建独立的 MetaData（带约束命名规则），用作该 schema 的 DeclarativeBase。

    用法（写成 class 语句，mypy 才能把它当作基类）::

        class Base(DeclarativeBase):
            metadata = schema_metadata("contract_review")
    """
    return MetaData(schema=schema, naming_convention=NAMING_CONVENTION)


def db_readiness_check(engine: AsyncEngine, name: str = "postgres") -> ReadinessCheck:
    """供 ``create_base_app`` 使用的数据库就绪检查（``SELECT 1``）。"""

    async def check() -> None:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))

    return ReadinessCheck(name=name, check=check)
