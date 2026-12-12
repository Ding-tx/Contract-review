"""CR-11：确定性规则（每条规则 ≥ 5 个单测；UC3）。"""

from decimal import Decimal

import pytest
from contract_review.domain.findings import Finding
from contract_review.domain.parsing.models import Block, block_id
from contract_review.domain.parsing.segmenter import segment
from contract_review.domain.rules import RuleContext, run_rules
from contract_review.domain.rules.amount import AmountParseError, check_amounts, parse_cn_amount
from contract_review.domain.rules.dates import check_dates, find_dates
from contract_review.domain.rules.law_validity import check_law_validity
from contract_review.domain.rules.parties import check_parties
from contract_review.domain.rules.required_fields import check_required_fields

HEAD = [
    "<title>采购合同",
    "甲方（买方）：青岚食品股份有限公司",
    "乙方（卖方）：恒拓包装机械有限公司",
]
SIGN = ["<sig>甲方（盖章）：", "<sig>乙方（盖章）：", "<sig>签订日期：2025年6月18日"]
BODY = [
    "第一条 价款",
    "本合同总价为人民币910,000元（大写：玖拾壹万元整）。",
    "第二条 争议",
    "提交仲裁。",
]


def _ctx(lines: list[str], contract_type: str = "purchase") -> RuleContext:
    blocks = []
    for n, line in enumerate(lines, start=1):
        kind, text = "paragraph", line
        if line.startswith("<sig>"):
            kind, text = "signature", line[5:]
        elif line.startswith("<title>"):
            kind, text = "title", line[7:]
        blocks.append(Block(block_id=block_id(n), type=kind, text=text))
    return RuleContext(blocks, segment(blocks).clauses, contract_type)


def _quotes_in_source(ctx: RuleContext, findings: list[Finding]) -> None:
    full = "\n".join(b.text for b in ctx.blocks)
    for f in findings:
        assert f.source == "rule"
        if f.quote is not None:
            assert f.quote in full  # 出处必须逐字来自原文


# ---------------------------------------------------------------- 大写金额解析


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("壹佰贰拾捌万元整", "1280000"),
        ("壹佰贰拾捌万伍仟元正", "1285000"),
        ("叁亿零伍佰万元整", "305000000"),
        ("壹拾亿元整", "1000000000"),
        ("贰万亿元", "2000000000000"),
        ("壹万零贰元叁角肆分", "10002.34"),
        ("伍角", "0.5"),
        ("捌分", "0.08"),
        ("玖元零伍分", "9.05"),
        ("拾元整", "10"),
        ("壹仟零伍拾圆整", "1050"),
        ("陆万柒仟捌佰玖拾元", "67890"),
    ],
)
def test_parse_cn_amount(text: str, value: str) -> None:
    assert parse_cn_amount(text) == Decimal(value)


@pytest.mark.parametrize("text", ["整", "万元", "壹佰贰拾", "伍元叁", "元整"])
def test_parse_cn_amount_rejects(text: str) -> None:
    with pytest.raises(AmountParseError):
        parse_cn_amount(text)


# ---------------------------------------------------------------- RULE-AMOUNT


def test_amount_consistent() -> None:
    assert check_amounts(_ctx([*HEAD, *BODY])) == []


def test_amount_mismatch_high_risk() -> None:
    ctx = _ctx([*HEAD, "第一条 价款", "总价为人民币910,000元（大写：玖拾壹万伍仟元整）。"])
    [f] = check_amounts(ctx)
    assert (f.checklist_item_id, f.verdict, f.risk_level) == ("RULE-AMOUNT", "risk", "high")
    assert f.clause_ids == ["c-1-1"]
    assert f.quote == "910,000元（大写：玖拾壹万伍仟元整"
    assert "915,000" in f.reason
    _quotes_in_source(ctx, [f])


def test_amount_upper_before_number() -> None:
    ctx = _ctx(["第一条 价款", "租金为壹万贰仟元整（¥12,000.00）每月。", "押金贰万元（¥25,000）。"])
    findings = check_amounts(ctx)
    assert len(findings) == 1
    assert "25,000" in (findings[0].quote or "")


def test_amount_wan_unit_and_cents() -> None:
    ctx = _ctx(
        ["第一条 价款", "合计12.5万元（大写：壹拾贰万伍仟元整），尾款3,000.50元（叁仟元伍分）。"]
    )
    [f] = check_amounts(ctx)
    assert "3,000.50" in (f.quote or "")


