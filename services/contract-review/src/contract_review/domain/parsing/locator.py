"""docx 来源：以 python-docx 段落为定位基准，把 MinerU 块按文本相似度对齐（ADR-CR-003）。

对齐成功率 = 能对上 docx 段落的 MinerU 文本块 / MinerU 文本块总数。成功率 ≥ 95% 时，
MinerU 识别出的表格按对齐位置插入；否则完全不用 MinerU 结果，只用 docx 段落。
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from rapidfuzz import fuzz

from contract_review.domain.parsing.models import Block, BlockType, SourceRef, block_id
from contract_review.domain.parsing.normalize import (
    classify_text,
    is_page_furniture_text,
    normalize,
)

MIN_ALIGN_RATE = 0.95
MATCH_SCORE = 85.0
SEARCH_WINDOW = 8
PARTIAL_MIN_LEN = 6
_SPACE = re.compile(r"\s+")


class SourceParagraph(Protocol):
    """docx 正文段落（infra.docx_content.DocxParagraph 满足此接口）。"""

    @property
    def index(self) -> int:
        """``document.paragraphs`` 下标。"""
        ...

    @property
    def text(self) -> str:
        """段落文本。"""
        ...

    @property
    def style(self) -> str:
        """段落样式名。"""
        ...


@dataclass(frozen=True)
class AlignmentReport:
    """对齐结果统计。"""

    total: int
    aligned: int
    used_mineru: bool

    @property
    def rate(self) -> float:
        """对齐成功率（没有 MinerU 文本块时视为 1）。"""
        return self.aligned / self.total if self.total else 1.0


def match_key(text: str) -> str:
    """比对用文本：NFKC（全角转半角）、去空白、小写。"""
    return _SPACE.sub("", unicodedata.normalize("NFKC", text)).lower()


def _score(mineru: str, para: str) -> float:
    if not mineru or not para:
        return 0.0
    if mineru == para:
        return 100.0
    full = fuzz.ratio(mineru, para)
    if len(mineru) < len(para):  # MinerU 把一个段落拆成多块时，按包含关系比较
        if len(mineru) < PARTIAL_MIN_LEN:  # 短碎片只认精确包含，避免模糊误配
            return 100.0 if mineru in para else full
        return max(full, fuzz.partial_ratio(mineru, para))
    return full


def align(mineru_texts: Sequence[str], paragraphs: Sequence[str]) -> list[int | None]:
    """返回每个 MinerU 文本块对应的段落序号（``paragraphs`` 中的位置），对不上为 None。

    单调对齐：只在上一个匹配位置之后的窗口内查找，避免重复文本（如"甲方："）错配到后文。
    """
    keys = [match_key(t) for t in paragraphs]
    result: list[int | None] = []
    cursor = 0
    for text in mineru_texts:
        key = match_key(text)
        best, best_score = None, 0.0
        for pos in range(cursor, min(len(keys), cursor + SEARCH_WINDOW)):
            score = _score(key, keys[pos])
            if score > best_score:
                best, best_score = pos, score
            if score == 100.0:
                break
        if best is not None and best_score >= MATCH_SCORE:
            result.append(best)
            cursor = best
        else:
            result.append(None)
    return result


def _docx_type(text: str, style: str) -> BlockType:
    return classify_text(
        text,
        is_title=style == "Title" or style.startswith("Heading"),
        is_list=style.startswith("List"),
    )


def build_docx_blocks(
    paragraphs: Sequence[SourceParagraph], items: list[dict[str, Any]]
) -> tuple[list[Block], AlignmentReport]:
    """docx 段落 + MinerU content_list → Block 列表（段落带 paragraph_idx）。"""
    body = [p for p in paragraphs if p.text.strip() and not is_page_furniture_text(p.text)]
    mineru = normalize(items)
    texts = [b for b in mineru if b.type != "table"]
    mapping = align([b.text for b in texts], [p.text for p in body])
    aligned = sum(1 for m in mapping if m is not None)
    report = AlignmentReport(total=len(texts), aligned=aligned, used_mineru=False)
    use_mineru = report.rate >= MIN_ALIGN_RATE

    pages: dict[int, int] = {}
    tables_after: dict[int, list[Block]] = {}
    if use_mineru:
        report = AlignmentReport(total=len(texts), aligned=aligned, used_mineru=True)
        text_pos = {b.block_id: m for b, m in zip(texts, mapping, strict=True)}
        anchor = -1
        for b in mineru:
            if b.type == "table":
                tables_after.setdefault(anchor, []).append(b)
                continue
            pos = text_pos.get(b.block_id)
            if pos is not None:
                anchor = pos
                pages.setdefault(pos, b.page)

    blocks: list[Block] = []
    table_idx = 0

    def add_tables(pos: int) -> None:
        nonlocal table_idx
        for t in tables_after.get(pos, []):
            blocks.append(
                Block(
                    block_id=block_id(len(blocks) + 1),
                    type="table",
                    text=t.text,
                    page=t.page,
                    bbox=t.bbox,
                    source_ref=SourceRef(table_idx=table_idx, page=t.page, bbox=t.bbox),
                )
            )
            table_idx += 1

    add_tables(-1)
    page = 0
    for pos, para in enumerate(body):
        page = pages.get(pos, page)
        text = para.text.strip()
        blocks.append(
            Block(
                block_id=block_id(len(blocks) + 1),
                type=_docx_type(text, para.style),
                text=text,
                page=page,
                source_ref=SourceRef(paragraph_idx=para.index, page=page),
            )
        )
        add_tables(pos)
    return blocks, report
