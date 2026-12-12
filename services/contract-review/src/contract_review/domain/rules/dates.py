"""RULE-DATE：日期先后矛盾（技术设计 §3.3）。

- 同一段落中"A 至 B"形式的期限，起始日晚于届满日 → 中风险
- 日期本身不存在（如 2月30日）→ 中风险
- 签订日期晚于合同中任一期限的届满日 → 中风险
"""

from __future__ import annotations

import itertools
import re
from dataclasses import dataclass
from datetime import date

from contract_review.domain.findings import Finding
from contract_review.domain.parsing.models import Block
from contract_review.domain.parsing.segmenter import cn_to_int
from contract_review.domain.rules.base import RuleContext

RULE_ID = "RULE-DATE"
_CN_YEAR = "\u3007零一二三四五六七八九"
_CN_MD = "一二三四五六七八九十"
_YEAR_DIGITS = {"\u3007": 0, "零": 0} | {c: i for i, c in enumerate("一二三四五六七八九", start=1)}
_DATE = re.compile(
    r"(?P<y>\d{4})\s*年\s*(?P<m>\d{1,2})\s*月\s*(?P<d>\d{1,2})\s*日"
    r"|(?P<y2>\d{4})[-/.](?P<m2>\d{1,2})[-/.](?P<d2>\d{1,2})(?!\d)"
    rf"|(?P<y3>[{_CN_YEAR}]{{4}})年(?P<m3>[{_CN_MD}]{{1,2}})月(?P<d3>[{_CN_MD}]{{1,3}})日"
)
_RANGE_SEP = re.compile(r"^\s*(?:起)?\s*(?:至|到|—+|-|~|\uff5e)\s*$")
_SIGN = re.compile(r"(?:签订|签署|签约)(?:日期|时间)\s*[:：]\s*$")


@dataclass(frozen=True)
class _Date:
    start: int
    end: int
    raw: str
    value: date | None  # None：日期不存在


def _parse(m: re.Match[str]) -> _Date:
    try:
        if m.group("y"):
            y, mo, d = int(m.group("y")), int(m.group("m")), int(m.group("d"))
        elif m.group("y2"):
            y, mo, d = int(m.group("y2")), int(m.group("m2")), int(m.group("d2"))
        else:
            y = int("".join(str(_YEAR_DIGITS[c]) for c in m.group("y3")))
            mo, d = cn_to_int(m.group("m3")), cn_to_int(m.group("d3"))
        value: date | None = date(y, mo, d)
    except ValueError:
        value = None
    return _Date(m.start(), m.end(), m.group(), value)


def find_dates(text: str) -> list[_Date]:
    """段落中的全部日期。"""
    return [_parse(m) for m in _DATE.finditer(text)]


def _finding(ctx: RuleContext, block: Block, title: str, quote: str, reason: str) -> Finding:
    return Finding(
        source="rule",
        checklist_item_id=RULE_ID,
        verdict="risk",
        risk_level="medium",
        title=title,
        clause_ids=ctx.owner(block),
        quote=quote,
        reason=reason,
        suggestion="核对并更正相关日期，确保签订、生效、履行与终止的先后顺序合理。",
    )


def check_dates(ctx: RuleContext) -> list[Finding]:
    """检查日期合法性与先后顺序。"""
    findings: list[Finding] = []
    range_ends: list[date] = []
    sign: tuple[Block, _Date] | None = None
    for block in ctx.blocks:
        text = block.text
        dates = find_dates(text)
        for dt in dates:
            if dt.value is None:
                findings.append(
                    _finding(ctx, block, "日期不存在", dt.raw, f"{dt.raw}不是有效日期。")
                )
            if _SIGN.search(text[: dt.start]) and dt.value is not None:
                sign = (block, dt)
        for a, b in itertools.pairwise(dates):
            if not _RANGE_SEP.match(text[a.end : b.start]) or a.value is None or b.value is None:
                continue
            range_ends.append(b.value)
            if a.value > b.value:
                findings.append(
                    _finding(
                        ctx,
                        block,
                        "期限起止日期颠倒",
                        text[a.start : b.end],
                        f"期限起始日 {a.raw} 晚于届满日 {b.raw}。",
                    )
                )
    if sign is not None and range_ends:
        block, dt = sign
        last = max(range_ends)
        if dt.value is not None and dt.value > last:
            findings.append(
                _finding(
                    ctx,
                    block,
                    "签订日期晚于期限届满日",
                    dt.raw,
                    f"签订日期 {dt.raw} 晚于合同约定期限的届满日 {last:%Y年%-m月%-d日}。",
                )
            )
    return findings
