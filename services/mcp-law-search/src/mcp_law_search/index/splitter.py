"""法规 Markdown → 法规元数据 + 按"条"切分的条文（deploy/seed/law-kb/README.md）。

文件格式::

    ---
    law_id: civil-code-2020
    level: 法律
    ...
    ---
    # 中华人民共和国民法典
    ## 第三编 合同
    ### 第八章 违约责任
    第五百八十五条 当事人可以约定……
    （第二款另起一行）

- 编 / 分编 / 章 / 节：Markdown 标题，或单独成行的"第X编 / 第X章 / 第X节"，组成 ``chapter_path``。
- 条：行首"第X条"或"第X条之一"；``article_no`` 统一为阿拉伯数字（"585"、"133-1"）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

import yaml

VALIDITY = ("现行有效", "已修改", "已废止", "尚未生效")
_CN = "零\u3007一二三四五六七八九十百千"
_ARTICLE = re.compile(rf"^第([{_CN}\d]+)条(?:之([{_CN}\d]+))?[\s　]*")
_LEVEL = re.compile(rf"^第[{_CN}\d]+(编|分编|章|节)[\s　]")
_LEVEL_ORDER = {"编": 0, "分编": 1, "章": 2, "节": 3}
_DIGITS = {c: i for i, c in enumerate("零一二三四五六七八九")} | {"\u3007": 0}
_UNITS = {"十": 10, "百": 100, "千": 1000}


class LawFormatError(ValueError):
    """法规文件格式错误。"""


def cn_number(text: str) -> int:
    """中文数字（≤ 9999）或阿拉伯数字 → int。"""
    if text.isdigit():
        return int(text)
    total, digit = 0, 0
    for ch in text:
        if ch in _DIGITS:
            digit = _DIGITS[ch]
        elif ch in _UNITS:
            total += (digit or 1) * _UNITS[ch]
            digit = 0
        else:
            raise LawFormatError(f"无法识别的数字：{text}")
    return total + digit


@dataclass(frozen=True)
class Law:
    """法规元数据（law_kb.laws）。"""

    law_id: str
    name: str
    level: str
    validity: str
    issuer: str | None = None
    promulgated_date: date | None = None
    effective_date: date | None = None
    source_url: str | None = None
    replaced_by: str | None = None


@dataclass(frozen=True)
class Article:
    """一条条文（law_kb.articles）。"""

    law_id: str
    article_no: str
    article_label: str
    chapter_path: str | None
    content: str


def article_no(label_match: re.Match[str]) -> str:
    """ "第一百三十三条之一" → "133-1"。"""
    main = cn_number(label_match.group(1))
    sub = label_match.group(2)
    return f"{main}-{cn_number(sub)}" if sub else str(main)


def _frontmatter(text: str) -> tuple[dict[str, object], str]:
    if not text.startswith("---"):
        raise LawFormatError("缺少 YAML frontmatter")
    _, meta, body = text.split("---", 2)
    data = yaml.safe_load(meta) or {}
    if not isinstance(data, dict):
        raise LawFormatError("frontmatter 必须是映射")
    return data, body


def _date(value: object) -> date | None:
    if value is None or isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def parse_law(text: str) -> tuple[Law, list[Article]]:
    """解析一个法规文件。"""
    meta, body = _frontmatter(text)
    lines = [ln.rstrip() for ln in body.splitlines()]
    title = next((ln[2:].strip() for ln in lines if ln.startswith("# ")), None)
    missing = [k for k in ("law_id", "level", "validity") if not meta.get(k)]
    if title is None:
        missing.append("标题（# 法规全称）")
    if missing:
        raise LawFormatError(f"缺少字段：{', '.join(missing)}")
    if meta["validity"] not in VALIDITY:
        raise LawFormatError(f"validity 只能是 {'/'.join(VALIDITY)}")
    law = Law(
        law_id=str(meta["law_id"]),
        name=str(title),
        level=str(meta["level"]),
        validity=str(meta["validity"]),
        issuer=str(meta["issuer"]) if meta.get("issuer") else None,
        promulgated_date=_date(meta.get("promulgated_date")),
        effective_date=_date(meta.get("effective_date")),
        source_url=str(meta["source_url"]) if meta.get("source_url") else None,
        replaced_by=str(meta["replaced_by"]) if meta.get("replaced_by") else None,
    )
    articles: list[Article] = []
    path: list[tuple[int, str]] = []
    current: tuple[str, str, str | None, list[str]] | None = None

    def flush() -> None:
        if current is not None:
            no, label, chapter, content = current
            articles.append(Article(law.law_id, no, label, chapter, "\n".join(content).strip()))

    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("# "):
            continue
        heading = line.lstrip("#").strip() if line.startswith("##") else line
        level = _LEVEL.match(heading)
        if level and (line.startswith("##") or len(heading) <= 40):
            flush()
            current = None
            depth = _LEVEL_ORDER[level.group(1)]
            path = [p for p in path if p[0] < depth] + [(depth, heading)]
            continue
        m = _ARTICLE.match(line)
        if m:
            flush()
            label = line[: m.end()].strip()
            chapter = " > ".join(p[1] for p in path) or None
            current = (article_no(m), label, chapter, [line[m.end() :]])
            continue
        if current is not None:
            current[3].append(line)
    flush()
    seen: set[str] = set()
    for a in articles:
        if a.article_no in seen:
            raise LawFormatError(f"{law.law_id} 条号重复：{a.article_label}")
        seen.add(a.article_no)
        if not a.content:
            raise LawFormatError(f"{law.law_id} {a.article_label} 内容为空")
    return law, articles
