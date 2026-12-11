"""contract_review 业务表（docs/design/数据模型.md §2）

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-11 07:48:01.862648
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "audit_logs",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=True),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("target_id", sa.UUID(), nullable=True),
        sa.Column("ip", postgresql.INET(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_logs")),
        schema="contract_review",
    )
    op.create_table(
        "checklists",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("contract_type", sa.Text(), nullable=False),
        sa.Column("version", sa.Text(), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("source_yaml", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_checklists")),
        sa.UniqueConstraint(
            "tenant_id", "contract_type", "version", name="uq_checklists_tenant_type_version"
        ),
        schema="contract_review",
    )
    op.create_table(
        "contracts",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("file_key", sa.Text(), nullable=False),
        sa.Column("file_type", sa.Text(), nullable=False),
        sa.Column("file_sha256", sa.CHAR(length=64), nullable=False),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column("contract_type", sa.Text(), nullable=True),
        sa.Column("stance", sa.Text(), server_default="neutral", nullable=False),
        sa.Column("uploaded_by", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("file_type IN ('docx', 'pdf')", name=op.f("ck_contracts_file_type")),
        sa.CheckConstraint(
            "stance IN ('party_a', 'party_b', 'neutral')", name=op.f("ck_contracts_stance")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_contracts")),
        schema="contract_review",
    )
    op.create_index(
        "uq_contracts_tenant_sha256",
        "contracts",
        ["tenant_id", "file_sha256"],
        unique=True,
        schema="contract_review",
    )
    op.create_table(
        "standard_clauses",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("item_code", sa.Text(), nullable=False),
        sa.Column("contract_type", sa.Text(), nullable=False),
        sa.Column("clause_text", sa.Text(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_standard_clauses")),
        schema="contract_review",
    )
    op.create_table(
        "checklist_items",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("checklist_id", sa.UUID(), nullable=False),
        sa.Column("item_code", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column(
            "locate_hints",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column(
            "stance_sensitive", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("critical", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("needs_law", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("risk_rules", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["checklist_id"],
            ["contract_review.checklists.id"],
            name=op.f("fk_checklist_items_checklist_id_checklists"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_checklist_items")),
        sa.UniqueConstraint("checklist_id", "item_code", name="uq_checklist_items_checklist_code"),
        schema="contract_review",
    )
    op.create_table(
        "review_tasks",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("contract_id", sa.UUID(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("progress", sa.SmallInteger(), server_default="0", nullable=False),
        sa.Column("checklist_version", sa.Text(), nullable=True),
        sa.Column(
            "prompt_versions",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "model_map",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("parsed_ref", sa.Text(), nullable=True),
        sa.Column("segment_quality", sa.Text(), nullable=True),
        sa.Column(
            "stats",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("error_code", sa.Integer(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("callback_url", sa.Text(), nullable=True),
        sa.Column("created_by", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'parsing', 'reviewing', 'exporting', "
            "'succeeded', 'failed', 'cancelled')",
            name=op.f("ck_review_tasks_status"),
        ),
        sa.ForeignKeyConstraint(
            ["contract_id"],
            ["contract_review.contracts.id"],
            name=op.f("fk_review_tasks_contract_id_contracts"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_review_tasks")),
        schema="contract_review",
    )
    op.create_index(
        "ix_review_tasks_tenant_status_created",
        "review_tasks",
        ["tenant_id", "status", sa.literal_column("created_at DESC")],
        unique=False,
        schema="contract_review",
    )
    op.create_table(
        "findings",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("task_id", sa.UUID(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("checklist_item_id", sa.Text(), nullable=True),
        sa.Column("verdict", sa.Text(), nullable=False),
        sa.Column("risk_level", sa.Text(), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column(
            "clause_ids",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column("quote", sa.Text(), nullable=True),
        sa.Column("locator", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("suggestion", sa.Text(), nullable=True),
        sa.Column(
            "law_refs",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("citation_status", sa.Text(), server_default="verified", nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "citation_status IN ('verified', 'fuzzy_fixed', 'law_unverified')",
            name=op.f("ck_findings_citation_status"),
        ),
        sa.CheckConstraint(
            "risk_level IN ('high', 'medium', 'low')", name=op.f("ck_findings_risk_level")
        ),
        sa.CheckConstraint(
            "source IN ('rule', 'checklist', 'agent')", name=op.f("ck_findings_source")
        ),
        sa.CheckConstraint(
            "verdict IN ('risk', 'missing', 'ok', 'na')", name=op.f("ck_findings_verdict")
        ),
        sa.ForeignKeyConstraint(
            ["task_id"],
            ["contract_review.review_tasks.id"],
            name=op.f("fk_findings_task_id_review_tasks"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_findings")),
        schema="contract_review",
    )
    op.create_index(
        "ix_findings_task_sort",
        "findings",
        ["task_id", "sort_order"],
        unique=False,
        schema="contract_review",
    )
    op.create_table(
        "review_artifacts",
        sa.Column("task_id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("annotated_docx_key", sa.Text(), nullable=False),
        sa.Column("summary_json_key", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["task_id"],
            ["contract_review.review_tasks.id"],
            name=op.f("fk_review_artifacts_task_id_review_tasks"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("task_id", name=op.f("pk_review_artifacts")),
        schema="contract_review",
    )
    op.create_table(
        "finding_feedback",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("finding_id", sa.UUID(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("edited_text", sa.Text(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "action IN ('accept', 'reject', 'edit')", name=op.f("ck_finding_feedback_action")
        ),
        sa.ForeignKeyConstraint(
            ["finding_id"],
            ["contract_review.findings.id"],
            name=op.f("fk_finding_feedback_finding_id_findings"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_finding_feedback")),
        schema="contract_review",
    )


def downgrade() -> None:
    op.drop_table("finding_feedback", schema="contract_review")
    op.drop_table("review_artifacts", schema="contract_review")
    op.drop_index("ix_findings_task_sort", table_name="findings", schema="contract_review")
    op.drop_table("findings", schema="contract_review")
    op.drop_index(
        "ix_review_tasks_tenant_status_created", table_name="review_tasks", schema="contract_review"
    )
    op.drop_table("review_tasks", schema="contract_review")
    op.drop_table("checklist_items", schema="contract_review")
    op.drop_table("standard_clauses", schema="contract_review")
    op.drop_index("uq_contracts_tenant_sha256", table_name="contracts", schema="contract_review")
    op.drop_table("contracts", schema="contract_review")
    op.drop_table("checklists", schema="contract_review")
    op.drop_table("audit_logs", schema="contract_review")
