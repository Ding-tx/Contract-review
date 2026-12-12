"""领域实体（纯数据，不依赖框架）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

FileType = Literal["docx", "pdf"]
Stance = Literal["party_a", "party_b", "neutral"]
ContractType = Literal[
    "purchase",
    "sales",
    "tech_service",
    "lease",
    "labor_outsourcing",
    "nda",
    "loan_guarantee",
    "other",
]
TaskStatus = Literal[
    "pending", "parsing", "reviewing", "exporting", "succeeded", "failed", "cancelled"
]
TERMINAL_STATUSES: frozenset[str] = frozenset({"succeeded", "failed", "cancelled"})


@dataclass(frozen=True)
class Actor:
    """当前操作人（来自 JWT）。"""

    user_id: UUID
    tenant_id: UUID
    ip: str | None = None


@dataclass
class Contract:
    """合同。"""

    id: UUID
    tenant_id: UUID
    title: str
    file_key: str
    file_type: FileType
    file_sha256: str
    uploaded_by: UUID
    stance: Stance = "neutral"
    contract_type: str | None = None
    page_count: int | None = None
    created_at: datetime | None = None
    latest_task_id: UUID | None = None


@dataclass
class ReviewTask:
    """审查任务。"""

    id: UUID
    tenant_id: UUID
    contract_id: UUID
    created_by: UUID
    status: TaskStatus = "pending"
    progress: int = 0
    checklist_version: str | None = None
    callback_url: str | None = None
    stats: dict[str, Any] = field(default_factory=dict)
    error_code: int | None = None
    error_message: str | None = None
    created_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    parsed_ref: str | None = None


@dataclass(frozen=True)
class AuditEvent:
    """审计事件（不含合同内容）。"""

    tenant_id: UUID
    action: str
    user_id: UUID | None = None
    target_id: UUID | None = None
    ip: str | None = None
