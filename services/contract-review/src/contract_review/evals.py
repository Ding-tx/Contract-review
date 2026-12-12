"""contract-review 评测注册（docs/design/评测与验收.md，docs/02-工程规范.md §10）。

子集：
- segmentation：评测集 parsed.json → Block → 条款树，
  指标为条款边界 F1（``(clause_id, 起, 止)`` 三元组）。
- classify：合同类型识别准确率。调用真实模型（``ADP_LLM_ENDPOINTS`` 中的 chat-fast）；
  没有配置端点时每个样例报错、准确率为 0。
- findings：风险召回 / 精确率 / 等级一致率，按 ``reviewed`` 区分金标准是否经人工审核。
  审查 workflow 由 CR-18 / CR-19 接入，接入前每个样例报"未实现"。
- law_search：法规检索 Recall@5、MRR@10。经 MCP 调 ``search_law``（``CR_MCP_LAW_URL`` /
  ``CR_MCP_LAW_TOKEN``），需要先起 mcp-law-search 并导入法规库。

报告按 ``tags``（合同类型、docx / pdf / scanned）分组。
"""

from __future__ import annotations

import functools
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any

from adp_eval_kit import CaseResult, Metric, Subset, accuracy, mrr_at_k, recall_at_k, register
from adp_llm import Gateway
from adp_mcp_kit import McpClient

from contract_review.domain.classify import classify_contract
from contract_review.domain.parsing.pipeline import Structured, structure
from contract_review.domain.parsing.segmenter import boundaries
from contract_review.infra.docx_content import read_paragraphs
from contract_review.infra.fake_parser import FakeParser, default_fixture_dir
from contract_review.infra.llm import GatewayLLM, prompt_registry
from contract_review.settings import Settings

PROJECT = "contract-review"
DATA_DIR = "evals/contract-review"
FINDING_VERDICTS = ("risk", "missing")
RISK_LEVELS = ("high", "medium", "low")

Triple = tuple[str, str, str]


def _ratio(num: float, den: float) -> float:
    return num / den if den else 0.0


def _case_file(case: dict[str, Any]) -> Path:
    files = default_fixture_dir()
    if files is None:
        raise FileNotFoundError("找不到 evals/contract-review/files")
    return files.parent / str(case["file"])


# ---------------------------------------------------------------- segmentation


def structured_case(case: dict[str, Any]) -> Structured:
    """评测样例 → Block + 条款树（mock 解析，与 ``CR_MINERU_MODE=mock`` 一致）。"""
    items = FakeParser().load_case(str(case["case_id"]))
    path = _case_file(case)
    paragraphs = read_paragraphs(path.read_bytes()) if path.suffix.lower() == ".docx" else None
    return structure(items, paragraphs)


def segmentation_target(case: dict[str, Any]) -> dict[str, Any]:
    """按评测集的 parsed.json 切分，返回预测的条款边界。"""
    result = structured_case(case)
    return {
        "boundaries": boundaries(result.segmentation),
        "quality": result.segmentation.quality,
        "align_rate": result.alignment.rate if result.alignment else None,
    }


def _triples(rows: Sequence[dict[str, Any]]) -> set[Triple]:
    return {(str(b["clause_id"]), str(b["start_block_id"]), str(b["end_block_id"])) for b in rows}


def _segmentation_scores(results: Sequence[CaseResult]) -> dict[str, float]:
    tp = fp = fn = 0
    for r in results:
        gold = _triples(r.case.get("boundaries", []))
        pred = _triples(r.output.get("boundaries", [])) if r.ok else set()
        tp += len(gold & pred)
        fp += len(pred - gold)
        fn += len(gold - pred)
    precision, recall = _ratio(tp, tp + fp), _ratio(tp, tp + fn)
    return {
        "f1": _ratio(2 * precision * recall, precision + recall),
        "precision": precision,
        "recall": recall,
    }


SEGMENTATION_F1 = Metric("f1", _segmentation_scores)
DEGRADED_RATIO = Metric(
    "degraded_ratio",
    lambda rs: {
        "degraded_ratio": _ratio(
            sum(1 for r in rs if not r.ok or r.output.get("quality") != "ok"), len(rs)
        )
    },
    higher_is_better=False,
)


# ---------------------------------------------------------------- classify

Classifier = Callable[[dict[str, Any]], Awaitable[str]]


def _not_implemented(task: str) -> Callable[[dict[str, Any]], Any]:
    def run(case: dict[str, Any]) -> Any:
        raise NotImplementedError(f"{task} 尚未接入")

    return run


def make_classify_target(
    classifier: Classifier,
) -> Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]:
    """把"样例 → 合同类型"的异步识别函数包装成评测 target。"""

    async def target(case: dict[str, Any]) -> dict[str, Any]:
        predicted = await classifier(case)
        return {"predicted": predicted, "correct": predicted == case["contract_type"]}

    return target


@functools.cache
def _model_classifier() -> Classifier:
    settings = Settings()
    llm = GatewayLLM(Gateway(settings))
    prompts = prompt_registry()
    version = settings.prompt_version("classify")

    async def classify(case: dict[str, Any]) -> str:
        blocks = structured_case(case).blocks
        result = await classify_contract(llm, prompts, blocks, version=version)
        return result.contract_type

    return classify


