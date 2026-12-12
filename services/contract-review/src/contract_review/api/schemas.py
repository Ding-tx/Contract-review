"""请求 / 响应 schema（与 contracts/contract-review/openapi.yaml 一一对应）。"""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, HttpUrl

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
Stance = Literal["party_a", "party_b", "neutral"]
TaskStatus = Literal[
    "pending", "parsing", "reviewing", "exporting", "succeeded", "failed", "cancelled"
]
RiskLevel = Literal["high", "medium", "low"]
FeedbackAction = Literal["accept", "reject", "edit"]


class ContractOut(BaseModel):
    """合同（契约 Contract）。"""

    id: str
    title: str
    file_type: Literal["docx", "pdf"]
    page_count: int | None = None
    contract_type: ContractType | None = None
    stance: str
    latest_task_id: str | None = None
    created_at: datetime


class ChecklistOut(BaseModel):
    """审查清单（契约 Checklist）。"""

    id: str
    contract_type: ContractType
    version: str
    is_active: bool
    item_count: int
    created_at: datetime | None = None


class ChecklistList(BaseModel):
    """清单列表。"""

    items: list[ChecklistOut]


class ContractPage(BaseModel):
    """合同分页。"""

    items: list[ContractOut]
    total: int


class BlockOut(BaseModel):
    """原文文本块（契约 Block）。"""

    block_id: str
    type: Literal["title", "paragraph", "table", "list_item", "header", "footer", "signature"]
    text: str
    page: int


class ClauseOut(BaseModel):
    """条款树节点（契约 Clause，不含正文，正文由 block_ids 指向 blocks）。"""

    clause_id: str
    number: str
    title: str | None = None
    level: int
    block_ids: list[str]
    children: list[ClauseOut]


class DocumentOut(BaseModel):
    """审查用原文（契约 Document）。"""

    blocks: list[BlockOut]
    clauses: list[ClauseOut]


class TaskStats(BaseModel):
    """任务统计。"""

    findings: int | None = None
    high: int | None = None
    medium: int | None = None
    low: int | None = None
    citation_dropped: int | None = None
    duration_ms: int | None = None


class ReviewTaskOut(BaseModel):
    """审查任务（契约 ReviewTask）。"""

    id: str
    contract_id: str
    status: TaskStatus
    progress: int = Field(ge=0, le=100)
    stats: TaskStats = Field(default_factory=TaskStats)
    error_code: int | None = None
    error_message: str | None = None
    created_at: datetime | None = None
    finished_at: datetime | None = None


class CreateReviewRequest(BaseModel):
    """创建审查任务。"""

    contract_id: UUID = Field(description="合同 ID")
    checklist_version: str | None = Field(None, description="不填用当前激活版本")
    callback_url: HttpUrl | None = None


class LawRefOut(BaseModel):
    """法规引用。"""

    law_id: str
    article_no: str
    title: str
    validity: str


class FindingOut(BaseModel):
    """审查意见（契约 Finding）。"""

    id: str
    source: Literal["rule", "checklist", "agent"]
    checklist_item_id: str | None = None
    verdict: Literal["risk", "missing", "ok", "na"]
    risk_level: RiskLevel | None = None
    title: str
    clause_ids: list[str]
    quote: str | None = None
    locator: dict[str, object] | None = None
    reason: str
    suggestion: str | None = None
    law_refs: list[LawRefOut] = Field(default_factory=list)
    citation_status: Literal["verified", "fuzzy_fixed", "law_unverified"]
    feedback: FeedbackAction | None = None


class FeedbackRequest(BaseModel):
    """对意见反馈。"""

    action: FeedbackAction
    edited_text: str | None = Field(None, max_length=5000)
    reason: str | None = Field(None, max_length=500)
