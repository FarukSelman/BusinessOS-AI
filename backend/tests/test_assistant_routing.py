"""
Routing labels, forced knowledge-base search and out-of-scope refusals (no real LLM).
"""
import json
import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.ai.agents.orchestrator import (
    CLASSIFICATION_PROMPT,
    OUT_OF_SCOPE_FALLBACK,
    AgentOrchestrator,
)
from app.ai.agents.schemas import AgentContext, AgentResponse
from app.ai.agents.tools.rag_tools import KB_NOT_FOUND
from app.ai.agents.tools.service_tools import fold_tr


def _orchestrator(client):
    return AgentOrchestrator(client=client, db=MagicMock(), business_id=uuid.uuid4(), user_id=uuid.uuid4(),
                             embedding_service=MagicMock(), role="OWNER")


def _ctx(o):
    return AgentContext(business_id=o.business_id, user_id=o.user_id, role="OWNER")


def test_router_prompt_has_policy_and_out_of_scope_and_service_rules():
    for label in ("policy —", "out_of_scope —"):
        assert label in CLASSIFICATION_PROMPT
    assert "Bir hizmetin veya ürünün fiyatı finance değildir" in CLASSIFICATION_PROMPT
    assert "Hizmetin fiyatı, süresi" in CLASSIFICATION_PROMPT


@pytest.mark.parametrize("answer, label", [("policy", "policy"), ("out_of_scope", "out_of_scope"),
                                           ("Etiket: policy.", "policy"), ("sales", "sales")])
def test_router_reads_the_new_labels(answer, label):
    client = MagicMock()
    client.chat.return_value = answer
    assert _orchestrator(client)._classify_intent(question="x") == label


def test_policy_goes_to_customer_support_with_kb_search_forced_first():
    client = MagicMock()
    client.chat.return_value = "policy"
    o = _orchestrator(client)
    for agent in o.agents.values():
        agent.execute = MagicMock(return_value=AgentResponse(answer="ok", agent_name=agent.name))
    o.route(question="kural?", context=_ctx(o))
    o.agents["customer_support"].execute.assert_called_once()
    assert o.agents["customer_support"].execute.call_args.kwargs["first_tool"] == "search_knowledge_base"
    assert not any(a.execute.called for n, a in o.agents.items() if n != "customer_support")


def test_first_tool_is_forced_only_on_the_first_call():
    client = MagicMock()
    o = _orchestrator(client)
    agent = o.agents["customer_support"]
    kb = next(t for t in agent.tools if t.name == "search_knowledge_base")
    kb.repository = MagicMock()
    kb.repository.search.return_value = SimpleNamespace(is_empty=True, context="")
    call = SimpleNamespace(id="c1", function=SimpleNamespace(name="search_knowledge_base",
                                                            arguments=json.dumps({"query": "iptal kuralı"})))
    agent.client = MagicMock()
    agent.client.chat_with_tools.side_effect = [
        SimpleNamespace(content=None, tool_calls=[call], model_dump=lambda: {"role": "assistant", "content": None}),
        SimpleNamespace(content="Bu bilgi bilgi tabanında bulunamadı.", tool_calls=None),
    ]
    agent.execute(question="kural?", context=_ctx(o), first_tool="search_knowledge_base")
    first, second = agent.client.chat_with_tools.call_args_list
    assert first.kwargs["tool_choice"] == {"type": "function", "function": {"name": "search_knowledge_base"}}
    assert "tool_choice" not in second.kwargs
    tool_msgs = [m for m in second.kwargs["messages"] if isinstance(m, dict) and m.get("role") == "tool"]
    assert tool_msgs[-1]["content"] == KB_NOT_FOUND
    assert "BULUNAMADI" in KB_NOT_FOUND and "uydurma" in KB_NOT_FOUND


