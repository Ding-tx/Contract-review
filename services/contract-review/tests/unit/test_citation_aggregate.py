"""CR-17：出处校验（UC5 幻觉引用拦截、模糊修正、法规引用核验）与汇总去重。"""

from typing import Any

from contract_review.domain.findings import Finding, LawRef
from contract_review.domain.parsing.models import Block, block_id
from contract_review.domain.parsing.segmenter import segment
from contract_review.domain.review.aggregate import aggregate, dedupe
from contract_review.domain.review.citation import (
    ContractText,
    normalize_quote,
    verify_citations,
)

LINES = [
    "采购合同",
    "第一条 合同价款",
    "总价为人民币100,000元（大写：壹拾万元整）。",
    "第二条 违约责任",
    "甲方逾期付款的，每日按应付金额千分之五支付违约金。",
    "乙方逾期交货的，每日按货值万分之三支付违约金。",
    "第三条 争议解决",
    "争议提交甲方所在地法院诉讼解决。",
]
LAW_585 = LawRef(law_id="civil-code-2020", article_no="585", title="《民法典》第585条",
                 validity="现行有效")  # fmt: skip
LAW_FAKE = LawRef(law_id="civil-code-2020", article_no="999", title="x", validity="未核验")


def _text() -> ContractText:
    blocks = [Block(block_id=block_id(n), type="paragraph", text=t) for n, t in enumerate(LINES, 1)]
    return ContractText(blocks, segment(blocks).clauses)


def _f(**kw: Any) -> Finding:
    base: dict[str, Any] = {
        "source": "checklist",
        "checklist_item_id": "PUR-007",
        "verdict": "risk",
        "risk_level": "high",
        "title": "违约责任对等性",
        "clause_ids": ["c-2-1"],
        "reason": "不对等",
    }
    return Finding(**{**base, **kw})


def test_normalize_quote() -> None:
    assert normalize_quote("\uff21\uff22\u3000c\n\uff11\uff10\uff10") == "abc100"


def test_uc5_hallucinated_quote_dropped() -> None:
    findings = [
        _f(quote="每日按应付金额千分之五支付违约金"),
        _f(checklist_item_id="PUR-008", quote="乙方应承担全部诉讼费用及律师费"),
    ]
    result = verify_citations(findings, _text(), [])
    assert result.dropped == 1
    assert [f.checklist_item_id for f in result.findings] == ["PUR-007"]
    assert result.findings[0].citation_status == "verified"


def test_quote_whitespace_and_fullwidth_restored_to_original() -> None:
    result = verify_citations(
        [_f(clause_ids=["c-1"], quote="总价为人民币\uff11\uff10\uff10,\uff10\uff10\uff10 元")],
        _text(),
        [],
    )
    assert result.findings[0].quote == "总价为人民币100,000元"
    assert result.findings[0].citation_status == "verified"


def test_quote_in_other_clause_is_not_hallucination() -> None:
    result = verify_citations([_f(clause_ids=["c-1"], quote="争议提交甲方所在地法院")], _text(), [])
    assert result.dropped == 0 and result.findings[0].citation_status == "verified"


def test_fuzzy_fixed_replaced_with_original_text() -> None:
    # 模型改了一个字（"应付金额" → "应付款额"），相似度 ≥ 90
    quote = "甲方逾期付款的，每日按应付款额千分之五支付违约金"
    result = verify_citations([_f(quote=quote)], _text(), [])
    fixed = result.findings[0]
    assert fixed.citation_status == "fuzzy_fixed" and result.fuzzy_fixed == 1
    assert fixed.quote is not None and "应付金额" in fixed.quote
    assert fixed.quote in "\n".join(LINES)


def test_short_quote_needs_exact_match() -> None:
    result = verify_citations([_f(quote="违约罚金")], _text(), [])
    assert result.dropped == 1


def test_no_quote_passes() -> None:
    result = verify_citations([_f(verdict="missing", quote=None, clause_ids=[])], _text(), [])
    assert result.findings[0].citation_status == "verified" and result.dropped == 0


def test_law_ref_not_in_tool_records_removed() -> None:
    finding = _f(source="agent", quote="每日按货值万分之三", law_refs=[LAW_585, LAW_FAKE])
    result = verify_citations([finding], _text(), [("civil-code-2020", "585")])
    out = result.findings[0]
    assert [r.article_no for r in out.law_refs] == ["585"]
    assert out.citation_status == "law_unverified" and result.law_removed == 1
    all_ok = verify_citations(
        [_f(source="agent", law_refs=[LAW_585])], _text(), [("civil-code-2020", "585")]
    )
    assert all_ok.findings[0].citation_status == "verified"


ORDER = {"c-1": 1, "c-1-1": 2, "c-2": 3, "c-2-1": 4, "c-2-2": 5, "c-3": 6, "c-3-1": 7}


def test_dedupe_same_problem_same_clause() -> None:
    a = _f(risk_level="medium", clause_ids=["c-2-1"], reason="短", law_refs=[LAW_585])
    b = _f(risk_level="high", clause_ids=["c-2-1", "c-2-2"], reason="更长的理由")
    c = _f(clause_ids=["c-3-1"])  # 同一清单项、不同位置：不合并
    d = _f(checklist_item_id="PUR-009", clause_ids=["c-2-1"])  # 不同问题：不合并
    out = dedupe([a, b, c, d])
    assert len(out) == 3
    assert out[0].risk_level == "high" and out[0].reason == "更长的理由"
    assert out[0].clause_ids == ["c-2-1", "c-2-2"] and out[0].law_refs == [LAW_585]


def test_dedupe_same_level_prefers_agent_then_longer_reason() -> None:
    rule = _f(source="rule", checklist_item_id="RULE-X", clause_ids=[], reason="规则理由很长很长")
    rule2 = _f(source="rule", checklist_item_id="RULE-X", clause_ids=[], reason="短")
    assert dedupe([rule2, rule])[0].reason == "规则理由很长很长"
    agent = _f(source="agent", reason="a")
    checklist = _f(source="checklist", reason="checklist 理由更长")
    assert dedupe([checklist, agent])[0].source == "agent"


def test_aggregate_agent_overrides_checklist_and_sorts() -> None:
    findings = [
        _f(checklist_item_id="PUR-007", source="checklist", risk_level="medium"),
        _f(checklist_item_id="PUR-007", source="agent", verdict="ok", risk_level=None),
        _f(checklist_item_id="PUR-015", clause_ids=["c-3-1"], risk_level="low"),
        _f(checklist_item_id="PUR-012", verdict="missing", clause_ids=[], risk_level="high"),
        _f(checklist_item_id="PUR-005", clause_ids=["c-1-1"], risk_level="high"),
        _f(source="rule", checklist_item_id="RULE-AMOUNT", clause_ids=["c-2-2"], risk_level="high"),
        _f(checklist_item_id="PUR-020", verdict="na", risk_level=None, clause_ids=[]),
    ]
    result = aggregate(findings, ORDER, citation_dropped=2)
    assert [f.checklist_item_id for f in result.findings] == [
        "PUR-005",  # 高，c-1
        "RULE-AMOUNT",  # 高，c-2
        "PUR-012",  # 高，无条款排在该等级末尾
        "PUR-015",  # 低
    ]
    assert result.stats == {
        "findings": 4, "high": 3, "medium": 0, "low": 1, "citation_dropped": 2,
    }  # fmt: skip
