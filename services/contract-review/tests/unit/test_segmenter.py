"""CR-08：条款树切分。"""

import json
from pathlib import Path

import pytest
from contract_review.domain.parsing.locator import build_docx_blocks
from contract_review.domain.parsing.models import Block, block_id
from contract_review.domain.parsing.normalize import normalize
from contract_review.domain.parsing.segmenter import (
    Segmentation,
    boundaries,
    cn_to_int,
    detect_heading,
    iter_clauses,
    segment,
)
from contract_review.infra.docx_content import read_paragraphs

EVALS = Path(__file__).resolve().parents[4] / "evals" / "contract-review"


def _blocks(lines: list[str]) -> list[Block]:
    out = []
    for n, line in enumerate(lines, start=1):
        if line == "<table>":
            out.append(Block(block_id=block_id(n), type="table", text="| a | b |"))
        elif line.startswith("<sig>"):
            out.append(Block(block_id=block_id(n), type="signature", text=line[5:]))
        elif line.startswith("<title>"):
            out.append(Block(block_id=block_id(n), type="title", text=line[7:]))
        else:
            out.append(Block(block_id=block_id(n), type="paragraph", text=line))
    return out


def _spans(seg: Segmentation) -> dict[str, tuple[int, int]]:
    return {
        b["clause_id"]: (int(b["start_block_id"][2:]), int(b["end_block_id"][2:]))
        for b in boundaries(seg)
    }


HEAD = ["<title>测试合同", "甲方：示例甲公司"]
SIGN = ["<sig>甲方（盖章）：", "<sig>签订日期：2026年1月1日"]


@pytest.mark.parametrize(
    ("text", "kind", "number", "label"),
    [
        ("第十二条 付款", "article", 12, "第十二条"),
        ("第 3 条 付款", "article", 3, "第 3 条"),
        ("第二章 履行", "chapter", 2, "第二章"),
        ("三、违约责任", "cn_dun", 3, "三"),
        ("4. 违约责任", "arabic_dot", 4, "4."),
        ("4\uff0e违约责任", "arabic_dot", 4, "4\uff0e"),
        ("12.3 乙方应当……", "arabic_sub", 3, "12.3"),
        ("（二）乙方应当……", "paren", 2, "（二）"),
        ("(2) 乙方应当……", "paren", 2, "(2)"),
        ("2）乙方应当……", "half_paren", 2, "2）"),
    ],
)
def test_detect_heading(text: str, kind: str, number: int, label: str) -> None:
    h = detect_heading(text)
    assert h is not None
    assert (h.kind, h.number, h.label) == (kind, number, label)


@pytest.mark.parametrize(
    "text",
    ["1.5万元由甲方支付", "2026年1月1日起生效", "第三条款所述内容", "一、", "甲方应当按时付款。"],
)
def test_not_heading(text: str) -> None:
    assert detect_heading(text) is None


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("一", 1),
        ("十", 10),
        ("十二", 12),
        ("二十", 20),
        ("二十三", 23),
        ("一百零五", 105),
        ("7", 7),
    ],
)
def test_cn_to_int(text: str, value: int) -> None:
    assert cn_to_int(text) == value


def test_article_cn_unnumbered_paragraphs_become_kuan() -> None:
    seg = segment(
        _blocks(
            [
                *HEAD,
                *("第一条 标的", "甲方向乙方采购。", "交付地点为甲方仓库。", "<table>"),
                *("第二条 价款", "总价为十万元。"),
                *SIGN,
            ]
        )
    )
    assert seg.quality == "ok"
    assert _spans(seg) == {
        "c-0": (1, 2),
        "c-1": (3, 6),
        "c-1-1": (4, 4),
        "c-1-2": (5, 6),  # 表格并入最后一款
        "c-2": (7, 8),
        "c-2-1": (8, 8),
        "c-sign": (9, 10),
    }
    first = seg.clauses[1]
    assert (first.number, first.title, first.level) == ("第一条", "标的", 1)
    assert first.children[0].level == 2
    assert "甲方向乙方采购。" in first.text


def test_article_cn_paren() -> None:
    seg = segment(
        _blocks(
            [
                *HEAD,
                "第一条 标的",
                "（一）甲方采购。",
                "（二）乙方交付。",
                "第二条 价款",
                "（一）总价。",
            ]
        )
    )
    assert seg.quality == "ok"
    assert set(_spans(seg)) == {"c-0", "c-1", "c-1-1", "c-1-2", "c-2", "c-2-1"}


def test_article_arabic_half_paren() -> None:
    seg = segment(
        _blocks(["第1条 标的", "1）甲方采购。", "2）乙方交付。", "第2条 价款", "1）总价。"])
    )
    assert seg.quality == "ok"
    assert _spans(seg)["c-1"] == (1, 3)
    assert _spans(seg)["c-2-1"] == (5, 5)
    assert "c-0" not in _spans(seg)


