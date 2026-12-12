"""出处校验（技术设计 §3.6）。

原文引用：``quote`` 规范化（NFKC 全半角统一、去空白、小写）后，
1. 在意见所引条款（含子条款）的文本中精确查找；找不到再在全文中精确查找
   （条款编号标错但原文确实存在时不算幻觉）——命中则把 quote 换成原文实际文本，状态 verified；
2. 都找不到时用 rapidfuzz 部分匹配（先条款、后全文），相似度 ≥ 90 则替换为原文实际文本，
   状态 fuzzy_fixed；
3. 否则丢弃该意见，计入 ``citation_dropped``。没有 quote 的意见不校验原文。

法规引用：``(law_id, article_no)`` 必须在本次任务的工具调用记录中出现过，
否则删除该引用，意见标 ``law_unverified``（导出时提示"法规依据待人工确认"）。
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field

from adp_core.logging import get_logger
from rapidfuzz import fuzz

from contract_review.domain.findings import Finding
from contract_review.domain.parsing.models import Block, ClauseNode
from contract_review.domain.parsing.segmenter import iter_clauses

_log = get_logger(__name__)
FUZZY_MIN = 90.0
FUZZY_MIN_CHARS = 6


@dataclass(frozen=True)
class _Normalized:
    """规范化文本，``pos[i]`` 为第 i 个规范化字符在原文中的位置。"""

    raw: str
    key: str
    pos: tuple[int, ...]

    @classmethod
    def of(cls, raw: str) -> _Normalized:
        chars: list[str] = []
        pos: list[int] = []
        for i, ch in enumerate(raw):
            for c in unicodedata.normalize("NFKC", ch).lower():
                if not c.isspace():
                    chars.append(c)
                    pos.append(i)
        return cls(raw, "".join(chars), tuple(pos))

    def original(self, start: int, end: int) -> str:
        """规范化区间 [start, end) 对应的原文。"""
        return self.raw[self.pos[start] : self.pos[end - 1] + 1]


def normalize_quote(text: str) -> str:
    """比对用的规范化文本。"""
    return _Normalized.of(text).key


class ContractText:
    """条款 → 文本（含子条款），以及全文。"""

    def __init__(self, blocks: list[Block], clauses: list[ClauseNode]) -> None:
        """``clauses`` 为 segmenter 输出的顶层条款列表。"""
        text = {b.block_id: b.text for b in blocks}
        self._blocks: dict[str, list[str]] = {}
        self.order: dict[str, int] = {}

        def collect(node: ClauseNode) -> list[str]:
            ids = list(node.block_ids)
            for child in node.children:
                ids += collect(child)
            self._blocks[node.clause_id] = ids
            return ids

        for node in clauses:
            collect(node)
        for n, node in enumerate(iter_clauses(clauses)):
            self.order[node.clause_id] = n
        self._text = text
        self.full = _Normalized.of("\n".join(b.text for b in blocks))

    def block_ids(self, clause_ids: Iterable[str]) -> list[str]:
        """所引条款（含子条款）的块 ID，按出现顺序去重。"""
        seen: list[str] = []
        for cid in clause_ids:
            for bid in self._blocks.get(cid, []):
                if bid not in seen:
                    seen.append(bid)
        return seen

    def scope(self, clause_ids: Iterable[str]) -> _Normalized | None:
        """所引条款的文本；没有可用条款时为 None。"""
        seen = self.block_ids(clause_ids)
        if not seen:
            return None
        return _Normalized.of("\n".join(self._text[b] for b in seen if b in self._text))


@dataclass
class CitationResult:
    """校验后的意见与计数。"""

    findings: list[Finding] = field(default_factory=list)
    dropped: int = 0
    fuzzy_fixed: int = 0
    law_removed: int = 0


def _exact(quote: str, text: _Normalized) -> str | None:
    at = text.key.find(quote)
    return text.original(at, at + len(quote)) if at >= 0 and quote else None


def _fuzzy(quote: str, text: _Normalized) -> str | None:
    if len(quote) < FUZZY_MIN_CHARS or not text.key:
        return None
    hit = fuzz.partial_ratio_alignment(quote, text.key, score_cutoff=FUZZY_MIN)
    if hit is None or hit.dest_end <= hit.dest_start:
        return None
    return text.original(hit.dest_start, hit.dest_end)


def check_quote(finding: Finding, text: ContractText) -> tuple[str | None, str] | None:
    """返回 (校正后的 quote, 状态)；原文中找不到时返回 None（应丢弃）。"""
    if not finding.quote or not finding.quote.strip():
        return (None, "verified")
    quote = normalize_quote(finding.quote)
    scopes = [s for s in (text.scope(finding.clause_ids), text.full) if s is not None]
    for scope in scopes:
        found = _exact(quote, scope)
        if found is not None:
            return (found, "verified")
    for scope in scopes:
        found = _fuzzy(quote, scope)
        if found is not None:
            return (found, "fuzzy_fixed")
    return None


def verify_citations(
    findings: Iterable[Finding],
    text: ContractText,
    seen_articles: Iterable[tuple[str, str]],
) -> CitationResult:
    """逐条校验原文引用与法规引用。``seen_articles`` 为本任务工具返回过的法条。"""
    seen = set(seen_articles)
    result = CitationResult()
    for finding in findings:
        checked = check_quote(finding, text)
        if checked is None:
            result.dropped += 1
            _log.info("citation_dropped", source=finding.source, item=finding.checklist_item_id)
            continue
        quote, status = checked
        if status == "fuzzy_fixed":
            result.fuzzy_fixed += 1
        refs = [r for r in finding.law_refs if (r.law_id, r.article_no) in seen]
        removed = len(finding.law_refs) - len(refs)
        if removed:
            status = "law_unverified"
            result.law_removed += removed
        result.findings.append(
            finding.model_copy(update={"quote": quote, "law_refs": refs, "citation_status": status})
        )
    return result
