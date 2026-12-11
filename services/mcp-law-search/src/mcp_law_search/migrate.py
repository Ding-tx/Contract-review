"""``python -m mcp_law_search.migrate``：law_kb 迁移（CR-13 实现，目前为空操作）。"""

from __future__ import annotations

from adp_core.logging import configure_logging, get_logger

from mcp_law_search.settings import Settings

_log = get_logger(__name__)


def main() -> int:
    """迁移入口；CR-13 之前没有表需要创建。"""
    settings = Settings()
    configure_logging(settings.service, settings.log_level)
    _log.info("migrate_noop", reason="law_kb 迁移在 CR-13 实现")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
