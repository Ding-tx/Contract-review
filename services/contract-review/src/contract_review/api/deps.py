"""依赖装配：从 ``app.state.container`` 取出 engine、session、存储等（api → domain ← infra）。"""

# 不使用 from __future__ import annotations：FastAPI 需要在运行时解析 Depends 注解。

from collections.abc import AsyncGenerator
from dataclasses import dataclass
from typing import Annotated

from adp_core.auth import SqlUserStore
from adp_core.storage import Storage
from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from contract_review.settings import Settings


@dataclass
class Container:
    """进程级单例资源，``create_app`` 创建后放在 ``app.state.container``。"""

    settings: Settings
    engine: AsyncEngine
    session_factory: async_sessionmaker[AsyncSession]
    storage: Storage


def get_container(request: Request) -> Container:
    """当前应用的资源容器。"""
    container: Container = request.app.state.container
    return container


ContainerDep = Annotated[Container, Depends(get_container)]


def get_settings(container: ContainerDep) -> Settings:
    """服务配置。"""
    return container.settings


async def get_session(container: ContainerDep) -> AsyncGenerator[AsyncSession]:
    """每个请求一个 session，异常时回滚；提交由业务代码显式调用。"""
    async with container.session_factory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


def get_storage(container: ContainerDep) -> Storage:
    """对象存储。"""
    return container.storage


SessionDep = Annotated[AsyncSession, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
StorageDep = Annotated[Storage, Depends(get_storage)]


def get_user_store(session: SessionDep) -> SqlUserStore:
    """登录用的用户查询（auth.users）。"""
    return SqlUserStore(session)
