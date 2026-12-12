"""BM25 预分词（jieba 搜索引擎模式），结果以空格连接后交给 ``to_tsvector('simple', …)``。"""

from __future__ import annotations

import logging
import re
import warnings
from functools import cache
from typing import Any

_KEEP = re.compile(r"[\w一-鿿]")


@cache
def _jieba() -> Any:
    with warnings.catch_warnings():  # jieba 0.42 的正则字面量在 Python 3.12 有 SyntaxWarning
        warnings.simplefilter("ignore", SyntaxWarning)
        import jieba

    jieba.setLogLevel(logging.WARNING)
    jieba.initialize()
    return jieba


def tokenize(text: str) -> list[str]:
    """分词并去掉标点、空白（保留中英文与数字）。"""
    return [t for t in _jieba().cut_for_search(text) if t.strip() and _KEEP.search(t)]


def to_search_text(text: str) -> str:
    """供 tsvector / tsquery 使用的空格分隔文本。"""
    return " ".join(tokenize(text))
