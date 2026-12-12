"""RULE-LAW-VALIDITY：引用已废止的法律。

《民法典》自 2021-01-01 施行，同时废止下列法律（民法典第一千二百六十条）。
引用这些法律的条款提示改为《民法典》对应规定。法规库接入后（CR-13 至 CR-15），
其他法规的效力由 Agent 通过 get_law_validity 工具判断。
"""

from __future__ import annotations

import re

from contract_review.domain.findings import Finding
from contract_review.domain.rules.base import RuleContext

RULE_ID = "RULE-LAW-VALIDITY"
REPEALED_BY_CIVIL_CODE = (
    "婚姻法", "继承法", "民法通则", "收养法", "担保法",
    "合同法", "物权法", "侵权责任法", "民法总则",
)  # fmt: skip
_LAW = re.compile(rf"《(?:中华人民共和国)?({'|'.join(REPEALED_BY_CIVIL_CODE)})》")


def check_law_validity(ctx: RuleContext) -> list[Finding]:
    """每个引用一条意见。"""
    findings: list[Finding] = []
    for block in ctx.body_blocks():
        for m in _LAW.finditer(block.text):
            findings.append(
                Finding(
                    source="rule",
                    checklist_item_id=RULE_ID,
                    verdict="risk",
                    risk_level="medium",
                    title="引用已废止的法律",
                    clause_ids=ctx.owner(block),
                    quote=m.group(),
                    reason=(
                        f"{m.group()}已于 2021 年 1 月 1 日《中华人民共和国民法典》施行时废止，"
                        "继续引用可能导致条款依据不明。"
                    ),
                    suggestion="将引用改为《中华人民共和国民法典》的相应规定。",
                )
            )
    return findings