def test_arabic_dot() -> None:
    seg = segment(
        _blocks(
            [
                *HEAD,
                "1. 标的",
                "1.1 甲方采购。",
                "1.2 乙方交付。",
                "<table>",
                "2. 价款",
                "2.1 总价。",
            ]
        )
    )
    assert seg.quality == "ok"
    spans = _spans(seg)
    assert spans["c-1"] == (3, 6)
    assert spans["c-1-2"] == (5, 6)
    assert spans["c-2-1"] == (8, 8)


def test_cn_dun() -> None:
    seg = segment(
        _blocks(["一、标的", "（一）甲方采购。", "二、价款", "（一）总价。", "（二）税费。"])
    )
    assert seg.quality == "ok"
    assert set(_spans(seg)) == {"c-1", "c-1-1", "c-2", "c-2-1", "c-2-2"}


def test_chapter_article_global_numbering() -> None:
    seg = segment(
        _blocks(
            [
                *HEAD,
                *("第一章 一般约定", "第一条 标的", "甲方采购。", "第二条 价款", "总价。"),
                *("第二章 其他", "第三条 争议", "协商解决。"),
                *SIGN,
            ]
        )
    )
    assert seg.quality == "ok"
    spans = _spans(seg)
    assert spans["ch-1"] == (3, 7)
    assert spans["ch-2"] == (8, 10)
    assert spans["c-3"] == (9, 10)
    assert spans["c-3-1"] == (10, 10)
    chapter = seg.clauses[1]
    assert (chapter.clause_id, chapter.level, chapter.children[0].level) == ("ch-1", 1, 2)


def test_chapter_article_restart_per_chapter_allowed() -> None:
    seg = segment(_blocks(["第一章 甲", "第一条 a", "第二条 b", "第二章 乙", "第一条 c"]))
    assert seg.quality == "ok"


def test_signature_like_text_in_body_is_not_signature() -> None:
    blocks = _blocks(
        ["第一条 验收", "<sig>甲方收到货物后签字确认。", "第二条 其他", "协商。", *SIGN]
    )
    seg = segment(blocks)
    spans = _spans(seg)
    assert spans["c-1-1"] == (2, 2)
    assert spans["c-sign"] == (5, 6)


def test_skipped_number_degrades() -> None:
    seg = segment(_blocks([*HEAD, "第一条 标的", "甲方采购。", "第三条 价款", "总价。"]))
    assert seg.quality == "degraded"
    assert seg.issues
    assert [c.clause_id for c in seg.clauses] == ["p-1", "p-2", "p-3", "p-4", "p-5", "p-6"]
    assert all(len(c.block_ids) == 1 for c in seg.clauses)


def test_mixed_numbering_degrades() -> None:
    seg = segment(_blocks(["第一条 标的", "甲方采购。", "第二条 价款", "3. 违约", "4. 争议"]))
    assert seg.quality == "degraded"


def test_sub_number_prefix_mismatch_degrades() -> None:
    seg = segment(_blocks(["1. 标的", "1.1 甲方采购。", "2. 价款", "1.2 总价。"]))
    assert seg.quality == "degraded"


def test_no_heading_degrades() -> None:
    seg = segment(_blocks(["甲方采购。", "乙方交付。"]))
    assert seg.quality == "degraded"
    assert len(seg.clauses) == 2


def test_iter_clauses_preorder() -> None:
    seg = segment(_blocks(["第一条 a", "x", "y", "第二条 b"]))
    assert [c.clause_id for c in iter_clauses(seg.clauses)] == ["c-1", "c-1-1", "c-1-2", "c-2"]


def _f1() -> tuple[float, list[str]]:
    tp = fp = fn = 0
    degraded = []
    for line in (EVALS / "segmentation.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        path = EVALS / row["file"]
        items = json.loads(
            (EVALS / "files" / f"{row['case_id']}.parsed.json").read_text(encoding="utf-8")
        )
        if path.suffix == ".docx":
            blocks, _ = build_docx_blocks(read_paragraphs(path.read_bytes()), items)
        else:
            blocks = normalize(items)
        seg = segment(blocks)
        if seg.quality != "ok":
            degraded.append(row["case_id"])
        pred = {(b["clause_id"], b["start_block_id"], b["end_block_id"]) for b in boundaries(seg)}
        gold = {(b["clause_id"], b["start_block_id"], b["end_block_id"]) for b in row["boundaries"]}
        tp += len(pred & gold)
        fp += len(pred - gold)
        fn += len(gold - pred)
    precision, recall = tp / (tp + fp), tp / (tp + fn)
    return 2 * precision * recall / (precision + recall), degraded


def test_segmentation_eval_f1() -> None:
    """CR-08 完成标准：segmentation 评测 F1 ≥ 0.95。"""
    f1, degraded = _f1()
    assert degraded == []
    assert f1 >= 0.95
