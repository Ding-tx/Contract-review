"""审查清单：YAML 校验、导入与激活（技术设计 §3.4，数据模型 checklists / checklist_items）。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

import yaml
from adp_core.errors import AppError
from adp_core.ids import uuid7
from adp_core.logging import get_logger
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from contract_review.domain.models import Actor, AuditEvent, ContractType
from contract_review.domain.ports import AuditLog, ChecklistRepo, UnitOfWork
from contract_review.errors import CHECKLIST_INVALID

_log = get_logger(__name__)
MAX_YAML_BYTES = 1 << 20
MAX_REPORTED = 5
MAX_ITEMS = 200
_ITEM_ID = re.compile(r"^[A-Z]{2,6}-\d{3}[A-Z]?$")


class ChecklistItemSpec(BaseModel):
    """清单项（YAML ``items[]``）。"""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: str
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1, max_length=1000)
    locate_hints: list[str] = Field(min_length=1)
    stance_sensitive: bool = False
    critical: bool = False
    needs_law: bool = False
    risk_rules: str | None = None

    @field_validator("id")
    @classmethod
    def _check_id(cls, v: str) -> str:
        if not _ITEM_ID.match(v):
            raise ValueError("清单项 id 格式应为 大写字母前缀-三位数字，如 PUR-007")
        return v

    @field_validator("locate_hints")
    @classmethod
    def _check_hints(cls, v: list[str]) -> list[str]:
        hints = [h.strip() for h in v if h and h.strip()]
        if not hints:
            raise ValueError("locate_hints 至少需要一个非空关键词")
        return hints


class ChecklistSpec(BaseModel):
    """一份清单（YAML 顶层）。"""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    contract_type: ContractType
    version: str = Field(min_length=1, max_length=40)
    items: list[ChecklistItemSpec] = Field(min_length=1, max_length=MAX_ITEMS)

    @field_validator("items")
    @classmethod
    def _unique_ids(cls, v: list[ChecklistItemSpec]) -> list[ChecklistItemSpec]:
        seen: set[str] = set()
        dup = [i.id for i in v if i.id in seen or seen.add(i.id)]  # type: ignore[func-returns-value]
        if dup:
            raise ValueError(f"清单项 id 重复：{', '.join(sorted(set(dup)))}")
        return v

    def item(self, item_id: str) -> ChecklistItemSpec | None:
        """按 ID 取清单项。"""
        return next((i for i in self.items if i.id == item_id), None)


def _errors(exc: ValidationError) -> list[str]:
    out = []
    for err in exc.errors(include_url=False, include_input=False):
        loc = ".".join(str(p) for p in err["loc"])
        msg = "缺少必填字段" if err["type"] == "missing" else err["msg"]
        out.append(f"{loc}：{msg}")
    return out


def parse_checklist(text: str | bytes) -> ChecklistSpec:
    """解析并校验清单 YAML；任何错误抛 30007，message 列出前 5 处问题（错误包络 data 为 null）。"""
    if len(text) > MAX_YAML_BYTES:
        raise AppError(CHECKLIST_INVALID, "清单文件超过 1MB")
    try:
        # 拒绝锚点 / 别名：别名可让很小的文件展开成指数级结构（校验时耗尽 CPU 与内存）
        if any(isinstance(e, yaml.AliasEvent) for e in yaml.parse(text, Loader=yaml.SafeLoader)):
            raise AppError(CHECKLIST_INVALID, "清单不支持 YAML 锚点与别名（& / *）")
        raw = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f"第 {mark.line + 1} 行" if mark is not None else ""
        raise AppError(CHECKLIST_INVALID, f"YAML 语法错误{where}") from None
    if not isinstance(raw, dict):
        raise AppError(CHECKLIST_INVALID, "清单顶层必须是映射（contract_type / version / items）")
    try:
        return ChecklistSpec.model_validate(raw)
    except ValidationError as exc:
        errors = _errors(exc)
        more = f"（共 {len(errors)} 处）" if len(errors) > MAX_REPORTED else ""
        message = "清单校验失败：" + "；".join(errors[:MAX_REPORTED]) + more
        raise AppError(CHECKLIST_INVALID, message) from None


@dataclass
class Checklist:
    """已入库的清单。"""

    id: UUID
    tenant_id: UUID
    contract_type: str
    version: str
    is_active: bool
    spec: ChecklistSpec
    created_at: datetime | None = None


class ChecklistService:
    """清单导入、列表、取激活版本。"""

    def __init__(self, repo: ChecklistRepo, audit: AuditLog, uow: UnitOfWork) -> None:
        """依赖由 api/deps.py 装配。"""
        self.repo = repo
        self.audit = audit
        self.uow = uow

    async def import_yaml(self, actor: Actor, data: bytes, *, activate: bool) -> Checklist:
        """导入清单；同租户同类型同版本已存在时覆盖其内容（幂等）。

        ``activate`` 时设为该类型唯一的激活版本。
        """
        spec = parse_checklist(data)
        source = data.decode("utf-8", errors="replace")
        checklist = Checklist(
            id=uuid7(),
            tenant_id=actor.tenant_id,
            contract_type=spec.contract_type,
            version=spec.version,
            is_active=False,
            spec=spec,
        )
        saved = await self.repo.upsert(checklist, source)
        if activate:
            await self.repo.activate(actor.tenant_id, saved.contract_type, saved.id)
            saved.is_active = True
        await self.audit.record(
            AuditEvent(
                tenant_id=actor.tenant_id,
                action="import_checklist",
                user_id=actor.user_id,
                target_id=saved.id,
                ip=actor.ip,
            )
        )
        await self.uow.commit()
        _log.info(
            "checklist_imported",
            checklist_id=str(saved.id),
            contract_type=spec.contract_type,
            version=spec.version,
            items=len(spec.items),
            activate=activate,
        )
        return saved

    async def list(self, tenant_id: UUID) -> list[Checklist]:
        """租户的全部清单（按类型、创建时间）。"""
        return await self.repo.list(tenant_id)

    async def active(self, tenant_id: UUID, contract_type: str) -> Checklist | None:
        """某合同类型当前激活的清单。"""
        return await self.repo.get_active(tenant_id, contract_type)
