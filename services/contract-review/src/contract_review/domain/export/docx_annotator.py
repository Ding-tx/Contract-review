"""批注版 Word 导出（技术设计 §4）。

- docx 来源：按块的 ``source_ref.paragraph_idx`` 找到原文段落，在 quote 对应的 run 范围上加批注；
  quote 跨 run 时先在边界处拆分 run（只拆纯文本 run，含图片等内容的 run 整个纳入范围）；
  找不到精确位置时批注加在整段；没有条款的意见（如缺失类）加在标题段落。
- pdf 来源：按块顺序生成新 docx（条标题加粗），再用同样的方式加批注。
- 文档末尾附"初审意见汇总表"。
"""

from __future__ import annotations

import copy
import io
from collections.abc import Sequence
from dataclasses import dataclass, field

from docx import Document
from docx.document import Document as DocxDocument
from docx.oxml.ns import qn
from docx.shared import Pt
from docx.text.paragraph import Paragraph
from docx.text.run import Run

from contract_review.domain.findings import Finding
from contract_review.domain.parsing.models import Block, ClauseNode
from contract_review.domain.parsing.segmenter import iter_clauses
from contract_review.domain.review.citation import ContractText

AUTHOR = "合同初审助手"
INITIALS = "AI"
LEVEL_LABELS = {"high": "高风险", "medium": "中风险", "low": "低风险", None: "提示"}
VERDICT_LABELS = {"risk": "风险", "missing": "缺失", "ok": "无问题", "na": "不适用"}
SUMMARY_TITLE = "初审意见汇总表"
SUMMARY_HEADER = ("序号", "风险等级", "问题", "条款", "理由", "建议", "依据")
LAW_PENDING = "法规依据待人工确认"
_SIMPLE_RUN_CHILDREN = {qn(t) for t in ("w:rPr", "w:t", "w:tab", "w:br", "w:cr")}


@dataclass
class AnnotateReport:
    """导出统计：精确定位到 quote 的、整段批注的、加在标题段落的。"""

    exact: int = 0
    paragraph: int = 0
    fallback: int = 0
    findings: int = 0
    notes: list[str] = field(default_factory=list)


def comment_lines(f: Finding) -> list[str]:
    """批注内容：``【高风险】标题 / 理由 / 建议 / 依据``。"""
    head = f"【{LEVEL_LABELS.get(f.risk_level, '提示')}】{f.title}"
    if f.verdict == "missing":
        head = f"【{LEVEL_LABELS.get(f.risk_level, '提示')}·缺失】{f.title}"
    lines = [head, f"理由：{f.reason}"]
    if f.suggestion:
        lines.append(f"建议：{f.suggestion}")
    basis = law_basis(f)
    if basis:
        lines.append(f"依据：{basis}")
    return lines


def law_basis(f: Finding) -> str:
    """依据栏：法规引用；被删除过未核验引用的意见加提示。"""
    parts = [r.title for r in f.law_refs]
    if f.citation_status == "law_unverified":
        parts.append(LAW_PENDING)
    return "；".join(parts)


def _is_simple(run: Run) -> bool:
    return all(child.tag in _SIMPLE_RUN_CHILDREN for child in run._r)


def _split(run: Run, offset: int) -> Run:
    """在 offset 处把 run 拆成两个，返回后一个（格式相同）。"""
    text = run.text
    new_r = copy.deepcopy(run._r)
    run._r.addnext(new_r)
    tail = Run(new_r, run._parent)
    run.text = text[:offset]
    tail.text = text[offset:]
    return tail


def _anchor_quote(paragraph: Paragraph, quote: str) -> list[Run] | None:
    """quote 在段落中的 run 范围（必要时拆分 run）；找不到返回 None。"""
    runs = list(paragraph.runs)
    text = "".join(r.text for r in runs)
    start = text.find(quote) if quote else -1
    if start < 0:
        return None
    end = start + len(quote)
    pos, covered = 0, []
    for run in runs:
        r_start, r_end = pos, pos + len(run.text)
        pos = r_end
        if r_end <= start or r_start >= end:
            continue
        current = run
        if r_start < start and _is_simple(current):
            current = _split(current, start - r_start)
            r_start = start
        if r_end > end and _is_simple(current):
            _split(current, end - r_start)
        covered.append(current)
    return covered or None


def _whole(paragraph: Paragraph) -> list[Run]:
    runs = list(paragraph.runs)
    return runs if runs else [paragraph.add_run("")]


