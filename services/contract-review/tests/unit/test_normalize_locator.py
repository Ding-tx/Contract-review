"""CR-07：normalize（去页眉页脚、分类）与 docx 段落对齐。"""

from dataclasses import dataclass
from typing import Any

from contract_review.domain.parsing.locator import align, build_docx_blocks, match_key
from contract_review.domain.parsing.normalize import (
    is_page_furniture_text,
    normalize,
    repeated_furniture,
    table_text,
)


def _t(text: str, page: int = 0, **kw: Any) -> dict[str, Any]:
    return {"type": "text", "text": text, "page_idx": page, "bbox": [0, 0, 10, 10], **kw}


@dataclass(frozen=True)
class P:
    index: int
    text: str
    style: str = "Normal"


def test_normalize_drops_typed_furniture_and_assigns_ids() -> None:
    items = [
        {"type": "header", "text": "机密", "page_idx": 0},
        _t("采购合同", text_level=1),
        _t("第一条 标的"),
        {"type": "image", "img_path": "x.jpg", "page_idx": 0},
        {
            "type": "table",
            "table_body": "<table><tr><td>品名</td><td>数量</td></tr></table>",
            "page_idx": 0,
        },
        {"type": "footer", "text": "某某公司", "page_idx": 0},
        {"type": "page_number", "text": "1", "page_idx": 0},
    ]
    blocks = normalize(items)
    assert [(b.block_id, b.type, b.text) for b in blocks] == [
        ("b-0001", "title", "采购合同"),
        ("b-0002", "paragraph", "第一条 标的"),
        ("b-0003", "table", "品名\t数量"),
    ]
    assert blocks[0].source_ref.page == 0
    assert blocks[0].source_ref.bbox == (0.0, 0.0, 10.0, 10.0)


def test_normalize_removes_untyped_repeated_headers_and_page_numbers() -> None:
    items = []
    for page in range(4):
        items += [
            _t("XX 科技有限公司 采购合同", page),
            _t(f"第{page + 1}条 正文内容 {page}", page),
            _t(f"第 {page + 1} 页 共 4 页", page),
            _t(f"- {page + 1} -", page),
        ]
    blocks = normalize(items)
    assert [b.text for b in blocks] == [f"第{i + 1}条 正文内容 {i}" for i in range(4)]


def test_repeated_furniture_needs_two_pages_and_page_edges() -> None:
    assert repeated_furniture([_t("页眉", 0), _t("正文", 0)]) == set()  # 只有一页
    items = []
    for page in range(2):
        items += [
            _t("XX 公司 合同", page),
            _t(f"正文一 {page}", page),
            _t(f"正文二 {page}", page),
            _t("甲方：", page),  # 两页都有，但不在页首 / 页尾
            _t(f"正文三 {page}", page),
            _t(f"正文四 {page}", page),
            _t("页脚文字", page),
        ]
    assert repeated_furniture(items) == {"XX 公司 合同", "页脚文字"}


def test_page_number_patterns() -> None:
    for text in ["第 3 页", "第3页，共10页", "- 7 -", "3 / 10", "Page 2 of 9", "12"]:
        assert is_page_furniture_text(text), text
    for text in ["第三条 付款", "合同总价 100 万元", "12.1 交付"]:
        assert not is_page_furniture_text(text), text


def test_signature_and_list_items() -> None:
    items = [
        {"type": "list", "list_items": ["1）甲", "2）乙"], "page_idx": 0},
        _t("甲方（盖章）："),
        _t("法定代表人或授权代表（签字）："),
        _t("签订日期：2025 年 6 月 1 日"),
    ]
    assert [b.type for b in normalize(items)] == [
        "list_item",
        "list_item",
        "signature",
        "signature",
        "signature",
    ]


def test_table_text_handles_th_and_empty() -> None:
    html = "<table><tr><th>a</th><th>b</th></tr><tr><td>1</td><td></td></tr><tr></tr></table>"
    assert table_text(html) == "a\tb\n1\t"
    assert table_text("") == ""


# ---------- 对齐 ----------


def test_match_key_normalizes_width_and_spaces() -> None:
    assert match_key("第 一 条（ABC）\uff11\uff12") == match_key("第一条(abc)12")


def test_align_handles_split_paragraphs_noise_and_missing() -> None:
    paras = ["第一条 甲方应于合同签订后十个工作日内支付预付款。", "甲方：", "第二条 交付", "甲方："]
    mineru = [
        "第一条 甲方应于合同签订后",  # 拆分的前半段
        "十个工作日内支付预付款。",  # 后半段
        "甲方:",  # 全角冒号被识别成半角
        "完全无关的水印文字XYZ",
        "第二条交付",
        "甲方：",
        "预付款。",  # 短碎片：后文没有包含它的段落
    ]
    assert align(mineru, paras) == [0, 0, 1, None, 2, 3, None]
    assert align(["按月结算。"], ["费用总计十万元，按月结算。"]) == [0]


def test_build_docx_blocks_uses_paragraph_idx_and_inserts_tables() -> None:
    paras = [
        P(0, "采购合同", "Title"),
        P(1, ""),
        P(2, "第一条 标的"),
        P(3, "第二条 价款"),
        P(4, "甲方（盖章）："),
    ]
    items = [
        {"type": "header", "text": "页眉", "page_idx": 0},
        _t("采购合同", 0, text_level=1),
        _t("第一条 标的", 0),
        {"type": "table", "table_body": "<table><tr><td>A</td></tr></table>", "page_idx": 0},
        _t("第二条 价款", 1),
        _t("甲方（盖章）：", 1),
    ]
    blocks, report = build_docx_blocks(paras, items)
    assert report.used_mineru and report.rate == 1.0
    assert [(b.type, b.text, b.source_ref.paragraph_idx, b.page) for b in blocks] == [
        ("title", "采购合同", 0, 0),
        ("paragraph", "第一条 标的", 2, 0),
        ("table", "A", None, 0),
        ("paragraph", "第二条 价款", 3, 1),
        ("signature", "甲方（盖章）：", 4, 1),
    ]
    assert blocks[2].source_ref.table_idx == 0
    assert [b.block_id for b in blocks] == [f"b-000{i}" for i in range(1, 6)]


def test_build_docx_blocks_falls_back_to_docx_when_alignment_poor() -> None:
    paras = [P(i, f"第{i + 1}条 条款内容编号{i}") for i in range(10)]
    items = [_t(f"OCR 乱码 {i} ####") for i in range(10)]
    items.append({"type": "table", "table_body": "<table><tr><td>A</td></tr></table>"})
    blocks, report = build_docx_blocks(paras, items)
    assert not report.used_mineru
    assert report.rate == 0.0
    assert [b.source_ref.paragraph_idx for b in blocks] == list(range(10))
    assert all(b.type != "table" for b in blocks)
