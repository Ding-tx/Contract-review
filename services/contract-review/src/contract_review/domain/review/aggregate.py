"""汇总（技术设计 §3.2 aggregate）：去重、排序、统计。

1. 只保留问题类意见（risk / missing）；ok / na 不出意见。
2. 同一清单项有 Agent 深审结论时，以 Agent 为准，丢弃该项的清单初审意见
   （Agent 结论为 ok / na 时该项不再出意见）。
3. 同一问题（同一 ``checklist_item_id``，规则意见为规则 ID）且条款重叠
   （或双方都没有条款）视为重复：保留风险更高的一条，同级时按来源 agent > checklist > rule，
   再按理由更长；条款与法规引用取并集。
4. 排序：风险等级（高 → 中 → 低），再按首个条款在合同中的顺序（无条款的排在该等级末尾），
   再按来源与标题，保证结果稳定。
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from contract_review.domain.findings import RISK_ORDER, Finding, LawRef

ISSUE_VERDICTS = ("risk", "missing")
SOURCE_RANK = {"agent": 0, "checklist": 1, "rule": 2}
_NO_CLAUSE = 1 << 30


@dataclass
class AggregateResult:
    """最终意见与统计（写入任务 stats，键与契约 ReviewTask.stats 一致）。"""

    findings: list[Finding] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)


def _problem(f: Finding) -> str:
    return f.checklist_item_id or f"title:{f.title}"


def _same_place(a: Finding, b: Finding) -> bool:
    if not a.clause_ids and not b.clause_ids:
        return True
    return bool(set(a.clause_ids) & set(b.clause_ids))


def _better(a: Finding, b: Finding) -> bool:
    """a 是否应作为保留的一条。"""
    key_a = (RISK_ORDER[a.risk_level], SOURCE_RANK[a.source], -len(a.reason))
    key_b = (RISK_ORDER[b.risk_level], SOURCE_RANK[b.source], -len(b.reason))
    return key_a < key_b


def _merge(keep: Finding, other: Finding) -> Finding:
    clause_ids = list(dict.fromkeys([*keep.clause_ids, *other.clause_ids]))
    refs: dict[tuple[str, str], LawRef] = {}
    for ref in [*keep.law_refs, *other.law_refs]:
        refs.setdefault((ref.law_id, ref.article_no), ref)
    return keep.model_copy(update={"clause_ids": clause_ids, "law_refs": list(refs.values())})


def dedupe(findings: Iterable[Finding]) -> list[Finding]:
    """合并同一问题、同一位置的重复意见（保持首次出现的顺序）。"""
    out: list[Finding] = []
    for f in findings:
        for i, kept in enumerate(out):
            if _problem(kept) == _problem(f) and _same_place(kept, f):
                out[i] = _merge(f, kept) if _better(f, kept) else _merge(kept, f)
                break
        else:
            out.append(f)
    return out


def aggregate(
    findings: Iterable[Finding],
    clause_order: Mapping[str, int],
    *,
    citation_dropped: int = 0,
) -> AggregateResult:
    """去重、排序、统计。``clause_order`` 为条款 ID → 在合同中的先序位置。"""
    items = list(findings)
    deep = {f.checklist_item_id for f in items if f.source == "agent" and f.checklist_item_id}
    kept = [f for f in items if not (f.source == "checklist" and f.checklist_item_id in deep)]
    issues = [f for f in kept if f.verdict in ISSUE_VERDICTS]
    merged = dedupe(issues)

    def sort_key(f: Finding) -> tuple[int, int, int, str]:
        first = min((clause_order.get(c, _NO_CLAUSE) for c in f.clause_ids), default=_NO_CLAUSE)
        return (RISK_ORDER[f.risk_level], first, SOURCE_RANK[f.source], f.title)

    merged.sort(key=sort_key)
    stats: dict[str, Any] = {
        "findings": len(merged),
        "high": sum(1 for f in merged if f.risk_level == "high"),
        "medium": sum(1 for f in merged if f.risk_level == "medium"),
        "low": sum(1 for f in merged if f.risk_level == "low"),
        "citation_dropped": citation_dropped,
    }
    return AggregateResult(merged, stats)
