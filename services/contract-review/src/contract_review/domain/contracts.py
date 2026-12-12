"""合同上传用例：校验 → 去重 → 写对象存储 → 入库 → 审计。"""

from __future__ import annotations

import hashlib
from pathlib import PurePath
from uuid import UUID

from adp_core.errors import NOT_FOUND, AppError
from adp_core.ids import uuid7
from adp_core.logging import get_logger

from contract_review.domain.files import CONTENT_TYPES, inspect_upload
from contract_review.domain.models import Actor, AuditEvent, Contract, Stance
from contract_review.domain.ports import (
    AuditLog,
    ContractRepo,
    DuplicateContractError,
    FileStore,
    UnitOfWork,
)

_log = get_logger(__name__)
_TITLE_MAX = 200


def contract_file_key(tenant_id: UUID, contract_id: UUID, file_type: str) -> str:
    """对象键：``{tenant}/contracts/{id}/original.{ext}``（数据模型 §4）。"""
    return f"{tenant_id}/contracts/{contract_id}/original.{file_type}"


def _title(title: str | None, filename: str) -> str:
    raw = (title or "").strip() or PurePath(filename or "").stem.strip() or "未命名合同"
    return raw[:_TITLE_MAX]


class ContractService:
    """合同用例。"""

    def __init__(
        self,
        repo: ContractRepo,
        files: FileStore,
        audit: AuditLog,
        uow: UnitOfWork,
        *,
        max_bytes: int,
        max_pages: int,
    ) -> None:
        """依赖由 api/deps.py 装配。"""
        self.repo = repo
        self.files = files
        self.audit = audit
        self.uow = uow
        self.max_bytes = max_bytes
        self.max_pages = max_pages

    async def upload(
        self,
        actor: Actor,
        filename: str,
        data: bytes,
        *,
        title: str | None = None,
        contract_type: str | None = None,
        stance: Stance = "neutral",
    ) -> Contract:
        """上传合同；同租户同文件（sha256 相同）返回已有合同。"""
        info = inspect_upload(filename, data, max_bytes=self.max_bytes, max_pages=self.max_pages)
        sha256 = hashlib.sha256(data).hexdigest()
        existing = await self.repo.find_by_sha256(actor.tenant_id, sha256)
        if existing is not None:
            await self._audit(actor, "upload_contract_reused", existing.id)
            _log.info("contract_upload_reused", contract_id=str(existing.id))
            return existing

        contract_id = uuid7()
        key = contract_file_key(actor.tenant_id, contract_id, info.file_type)
        await self.files.put(key, data, CONTENT_TYPES[info.file_type])
        contract = Contract(
            id=contract_id,
            tenant_id=actor.tenant_id,
            title=_title(title, filename),
            file_key=key,
            file_type=info.file_type,
            file_sha256=sha256,
            uploaded_by=actor.user_id,
            stance=stance,
            contract_type=contract_type,
            page_count=info.page_count,
        )
        try:
            saved = await self.repo.add(contract)
        except DuplicateContractError:
            # 并发上传同一文件：另一请求已入库，删除本次写入的对象并返回已有合同
            await self.uow.rollback()
            await self.files.delete(key)
            winner = await self.repo.find_by_sha256(actor.tenant_id, sha256)
            if winner is None:  # pragma: no cover - 唯一约束冲突后必然存在
                raise
            await self._audit(actor, "upload_contract_reused", winner.id)
            return winner
        except Exception:
            await self.uow.rollback()
            await self.files.delete(key)
            raise
        await self._audit(actor, "upload_contract", saved.id)
        _log.info(
            "contract_uploaded",
            contract_id=str(saved.id),
            file_type=info.file_type,
            size=len(data),
            page_count=info.page_count,
        )
        return saved

    async def list(
        self, actor: Actor, *, page: int = 1, page_size: int = 20, keyword: str | None = None
    ) -> tuple[list[Contract], int]:
        """本租户合同列表。"""
        return await self.repo.list(
            actor.tenant_id, page=page, page_size=page_size, keyword=(keyword or "").strip() or None
        )

    async def get(self, actor: Actor, contract_id: UUID) -> Contract:
        """合同详情；跨租户或不存在 404。写审计 ``view_contract``。"""
        contract = await self.repo.get(actor.tenant_id, contract_id)
        if contract is None:
            raise AppError(NOT_FOUND, "合同不存在")
        await self._audit(actor, "view_contract", contract_id)
        return contract

    async def _audit(self, actor: Actor, action: str, target_id: UUID) -> None:
        await self.audit.record(
            AuditEvent(
                tenant_id=actor.tenant_id,
                action=action,
                user_id=actor.user_id,
                target_id=target_id,
                ip=actor.ip,
            )
        )
        await self.uow.commit()
