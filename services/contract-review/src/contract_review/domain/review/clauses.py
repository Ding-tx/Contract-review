"""审查用的条款视图：条级候选单元、每个条款自身的文本（不含子条款）。"""

from __future__ import annotations

import re
from dataclasses import dataclass

from contract_review.domain.parsing.models import Block, ClauseNode
from contract_review.domain.parsing.segmenter import iter_clauses

_UNIT_ID = re.compile(r"^(?:c-\d+|c-0|p-\d+)$")


@dataclass(frozen=True)
class ClauseLine:
    """条款自身的一行（块），带所属最深条款 ID。"""

    clause_id: str
    text: str


@dataclass(frozen=True)
class ClauseUnit:
    """定位与送审的单位：一条（含其款），降级切分时为一个段落。"""

    clause_id: str
    title: str | None
    lines: tuple[ClauseLine, ...]

    @property
    def text(self) -> str:
        """全文。"""
        return "\n".join(line.text for line in self.lines)


class ClauseIndex:
    """按块归属最深条款，组装条级单元。签署区不参与审查定位。"""

    def __init__(self, blocks: list[Block], clauses: list[ClauseNode]) -> None:
        """``clauses`` 为 segmenter 输出的顶层条款列表。"""
        owner: dict[str, str] = {}
        for clause in iter_clauses(clauses):
            for bid in clause.block_ids:
                owner[bid] = clause.clause_id
        self.ids = set(owner.values())
        text = {b.block_id: b.text for b in blocks}
        units = []
        for clause in iter_clauses(clauses):
            if not _UNIT_ID.match(clause.clause_id):
                continue
            lines = tuple(
                ClauseLine(owner[bid], text[bid]) for bid in clause.block_ids if bid in text
            )
            units.append(ClauseUnit(clause.clause_id, clause.title, lines))
        self.units: list[ClauseUnit] = units

    def unit(self, clause_id: str) -> ClauseUnit | None:
        """按 ID 取单元。"""
        return next((u for u in self.units if u.clause_id == clause_id), None)
