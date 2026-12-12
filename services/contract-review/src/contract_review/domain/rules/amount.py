"""RULE-AMOUNT：阿拉伯数字金额与中文大写金额不一致（技术设计 §3.3）。

同一段落内，大写金额与紧邻的数字金额（前 30 字内或后 15 字内，中间没有其他金额）
配对比较，差额超过 1 分即报高风险。
大写金额支持 零壹贰叁肆伍陆柒捌玖 / 拾佰仟 / 万 / 亿 / 元(圆) / 角 / 分 / 整(正)。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from contract_review.domain.findings import Finding
from contract_review.domain.rules.base import RuleContext

RULE_ID = "RULE-AMOUNT"
BEFORE_WINDOW = 30
AFTER_WINDOW = 15
TOLERANCE = Decimal("0.01")

_CN_DIGITS = {
    "零": 0, "\u3007": 0, "壹": 1, "贰": 2, "貳": 2, "叁": 3, "參": 3, "肆": 4, "伍": 5,
    "陆": 6, "陸": 6, "柒": 7, "捌": 8, "玖": 9,
}  # fmt: skip
_CN_UNITS = {"拾": 10, "佰": 100, "仟": 1000}
_UPPER_CHARS = "".join(_CN_DIGITS) + "".join(_CN_UNITS) + "万萬亿億元圆圓角分整正"
_UPPER = re.compile(rf"[{_UPPER_CHARS}]{{2,}}")
_HALF = str.maketrans("".join(chr(0xFF10 + i) for i in range(10)) + "，\uff0e", "0123456789,.")
_ARABIC = re.compile(
    r"(?P<cur>[¥￥]\s*)?"
    r"(?P<num>\d{1,3}(?:,\d{3})+|\d+)(?:\.(?P<dec>\d{1,2}))?"
    r"\s*(?P<unit>万|亿)?\s*(?P<yuan>元)?"
)


class AmountParseError(ValueError):
    """不是合法的中文大写金额。"""


def _section(text: str) -> int:
    """万以下的一节：如 "壹仟零伍拾"。"""
    total, digit = 0, None
    for ch in text:
        if ch in _CN_DIGITS:
            digit = _CN_DIGITS[ch]
        elif ch in _CN_UNITS:
            total += (1 if digit is None else digit) * _CN_UNITS[ch]
            digit = None
        else:
            raise AmountParseError(text)
    return total + (digit or 0)


def _integer(text: str) -> int:
    text = text.replace("萬", "万").replace("億", "亿")
    if not text:
        return 0
    if "亿" in text:
        high, _, low = text.rpartition("亿")
        return _integer(high) * 10**8 + _integer(low)
    if "万" in text:
        high, _, low = text.rpartition("万")
        return _integer(high) * 10**4 + _integer(low)
    return _section(text)


def parse_cn_amount(text: str) -> Decimal:
    """中文大写金额 → Decimal（元）。如 "壹佰贰拾捌万元整" → 1280000。"""
    s = text.strip().rstrip("整正").replace("圆", "元").replace("圓", "元")
    if not any(c in s for c in "元角分") or not any(c in _CN_DIGITS or c in _CN_UNITS for c in s):
        raise AmountParseError(text)
    if "元" in s:
        int_part, _, frac = s.partition("元")
    else:
        int_part, frac = "", s
    value = Decimal(_integer(int_part))
    digit: int | None = None
    for ch in frac:
        if ch in _CN_DIGITS:
            digit = _CN_DIGITS[ch]
        elif ch in "角分" and digit is not None:
            value += Decimal(digit) * (Decimal("0.1") if ch == "角" else Decimal("0.01"))
            digit = None
        else:
            raise AmountParseError(text)
    if digit:  # 末尾多出的数字（如 "伍元叁"）
        raise AmountParseError(text)
    return value


@dataclass(frozen=True)
class _Amount:
    start: int
    end: int
    value: Decimal


def _arabic_amounts(text: str) -> list[_Amount]:
    out = []
    for m in _ARABIC.finditer(text.translate(_HALF)):
        if not (m.group("cur") or m.group("yuan")):
            continue
        try:
            value = Decimal(m.group("num").replace(",", ""))
            if m.group("dec"):
                value += Decimal(f"0.{m.group('dec')}")
        except InvalidOperation:
            continue
        if m.group("unit") == "万":
            value *= 10**4
        elif m.group("unit") == "亿":
            value *= 10**8
        out.append(_Amount(m.start(), m.end(), value))
    return out


def _upper_amounts(text: str, arabic: list[_Amount]) -> list[_Amount]:
    out = []
    for m in _UPPER.finditer(text):
        if any(a.start <= m.start() < a.end for a in arabic):  # "128万元" 中的 "万元"
            continue
        try:
            out.append(_Amount(m.start(), m.end(), parse_cn_amount(m.group())))
        except AmountParseError:
            continue
    return out


def _pair(upper: _Amount, arabic: list[_Amount], uppers: list[_Amount]) -> _Amount | None:
    def clear(lo: int, hi: int) -> bool:
        return not any(lo <= a.start < hi for a in [*arabic, *uppers] if a is not upper)

    before = [a for a in arabic if a.end <= upper.start and upper.start - a.end <= BEFORE_WINDOW]
    if before and clear(before[-1].end, upper.start):
        return before[-1]
    after = [a for a in arabic if a.start >= upper.end and a.start - upper.end <= AFTER_WINDOW]
    if after and clear(upper.end, after[0].start):
        return after[0]
    return None


def _fmt(value: Decimal) -> str:
    return f"{value:,.2f}".removesuffix(".00")


def check_amounts(ctx: RuleContext) -> list[Finding]:
    """逐段比对大小写金额。"""
    findings: list[Finding] = []
    for block in ctx.body_blocks():
        text = block.text
        arabic = _arabic_amounts(text)
        uppers = _upper_amounts(text, arabic)
        for upper in uppers:
            num = _pair(upper, arabic, uppers)
            if num is None or abs(num.value - upper.value) < TOLERANCE:
                continue
            lo, hi = min(num.start, upper.start), max(num.end, upper.end)
            findings.append(
                Finding(
                    source="rule",
                    checklist_item_id=RULE_ID,
                    verdict="risk",
                    risk_level="high",
                    title="金额大小写不一致",
                    clause_ids=ctx.owner(block),
                    quote=text[lo:hi],
                    reason=(
                        f"小写金额为 {_fmt(num.value)} 元，大写金额折合 {_fmt(upper.value)} 元，"
                        "两者不一致。发生争议时可能按大写金额认定，存在金额争议风险。"
                    ),
                    suggestion="核对合同金额，使阿拉伯数字与中文大写金额一致。",
                )
            )
    return findings
