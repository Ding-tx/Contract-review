"""依赖装配：从 ``app.state.container`` 取出 engine、session、存储等（api → domain ← infra）。"""

# 不使用 from __future__ import annotations：FastAPI 需要在运行时解析 Depends 注解。

import ipaddress
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from adp_core.auth import Principal, SqlUserStore
from adp_core.storage import Storage
from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from contract_review.domain.checklists import ChecklistService
from contract_review.domain.contracts import ContractService
from contract_review.domain.models import Actor
from contract_review.domain.ports import TaskQueue
from contract_review.domain.results import ResultService
from contract_review.domain.reviews import ReviewService
from contract_review.infra.repo_checklists import SqlChecklistRepo
from contract_review.infra.repo_sqlalchemy import (
    SqlAuditLog,
    SqlContractRepo,
    SqlResultRepo,
    SqlTaskRepo,
)
from contract_review.settings import Settings


@dataclass
class Container:
    """进程级单例资源，``create_app`` 创建后放在 ``app.state.container``。"""

    settings: Settings
    engine: AsyncEngine
    session_factory: async_sessionmaker[AsyncSession]
    storage: Storage
    queue: TaskQueue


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


def get_contract_service(
    session: SessionDep, storage: StorageDep, settings: SettingsDep
) -> ContractService:
    """合同用例（SQLAlchemy repo + 对象存储）。"""
    return ContractService(
        SqlContractRepo(session),
        storage,
        SqlAuditLog(session),
        session,
        max_bytes=settings.max_file_mb * (1 << 20),
        max_pages=settings.max_pages,
    )


ContractServiceDep = Annotated[ContractService, Depends(get_contract_service)]


def get_review_service(container: ContainerDep, session: SessionDep) -> ReviewService:
    """审查任务用例。"""
    return ReviewService(
        SqlContractRepo(session),
        SqlTaskRepo(session),
        container.queue,
        SqlAuditLog(session),
        session,
    )


ReviewServiceDep = Annotated[ReviewService, Depends(get_review_service)]


def get_result_service(session: SessionDep, storage: StorageDep) -> ResultService:
    """审查结果用例。"""
    return ResultService(
        SqlTaskRepo(session), SqlResultRepo(session), storage, SqlAuditLog(session), session
    )


ResultServiceDep = Annotated[ResultService, Depends(get_result_service)]


def get_checklist_service(session: SessionDep) -> ChecklistService:
    """审查清单用例。"""
    return ChecklistService(SqlChecklistRepo(session), SqlAuditLog(session), session)


ChecklistServiceDep = Annotated[ChecklistService, Depends(get_checklist_service)]


def actor_of(principal: Principal, request: Request) -> Actor:
    """JWT 调用方 → 领域 Actor；IP 不合法（如测试客户端）时记为空。"""
    host = request.client.host if request.client else None
    try:
        ip = str(ipaddress.ip_address(host)) if host else None
    except ValueError:
        ip = None
    return Actor(user_id=UUID(principal.sub), tenant_id=UUID(principal.tenant_id), ip=ip)
