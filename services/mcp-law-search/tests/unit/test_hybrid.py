"""CR-14：RRF 融合与 tsquery 构造。"""

from datetime import date

import pytest
from mcp_law_search.index.hybrid import Hit, rrf, to_tsquery


def _hit(no: str, law: str = "civil-code-2020") -> Hit:
    return Hit(
        law,
        "中华人民共和国民法典",
        no,
        f"第{no}条",
        None,
        "内容",
        "现行有效",
        date(2021, 1, 1),
        "法律",
    )


def test_rrf_merges_and_orders() -> None:
    bm25 = [_hit("585"), _hit("584"), _hit("577")]
    vector = [_hit("584"), _hit("588")]
    fused = rrf([bm25, vector])
    assert [h.article_no for h in fused] == ["584", "585", "588", "577"]
    assert fused[0].score == pytest.approx(1 / 62 + 1 / 61)


def test_rrf_single_ranking_keeps_order() -> None:
    assert [h.article_no for h in rrf([[_hit("1"), _hit("2")]])] == ["1", "2"]
    assert rrf([]) == []


def test_to_tsquery_or_terms_and_escaping() -> None:
    q = to_tsquery("违约金过高，请求调整")
    assert "'违约金'" in q and " | " in q and "，" not in q
    # jieba 会把撇号拆开；无论如何输出里不能出现未配对的单引号或反斜杠
    for raw in ("O'Brien 条款", "a\\b'c"):
        q = to_tsquery(raw)
        assert "\\" not in q
        assert all(part.startswith("'") and part.endswith("'") for part in q.split(" | "))
    assert to_tsquery("\uff01\uff01") == ""
