"""主键生成：UUIDv7（RFC 9562，时间有序，利于 B-tree 索引；docs/design/数据模型.md）。"""

from __future__ import annotations

import os
import time
import uuid


def uuid7(timestamp_ms: int | None = None) -> uuid.UUID:
    """生成 UUIDv7：48 位毫秒时间戳 + 版本 7 + 74 位随机数（Python 3.14 前标准库没有）。"""
    ms = time.time_ns() // 1_000_000 if timestamp_ms is None else timestamp_ms
    if not 0 <= ms < 1 << 48:
        raise ValueError("timestamp_ms 超出 48 位范围")
    rand = int.from_bytes(os.urandom(10), "big")  # 80 位，取 74 位
    value = (ms << 80) | (0x7 << 76) | (((rand >> 62) & 0xFFF) << 64) | (0b10 << 62)
    value |= rand & ((1 << 62) - 1)
    return uuid.UUID(int=value)
