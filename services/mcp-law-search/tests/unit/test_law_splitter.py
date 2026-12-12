"""CR-13：法规文件解析与按条切分。"""

from pathlib import Path

import pytest
from mcp_law_search.index.splitter import LawFormatError, cn_number, parse_law
from mcp_law_search.index.tokens import to_search_text, tokenize

LAWS = Path(__file__).resolve().parents[4] / "deploy" / "seed" / "law-kb" / "laws"
HEAD = """---
law_id: test-law
level: 法律
validity: 现行有效
promulgated_date: 2020-05-28
---
# 测试法
"""


@pytest.mark.parametrize(
    ("text", "value"),
    [("一", 1), ("十", 10), ("十二", 12), ("一百", 100), ("一百零五", 105), ("五百八十五", 585),
     ("一千二百六十", 1260), ("二百", 200), ("133", 133)],
)  # fmt: skip
def test_cn_number(text: str, value: int) -> None:
    assert cn_number(text) == value


def test_split_articles_with_chapter_path_and_paragraphs() -> None:
    law, articles = parse_law(
        HEAD
        + "## 第一编 总则\n### 第一章 基本规定\n"
        + "第一条 为了测试，制定本法。\n第二款内容。\n\n"
        + "第二条 第二条内容。\n"
        + "### 第二章 其他\n第三条 第三条内容。\n"
    )
    assert law.name == "测试法"
    assert str(law.promulgated_date) == "2020-05-28"
    assert [a.article_no for a in articles] == ["1", "2", "3"]
    assert articles[0].content == "为了测试，制定本法。\n第二款内容。"
    assert articles[0].article_label == "第一条"
    assert articles[0].chapter_path == "第一编 总则 > 第一章 基本规定"
    assert articles[2].chapter_path == "第一编 总则 > 第二章 其他"


def test_article_zhi_yi() -> None:
    _, articles = parse_law(
        HEAD + "第一百三十三条 原条文。\n第一百三十三条之一 新增条文。\n第一百三十四条 下一条。\n"
    )
    assert [(a.article_no, a.article_label) for a in articles] == [
        ("133", "第一百三十三条"),
        ("133-1", "第一百三十三条之一"),
        ("134", "第一百三十四条"),
    ]


def test_plain_line_chapter_headings() -> None:
    _, articles = parse_law(HEAD + "第一章 总则\n第一条 内容一。\n第二章 附则\n第二条 内容二。\n")
    assert [a.chapter_path for a in articles] == ["第一章 总则", "第二章 附则"]


def test_reference_to_article_inside_content_not_split() -> None:
    _, articles = parse_law(HEAD + "第一条 依照本法第五条规定处理。\n")
    assert len(articles) == 1


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("# 无元数据\n第一条 内容。", "frontmatter"),
        ("---\nlevel: 法律\nvalidity: 现行有效\n---\n# 法\n", "law_id"),
        ("---\nlaw_id: x\nlevel: 法律\nvalidity: 有效\n---\n# 法\n", "validity"),
        (HEAD + "第一条 a。\n第一条 b。\n", "重复"),
        (HEAD + "第一条\n第二条 b。\n", "内容为空"),
    ],
)
def test_format_errors(text: str, message: str) -> None:
    with pytest.raises(LawFormatError, match=message):
        parse_law(text)


def test_fixtures_parse() -> None:
    parsed = {p.stem: parse_law(p.read_text(encoding="utf-8")) for p in LAWS.glob("*.md")}
    civil, articles = parsed["_fixture_civil_code_excerpt"]
    assert civil.validity == "现行有效"
    nos = {a.article_no for a in articles}
    assert {"496", "497", "585", "588", "692", "705"} <= nos  # README 约定的条文
    contract_law, _ = parsed["_fixture_contract_law_excerpt"]
    assert contract_law.validity == "已废止"


def test_tokenize_drops_punctuation() -> None:
    tokens = tokenize("约定的违约金过分高于造成的损失的，人民法院可以予以适当减少。")
    assert "违约金" in tokens and "人民法院" in tokens
    assert "，" not in tokens and "。" not in tokens
    assert to_search_text("违约金") == "违约 违约金"
