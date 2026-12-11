"""评测注册：服务在 ``src/<pkg>/evals.py`` 中调用 ``register``（docs/02-工程规范.md §10）。"""

from __future__ import annotations

import importlib
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from adp_eval_kit.metrics import Metric

Target = Callable[[dict[str, Any]], dict[str, Any] | Awaitable[dict[str, Any]]]


class RegistryError(LookupError):
    """项目或子集未注册、registry.yaml 配置错误。"""


@dataclass(frozen=True)
class Subset:
    """一个评测子集：数据集 + 被测函数 + 指标 + 分组字段。"""

    name: str
    dataset: str
    target: Target
    metrics: Sequence[Metric]
    group_by: Sequence[str] = field(default_factory=tuple)


_PROJECTS: dict[str, dict[str, Subset]] = {}


def register(project: str, subsets: Sequence[Subset]) -> None:
    """注册项目的子集（同名子集后注册覆盖先注册，便于重复导入）。"""
    bucket = _PROJECTS.setdefault(project, {})
    for subset in subsets:
        bucket[subset.name] = subset


def load_project(project: str, registry_path: Path) -> dict[str, Subset]:
    """按 ``evals/registry.yaml`` 导入项目模块并返回其子集。"""
    mapping = yaml.safe_load(Path(registry_path).read_text(encoding="utf-8")) or {}
    module = mapping.get(project)
    if not module:
        raise RegistryError(f"{registry_path} 中没有项目 {project}")
    try:
        importlib.import_module(str(module))
    except ModuleNotFoundError as exc:
        raise RegistryError(f"无法导入评测模块 {module}：{exc}") from None
    subsets = _PROJECTS.get(project)
    if not subsets:
        raise RegistryError(f"模块 {module} 没有为项目 {project} 注册任何子集")
    return dict(subsets)


def clear_registry() -> None:
    """清空注册表（测试用）。"""
    _PROJECTS.clear()
