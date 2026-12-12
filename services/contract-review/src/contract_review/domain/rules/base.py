"""规则的输入：Block 序列 + 条款树，以及按块取所属最深条款的工具。"""

from __future__ import annotations

from dataclasses import dataclass, field

from contract_review.domain.parsing.models import Block, ClauseNode
from contract_review.domain.parsing.segmenter import iter_clauses


@dataclass
class RuleContext:
    """一次规则校验的上下文。"""

    blocks: list[Block]
    clauses: list[ClauseNode]
    contract_type: str = "other"
    _owner: dict[str, str] = field(default_factory=dict, init=False, repr=False)

    def __post_init__(self) -> None:
        # 先序遍历，子节点覆盖父节点 → 每个块归属最深的条款
        for clause in iter_clauses(self.clauses):
            for bid in clause.block_ids:
                self._owner[bid] = clause.clause_id

    def owner(self, block: Block) -> list[str]:
        """块所属最深条款的 ID 列表（未归属任何条款时为空）。"""
        cid = self._owner.get(block.block_id)
        return [cid] if cid else []

    def body_blocks(self) -> list[Block]:
        """正文块（不含签署区）。"""
        sign = {b for c in self.clauses if c.clause_id == "c-sign" for b in c.block_ids}
        return [b for b in self.blocks if b.block_id not in sign]

    def clause(self, clause_id: str) -> ClauseNode | None:
        """按 ID 查条款。"""
        return next((c for c in iter_clauses(self.clauses) if c.clause_id == clause_id), None)


def snippet(text: str, start: int, end: int, pad: int = 0) -> str:
    """原文逐字片段（供出处校验）。"""
    return text[max(0, start - pad) : min(len(text), end + pad)]
