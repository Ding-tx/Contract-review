"""RULE-REQUIRED-*：通用必备要素缺失（技术设计 §3.3）。

只检查各类合同都应具备的要素（当事人、争议解决、签署区，有偿合同的价款），
具体类型的专项要素（验收、知识产权、保密等）由审查清单负责，避免重复意见。
"""

from __future__ import annotations

from dataclasses import dataclass

from contract_review.domain.findings import Finding
from contract_review.domain.rules.base import RuleContext
from contract_review.domain.rules.parties import ROLES

PAID_TYPES = frozenset(
    {"purchase", "sales", "tech_service", "lease", "labor_outsourcing", "loan_guarantee"}
)


@dataclass(frozen=True)
class Requirement:
    """一个必备要素：任一关键词出现即视为具备。"""

    key: str
    name: str
    keywords: tuple[str, ...]
    types: frozenset[str] | None = None  # None：全部类型


REQUIREMENTS: tuple[Requirement, ...] = (
    Requirement("PARTIES", "当事人", ROLES),
    Requirement("DISPUTE", "争议解决", ("争议", "纠纷", "仲裁", "诉讼", "人民法院")),
    Requirement(
        "PRICE",
        "价款或报酬",
        ("价款", "总价", "价格", "金额", "费用", "租金", "报酬", "借款金额", "单价"),
        PAID_TYPES,
    ),
)


def check_required_fields(ctx: RuleContext) -> list[Finding]:
    """要素缺失 → missing 意见（不关联条款）。签署区缺失看条款树中有无 c-sign。"""
    text = "\n".join(b.text for b in ctx.blocks)
    findings: list[Finding] = []
    for req in REQUIREMENTS:
        if req.types is not None and ctx.contract_type not in req.types:
            continue
        if any(k in text for k in req.keywords):
            continue
        findings.append(_missing(req.key, req.name))
    if ctx.clauses and not any(c.clause_id == "c-sign" for c in ctx.clauses):
        findings.append(_missing("SIGNATURE", "签署区"))
    return findings


def _missing(key: str, name: str) -> Finding:
    return Finding(
        source="rule",
        checklist_item_id=f"RULE-REQUIRED-{key}",
        verdict="missing",
        risk_level="medium",
        title=f"缺少{name}",
        reason=f"合同中未找到{name}相关内容，属于合同的必备要素。",
        suggestion=f"补充{name}条款。",
    )
