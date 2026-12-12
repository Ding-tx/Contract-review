"""统一中间表示：Block 与条款树（技术设计 §2.1、§2.2）。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

BlockType = Literal["title", "paragraph", "table", "list_item", "header", "footer", "signature"]


class SourceRef(BaseModel):
    """原文定位：docx 用段落下标（表格用表格序号），pdf 用页码 + bbox。"""

    paragraph_idx: int | None = None
    table_idx: int | None = None
    page: int | None = None
    bbox: tuple[float, float, float, float] | None = None


class Block(BaseModel):
    """归一化后的文本块。"""

    block_id: str
    type: BlockType
    text: str
    page: int = 0
    bbox: tuple[float, float, float, float] | None = None
    source_ref: SourceRef = Field(default_factory=SourceRef)


class ClauseNode(BaseModel):
    """条款树节点。"""

    clause_id: str
    number: str
    title: str | None = None
    text: str
    level: int
    block_ids: list[str]
    children: list[ClauseNode] = Field(default_factory=list)


def block_id(n: int) -> str:
    """``b-0001`` 形式的块 ID（从 1 开始）。"""
    return f"b-{n:04d}"
