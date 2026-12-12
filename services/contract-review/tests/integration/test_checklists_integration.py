"""CR-12：清单入库、激活、幂等导入（需要 make up PROFILE=infra）。"""

import asyncio
import uuid
from collections.abc import Callable
from pathlib import Path

import pytest
from adp_core.db import create_session_factory
from adp_core.testing import make_test_engine, test_settings
from contract_review import migrate
from contract_review.domain.checklists import ChecklistService, parse_checklist
from contract_review.domain.models import Actor
from contract_review.infra.repo_checklists import SqlChecklistRepo
from contract_review.infra.repo_sqlalchemy import SqlAuditLog
from contract_review.seed import seed_checklists
from contract_review.settings import Settings
from sqlalchemy import text

pytestmark = pytest.mark.integration
SEED = Path(__file__).resolve().parents[4] / "deploy" / "seed" / "contract-review" / "checklists"
PURCHASE = (SEED / "purchase.yaml").read_bytes()
ITEM_COUNT_SQL = "SELECT count(*) FROM contract_review.checklist_items WHERE checklist_id = :id"


async def test_import_activate_and_reimport() -> None:
    url = test_settings().test_database_url
    await asyncio.to_thread(migrate.upgrade, url, "head")
    engine = make_test_engine()
    actor = Actor(user_id=uuid.uuid4(), tenant_id=uuid.uuid4())  # 每次新租户，互不影响
    v2 = PURCHASE.replace(b'version: "2025.06"', b'version: "2099.01"')
    try:
        async with create_session_factory(engine)() as session:
            service = ChecklistService(SqlChecklistRepo(session), SqlAuditLog(session), session)
            first = await service.import_yaml(actor, PURCHASE, activate=True)
            second = await service.import_yaml(actor, v2, activate=True)
            again = await service.import_yaml(actor, v2, activate=False)
            assert again.id == second.id
            assert again.is_active  # 重复导入不改变激活状态
            active = await service.active(actor.tenant_id, "purchase")
            assert active is not None and active.version == "2099.01"
            listed = await service.list(actor.tenant_id)
            assert {(c.version, c.is_active) for c in listed} == {
                ("2025.06", False),
                ("2099.01", True),
            }
            assert await service.active(actor.tenant_id, "lease") is None
        async with engine.connect() as conn:
            items = (
                await conn.execute(
                    text(ITEM_COUNT_SQL),
                    {"id": second.id},
                )
            ).scalar_one()
            audits = (
                await conn.execute(
                    text(
                        "SELECT count(*) FROM contract_review.audit_logs "
                        "WHERE tenant_id = :t AND action = 'import_checklist'"
                    ),
                    {"t": actor.tenant_id},
                )
            ).scalar_one()
        assert items == len(parse_checklist(v2).items)  # 重复导入不重复插入清单项
        assert audits == 3
        assert first.id != second.id
    finally:
        await engine.dispose()


async def test_seed_is_idempotent(make_settings: Callable[..., Settings]) -> None:
    url = test_settings().test_database_url
    await asyncio.to_thread(migrate.upgrade, url, "head")
    settings = make_settings(database_url=url, default_tenant_id=str(uuid.uuid4()))
    assert await seed_checklists(settings, SEED) == 8
    assert await seed_checklists(settings, SEED) == 8
    engine = make_test_engine()
    try:
        async with engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT contract_type, count(*), bool_and(is_active) "
                        "FROM contract_review.checklists WHERE tenant_id = :t "
                        "GROUP BY contract_type"
                    ),
                    {"t": settings.default_tenant_id},
                )
            ).all()
    finally:
        await engine.dispose()
    assert len(rows) == 8
    assert all(count == 1 and active for _, count, active in rows)
