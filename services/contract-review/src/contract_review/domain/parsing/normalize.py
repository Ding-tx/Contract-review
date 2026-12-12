"""MinerU content_list → Block 列表（技术设计 §2.1）。

- 丢弃页眉、页脚、页码、图片等非正文项；
- 再按"多页重复出现的短文本""页码样式文本"识别 MinerU 未标注的页眉页脚；
- 标题（text_level）、表格、列表项、签署区分别归类，块 ID 依次编号。
"""

from __future__ import annotations

import re
from collections import defaultdict
from html.parser import HTMLParser
from typing import Any

from contract_review.domain.parsing.models import Block, BlockType, SourceRef, block_id

DROP_TYPES = frozenset(
    {"header", "footer", "page_number", "image", "discarded", "aside_text", "page_footnote"}
)
_PAGE_NO = re.compile(
    r"^\s*(?:第\s*\d+\s*页(?:\s*[,，/]?\s*共\s*\d+\s*页)?|[-\u2014\u2013]\s*\d+\s*[-\u2014\u2013]|\d+\s*/\s*\d+"
    r"|page\s*\d+(?:\s*of\s*\d+)?|\d{1,4})\s*$",
    re.IGNORECASE,
)
_SIGNATURE = re.compile(
    r"^(?:[甲乙丙丁]方|出租方|承租方|买方|卖方|供方|需方|委托方|受托方|借款人|出借人|保证人|披露方|接收方)"
    r"[^。；;]{0,20}(?:盖章|签字|签章|签名|法定代表人|授权代表)"
    r"|^(?:签订|签署)?日期\s*[:：]|^(?:法定代表人|授权代表)(?:或授权代表)?\s*[（(]?签"
)
REPEAT_MIN_PAGES = 2
EDGE_ITEMS = 2
REPEAT_RATIO = 0.5
REPEAT_MAX_LEN = 40


class _TableText(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self._cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "tr":
            self.rows.append([])
        elif tag in ("td", "th"):
            self._cell = []

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th") and self._cell is not None:
            if not self.rows:
                self.rows.append([])
            self.rows[-1].append("".join(self._cell).strip())
            self._cell = None

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)


def table_text(html: str) -> str:
    """表格 HTML → 文本（单元格用制表符、行用换行分隔）。"""
    parser = _TableText()
    parser.feed(html or "")
    return "\n".join("\t".join(row) for row in parser.rows if any(row))


def _item_text(item: dict[str, Any]) -> str:
    if item.get("type") == "table":
        body = table_text(str(item.get("table_body") or ""))
        caption = item.get("table_caption") or []
        cap = " ".join(caption) if isinstance(caption, list) else str(caption)
        return "\n".join(t for t in (cap.strip(), body) if t)
    return str(item.get("text") or "").strip()


def _bbox(item: dict[str, Any]) -> tuple[float, float, float, float] | None:
    box = item.get("bbox")
    if isinstance(box, list | tuple) and len(box) == 4:
        return (float(box[0]), float(box[1]), float(box[2]), float(box[3]))
    return None


def is_page_furniture_text(text: str) -> bool:
    """页码样式文本（第 X 页、- 3 -、3/10、Page 3 …）。"""
    return bool(_PAGE_NO.match(text))


def _repeat_key(text: str) -> str:
    # 含"页"的文本（如"合同编号 A-1 第 3 页"）忽略数字后比较；其余按原文比较，
    # 避免"第1条 …""第2条 …"这类短条款被误判为页眉
    if "页" in text or "page" in text.lower():
        return re.sub(r"\d+", "#", text)
    return text


def repeated_furniture(items: list[dict[str, Any]]) -> set[str]:
    """多页重复出现在页首或页尾的短文本（未被 MinerU 标注的页眉页脚 / 水印）。

    只看每页最前、最后 ``EDGE_ITEMS`` 个文本项，避免把正文中重复的短句（如"甲方："）误删。
    """
    by_page: dict[int, list[str]] = defaultdict(list)
    for item in items:
        if str(item.get("type") or "text") in DROP_TYPES or item.get("type") == "table":
            continue
        text = _item_text(item)
        if text:
            by_page[int(item.get("page_idx") or 0)].append(text)
    if len(by_page) < REPEAT_MIN_PAGES:
        return set()
    pages_of: dict[str, set[int]] = defaultdict(set)
    for page, texts in by_page.items():
        edge = texts[:EDGE_ITEMS] + texts[-EDGE_ITEMS:]
        for text in edge:
            if len(text) <= REPEAT_MAX_LEN:
                pages_of[_repeat_key(text)].add(page)
    threshold = max(REPEAT_MIN_PAGES, round(len(by_page) * REPEAT_RATIO))
    return {text for text, pages in pages_of.items() if len(pages) >= threshold}


def classify_text(text: str, *, is_title: bool = False, is_list: bool = False) -> BlockType:
    """文本块类型。"""
    if _SIGNATURE.search(text):
        return "signature"
    if is_title:
        return "title"
    if is_list:
        return "list_item"
    return "paragraph"


def normalize(items: list[dict[str, Any]]) -> list[Block]:
    """content_list → Block 列表（pdf 来源的主路径；docx 来源见 locator.build_docx_blocks）。"""
    furniture = repeated_furniture(items)
    blocks: list[Block] = []

    def add(text: str, kind: BlockType, item: dict[str, Any]) -> None:
        page = int(item.get("page_idx") or 0)
        bbox = _bbox(item)
        blocks.append(
            Block(
                block_id=block_id(len(blocks) + 1),
                type=kind,
                text=text,
                page=page,
                bbox=bbox,
                source_ref=SourceRef(page=page, bbox=bbox),
            )
        )

    for item in items:
        kind = str(item.get("type") or "text")
        if kind in DROP_TYPES:
            continue
        if kind == "list" and isinstance(item.get("list_items"), list):
            for sub in item["list_items"]:
                text = str(sub).strip()
                if text and not is_page_furniture_text(text):
                    add(text, classify_text(text, is_list=True), item)
            continue
        text = _item_text(item)
        if not text or is_page_furniture_text(text):
            continue
        if kind != "table" and _repeat_key(text) in furniture:
            continue
        if kind == "table":
            add(text, "table", item)
        else:
            add(text, classify_text(text, is_title=bool(item.get("text_level"))), item)
    return blocks
