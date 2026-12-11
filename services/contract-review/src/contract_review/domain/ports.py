"""domain 依赖的外部能力（Protocol），由 infra 实现、api/deps.py 装配。"""

from __future__ import annotations

from typing import Protocol
from uuid import UUID

from contract_review.domain.models import AuditEvent, Contract, ReviewTask


class FileStore(Protocol):
    """对象存储（adp_core.storage.Storage 满足此接口）。"""

    async def put(
        self, key: str, data: bytes, content_type: str = "application/octet-stream"
    ) -> None:
        """写入对象。"""
        ...

    async def delete(self, key: str) -> None:
        """删除对象。"""
        ...


class DuplicateContractError(Exception):
    """同租户同 sha256 的合同已存在（并发上传时由唯一约束触发）。"""


class ContractRepo(Protocol):
    """合同持久化。"""

    async def get(self, tenant_id: UUID, contract_id: UUID) -> Contract | None:
        """按 ID 查询（限定租户）。"""
        ...

    async def find_by_sha256(self, tenant_id: UUID, sha256: str) -> Contract | None:
        """按文件哈希查询。"""
        ...

    async def add(self, contract: Contract) -> Contract:
        """新增；唯一约束冲突抛 ``DuplicateContractError``。返回含数据库默认值的实体。"""
        ...


class TaskRepo(Protocol):
    """审查任务持久化。"""

    async def add(self, task: ReviewTask) -> ReviewTask:
        """新增任务。"""
        ...

    async def get(self, tenant_id: UUID, task_id: UUID) -> ReviewTask | None:
        """按 ID 查询（限定租户）。"""
        ...


class AuditLog(Protocol):
    """审计日志。"""

    async def record(self, event: AuditEvent) -> None:
        """写入一条审计记录。"""
        ...


class UnitOfWork(Protocol):
    """事务边界。"""

    async def commit(self) -> None:
        """提交。"""
        ...

    async def rollback(self) -> None:
        """回滚。"""
        ...