def test_amount_fullwidth_digits() -> None:
    ctx = _ctx(["第一条 价款", "总价为人民币９１０，０００元（大写：玖拾壹万元整）。"])
    assert check_amounts(ctx) == []


def test_amount_far_apart_not_paired() -> None:
    ctx = _ctx(
        [
            "第一条 价款",
            "首付款100元，"
            + "其余款项按照双方另行签署的补充协议约定的进度分期支付，"
            + "违约金为伍佰元整。",
        ]
    )
    assert check_amounts(ctx) == []


def test_amount_ignores_signature_area() -> None:
    ctx = _ctx([*HEAD, *BODY, "<sig>甲方（盖章）：备注100元（壹仟元）"])
    assert check_amounts(ctx) == []


def test_uc3_sales_amount_mismatch_sample() -> None:
    """UC3：sales-amount-mismatch.docx 存在 RULE-AMOUNT 高风险意见。"""
    from contract_review.evals import structured_case

    s = structured_case(
        {"case_id": "sales-amount-mismatch", "file": "files/sales-amount-mismatch.docx"}
    )
    findings = run_rules(RuleContext(s.blocks, s.segmentation.clauses, "sales"))
    hits = [f for f in findings if f.checklist_item_id == "RULE-AMOUNT" and f.risk_level == "high"]
    assert hits
    assert hits[0].source == "rule"


# ---------------------------------------------------------------- RULE-DATE


def test_dates_parse_formats() -> None:
    found = find_dates("2025年7月1日、2025-08-02、2025/9/3、二〇二五年十月十五日")
    assert [str(d.value) for d in found] == ["2025-07-01", "2025-08-02", "2025-09-03", "2025-10-15"]


def test_dates_range_ok() -> None:
    assert (
        check_dates(_ctx(["第一条 期限", "服务期限自2025年7月1日起至2026年6月30日止。", *SIGN]))
        == []
    )


def test_dates_range_reversed() -> None:
    ctx = _ctx(["第一条 期限", "租赁期限自2026年7月1日起至2025年6月30日止。"])
    [f] = check_dates(ctx)
    assert (f.checklist_item_id, f.risk_level, f.title) == (
        "RULE-DATE",
        "medium",
        "期限起止日期颠倒",
    )
    assert f.quote == "2026年7月1日起至2025年6月30日"
    _quotes_in_source(ctx, [f])


def test_dates_invalid_day() -> None:
    [f] = check_dates(_ctx(["第一条 交付", "乙方应于2025年2月30日前交货。"]))
    assert f.title == "日期不存在"


def test_dates_sign_after_term_end() -> None:
    ctx = _ctx(
        ["第一条 期限", "合作期间为2024年1月1日至2024年12月31日。", "<sig>签订日期：2025年6月18日"]
    )
    [f] = check_dates(ctx)
    assert f.title == "签订日期晚于期限届满日"
    assert f.clause_ids == ["c-sign"]


def test_dates_unrelated_pair_ignored() -> None:
    ctx = _ctx(["第一条 交付", "乙方于2025年9月30日前交货，甲方于2025年8月1日前付款。"])
    assert check_dates(ctx) == []


# ---------------------------------------------------------------- RULE-PARTY


def test_parties_consistent() -> None:
    sign = ["<sig>甲方（盖章）：青岚食品股份有限公司", "<sig>乙方（盖章）：恒拓包装机械有限公司"]
    assert check_parties(_ctx([*HEAD, *BODY, *sign])) == []


def test_parties_signature_mismatch() -> None:
    ctx = _ctx([*HEAD, *BODY, "<sig>乙方（盖章）：恒拓包装设备有限公司"])
    [f] = check_parties(ctx)
    assert (f.checklist_item_id, f.risk_level) == ("RULE-PARTY", "high")
    assert "恒拓包装设备有限公司" in f.reason
    assert f.clause_ids == ["c-sign"]


def test_parties_body_mismatch() -> None:
    ctx = _ctx([*HEAD, "第一条 标的", "甲方（青岚食品有限公司）向乙方采购包装线。"])
    [f] = check_parties(ctx)
    assert f.quote == "甲方（青岚食品有限公司）"
    assert f.clause_ids == ["c-1-1"]
    _quotes_in_source(ctx, [f])


def test_parties_same_name_two_roles() -> None:
    ctx = _ctx(["甲方：青岚食品股份有限公司", "乙方：青岚食品股份有限公司", *BODY])
    [f] = check_parties(ctx)
    assert "名称相同" in f.reason


