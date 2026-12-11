"""ORM 模型（schema ``contract_review``，目标结构见 docs/design/数据模型.md §2）。

表结构只通过 Alembic 迁移变更（migrations/versions/），修改本文件后需新增迁移。
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from adp_core.db import schema_metadata
from adp_core.ids import uuid7
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, CHAR, INET, JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

SCHEMA = "contract_review"

FILE_TYPES = ("docx", "pdf")
STANCES = ("party_a", "party_b", "neutral")
TASK_STATUSES = (
    "pending",
    "parsing",
    "reviewing",
    "exporting",
    "succeeded",
    "failed",
    "cancelled",
)
FINDING_SOURCES = ("rule", "checklist", "agent")
VERDICTS = ("risk", "missing", "ok", "na")
RISK_LEVELS = ("high", "medium", "low")
CITATION_STATUSES = ("verified", "fuzzy_fixed", "law_unverified")
FEEDBACK_ACTIONS = ("accept", "reject", "edit")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Base(DeclarativeBase):
    """contract_review schema 的 DeclarativeBase。"""

    metadata = schema_metadata(SCHEMA)


def _pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)


def _tenant() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), nullable=False)


def _created_at() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class Contract(Base):
    """上传的合同（同租户同文件复用，见 tenant_id + file_sha256 唯一索引）。"""

    __tablename__ = "contracts"
    __table_args__ = (
        CheckConstraint(_in("file_type", FILE_TYPES), name="file_type"),
        CheckConstraint(_in("stance", STANCES), name="stance"),
        Index("uq_contracts_tenant_sha256", "tenant_id", "file_sha256", unique=True),
    )

    id: Mapped[uuid.UUID] = _pk()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    title: Mapped[str] = mapped_column(Text, nullable=False)
    file_key: Mapped[str] = mapped_column(Text, nullable=False)
    file_type: Mapped[str] = mapped_column(Text, nullable=False)
    file_sha256: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    page_count: Mapped[int | None] = mapped_column(Integer)
    contract_type: Mapped[str | None] = mapped_column(Text)
    stance: Mapped[str] = mapped_column(Text, nullable=False, server_default="neutral")
    uploaded_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ReviewTask(Base):
    """审查任务；状态以本表为准（Celery 不存结果）。"""

    __tablename__ = "review_tasks"
    __table_args__ = (
        CheckConstraint(_in("status", TASK_STATUSES), name="status"),
        Index(
            "ix_review_tasks_tenant_status_created",
            "tenant_id",
            "status",
            text("created_at DESC"),
        ),
    )

    id: Mapped[uuid.UUID] = _pk()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    contract_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contracts.id"), nullable=False
    )
    status: Mapped[str] = mapped_column(Text, nullable=False)
    progress: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    checklist_version: Mapped[str | None] = mapped_column(Text)
    prompt_versions: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    model_map: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    parsed_ref: Mapped[str | None] = mapped_column(Text)
    segment_quality: Mapped[str | None] = mapped_column(Text)
    stats: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    error_code: Mapped[int | None] = mapped_column(Integer)
    error_message: Mapped[str | None] = mapped_column(Text)
    callback_url: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = _created_at()
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Finding(Base):
    """审查意见。"""

    __tablename__ = "findings"
    __table_args__ = (
        CheckConstraint(_in("source", FINDING_SOURCES), name="source"),
        CheckConstraint(_in("verdict", VERDICTS), name="verdict"),
        CheckConstraint(_in("risk_level", RISK_LEVELS), name="risk_level"),
        CheckConstraint(_in("citation_status", CITATION_STATUSES), name="citation_status"),
        Index("ix_findings_task_sort", "task_id", "sort_order"),
    )

    id: Mapped[uuid.UUID] = _pk()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    task_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("review_tasks.id", ondelete="CASCADE"), nullable=False
    )
    source: Mapped[str] = mapped_column(Text, nullable=False)
    checklist_item_id: Mapped[str | None] = mapped_column(Text)
    verdict: Mapped[str] = mapped_column(Text, nullable=False)
    risk_level: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    clause_ids: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{}'")
    )
    quote: Mapped[str | None] = mapped_column(Text)
    locator: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    suggestion: Mapped[str | None] = mapped_column(Text)
    law_refs: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    citation_status: Mapped[str] = mapped_column(Text, nullable=False, server_default="verified")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = _created_at()


class FindingFeedback(Base):
    """用户对意见的反馈（采纳 / 驳回 / 修改）。"""

    __tablename__ = "finding_feedback"
    __table_args__ = (CheckConstraint(_in("action", FEEDBACK_ACTIONS), name="action"),)

    id: Mapped[uuid.UUID] = _pk()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    finding_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("findings.id", ondelete="CASCADE"), nullable=False
    )
    action: Mapped[str] = mapped_column(Text, nullable=False)
    edited_text: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(Text)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = _created_at()


class ReviewArtifact(Base):
    """导出产物（批注版 docx、汇总 JSON）的对象键。"""

    __tablename__ = "review_artifacts"

    task_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("review_tasks.id", ondelete="CASCADE"),
        primary_key=True,
    )
    tenant_id: Mapped[uuid.UUID] = _tenant()
    annotated_docx_key: Mapped[str] = mapped_column(Text, nullable=False)
    summary_json_key: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = _created_at()


class Checklist(Base):
    """审查清单（按合同类型 + 版本）。"""

    __tablename__ = "checklists"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "contract_type", "version", name="uq_checklists_tenant_type_version"
        ),
    )

    id: Mapped[uuid.UUID] = _pk()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    contract_type: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    source_yaml: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = _created_at()


class ChecklistItem(Base):
    """清单项（如 PUR-007）。"""

    __tablename__ = "checklist_items"
    __table_args__ = (
        UniqueConstraint("checklist_id", "item_code", name="uq_checklist_items_checklist_code"),
    )

    id: Mapped[uuid.UUID] = _pk()
    checklist_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("checklists.id", ondelete="CASCADE"), nullable=False
    )
    item_code: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    locate_hints: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{}'")
    )
    stance_sensitive: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    critical: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    needs_law: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    risk_rules: Mapped[str | None] = mapped_column(Text)


class StandardClause(Base):
    """标准条款模板。"""

    __tablename__ = "standard_clauses"

    id: Mapped[uuid.UUID] = _pk()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    item_code: Mapped[str] = mapped_column(Text, nullable=False)
    contract_type: Mapped[str] = mapped_column(Text, nullable=False)
    clause_text: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[str | None] = mapped_column(Text)


class AuditLog(Base):
    """审计日志：谁在何时对哪份合同做了什么（PRD 安全要求）。"""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    tenant_id: Mapped[uuid.UUID] = _tenant()
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    action: Mapped[str] = mapped_column(Text, nullable=False)
    target_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    ip: Mapped[str | None] = mapped_column(INET)
    created_at: Mapped[datetime] = _created_at()
