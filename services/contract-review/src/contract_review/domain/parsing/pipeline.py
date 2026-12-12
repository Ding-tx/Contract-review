"""解析结果 → Block → 条款树（workflow 的 structure 节点与评测共用）。"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from contract_review.domain.parsing.locator import (
    AlignmentReport,
    SourceParagraph,
    build_docx_blocks,
)
from contract_review.domain.parsing.models import Block
from contract_review.domain.parsing.normalize import normalize
from contract_review.domain.parsing.segmenter import Segmentation, segment


@dataclass(frozen=True)
class Structured:
    """结构化结果。``alignment`` 只有 docx 才有。"""

    blocks: list[Block]
    segmentation: Segmentation
    alignment: AlignmentReport | None = None


def structure(
    items: list[dict[str, Any]],
    paragraphs: Sequence[SourceParagraph] | None = None,
) -> Structured:
    """docx 传入 python-docx 段落（以原文段落为准对齐）；pdf 传 None（保留 page + bbox）。"""
    if paragraphs is not None:
        blocks, report = build_docx_blocks(paragraphs, items)
        return Structured(blocks, segment(blocks), report)
    blocks = normalize(items)
    return Structured(blocks, segment(blocks))
