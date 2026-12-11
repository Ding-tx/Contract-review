from pathlib import Path

import pytest
from adp_core.settings import BaseServiceSettings
from adp_llm import Gateway
from adp_llm.fake import FakeLLM, FakeLLMNoMatchError

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "llm" / "demo.yaml"


def _gw(fake: FakeLLM) -> Gateway:
    return Gateway(BaseServiceSettings(_env_file=None), backend=fake)


async def test_fixture_match_by_model_and_contains() -> None:
    fake = FakeLLM(fixtures=FIXTURE)
    gw = _gw(fake)
    msgs = [
        {"role": "system", "content": "你是法务"},
        {"role": "user", "content": "检查违约责任对等性"},
    ]
    r = await gw.chat("chat-main", msgs)
    assert r.content == '{"item_id": "PUR-007", "verdict": "risk", "risk_level": "high"}'
    assert fake.calls[-1].messages == msgs
    assert fake.calls[-1].model == "chat-main"

    r = await gw.chat("chat-fast", [{"role": "user", "content": "这是什么合同"}])
    assert r.content == "采购合同"


async def test_contains_only_checks_last_user_message() -> None:
    fake = FakeLLM(fixtures=FIXTURE)
    msgs = [
        {"role": "user", "content": "违约责任对等性"},
        {"role": "assistant", "content": "好的"},
        {"role": "user", "content": "继续"},
    ]
    with pytest.raises(FakeLLMNoMatchError):
        await _gw(fake).chat("chat-main", msgs)


async def test_tool_calls_response() -> None:
    fake = FakeLLM(fixtures=FIXTURE)
    r = await _gw(fake).chat("chat-main", [{"role": "user", "content": "请调用 search_law"}])
    assert r.content is None
    assert [(c.name, c.arguments) for c in r.tool_calls] == [
        ("search_law", {"query": "违约金过高"})
    ]


async def test_fallback_rule_and_inline_rules() -> None:
    fake = FakeLLM([{"match": {}, "response": {"content": "FAKE_DEFAULT"}}], fixtures=FIXTURE)
    r = await _gw(fake).chat("chat-main", [{"role": "user", "content": "随便"}])
    assert r.content == "FAKE_DEFAULT"


def test_invalid_rule_rejected() -> None:
    with pytest.raises(ValueError, match="content 或 tool_calls"):
        FakeLLM([{"match": {}, "response": {}}])


async def test_fake_embed_and_rerank() -> None:
    fake = FakeLLM(embed_dim=8)
    gw = _gw(fake)
    v1, v2, v3 = await gw.embed(["甲", "乙", "甲"])
    assert len(v1) == 8
    assert v1 == v3
    assert v1 != v2
    assert abs(sum(x * x for x in v1) - 1.0) < 1e-9
    ranked = await gw.rerank("违约金", ["保密条款", "违约金上限", "违约责任"])
    assert ranked[0][0] == 1
    assert [c.kind for c in fake.calls] == ["embed", "rerank"]