async def model_classify_target(case: dict[str, Any]) -> dict[str, Any]:
    """真实模型识别（按 Settings 中的端点与 Prompt 版本）。"""
    return await make_classify_target(_model_classifier())(case)


# ---------------------------------------------------------------- law_search

LawSearch = Callable[[str, int], Awaitable[list[dict[str, Any]]]]
LAW_SEARCH_TOP_K = 10


def article_id(item: dict[str, Any]) -> str:
    """法条标识：``law_id#article_no``（评测集 expected 与 search_law 结果共用）。"""
    return f"{item['law_id']}#{item['article_no']}"


def make_law_search_target(
    search: LawSearch,
) -> Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]:
    """把"查询 → 结果列表"的检索函数包装成评测 target（输出 ``ranked``）。"""

    async def target(case: dict[str, Any]) -> dict[str, Any]:
        results = await search(case["query"], LAW_SEARCH_TOP_K)
        return {"ranked": [{"law_id": r["law_id"], "article_no": r["article_no"]} for r in results]}

    return target


async def _mcp_search(query: str, top_k: int) -> list[dict[str, Any]]:
    settings = Settings()
    client = McpClient(settings.mcp_law_url, settings.mcp_law_token.get_secret_value())
    out = await client.call("search_law", {"query": query, "top_k": top_k})
    return list(out["results"])


mcp_law_search_target = make_law_search_target(_mcp_search)


# ---------------------------------------------------------------- findings


def finding_matches(pred: dict[str, Any], gold: dict[str, Any]) -> bool:
    """评测与验收 §3：checklist_item_id 相同，且 clause_ids 有交集（缺失类不要求条款）。"""
    if pred.get("checklist_item_id") != gold.get("checklist_item_id"):
        return False
    if gold.get("verdict") == "missing":
        return True
    return bool(set(pred.get("clause_ids") or []) & set(gold.get("clause_ids") or []))


def match_findings(
    preds: Sequence[dict[str, Any]], golds: Sequence[dict[str, Any]]
) -> list[tuple[int, int]]:
    """一对一贪心匹配，返回 ``(预测下标, 金标准下标)``。"""
    used: set[int] = set()
    pairs: list[tuple[int, int]] = []
    for gi, gold in enumerate(golds):
        for pi, pred in enumerate(preds):
            if pi not in used and finding_matches(pred, gold):
                used.add(pi)
                pairs.append((pi, gi))
                break
    return pairs


def _findings_scores(results: Sequence[CaseResult]) -> dict[str, float]:
    gold_total = {lvl: 0 for lvl in RISK_LEVELS}
    gold_hit = {lvl: 0 for lvl in RISK_LEVELS}
    pred_total = pred_hit = same_level = 0
    for r in results:
        golds = [g for g in r.case.get("gold", []) if g.get("verdict") in FINDING_VERDICTS]
        preds = [
            p
            for p in (r.output.get("findings", []) if r.ok else [])
            if p.get("verdict") in FINDING_VERDICTS
        ]
        pairs = match_findings(preds, golds)
        for g in golds:
            gold_total[g["risk_level"]] = gold_total.get(g["risk_level"], 0) + 1
        for pi, gi in pairs:
            level = golds[gi]["risk_level"]
            gold_hit[level] = gold_hit.get(level, 0) + 1
            same_level += preds[pi].get("risk_level") == level
        pred_total += len(preds)
        pred_hit += len(pairs)
    scores = {f"recall.{lvl}": _ratio(gold_hit[lvl], gold_total[lvl]) for lvl in RISK_LEVELS}
    scores["recall"] = _ratio(sum(gold_hit.values()), sum(gold_total.values()))
    scores["precision"] = _ratio(pred_hit, pred_total)
    scores["level_agreement"] = _ratio(same_level, pred_hit)
    return scores


FINDINGS_METRICS = Metric("findings", _findings_scores)


# ---------------------------------------------------------------- 注册


def subsets(
    *,
    classify_target: Callable[[dict[str, Any]], Any] | None = None,
    findings_target: Callable[[dict[str, Any]], Any] | None = None,
    law_search_target: Callable[[dict[str, Any]], Any] | None = None,
) -> list[Subset]:
    """构造子集；后续任务接入真实 target 时传入。"""
    return [
        Subset(
            name="segmentation",
            dataset=f"{DATA_DIR}/segmentation.jsonl",
            target=segmentation_target,
            metrics=[SEGMENTATION_F1, DEGRADED_RATIO],
            group_by=["tags", "numbering"],
        ),
        Subset(
            name="classify",
            dataset=f"{DATA_DIR}/classify.jsonl",
            target=classify_target or model_classify_target,
            metrics=[accuracy("correct")],
            group_by=["tags"],
        ),
        Subset(
            name="findings",
            dataset=f"{DATA_DIR}/findings.jsonl",
            target=findings_target or _not_implemented("审查 workflow（CR-18）"),
            metrics=[FINDINGS_METRICS],
            group_by=["reviewed", "tags"],
        ),
        Subset(
            name="law_search",
            dataset=f"{DATA_DIR}/law_search.jsonl",
            target=law_search_target or mcp_law_search_target,
            metrics=[recall_at_k(5, article_id), mrr_at_k(10, article_id)],
            group_by=["tags"],
        ),
    ]


register(PROJECT, subsets())
