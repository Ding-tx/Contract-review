"""条款树切分（docs/design/技术设计.md §2.2）。

识别的编号体系（括号同时接受全角/半角）：
``第X章`` / ``第X条`` / ``X、`` / ``X.`` / ``X.Y`` / ``（X）`` / ``X）``。

层级不预先写死，而是按出现顺序用"编号种类栈"推断：
- 新出现的种类压栈，成为当前节点的子节点，序号须从 1 开始（``第X条`` 也可接续全文序号）；
- 已在栈中的种类弹回该层，成为兄弟节点，序号须连续（``第X条`` 跨章全文连续）；
- ``X.Y`` 的前缀须等于最近一个阿拉伯数字编号祖先的序号。

条款下没有编号的正文段落各自成为一款（``c-<条>-<j>``）；表格并入当前最深的节点（条下按款切分时并入最后一款）。
标题和首个编号前的内容归 ``c-0``，最后一个编号之后从签署块开始的内容归 ``c-sign``。

跳号、混用编号体系（表现为子级不从 1 开始、兄弟不连续或 ``X.Y`` 前缀不符）时
降级为按段落切分，``quality="degraded"``。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel

from contract_review.domain.parsing.models import Block, ClauseNode

SegmentQuality = Literal["ok", "degraded"]
Kind = Literal["chapter", "article", "cn_dun", "arabic_dot", "arabic_sub", "paren", "half_paren"]

_CN = "零\u3007一二三四五六七八九十百千两"
_NUM = rf"[{_CN}]+|\d{{1,3}}"
_PATTERNS: tuple[tuple[Kind, re.Pattern[str]], ...] = (
    ("chapter", re.compile(rf"^第\s*({_NUM})\s*章\s*")),
    ("article", re.compile(rf"^第\s*({_NUM})\s*条(?![款件])\s*")),
    ("arabic_sub", re.compile(r"^(\d{1,3})[.\uff0e](\d{1,3})(?:\s+|[、\uff0e.](?!\d)\s*)")),
    ("cn_dun", re.compile(rf"^([{_CN}]+)、\s*")),
    ("arabic_dot", re.compile(r"^(\d{1,3})(?:[.\uff0e](?!\d)|、)\s*")),
    ("paren", re.compile(rf"^[（(]\s*({_NUM})\s*[）)]\s*")),
    ("half_paren", re.compile(r"^(\d{1,3})[）)]\s*")),
)
TITLE_MAX_LEN = 30
_DIGITS = {c: i for i, c in enumerate("零一二三四五六七八九")} | {"\u3007": 0, "两": 2}
_UNITS = {"十": 10, "百": 100, "千": 1000}


def cn_to_int(text: str) -> int:
    """中文小写数字（≤ 9999）或阿拉伯数字 → int。"""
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
            raise ValueError(text)
    return total + digit


@dataclass(frozen=True)
class Heading:
    """一个编号行。"""

    kind: Kind
    number: int
    label: str  # 原文编号，如 "第十二条" / "12.3" / "（一）"
    rest: str  # 编号之后的文字
    prefix: int | None = None  # X.Y 的 X


def detect_heading(text: str) -> Heading | None:
    """识别段首编号；不是编号行返回 None。"""
    stripped = text.strip()
    for kind, pattern in _PATTERNS:
        m = pattern.match(stripped)
        if m is None:
            continue
        rest = stripped[m.end() :].strip()
        label = stripped[: m.end()].strip()
        if kind == "arabic_sub":
            return Heading(kind, int(m.group(2)), label, rest, prefix=int(m.group(1)))
        try:
            number = cn_to_int(m.group(1))
        except ValueError:
            continue
        if kind == "cn_dun" and not rest:
            continue
        return Heading(kind, number, label.rstrip("、"), rest)
    return None


class Segmentation(BaseModel):
    """切分结果：顶层条款列表 + 质量标记。"""

    clauses: list[ClauseNode]
    quality: SegmentQuality
    issues: list[str] = []


@dataclass
class _Node:
    clause_id: str
    number: str
    title: str | None
    level: int
    kind: Kind | None
    value: int = 0
    blocks: list[Block] = field(default_factory=list)
    children: list[_Node] = field(default_factory=list)
    implicit: bool = False

    def to_model(self) -> ClauseNode:
        children = [c.to_model() for c in self.children]
        ids = [b.block_id for b in self.blocks]
        texts = [b.text for b in self.blocks]
        for child in children:
            ids += child.block_ids
            texts.append(child.text)
        order = sorted(range(len(ids)), key=lambda k: ids[k])
        return ClauseNode(
            clause_id=self.clause_id,
            number=self.number,
            title=self.title,
            text="\n".join(t for t in texts if t),
            level=self.level,
            block_ids=[ids[k] for k in order],
            children=children,
        )


class _Builder:
    def __init__(self) -> None:
        self.root = _Node("root", "", None, 0, None)
        self.stack: list[_Node] = [self.root]
        self.issues: list[str] = []
        self.article_kind: Kind | None = None
        self.last_article = 0
        self.used: set[str] = set()

    def _id(self, parent: _Node, kind: Kind, value: int) -> str:
        if kind == "chapter":
            base = f"ch-{value}"
        elif kind == self.article_kind:
            base = f"c-{value}"
        else:
            base = f"{parent.clause_id}-{value}"
        cid, k = base, 1
        while cid in self.used:  # 降级场景下的兜底，正常编号不会重复
            k += 1
            cid = f"{base}-dup{k}"
        self.used.add(cid)
        return cid

    def heading(self, block: Block, h: Heading) -> None:
        kinds = [n.kind for n in self.stack]
        if h.kind in kinds:
            pos = kinds.index(h.kind)
            expected = {self.stack[pos].value + 1}
            del self.stack[pos:]
        else:
            expected = {1}
            if self.article_kind is None and h.kind != "chapter":
                self.article_kind = h.kind
        if h.kind == self.article_kind and self.article_kind == "article":
            expected.add(self.last_article + 1)  # 第X条 全文连续
        if h.number not in expected:
            self.issues.append(f"{block.block_id}：{h.label} 序号不连续")
        if h.kind == "arabic_sub":
            anchor = next(
                (n.value for n in reversed(self.stack) if n.kind in ("arabic_dot", "article")),
                None,
            )
            if anchor is not None and anchor != h.prefix:
                self.issues.append(f"{block.block_id}：{h.label} 与上级编号不符")
        if h.kind == self.article_kind:
            self.last_article = h.number
        parent = self.stack[-1]
        title = h.rest if h.rest and len(h.rest) <= TITLE_MAX_LEN and "。" not in h.rest else None
        node = _Node(
            self._id(parent, h.kind, h.number),
            h.label,
            title,
            parent.level + 1,
            h.kind,
            h.number,
            [block],
        )
        parent.children.append(node)
        self.stack.append(node)

    def body(self, block: Block) -> None:
        top = self.stack[-1]
        if top.kind is not None and top.kind == self.article_kind:
            if block.type == "table" and top.children and top.children[-1].implicit:
                top.children[-1].blocks.append(block)
                return
            if block.type != "table" or not top.children:
                j = len(top.children) + 1
                cid = f"{top.clause_id}-{j}"
                if cid in self.used:
                    cid = f"{top.clause_id}-p{j}"
                self.used.add(cid)
                top.children.append(
                    _Node(cid, "", None, top.level + 1, None, j, [block], implicit=True)
                )
                return
        top.blocks.append(block)


def _paragraph_fallback(blocks: list[Block], issues: list[str]) -> Segmentation:
    clauses = [
        ClauseNode(
            clause_id=f"p-{k}",
            number="",
            text=b.text,
            level=1,
            block_ids=[b.block_id],
        )
        for k, b in enumerate(blocks, start=1)
    ]
    return Segmentation(clauses=clauses, quality="degraded", issues=issues)


def segment(blocks: list[Block]) -> Segmentation:
    """Block 序列 → 条款树。"""
    heads = [detect_heading(b.text) if b.type != "table" else None for b in blocks]
    last_head = max((i for i, h in enumerate(heads) if h is not None), default=-1)
    if last_head < 0:
        return _paragraph_fallback(blocks, ["未识别到任何条款编号"])
    sign_start = next(
        (i for i in range(last_head + 1, len(blocks)) if blocks[i].type == "signature"),
        len(blocks),
    )
    first_head = heads.index(next(h for h in heads if h is not None))

    builder = _Builder()
    for block, h in zip(blocks[first_head:sign_start], heads[first_head:sign_start], strict=True):
        if h is None:
            builder.body(block)
        else:
            builder.heading(block, h)
    if builder.issues:
        return _paragraph_fallback(blocks, builder.issues)

    clauses: list[ClauseNode] = []
    if first_head > 0:
        clauses.append(_flat("c-0", blocks[:first_head]))
    clauses += [n.to_model() for n in builder.root.children]
    if sign_start < len(blocks):
        clauses.append(_flat("c-sign", blocks[sign_start:]))
    return Segmentation(clauses=clauses, quality="ok")


def _flat(clause_id: str, blocks: list[Block]) -> ClauseNode:
    title = blocks[0].text if clause_id == "c-0" and blocks[0].type == "title" else None
    return ClauseNode(
        clause_id=clause_id,
        number="",
        title=title,
        text="\n".join(b.text for b in blocks),
        level=1,
        block_ids=[b.block_id for b in blocks],
    )


def iter_clauses(clauses: list[ClauseNode]) -> list[ClauseNode]:
    """先序展开条款树。"""
    out: list[ClauseNode] = []
    for c in clauses:
        out.append(c)
        out += iter_clauses(c.children)
    return out


def boundaries(seg: Segmentation) -> list[dict[str, str]]:
    """条款 → ``{clause_id, start_block_id, end_block_id}``（评测格式）。"""
    return [
        {
            "clause_id": c.clause_id,
            "start_block_id": c.block_ids[0],
            "end_block_id": c.block_ids[-1],
        }
        for c in iter_clauses(seg.clauses)
        if c.block_ids
    ]
