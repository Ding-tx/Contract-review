"""RULE-PARTY：主体名称不一致（技术设计 §3.3）。

首部（c-0）的"甲方（买方）：名称"为准，与签署区"甲方（盖章）：名称"、正文"甲方（名称）"比对；
不同角色写成同一名称也报。均为高风险。
"""

from __future__ import annotations

import re

from contract_review.domain.findings import Finding
from contract_review.domain.parsing.models import Block
from contract_review.domain.rules.base import RuleContext

RULE_ID = "RULE-PARTY"
ROLES = (
    "甲方", "乙方", "丙方", "丁方", "出租方", "承租方", "出租人", "承租人", "买方", "卖方",
    "供方", "需方", "委托方", "受托方", "借款人", "出借人", "贷款人", "保证人", "担保人",
    "披露方", "接收方", "发包方", "承包方",
)  # fmt: skip
_ROLE = "|".join(sorted(ROLES, key=len, reverse=True))
_DECL = re.compile(rf"^\s*({_ROLE})\s*(?:[（(]\s*([^）)]{{1,12}})\s*[）)])?\s*[:：]\s*(.*?)\s*$")
_ORG_SUFFIX = (
    r"(?:有限责任公司|股份有限公司|有限公司|公司|集团|研究院|研究所|事务所|合伙企业|中心|厂)"
)
_BODY = re.compile(rf"({_ROLE})[（(]\s*([^（）()]{{2,40}}?{_ORG_SUFFIX})\s*[）)]")
_NOT_NAME = re.compile(r"^[（(]?\s*(?:盖章|签字|签章|签名|公章)|^_+$")


def _norm(name: str) -> str:
    return re.sub(r"\s+", "", name).replace("(", "（").replace(")", "）").rstrip("。；;，,")


def _declarations(blocks: list[Block]) -> list[tuple[Block, list[str], str]]:
    out = []
    for b in blocks:
        m = _DECL.match(b.text)
        if not m:
            continue
        name = _norm(m.group(3))
        if not name or _NOT_NAME.search(name):
            continue
        roles = [m.group(1)] + ([m.group(2)] if m.group(2) in ROLES else [])
        out.append((b, roles, name))
    return out


def _finding(ctx: RuleContext, block: Block, quote: str, reason: str) -> Finding:
    return Finding(
        source="rule",
        checklist_item_id=RULE_ID,
        verdict="risk",
        risk_level="high",
        title="主体名称不一致",
        clause_ids=ctx.owner(block),
        quote=quote,
        reason=reason,
        suggestion="统一首部、正文与签署区的当事人名称，以营业执照登记名称为准。",
    )


def check_parties(ctx: RuleContext) -> list[Finding]:
    """首部 vs 签署区 / 正文；不同角色同名。"""
    groups: dict[str, list[str]] = {
        c.clause_id: c.block_ids for c in ctx.clauses if c.clause_id in ("c-0", "c-sign")
    }
    by_id = {b.block_id: b for b in ctx.blocks}
    head = [by_id[i] for i in groups.get("c-0", []) if i in by_id]
    sign = [by_id[i] for i in groups.get("c-sign", []) if i in by_id]
    findings: list[Finding] = []
    parties: dict[str, str] = {}
    for block, roles, name in _declarations(head):
        for role in roles:
            parties.setdefault(role, name)
        others = {r: n for r, n in parties.items() if n == name and r not in roles}
        if others:
            findings.append(
                _finding(
                    ctx, block, block.text.strip(),
                    f"{roles[0]}与{next(iter(others))}的名称相同（{name}），合同主体可能填写错误。",
                )
            )  # fmt: skip
    if not parties:
        return findings
    for block, roles, name in _declarations(sign):
        expected = parties.get(roles[0])
        if expected is not None and expected != name:
            findings.append(
                _finding(
                    ctx, block, block.text.strip(),
                    f"签署区{roles[0]}名称为“{name}”，与首部“{expected}”不一致。",
                )
            )  # fmt: skip
    head_ids = {b.block_id for b in head} | {b.block_id for b in sign}
    for block in ctx.blocks:
        if block.block_id in head_ids:
            continue
        for m in _BODY.finditer(block.text):
            role, name = m.group(1), _norm(m.group(2))
            expected = parties.get(role)
            if expected is not None and expected != name:
                findings.append(
                    _finding(
                        ctx, block, m.group(),
                        f"正文中{role}称为“{name}”，与首部“{expected}”不一致。",
                    )
                )  # fmt: skip
    return findings
