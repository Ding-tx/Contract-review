"""``python -m mcp_law_search.migrate``：law_kb 迁移（alembic upgrade head）。"""

from __future__ import annotations

from pathlib import Path

from adp_core.logging import configure_logging, get_logger
from alembic import command
from alembic.config import Config

from mcp_law_search.settings import Settings

_log = get_logger(__name__)
SERVICE_DIR = Path(__file__).resolve().parents[2]
"""``services/mcp-law-search``（容器内为 ``/app/services/mcp-law-search``）。"""


def alembic_config(database_url: str | None = None) -> Config:
    """指向本服务 ``alembic.ini`` 的配置；``database_url`` 覆盖 Settings 中的连接串。"""
    cfg = Config(str(SERVICE_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(SERVICE_DIR / "migrations"))
    if database_url:
        cfg.set_main_option("sqlalchemy.url", database_url)
    return cfg


def upgrade(database_url: str, revision: str = "head") -> None:
    """升级（env.py 内部用 asyncio.run，必须在事件循环之外调用）。"""
    command.upgrade(alembic_config(database_url), revision)


def downgrade(database_url: str, revision: str = "base") -> None:
    """回退。"""
    command.downgrade(alembic_config(database_url), revision)


def main() -> int:
    """迁移入口。"""
    settings = Settings()
    configure_logging(settings.service, settings.log_level)
    upgrade(settings.database_url)
    _log.info("migrate_done", revision="head")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
