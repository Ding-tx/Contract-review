"""ORM 模型（schema ``contract_review``，结构见 docs/design/数据模型.md §2）。"""

from __future__ import annotations

from adp_core.db import schema_metadata
from sqlalchemy.orm import DeclarativeBase

SCHEMA = "contract_review"


class Base(DeclarativeBase):
    """contract_review schema 的 DeclarativeBase。"""

    metadata = schema_metadata(SCHEMA)
