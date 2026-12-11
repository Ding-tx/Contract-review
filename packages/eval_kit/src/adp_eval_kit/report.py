"""报告输出（json + md）与 baseline 比较（docs/02-工程规范.md §10）。

baseline 键名 = ``<subset>.<metric>[.<group>]``。比较规则：
- 键以 ``_max`` 结尾：去掉后缀得到指标名，结果必须 ≤ 阈值；
- 产出该键的指标声明 ``higher_is_better=False``：结果必须 ≤ 阈值；
- 其余：结果必须 ≥ 阈值。
只比较本次运行过的子集；运行过的子集缺少 baseline 中的指标视为失败。
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from adp_eval_kit.runner import SubsetReport


@dataclass(frozen=True)
class Check:
    """一条 baseline 比较结果。"""

    key: str
    threshold: float
    value: float | None
    direction: str  # ">=" 或 "<="
    status: str  # pass / fail / missing / skipped

    @property
    def failed(self) -> bool:
        """是否导致评测失败。"""
        return self.status in ("fail", "missing")


def compare(reports: list[SubsetReport], baseline: dict[str, float]) -> list[Check]:
    """逐条比较 baseline。"""
    values: dict[str, float] = {}
    lower: set[str] = set()
    for rep in reports:
        values.update(rep.metrics)
        for bucket in rep.groups.values():
            values.update(bucket)
        lower |= rep.lower_is_better
    ran = {rep.name for rep in reports}
    checks: list[Check] = []
    for key, threshold in sorted(baseline.items()):
        metric_key = key.removesuffix("_max")
        upper = key.endswith("_max") or metric_key in lower
        direction = "<=" if upper else ">="
        if metric_key.split(".", 1)[0] not in ran:
            checks.append(Check(key, threshold, None, direction, "skipped"))
            continue
        value = values.get(metric_key)
        if value is None:
            checks.append(Check(key, threshold, None, direction, "missing"))
            continue
        ok = value <= threshold if upper else value >= threshold
        checks.append(Check(key, threshold, value, direction, "pass" if ok else "fail"))
    return checks


def _fmt(v: float | None) -> str:
    return "—" if v is None else f"{v:.4g}"


def render_markdown(project: str, reports: list[SubsetReport], checks: list[Check]) -> str:
    """生成 Markdown 报告。"""
    lines = [f"# 评测报告 · {project}", ""]
    failed = [c for c in checks if c.failed]
    lines.append(f"结论：{'❌ 未达到 baseline' if failed else '✅ 达到 baseline'}")
    lines += ["", "## baseline 比较", "", "| 指标 | 结果 | 阈值 | 状态 |", "|---|---|---|---|"]
    for c in checks:
        lines.append(f"| {c.key} | {_fmt(c.value)} | {c.direction} {c.threshold:g} | {c.status} |")
    for rep in reports:
        lines += [
            "",
            f"## 子集 {rep.name}",
            "",
            f"样例 {rep.cases} 个，失败 {len(rep.errors)} 个，耗时 {rep.duration_s:.1f}s",
            "",
            "| 指标 | 值 |",
            "|---|---|",
        ]
        lines += [f"| {k} | {_fmt(v)} |" for k, v in sorted(rep.metrics.items())]
        for group, bucket in sorted(rep.groups.items()):
            lines += ["", f"### 分组 {group}", "", "| 指标 | 值 |", "|---|---|"]
            lines += [f"| {k} | {_fmt(v)} |" for k, v in sorted(bucket.items())]
        if rep.errors:
            lines += ["", "### 失败样例", ""]
            lines += [f"- `{e['case_id']}`：{e['error'][:200]}" for e in rep.errors]
    return "\n".join(lines) + "\n"


def write_reports(
    project: str, reports: list[SubsetReport], checks: list[Check], out_dir: Path
) -> tuple[Path, Path]:
    """写 ``<out>/<时间戳>.json`` 与 ``.md``，返回两个路径。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    data: dict[str, Any] = {
        "project": project,
        "created_at": datetime.now(UTC).isoformat(),
        "passed": not any(c.failed for c in checks),
        "subsets": [{**asdict(r), "lower_is_better": sorted(r.lower_is_better)} for r in reports],
        "baseline": [asdict(c) for c in checks],
    }
    json_path = out_dir / f"{stamp}.json"
    md_path = out_dir / f"{stamp}.md"
    json_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(render_markdown(project, reports, checks), encoding="utf-8")
    return json_path, md_path
