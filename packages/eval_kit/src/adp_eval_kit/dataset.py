"""评测数据集读取（JSONL，一行一个样例）。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class DatasetError(ValueError):
    """数据集格式错误。"""


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    """读取 JSONL；空行跳过；每行必须是 JSON 对象，行号写进错误信息。"""
    cases: list[dict[str, Any]] = []
    for lineno, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError as exc:
            raise DatasetError(f"{path}:{lineno} 不是合法 JSON：{exc.msg}") from None
        if not isinstance(item, dict):
            raise DatasetError(f"{path}:{lineno} 必须是 JSON 对象")
        cases.append(item)
    return cases


def case_id(case: dict[str, Any], index: int) -> str:
    """样例标识：优先 ``case_id``，其次 ``query``，否则用序号。"""
    return str(case.get("case_id") or case.get("query") or f"#{index}")
