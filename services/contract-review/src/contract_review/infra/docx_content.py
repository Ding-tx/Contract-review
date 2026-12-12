"""用 python-docx 读取 docx：正文段落序列（定位基准，ADR-CR-003）与等价的 content_list。

``docx_to_content_list`` 生成与 MinerU content_list 同构的结构，供 mock 模式、
``scripts/make_fake_parsed.py`` 和单测使用；页码按显式分页符估算，没有分页符时每 30 段一页。
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from html import escape
from typing import Any

from docx import Document
from docx.document import Document as DocxDocument
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

PARAGRAPHS_PER_PAGE = 30


@dataclass(frozen=True)
class DocxParagraph:
    """正文段落：``index`` 为 ``document.paragraphs`` 中的下标（批注定位用）。"""

    index: int
    text: str
    style: str


def _open(data: bytes) -> DocxDocument:
    return Document(io.BytesIO(data))


def read_paragraphs(data: bytes) -> list[DocxParagraph]:
    """正文段落（不含表格内段落、页眉页脚），保留空段落以保证下标与 python-docx 一致。"""
    doc = _open(data)
    return [
        DocxParagraph(i, p.text, p.style.name if p.style is not None else "")
        for i, p in enumerate(doc.paragraphs)
    ]


def _has_page_break(p: Paragraph) -> bool:
    for br in p._p.iter(qn("w:br")):
        if br.get(qn("w:type")) == "page":
            return True
    return any(True for _ in p._p.iter(qn("w:lastRenderedPageBreak")))


def _table_html(table: Table) -> str:
    rows = []
    for row in table.rows:
        cells = "".join(f"<td>{escape(c.text)}</td>" for c in row.cells)
        rows.append(f"<tr>{cells}</tr>")
    return f"<table>{''.join(rows)}</table>"


def _heading_level(style: str) -> int | None:
    if style == "Title":
        return 1
    if style.startswith("Heading"):
        digits = style.removeprefix("Heading").strip()
        return int(digits) if digits.isdigit() else 1
    return None


def docx_to_content_list(data: bytes) -> list[dict[str, Any]]:
    """docx → MinerU 风格 content_list（含每页页眉 / 页脚 / 页码项，便于验证去除逻辑）。"""
    doc = _open(data)
    body = doc.element.body
    items: list[dict[str, Any]] = []
    page = 0
    since_break = 0
    for child in body.iterchildren():
        if child.tag == qn("w:p"):
            para = Paragraph(child, doc)
            if _has_page_break(para) and since_break:
                page += 1
                since_break = 0
            text = para.text.strip()
            if not text:
                continue
            item: dict[str, Any] = {"type": "text", "text": text, "page_idx": page, "bbox": None}
            level = _heading_level(para.style.name if para.style is not None else "")
            if level is not None:
                item["text_level"] = level
            items.append(item)
        elif child.tag == qn("w:tbl"):
            table = Table(child, doc)
            items.append(
                {"type": "table", "table_body": _table_html(table), "page_idx": page, "bbox": None}
            )
        else:
            continue
        since_break += 1
        if since_break >= PARAGRAPHS_PER_PAGE:
            page += 1
            since_break = 0
    return _with_page_furniture(items, doc)


def _with_page_furniture(items: list[dict[str, Any]], doc: DocxDocument) -> list[dict[str, Any]]:
    section = doc.sections[0] if doc.sections else None
    header = " ".join(p.text for p in section.header.paragraphs).strip() if section else ""
    footer = " ".join(p.text for p in section.footer.paragraphs).strip() if section else ""
    pages = sorted({int(i["page_idx"]) for i in items}) or [0]
    total = len(pages)
    out: list[dict[str, Any]] = []
    for page in pages:
        if header:
            out.append({"type": "header", "text": header, "page_idx": page, "bbox": None})
        out.extend(i for i in items if i["page_idx"] == page)
        if footer:
            out.append({"type": "footer", "text": footer, "page_idx": page, "bbox": None})
        out.append(
            {
                "type": "page_number",
                "text": f"第 {page + 1} 页 共 {total} 页",
                "page_idx": page,
                "bbox": None,
            }
        )
    return out
