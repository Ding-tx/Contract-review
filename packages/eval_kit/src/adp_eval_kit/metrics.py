"""指标定义与通用指标（项目特有指标在服务的 ``evals.py`` 中定义）。

指标是 ``Metric(name, fn, higher_is_better)``：``fn(results)`` 返回 ``{键: 值}``，
键会被加上子集名前缀，如 ``findings.recall.high``。
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any


@dataclass
class CaseResult:
    """一个样例的运行结果。"""

    case_id: str
    case: dict[str, Any]
    output: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    duration_s: float = 0.0

    @property
    def ok(self) -> bool:
        """target 是否正常返回。"""
        return self.error is None


MetricFn = Callable[[Sequence[CaseResult]], dict[str, float]]


@dataclass(frozen=True)
class Metric:
    """一个指标；``higher_is_better=False`` 表示与 baseline 比较时阈值是上限。"""

    name: str
    fn: MetricFn
    higher_is_better: bool = True

    def __call__(self, results: Sequence[CaseResult]) -> dict[str, float]:
        """计算指标。"""
        return self.fn(results)


def _ratio(num: float, den: float) -> float:
    return num / den if den else 0.0


def accuracy(key: str = "correct") -> Metric:
    """``output[key]`` 为真的比例（target 报错的样例算错）。"""
    return Metric(
        "accuracy",
        lambda rs: {"accuracy": _ratio(sum(1 for r in rs if r.ok and r.output.get(key)), len(rs))},
    )


def _ranked_ids(r: CaseResult, id_fn: Callable[[Any], str]) -> list[str]:
    return [id_fn(x) for x in r.output.get("ranked", [])] if r.ok else []


def recall_at_k(k: int, id_fn: Callable[[Any], str] = str) -> Metric:
    """检索 Recall@k：``case["expected"]`` 中出现在 ``output["ranked"][:k]`` 的比例，样例间平均。"""

    def fn(rs: Sequence[CaseResult]) -> dict[str, float]:
        scores = []
        for r in rs:
            expected = {id_fn(x) for x in r.case.get("expected", [])}
            top = set(_ranked_ids(r, id_fn)[:k])
            scores.append(_ratio(len(expected & top), len(expected)))
        return {f"recall@{k}": _ratio(sum(scores), len(scores))}

    return Metric(f"recall@{k}", fn)


def mrr_at_k(k: int, id_fn: Callable[[Any], str] = str) -> Metric:
    """MRR@k：第一个命中的倒数排名，样例间平均。"""

    def fn(rs: Sequence[CaseResult]) -> dict[str, float]:
        scores = []
        for r in rs:
            expected = {id_fn(x) for x in r.case.get("expected", [])}
            rr = 0.0
            for rank, item in enumerate(_ranked_ids(r, id_fn)[:k], 1):
                if item in expected:
                    rr = 1.0 / rank
                    break
            scores.append(rr)
        return {f"mrr@{k}": _ratio(sum(scores), len(scores))}

    return Metric(f"mrr@{k}", fn)


def percentile(values: Sequence[float], pct: float) -> float:
    """最近秩法分位数（pct 取 0 到 100）。"""
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100 * len(ordered)))
    return ordered[rank - 1]


def p95_seconds(name: str = "p95_seconds") -> Metric:
    """target 耗时的 P95（秒），越低越好。"""
    return Metric(
        name,
        lambda rs: {name: percentile([r.duration_s for r in rs], 95)},
        higher_is_better=False,
    )
