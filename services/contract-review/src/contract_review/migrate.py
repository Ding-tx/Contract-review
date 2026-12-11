"""``python -m contract_review.migrate``：alembic upgrade head + 创建 bootstrap 管理员（幂等）。"""

from __future__ import annotations

import asyncio
from pathlib import Path

from adp_core.auth import ensure_bootstrap_admin
from adp_core.db import create_engine, create_session_factory
from adp_core.logging import configure_logging, get_logger
from alembic import command
from alembic.config import Config

from contract_review.settings import Settings

_log = get_logger(__name__)
SERVICE_DIR = Path(__file__).resolve().parents[2]
"""``services/contract-review``（容器内为 ``/app/services/contract-review``）。"""


def alembic_config(database_url: str | None = None) -> Config:
    """指向本服务 ``alembic.ini`` 的配置；``database_url`` 覆盖 Settings 中的连接串。"""
    cfg = Config(str(SERVICE_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(SERVICE_DIR / "migrations"))
    if database_url:
        cfg.set_main_option("sqlalchemy.url", database_url)
    return cfg


def upgrade(database_url: str, revision: str = "head") -> None:
    """升级到指定版本（env.py 内部用 asyncio.run，必须在事件循环之外调用）。"""
    command.upgrade(alembic_config(database_url), revision)


def downgrade(database_url: str, revision: str = "base") -> None:
    """回退到指定版本。"""
    command.downgrade(alembic_config(database_url), revision)


async def bootstrap(settings: Settings) -> bool:
    """创建 bootstrap 管理员，返回是否新建。"""
    engine = create_engine(settings.database_url)
    try:
        async with create_session_factory(engine)() as session:
            return await ensure_bootstrap_admin(session, settings)
    finally:
        await engine.dispose()


def main() -> int:
    """迁移入口。"""
    settings = Settings()
    configure_logging(settings.service, settings.log_level)
    upgrade(settings.database_url)
    _log.info("migrate_done", revision="head")
    created = asyncio.run(bootstrap(settings))
    _log.info("bootstrap_admin_checked", created=created)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