def test_unknown_first_tool_is_ignored():
    o = _orchestrator(MagicMock())
    agent = o.agents["appointment"]
    agent.client = MagicMock()
    agent.client.chat_with_tools.return_value = SimpleNamespace(content="ok", tool_calls=None)
    agent.execute(question="x", context=_ctx(o), first_tool="search_knowledge_base")
    assert "tool_choice" not in agent.client.chat_with_tools.call_args.kwargs


def test_out_of_scope_runs_no_agent_and_no_tool():
    client = MagicMock()
    client.chat.side_effect = ["out_of_scope", "Bu konuda yardımcı olamam."]
    o = _orchestrator(client)
    for agent in o.agents.values():
        agent.execute = MagicMock()
    resp = o.route(question="genel bir soru", context=_ctx(o))
    assert resp.answer == "Bu konuda yardımcı olamam." and resp.metadata == {"out_of_scope": True}
    assert resp.tools_used == []
    assert not any(a.execute.called for a in o.agents.values())
    refusal_call = client.chat.call_args_list[1].kwargs
    assert "CEVAPLAMA" in refusal_call["system_prompt"] and refusal_call["user_prompt"] == "genel bir soru"
    client.chat_with_tools.assert_not_called()


def test_out_of_scope_falls_back_to_a_fixed_refusal():
    client = MagicMock()
    client.chat.side_effect = ["out_of_scope", RuntimeError("down")]
    o = _orchestrator(client)
    assert o.route(question="x", context=_ctx(o)).answer == OUT_OF_SCOPE_FALLBACK


def test_every_agent_prompt_tells_the_model_not_to_guess_missing_data():
    o = _orchestrator(MagicMock())
    agent = o.agents["analytics"]
    agent.client = MagicMock()
    agent.client.chat_with_tools.return_value = SimpleNamespace(content="ok", tool_calls=None)
    agent.execute(question="x", context=_ctx(o))
    system = agent.client.chat_with_tools.call_args.kwargs["messages"][0]["content"]
    assert "tahmin etme" in system and "erişemediğini" in system


@pytest.mark.parametrize("a, b", [("KERATİN Bakımı", "keratin bakimi"), ("Manikür", "MANIKUR"),
                                  ("Saç  Kesimi", "sac kesimi")])
def test_turkish_fold(a, b):
    assert fold_tr(a) == fold_tr(b)


def _section(number):
    """The text of one numbered category in the router prompt."""
    start = CLASSIFICATION_PROMPT.index(f"\n{number}. ")
    end = CLASSIFICATION_PROMPT.index(f"\n{number + 1}. ", start)
    return CLASSIFICATION_PROMPT[start:end]


def test_finance_category_covers_money_in_and_out_including_breakdowns():
    finance = _section(6)
    for word in ("Ciro", "gelir", "gider", "harcama", "masraf", "kâr", "kategori", "en çok"):
        assert word in finance, word


def test_analytics_category_excludes_money_questions():
    analytics = _section(4)
    assert "para tutarı içermeyen" in analytics
    assert "ciro, gelir, gider veya kâr içeren" in analytics


def test_money_rule_holds_for_rankings_and_keeps_prices_in_sales():
    rule = next(line for line in CLASSIFICATION_PROMPT.splitlines() if line.startswith("- İşletmenin kazandığı"))
    assert "sıralama, dağılım veya karşılaştırma olsa da finance" in rule
    assert "harcama" in rule and "Bir hizmetin veya ürünün fiyatı finance değildir: sales" in rule


@pytest.mark.parametrize("label", ["finance", "analytics"])
def test_router_label_reaches_the_matching_agent(label):
    client = MagicMock()
    client.chat.return_value = label
    o = _orchestrator(client)
    for agent in o.agents.values():
        agent.execute = MagicMock(return_value=AgentResponse(answer="ok", agent_name=agent.name))
    assert o.route(question="x", context=_ctx(o)).agent_name == label
    assert [n for n, a in o.agents.items() if a.execute.called] == [label]
