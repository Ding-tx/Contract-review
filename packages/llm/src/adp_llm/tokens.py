"""token 统计与粗略估算（ADR-0002：Gateway 负责 token 统计）。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_CJK = re.compile(r"[㐀-鿿豈-﫿　-〿＀-￯]")


def estimate_tokens(text: str) -> int:
    """粗略估算 token 数：中日韩字符与全角标点按 1 个，其余按每 4 个字符 1 个。

    只用于输入预检与日志，计费 / 统计以端点返回的 usage 为准。
    """
    cjk = len(_CJK.findall(text))
    other = len(text) - cjk
    return cjk + (other + 3) // 4


@dataclass
class Usage:
    """一次或多次调用的 token 用量。"""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    calls: int = 0

    @property
    def total_tokens(self) -> int:
        """总 token 数。"""
        return self.prompt_tokens + self.completion_tokens

    def add(self, prompt_tokens: int, completion_tokens: int) -> None:
        """累加一次调用的用量。"""
        self.prompt_tokens += prompt_tokens
        self.completion_tokens += completion_tokens
        self.calls += 1


@dataclass
class UsageTracker:
    """按逻辑模型名汇总用量。"""

    by_model: dict[str, Usage] = field(default_factory=dict)

    def record(self, model: str, prompt_tokens: int, completion_tokens: int) -> None:
        """记录一次调用。"""
        self.by_model.setdefault(model, Usage()).add(prompt_tokens, completion_tokens)
