"""确定性规则校验（技术设计 §3.3）。不调用模型，输出 ``source="rule"`` 的意见。

规则 ID（即意见的 ``checklist_item_id``）：
- RULE-AMOUNT：同一语境下阿拉伯数字金额与中文大写金额不一致（高）
- RULE-DATE：期限起止颠倒、签订日晚于期限届满日（中）
- RULE-PARTY：首部主体名称与签署区、正文称谓不一致，或不同角色同名（高）
- RULE-REQUIRED-<要素>：通用必备要素缺失（中）
- RULE-LAW-VALIDITY：引用已废止的法律（中）
"""

from __future__ import annotations

from collections.abc import Callable

from contract_review.domain.findings import Finding
from contract_review.domain.rules.amount import check_amounts
from contract_review.domain.rules.base import RuleContext
from contract_review.domain.rules.dates import check_dates
from contract_review.domain.rules.law_validity import check_law_validity
from contract_review.domain.rules.parties import check_parties
from contract_review.domain.rules.required_fields import check_required_fields

Rule = Callable[[RuleContext], list[Finding]]
RULES: tuple[Rule, ...] = (
    check_amounts,
    check_dates,
    check_parties,
    check_required_fields,
    check_law_validity,
)


def run_rules(ctx: RuleContext, rules: tuple[Rule, ...] = RULES) -> list[Finding]:
    """依次执行全部规则。"""
    findings: list[Finding] = []
    for rule in rules:
        findings += rule(ctx)
    return findings


__all__ = ["RULES", "RuleContext", "run_rules"]
