"""contract-review 评测注册（docs/design/评测与验收.md，docs/02-工程规范.md §10）。

子集：
- segmentation：评测集 parsed.json → Block → 条款树，
  指标为条款边界 F1（``(clause_id, 起, 止)`` 三元组）。
- classify：合同类型识别准确率。识别器由 CR-10 接入，接入前每个样例报"未实现"。
- findings：风险召回 / 精确率 / 等级一致率，按 ``reviewed`` 区分金标准是否经人工审核。
  审查 workflow 由 CR-14 接入，接入前每个样例报"未实现"。

报告按 ``tags``（合同类型、docx / pdf / scanned）分组。
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from adp_eval_kit import CaseResult, Metric, Subset, accuracy, register

from contract_review.domain.parsing.pipeline import structure
from contract_review.domain.parsing.segmenter import boundaries
from contract_review.infra.docx_content import read_paragraphs
from contract_review.infra.fake_parser import FakeParser, default_fixture_dir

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


def segmentation_target(case: dict[str, Any]) -> dict[str, Any]:
    """按评测集的 parsed.json 切分，返回预测的条款边界。"""
    items = FakeParser().load_case(str(case["case_id"]))
    path = _case_file(case)
    paragraphs = read_paragraphs(path.read_bytes()) if path.suffix.lower() == ".docx" else None
    result = structure(items, paragraphs)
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

Classifier = Callable[[dict[str, Any]], str]


def _not_implemented(task: str) -> Callable[[dict[str, Any]], Any]:
    def run(case: dict[str, Any]) -> Any:
        raise NotImplementedError(f"{task} 尚未接入")

    return run


def make_classify_target(classifier: Classifier) -> Callable[[dict[str, Any]], dict[str, Any]]:
    """把"样例 → 合同类型"的识别函数包装成评测 target。"""

    def target(case: dict[str, Any]) -> dict[str, Any]:
        predicted = classifier(case)
        return {"predicted": predicted, "correct": predicted == case["contract_type"]}

    return target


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
            target=classify_target or _not_implemented("合同类型识别（CR-10）"),
            metrics=[accuracy("correct")],
            group_by=["tags"],
        ),
        Subset(
            name="findings",
            dataset=f"{DATA_DIR}/findings.jsonl",
            target=findings_target or _not_implemented("审查 workflow（CR-14）"),
            metrics=[FINDINGS_METRICS],
            group_by=["reviewed", "tags"],
        ),
    ]


register(PROJECT, subsets())
