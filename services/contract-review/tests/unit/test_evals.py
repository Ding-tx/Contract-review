"""CR-09：评测注册与指标。"""

from collections.abc import Callable
from typing import Any

import pytest
from adp_eval_kit import CaseResult
from adp_llm import Gateway
from adp_llm.fake import FakeLLM
from contract_review import evals
from contract_review.infra.llm import GatewayLLM
from contract_review.settings import Settings


def _result(case: dict[str, Any], output: dict[str, Any] | None = None) -> CaseResult:
    if output is None:
        return CaseResult("x", case, error="boom")
    return CaseResult("x", case, output)


def test_subsets_registered() -> None:
    names = [s.name for s in evals.subsets()]
    assert names == ["segmentation", "classify", "findings", "citation", "law_search"]
    findings = evals.subsets()[2]
    assert "reviewed" in findings.group_by


def test_segmentation_target_on_sample() -> None:
    out = evals.segmentation_target({"case_id": "purchase-001", "file": "files/purchase-001.docx"})
    assert out["quality"] == "ok"
    assert out["align_rate"] >= 0.95
    assert out["boundaries"][0]["clause_id"] == "c-0"


def test_segmentation_target_on_scanned_pdf() -> None:
    out = evals.segmentation_target(
        {"case_id": "lease-scan-003", "file": "files/lease-scan-003.pdf"}
    )
    assert out["quality"] == "ok"
    assert out["align_rate"] is None


def test_segmentation_f1() -> None:
    gold = [
        {"clause_id": "c-1", "start_block_id": "b-0001", "end_block_id": "b-0002"},
        {"clause_id": "c-2", "start_block_id": "b-0003", "end_block_id": "b-0004"},
    ]
    pred = [gold[0], {"clause_id": "c-2", "start_block_id": "b-0003", "end_block_id": "b-0003"}]
    scores = evals.SEGMENTATION_F1(
        [_result({"boundaries": gold}, {"boundaries": pred, "quality": "ok"})]
    )
    assert scores == {"f1": 0.5, "precision": 0.5, "recall": 0.5}
    failed = evals.SEGMENTATION_F1([_result({"boundaries": gold})])
    assert failed["recall"] == 0.0


def test_degraded_ratio_lower_is_better() -> None:
    rs = [_result({}, {"quality": "ok"}), _result({}, {"quality": "degraded"}), _result({})]
    assert evals.DEGRADED_RATIO(rs)["degraded_ratio"] == pytest.approx(2 / 3)
    assert evals.DEGRADED_RATIO.higher_is_better is False


async def test_classify_target_wrapper() -> None:
    async def fixed(case: dict[str, Any]) -> str:
        return "purchase"

    target = evals.make_classify_target(fixed)
    assert (await target({"contract_type": "purchase"}))["correct"] is True
    assert (await target({"contract_type": "lease"}))["correct"] is False


def test_classify_subset_uses_model_target() -> None:
    subsets = {s.name: s for s in evals.subsets()}
    assert subsets["classify"].target is evals.model_classify_target


def test_structured_case_blocks() -> None:
    result = evals.structured_case({"case_id": "nda-001", "file": "files/nda-001.docx"})
    assert result.blocks[0].type == "title"
    assert result.segmentation.quality == "ok"


def test_findings_and_citation_use_workflow_target() -> None:
    subsets = {s.name: s for s in evals.subsets()}
    assert subsets["findings"].target is evals.model_findings_target
    assert subsets["citation"].target is evals.model_findings_target
    assert subsets["citation"].dataset == subsets["findings"].dataset


GOLD = [
    {"checklist_item_id": "PUR-012", "verdict": "missing", "risk_level": "high", "clause_ids": []},
    {
        "checklist_item_id": "RULE-AMOUNT",
        "verdict": "risk",
        "risk_level": "high",
        "clause_ids": ["c-2-1"],
    },
    {
        "checklist_item_id": "PUR-030",
        "verdict": "risk",
        "risk_level": "medium",
        "clause_ids": ["c-5-1"],
    },
    {"checklist_item_id": "PUR-040", "verdict": "ok", "risk_level": "low", "clause_ids": []},
]


def test_finding_matches_rules() -> None:
    assert evals.finding_matches({"checklist_item_id": "PUR-012", "clause_ids": ["c-9"]}, GOLD[0])
    assert evals.finding_matches(
        {"checklist_item_id": "RULE-AMOUNT", "clause_ids": ["c-2", "c-2-1"]}, GOLD[1]
    )
    assert not evals.finding_matches(
        {"checklist_item_id": "RULE-AMOUNT", "clause_ids": ["c-3-1"]}, GOLD[1]
    )
    assert not evals.finding_matches({"checklist_item_id": "PUR-013", "clause_ids": []}, GOLD[0])


def test_match_is_one_to_one() -> None:
    preds = [
        {"checklist_item_id": "PUR-012", "clause_ids": []},
        {"checklist_item_id": "PUR-012", "clause_ids": []},
    ]
    assert evals.match_findings(preds, [GOLD[0]]) == [(0, 0)]


def test_findings_scores() -> None:
    preds = [
        {
            "checklist_item_id": "PUR-012",
            "verdict": "missing",
            "risk_level": "high",
            "clause_ids": [],
        },
        {
            "checklist_item_id": "RULE-AMOUNT",
            "verdict": "risk",
            "risk_level": "medium",
            "clause_ids": ["c-2-1"],
        },
        {
            "checklist_item_id": "PUR-099",
            "verdict": "risk",
            "risk_level": "low",
            "clause_ids": ["c-1-1"],
        },
        {"checklist_item_id": "PUR-040", "verdict": "ok", "risk_level": "low", "clause_ids": []},
    ]
    scores = evals.FINDINGS_METRICS([_result({"gold": GOLD}, {"findings": preds})])
    assert scores["recall.high"] == 1.0
    assert scores["recall.medium"] == 0.0
    assert scores["recall.low"] == 0.0  # 没有 low 级 risk/missing 金标准
    assert scores["recall"] == pytest.approx(2 / 3)
    assert scores["precision"] == pytest.approx(2 / 3)  # ok 结论不计入
    assert scores["level_agreement"] == 0.5


