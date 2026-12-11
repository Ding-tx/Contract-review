"""CR-02：迁移建出全部业务表、与 ORM 无差异、可回退到 base（adp_test 库）。"""

import asyncio
from typing import Any

import pytest
from adp_core.testing import make_test_engine, test_settings
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from contract_review import migrate
from contract_review.infra.orm import SCHEMA, Base
from sqlalchemy import text
from sqlalchemy.engine import Connection

pytestmark = pytest.mark.integration

TABLES = {
    "contracts",
    "review_tasks",
    "findings",
    "finding_feedback",
    "review_artifacts",
    "checklists",
    "checklist_items",
    "standard_clauses",
    "audit_logs",
}


def _include_name(name: str | None, type_: str, _: object) -> bool:
    if type_ == "schema":
        return name == SCHEMA
    return not (type_ == "table" and name == "alembic_version")


def _diff(conn: Connection) -> list[Any]:
    ctx = MigrationContext.configure(
        conn,
        opts={
            "include_schemas": True,
            "include_name": _include_name,
            "compare_type": True,
        },
    )
    return list(compare_metadata(ctx, Base.metadata))


async def _tables() -> set[str]:
    engine = make_test_engine()
    try:
        async with engine.connect() as conn:
            rows = await conn.execute(
                text("SELECT table_name FROM information_schema.tables WHERE table_schema = :s"),
                {"s": SCHEMA},
            )
            return {r[0] for r in rows}
    finally:
        await engine.dispose()


async def test_upgrade_creates_all_tables_matching_orm_and_downgrades() -> None:
    url = test_settings().test_database_url
    await asyncio.to_thread(migrate.downgrade, url, "base")
    await asyncio.to_thread(migrate.upgrade, url, "head")
    assert TABLES <= await _tables()

    engine = make_test_engine()
    try:
        async with engine.connect() as conn:
            diff = await conn.run_sync(_diff)
    finally:
        await engine.dispose()
    assert diff == []  # ORM 与迁移一致，没有漏写的迁移

    await asyncio.to_thread(migrate.downgrade, url, "base")
    assert not (TABLES & await _tables())
    await asyncio.to_thread(migrate.upgrade, url, "head")  # 可再次升级
    assert TABLES <= await _tables()
