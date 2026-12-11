"""``python -m adp_eval_kit.cli run --project <P> [--subset S] [--limit N]``。

退出码：0 达到 baseline；1 有指标低于 baseline；2 配置错误（项目 / 子集 / 数据集）。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from adp_eval_kit.dataset import DatasetError
from adp_eval_kit.registry import RegistryError, load_project
from adp_eval_kit.report import compare, write_reports
from adp_eval_kit.runner import SubsetReport, run_subset


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="adp_eval_kit.cli", description="运行评测并与 baseline 比较"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run")
    run.add_argument("--project", required=True)
    run.add_argument("--subset", action="append", help="可重复；不填运行全部子集")
    run.add_argument("--out", type=Path, help="报告目录，默认 reports/<project>")
    run.add_argument("--limit", type=int, help="每个子集只跑前 N 个样例（冒烟）")
    run.add_argument("--concurrency", type=int, default=4)
    run.add_argument("--registry", type=Path, default=Path("evals/registry.yaml"))
    run.add_argument("--baseline", type=Path, help="默认 evals/<project>/baseline.json")
    run.add_argument("--root", type=Path, default=Path("."), help="数据集路径的根目录")
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI 入口。"""
    args = _parser().parse_args(argv)
    try:
        subsets = load_project(args.project, args.registry)
        names = args.subset or sorted(subsets)
        unknown = [n for n in names if n not in subsets]
        if unknown:
            raise RegistryError(
                f"未注册的子集：{', '.join(unknown)}（已注册：{', '.join(sorted(subsets))}）"
            )
        baseline_path = args.baseline or Path("evals") / args.project / "baseline.json"
        baseline: dict[str, float] = json.loads(baseline_path.read_text(encoding="utf-8"))
        reports: list[SubsetReport] = [
            asyncio.run(
                run_subset(subsets[n], args.root, limit=args.limit, concurrency=args.concurrency)
            )
            for n in names
        ]
    except (RegistryError, DatasetError, FileNotFoundError) as exc:
        print(f"评测配置错误：{exc}", file=sys.stderr)
        return 2

    checks = compare(reports, baseline)
    json_path, md_path = write_reports(
        args.project, reports, checks, args.out or Path("reports") / args.project
    )
    failed = [c for c in checks if c.failed]
    for c in checks:
        if c.status != "skipped":
            value = "—" if c.value is None else f"{c.value:.4g}"
            print(f"[{c.status:>7}] {c.key} = {value}（{c.direction} {c.threshold:g}）")
    print(f"报告：{json_path}  {md_path}")
    if args.limit is not None:
        print(f"注意：--limit {args.limit} 只跑了部分样例，结果仅供冒烟参考")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