def test_parties_alias_role_in_parentheses() -> None:
    head = ["卖方（甲方）：华衡精密制造有限公司", "买方（乙方）：远拓智能设备有限公司"]
    ctx = _ctx([*head, *BODY, "<sig>甲方（盖章）：华衡精密制造有限公司"])
    assert check_parties(ctx) == []


def test_parties_blank_signature_ignored() -> None:
    assert check_parties(_ctx([*HEAD, *BODY, *SIGN])) == []


def test_parties_no_header_no_findings() -> None:
    assert check_parties(_ctx([*BODY, "<sig>甲方（盖章）：某某公司"])) == []


# ---------------------------------------------------------------- RULE-REQUIRED-*


def test_required_all_present() -> None:
    assert check_required_fields(_ctx([*HEAD, *BODY, *SIGN])) == []


def test_required_missing_dispute() -> None:
    ctx = _ctx([*HEAD, "第一条 价款", "总价为人民币10元（大写：拾元整）。", *SIGN])
    [f] = check_required_fields(ctx)
    assert (f.checklist_item_id, f.verdict, f.clause_ids) == (
        "RULE-REQUIRED-DISPUTE",
        "missing",
        [],
    )


def test_required_price_only_for_paid_types() -> None:
    lines = [
        *HEAD,
        "第一条 保密",
        "双方对商业秘密负有保密义务。",
        "第二条 争议",
        "提交仲裁。",
        *SIGN,
    ]
    assert check_required_fields(_ctx(lines, "nda")) == []
    [f] = check_required_fields(_ctx(lines, "purchase"))
    assert f.checklist_item_id == "RULE-REQUIRED-PRICE"


def test_required_missing_signature() -> None:
    [f] = check_required_fields(_ctx([*HEAD, *BODY]))
    assert f.checklist_item_id == "RULE-REQUIRED-SIGNATURE"


def test_required_missing_parties() -> None:
    ids = {
        f.checklist_item_id
        for f in check_required_fields(
            _ctx(["第一条 价款", "总价十元。", "第二条 争议", "诉讼。"], "other")
        )
    }
    assert ids == {"RULE-REQUIRED-PARTIES", "RULE-REQUIRED-SIGNATURE"}


# ---------------------------------------------------------------- RULE-LAW-VALIDITY


def test_law_validity_contract_law() -> None:
    ctx = _ctx(["第一条 其他", "本合同依据《中华人民共和国合同法》订立。"])
    [f] = check_law_validity(ctx)
    assert (f.checklist_item_id, f.risk_level, f.quote) == (
        "RULE-LAW-VALIDITY",
        "medium",
        "《中华人民共和国合同法》",
    )
    assert "民法典" in f.reason


def test_law_validity_short_name() -> None:
    assert len(check_law_validity(_ctx(["第一条 其他", "按《担保法》及《物权法》执行。"]))) == 2


def test_law_validity_civil_code_ok() -> None:
    assert check_law_validity(_ctx(["第一条 其他", "依据《中华人民共和国民法典》订立。"])) == []


def test_law_validity_other_law_ok() -> None:
    ctx = _ctx(["第一条 其他", "遵守《中华人民共和国劳动合同法》《中华人民共和国招标投标法》。"])
    assert check_law_validity(ctx) == []


def test_law_validity_unbracketed_ignored() -> None:
    assert check_law_validity(_ctx(["第一条 其他", "原合同法已失效。"])) == []


# ---------------------------------------------------------------- 汇总


def test_run_rules_eval_samples_no_false_positive() -> None:
    """24 份评测样例：规则意见全部命中金标准，无多报。"""
    import json
    from pathlib import Path

    from contract_review.evals import match_findings, structured_case

    root = Path(__file__).resolve().parents[4] / "evals" / "contract-review"
    golds = {
        json.loads(line)["case_id"]: json.loads(line)["gold"]
        for line in (root / "findings.jsonl").read_text(encoding="utf-8").splitlines()
    }
    for line in (root / "classify.jsonl").read_text(encoding="utf-8").splitlines():
        case = json.loads(line)
        s = structured_case(case)
        preds = [
            f.model_dump()
            for f in run_rules(RuleContext(s.blocks, s.segmentation.clauses, case["contract_type"]))
        ]
        gold = [
            g for g in golds.get(case["case_id"], []) if g["checklist_item_id"].startswith("RULE-")
        ]
        assert len(match_findings(preds, gold)) == len(preds) == len(gold), case["case_id"]