def test_findings_scores_failed_case() -> None:
    scores = evals.FINDINGS_METRICS([_result({"gold": GOLD})])
    assert scores["recall"] == 0.0
    assert scores["precision"] == 0.0


async def test_law_search_target_and_metrics() -> None:
    corpus = {"违约金": [("civil-code-2020", "577"), ("civil-code-2020", "585")]}

    async def search(query: str, top_k: int) -> list[dict[str, Any]]:
        assert top_k == evals.LAW_SEARCH_TOP_K
        hits = corpus.get(query, [])
        return [{"law_id": law, "article_no": no, "score": 1.0} for law, no in hits]

    target = evals.make_law_search_target(search)
    hit_case = {"query": "违约金", "expected": [{"law_id": "civil-code-2020", "article_no": "585"}]}
    miss_case = {"query": "租赁", "expected": [{"law_id": "civil-code-2020", "article_no": "705"}]}
    results = [
        _result(hit_case, await target(hit_case)),
        _result(miss_case, await target(miss_case)),
    ]
    subset = {s.name: s for s in evals.subsets()}["law_search"]
    scores: dict[str, float] = {}
    for metric in subset.metrics:
        scores |= metric.fn(results)
    assert scores == {"recall@5": 0.5, "mrr@10": 0.25}
    assert subset.target is evals.mcp_law_search_target


def test_law_search_dataset_size() -> None:
    import json
    from pathlib import Path

    path = Path(__file__).resolve().parents[4] / "evals" / "contract-review" / "law_search.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    assert len(rows) >= 40
    assert all(r["expected"] and r["query"] for r in rows)


PURCHASE_CASE = {"case_id": "purchase-001", "file": "files/purchase-001.docx",
                 "contract_type": "purchase", "stance": "party_a"}  # fmt: skip
WORKFLOW_RULES: list[dict[str, Any]] = [
    {"match": {"contains": ["请开始深审"]},
     "response": {"content": {"action": "search_law", "args": {"query": "预付款"}}}},
    {"match": {"contains": ["工具结果（"]},
     "response": {"content": {"action": "finish", "conclusion": {
         "verdict": "risk", "risk_level": "high", "clause_ids": ["c-3-1"],
         "quote": "甲方于合同签订后五个工作日内支付合同总价的100%", "reason": "全额预付",
         "suggestion": "分期", "law_refs": [{"law_id": "civil-code-2020", "article_no": "1"}]}}}},
    {"match": {"contains": ["逐项审查下列清单项"]}, "response": {"content": {"results": [
        {"item_id": "PUR-005", "verdict": "risk", "risk_level": "high", "clause_ids": ["c-3-1"],
         "quote": "甲方于合同签订后五个工作日内支付合同总价的100%", "reason": "全额预付",
         "suggestion": "分期"},
        {"item_id": "PUR-012", "verdict": "missing", "risk_level": "high", "clause_ids": [],
         "quote": None, "reason": "无验收", "suggestion": "补充"},
        {"item_id": "PUR-015", "verdict": "risk", "risk_level": "low", "clause_ids": ["c-7-2"],
         "quote": "编造的仲裁条款原文内容", "reason": "x", "suggestion": "y"},
    ]}}},
]  # fmt: skip


class NoLaw:
    async def search_law(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        return []

    async def get_article(self, law_id: str, article_no: str) -> dict[str, Any]:
        return {"found": False}


async def test_run_workflow_case_and_metrics(make_settings: Callable[..., Settings]) -> None:
    llm = GatewayLLM(Gateway(make_settings(), backend=FakeLLM(WORKFLOW_RULES)))
    out = await evals.run_workflow_case(PURCHASE_CASE, llm=llm, law=NoLaw())
    items = {f["checklist_item_id"] for f in out["findings"]}
    assert {"PUR-005", "PUR-012", "RULE-AMOUNT"} <= items
    assert "PUR-015" not in items
    citation = out["citation"]
    assert citation["dropped"] == 1 and citation["total"] > citation["output"] > 0
    # PUR-005、PUR-012 都送 Agent 深审，引用了工具没有返回过的法条 → law_unverified，不计入通过
    assert citation["passed"] == citation["output"] - 2

    case = {**PURCHASE_CASE, "gold": [
        {"checklist_item_id": "PUR-005", "verdict": "risk", "risk_level": "high",
         "clause_ids": ["c-3-1"]},
        {"checklist_item_id": "RULE-AMOUNT", "verdict": "risk", "risk_level": "high",
         "clause_ids": ["c-2-1"]},
    ]}  # fmt: skip
    subsets = {s.name: s for s in evals.subsets()}
    result = [_result(case, out)]
    scores = subsets["findings"].metrics[0].fn(result)
    assert scores["recall.high"] == 1.0
    citation_scores: dict[str, float] = {}
    for metric in subsets["citation"].metrics:
        citation_scores |= metric.fn(result)
    assert citation_scores["pass_rate"] == pytest.approx(
        (citation["output"] - 2) / citation["output"]
    )
    assert citation_scores["dropped_ratio_max"] == pytest.approx(1 / citation["total"])
    assert not subsets["citation"].metrics[1].higher_is_better


def test_seed_checklists_cover_all_types() -> None:
    assert len(evals.seed_checklists()) == 8
