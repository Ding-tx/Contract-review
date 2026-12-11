"""Prompt 模板管理（docs/02-工程规范.md §11）。

模板放在 ``<package>/prompts/<name>.<version>.jinja2``，代码中用
``PromptRegistry("contract_review").render("checklist_item", version="v1", **vars)`` 渲染。
"""

from __future__ import annotations

import re
from importlib import resources
from pathlib import Path
from typing import Any

from jinja2 import BaseLoader, Environment, StrictUndefined, TemplateNotFound

_VERSION = re.compile(r"^v\d+$")


class PromptNotFoundError(LookupError):
    """模板不存在。"""


class _DirLoader(BaseLoader):
    def __init__(self, root: Any) -> None:
        self.root = root

    def get_source(self, environment: Environment, template: str) -> tuple[str, None, Any]:
        path = self.root.joinpath(template)
        if not path.is_file():
            raise TemplateNotFound(template)
        return path.read_text(encoding="utf-8"), None, lambda: True


class PromptRegistry:
    """按包（或目录）和版本加载 Jinja2 模板；未定义变量直接报错。"""

    def __init__(self, package: str | None = None, *, directory: Path | None = None) -> None:
        """``package`` 为导入名（读取其 ``prompts/`` 子目录），或直接给 ``directory``。"""
        if (package is None) == (directory is None):
            raise ValueError("package 与 directory 必须且只能给一个")
        root: Any = directory if directory is not None else resources.files(package) / "prompts"
        self._root = root
        self._env = Environment(
            loader=_DirLoader(root),
            undefined=StrictUndefined,
            autoescape=False,  # noqa: S701 - 渲染的是 Prompt 文本，不是 HTML
            keep_trailing_newline=True,
            trim_blocks=True,  # 去掉文件头 {# owner ... #} 注释后的换行
            lstrip_blocks=True,
        )

    def versions(self, name: str) -> list[str]:
        """列出某个模板的全部版本（按数字升序）。"""
        found = []
        for entry in self._root.iterdir():
            stem = entry.name.removesuffix(".jinja2")
            base, _, version = stem.rpartition(".")
            if entry.name.endswith(".jinja2") and base == name and _VERSION.match(version):
                found.append(version)
        return sorted(found, key=lambda v: int(v[1:]))

    def render(self, name: str, version: str = "v1", **variables: Any) -> str:
        """渲染 ``<name>.<version>.jinja2``。"""
        if not _VERSION.match(version):
            raise ValueError(f"版本号格式应为 v<数字>：{version!r}")
        try:
            template = self._env.get_template(f"{name}.{version}.jinja2")
        except TemplateNotFound:
            raise PromptNotFoundError(f"{name}.{version}") from None
        return template.render(**variables)
