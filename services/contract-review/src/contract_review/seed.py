"""种子数据：把 ``deploy/seed/contract-review/checklists/*.yaml`` 导入默认租户并激活（幂等）。"""

from __future__ import annotations

from pathlib import Path
from uuid import UUID

from adp_core.db import create_engine, create_session_factory
from adp_core.ids import uuid7
from adp_core.logging import get_logger

from contract_review.domain.checklists import Checklist, parse_checklist
from contract_review.infra.repo_checklists import SqlChecklistRepo
from contract_review.settings import Settings

_log = get_logger(__name__)


async def seed_checklists(settings: Settings, directory: Path) -> int:
    """导入目录下全部清单，返回导入份数。同类型同版本重复导入只覆盖内容。"""
    files = sorted(directory.glob("*.yaml"))  # noqa: ASYNC240 - 一次性种子脚本
    tenant_id = UUID(str(settings.default_tenant_id))
    engine = create_engine(settings.database_url)
    try:
        async with create_session_factory(engine)() as session:
            repo = SqlChecklistRepo(session)
            for path in files:
                data = path.read_bytes()
                spec = parse_checklist(data)
                checklist = Checklist(
                    id=uuid7(),  # 新建时使用；已存在则沿用原 ID
                    tenant_id=tenant_id,
                    contract_type=spec.contract_type,
                    version=spec.version,
                    is_active=False,
                    spec=spec,
                )
                saved = await repo.upsert(checklist, data.decode("utf-8"))
                await repo.activate(tenant_id, saved.contract_type, saved.id)
                _log.info(
                    "checklist_seeded", contract_type=spec.contract_type, version=spec.version
                )
            await session.commit()
    finally:
        await engine.dispose()
    return len(files)
