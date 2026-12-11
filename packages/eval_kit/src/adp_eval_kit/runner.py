"""评测运行器：并发执行子集样例、按 group_by 分组汇总指标。"""

from __future__ import annotations

import asyncio
import inspect
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from adp_core.logging import get_logger

from adp_eval_kit.dataset import case_id, load_jsonl
from adp_eval_kit.metrics import CaseResult
from adp_eval_kit.registry import Subset

_log = get_logger(__name__)


@dataclass
class SubsetReport:
    """一个子集的结果：总体指标、分组指标、失败样例。"""

    name: str
    cases: int
    errors: list[dict[str, str]] = field(default_factory=list)
    metrics: dict[str, float] = field(default_factory=dict)
    groups: dict[str, dict[str, float]] = field(default_factory=dict)
    lower_is_better: set[str] = field(default_factory=set)
    duration_s: float = 0.0


async def _run_case(subset: Subset, idx: int, case: dict[str, Any]) -> CaseResult:
    cid = case_id(case, idx)
    started = time.perf_counter()
    try:
        out = subset.target(case)
        if inspect.isawaitable(out):
            out = await out
        if not isinstance(out, dict):
            raise TypeError(f"target 必须返回 dict，实际为 {type(out).__name__}")
        return CaseResult(cid, case, out, duration_s=time.perf_counter() - started)
    except Exception as exc:  # 样例失败不中断整个评测
        _log.warning(
            "eval_case_failed", subset=subset.name, case_id=cid, exc_type=type(exc).__name__
        )
        return CaseResult(
            cid,
            case,
            error=f"{type(exc).__name__}: {exc}",
            duration_s=time.perf_counter() - started,
        )


def _group_values(case: dict[str, Any], key: str) -> list[str]:
    value = case.get(key)
    if value is None:
        return []
    if isinstance(value, list | tuple | set):
        return [str(v) for v in value]
    return [str(value)]


def summarize(subset: Subset, results: Sequence[CaseResult]) -> SubsetReport:
    """计算总体与分组指标；键为 ``<子集>.<指标键>``，分组再加 ``.<组>``。"""
    report = SubsetReport(name=subset.name, cases=len(results))
    report.errors = [{"case_id": r.case_id, "error": r.error or ""} for r in results if not r.ok]
    for metric in subset.metrics:
        for key, value in metric(results).items():
            full = f"{subset.name}.{key}"
            report.metrics[full] = value
            if not metric.higher_is_better:
                report.lower_is_better.add(full)
    for group_key in subset.group_by:
        group_values = sorted({g for r in results for g in _group_values(r.case, group_key)})
        for gv in group_values:
            members = [r for r in results if gv in _group_values(r.case, group_key)]
            bucket: dict[str, float] = {}
            for metric in subset.metrics:
                for key, v in metric(members).items():
                    bucket[f"{subset.name}.{key}.{gv}"] = v
            report.groups[f"{group_key}={gv}"] = bucket
    return report


async def run_subset(
    subset: Subset,
    root: Path,
    *,
    limit: int | None = None,
    concurrency: int = 4,
) -> SubsetReport:
    """运行一个子集；``limit`` 只取前 N 个样例（快速冒烟）。"""
    cases = load_jsonl(root / subset.dataset)
    if limit is not None:
        cases = cases[:limit]
    semaphore = asyncio.Semaphore(max(1, concurrency))

    async def guarded(idx: int, case: dict[str, Any]) -> CaseResult:
        async with semaphore:
            return await _run_case(subset, idx, case)

    started = time.perf_counter()
    results = await asyncio.gather(*(guarded(i, c) for i, c in enumerate(cases)))
    report = summarize(subset, results)
    report.duration_s = time.perf_counter() - started
    return report