def _add_comment(doc: DocxDocument, runs: Sequence[Run], lines: list[str]) -> None:
    comment = doc.add_comment(list(runs), text=lines[0], author=AUTHOR, initials=INITIALS)
    for line in lines[1:]:
        comment.add_paragraph(line)


def _clause_label(f: Finding, clauses: dict[str, ClauseNode]) -> str:
    labels = []
    for cid in f.clause_ids:
        node = clauses.get(cid)
        labels.append(node.number or cid if node else cid)
    return "、".join(labels)


def _summary(doc: DocxDocument, findings: Sequence[Finding], clauses: list[ClauseNode]) -> None:
    by_id = {c.clause_id: c for c in iter_clauses(clauses)}
    doc.add_page_break()  # type: ignore[no-untyped-call]  # python-docx 未标注
    title = doc.add_paragraph()
    run = title.add_run(SUMMARY_TITLE)
    run.bold = True
    run.font.size = Pt(16)
    table = doc.add_table(rows=1, cols=len(SUMMARY_HEADER))
    styles = {s.name for s in doc.styles}
    if "Table Grid" in styles:
        table.style = "Table Grid"
    for cell, label in zip(table.rows[0].cells, SUMMARY_HEADER, strict=True):
        cell.text = label
    for n, f in enumerate(findings, start=1):
        level = LEVEL_LABELS.get(f.risk_level, "提示")
        if f.verdict == "missing":
            level = f"{level}（缺失）"
        values = (
            str(n),
            level,
            f.title,
            _clause_label(f, by_id),
            f.reason,
            f.suggestion or "",
            law_basis(f),
        )
        for cell, value in zip(table.add_row().cells, values, strict=True):
            cell.text = value


def _annotate(
    doc: DocxDocument,
    paragraphs: dict[str, Paragraph],
    findings: Sequence[Finding],
    text: ContractText,
    title: Paragraph | None,
) -> AnnotateReport:
    report = AnnotateReport(findings=len(findings))
    all_paragraphs = list(dict.fromkeys(paragraphs.values()))
    for f in findings:
        candidates = [paragraphs[b] for b in text.block_ids(f.clause_ids) if b in paragraphs]
        candidates = list(dict.fromkeys(candidates))
        runs = None
        if f.quote:
            for paragraph in [*candidates, *all_paragraphs]:
                runs = _anchor_quote(paragraph, f.quote)
                if runs:
                    report.exact += 1
                    break
        if not runs and candidates:
            runs = _whole(candidates[0])
            report.paragraph += 1
        if not runs:
            anchor = title or (all_paragraphs[0] if all_paragraphs else doc.add_paragraph())
            runs = _whole(anchor)
            report.fallback += 1
        _add_comment(doc, runs, comment_lines(f))
    return report


def _save(doc: DocxDocument) -> bytes:
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def annotate_docx(
    original: bytes,
    blocks: Sequence[Block],
    clauses: list[ClauseNode],
    findings: Sequence[Finding],
) -> tuple[bytes, AnnotateReport]:
    """docx 来源：在原文上加批注并附汇总表。"""
    doc = Document(io.BytesIO(original))
    body = doc.paragraphs
    paragraphs: dict[str, Paragraph] = {}
    title: Paragraph | None = None
    for b in blocks:
        idx = b.source_ref.paragraph_idx
        if idx is None or not 0 <= idx < len(body):
            continue
        paragraphs[b.block_id] = body[idx]
        if title is None and b.type == "title":
            title = body[idx]
    report = _annotate(doc, paragraphs, findings, ContractText(list(blocks), clauses), title)
    _summary(doc, findings, clauses)
    return _save(doc), report


def build_annotated_docx(
    blocks: Sequence[Block],
    clauses: list[ClauseNode],
    findings: Sequence[Finding],
) -> tuple[bytes, AnnotateReport]:
    """pdf 来源：按块顺序生成新 docx（条标题加粗、页眉页脚不输出），再加批注与汇总表。"""
    doc = Document()
    heads = {c.block_ids[0] for c in iter_clauses(clauses) if c.block_ids and c.level <= 1}
    paragraphs: dict[str, Paragraph] = {}
    title: Paragraph | None = None
    for b in blocks:
        if b.type in ("header", "footer"):
            continue
        if b.type == "title":
            paragraph = doc.add_heading(b.text, level=1 if title is None else 2)
            title = title or paragraph
        else:
            paragraph = doc.add_paragraph()
            run = paragraph.add_run(b.text)
            run.bold = b.block_id in heads
        paragraphs[b.block_id] = paragraph
    report = _annotate(doc, paragraphs, findings, ContractText(list(blocks), clauses), title)
    _summary(doc, findings, clauses)
    return _save(doc), report
