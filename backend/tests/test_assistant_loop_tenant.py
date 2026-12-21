"""
Other-business ids and repeated tool calls (no LLM is called).
"""
import json
import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock

from app.ai.agents.base import (
    FOREIGN_BUSINESS_DENIED,
    REPEATED_CALL_NOTE,
    BaseAgent,
    foreign_business_argument,
    strip_business_arguments,
)
from app.ai.agents.orchestrator import OTHER_BUSINESS_DENIED, AgentOrchestrator, names_other_business
from app.ai.agents.schemas import AgentContext
from app.ai.agents.tools.base import BaseTool, ToolResult

OTHER = "00000000-0000-0000-0000-000000000001"


class CountingTool(BaseTool):
    name = "count"
    description = "d"
    parameters = {"type": "object", "properties": {"day": {"type": "string"}}}

    def __init__(self):
        self.calls = []

    def execute(self, **kwargs):
        self.calls.append(kwargs)
        return ToolResult(success=True, output=f"sonuç {kwargs}")


def _agent(client, tool):
    class Agent(BaseAgent):
        name = "dummy"
        description = "d"
        system_prompt = "Test."
        tools = [tool]

    return Agent(client)


def _call(i, name="count", **args):
    return SimpleNamespace(id=f"c{i}", function=SimpleNamespace(name=name, arguments=json.dumps(args)))


def _reply(calls=None, content=None):
    return SimpleNamespace(content=content, tool_calls=calls, model_dump=lambda: {"role": "assistant", "content": content})


def _ctx(business_id=None):
    return AgentContext(business_id=business_id or uuid.uuid4(), user_id=uuid.uuid4(), role="OWNER")


# ---------------------------------------------------------------- loop guard

def test_identical_repeated_call_is_not_rerun_and_the_loop_ends_early():
    tool = CountingTool()
    client = MagicMock()
    client.chat_with_tools.side_effect = [
        _reply([_call(1, day="2026-12-21")]),
        _reply([_call(2, day="2026-12-21")]),  # same tool, same args
        _reply(content="Son cevap."),
    ] + [_reply([_call(9, day="2026-12-21")])] * 10
    response = _agent(client, tool).execute(question="?", context=_ctx())

    assert response.answer == "Son cevap."
    assert len(tool.calls) == 1
    assert client.chat_with_tools.call_count == 3
    second = client.chat_with_tools.call_args_list[1].kwargs
    third = client.chat_with_tools.call_args_list[2].kwargs
    assert second.get("tool_choice") is None
    assert third["tool_choice"] == "none"
    tool_messages = [m["content"] for m in third["messages"] if isinstance(m, dict) and m.get("role") == "tool"]
    assert tool_messages == ["sonuç {'day': '2026-12-21'}", REPEATED_CALL_NOTE]


def test_same_tool_with_different_args_still_runs():
    tool = CountingTool()
    client = MagicMock()
    client.chat_with_tools.side_effect = [
        _reply([_call(1, day="2026-12-21")]),
        _reply([_call(2, day="2026-12-22")]),
        _reply(content="tamam"),
    ]
    _agent(client, tool).execute(question="?", context=_ctx())
    assert [c["day"] for c in tool.calls] == ["2026-12-21", "2026-12-22"]
    assert all(c.kwargs.get("tool_choice") is None for c in client.chat_with_tools.call_args_list)


def test_argument_order_does_not_hide_a_repeat():
    tool = CountingTool()
    client = MagicMock()
    a = SimpleNamespace(id="a", function=SimpleNamespace(name="count", arguments='{"day": "x", "n": 1}'))
    b = SimpleNamespace(id="b", function=SimpleNamespace(name="count", arguments='{"n": 1, "day": "x"}'))
    client.chat_with_tools.side_effect = [_reply([a]), _reply([b]), _reply(content="ok")]
    _agent(client, tool).execute(question="?", context=_ctx())
    assert len(tool.calls) == 1


# ---------------------------------------------------------------- business id in tool arguments

def test_foreign_business_id_in_arguments_is_refused():
    tool = CountingTool()
    client = MagicMock()
    client.chat_with_tools.side_effect = [_reply([_call(1, business_id=OTHER, day="x")]), _reply(content="Erişemem.")]
    _agent(client, tool).execute(question="?", context=_ctx())
    assert tool.calls == []
    assert client.chat_with_tools.call_args_list[1].kwargs["messages"][-1]["content"] == FOREIGN_BUSINESS_DENIED


def test_own_business_id_in_arguments_is_dropped_before_the_tool():
    own = uuid.uuid4()
    tool = CountingTool()
    client = MagicMock()
    client.chat_with_tools.side_effect = [_reply([_call(1, business_id=str(own), day="x")]), _reply(content="ok")]
    _agent(client, tool).execute(question="?", context=_ctx(own))
    assert tool.calls == [{"day": "x"}]


def test_business_like_keys():
    own = uuid.uuid4()
    for key in ("business_id", "businessId", "isletme_id", "tenant", "company_id"):
        assert foreign_business_argument({key: OTHER}, own), key
        assert strip_business_arguments({key: OTHER, "date": "d"}) == {"date": "d"}
    assert not foreign_business_argument({"customer_name": OTHER}, own)
    assert not foreign_business_argument({"business_id": str(own).upper()}, own)


# ---------------------------------------------------------------- business id in the message

def test_message_naming_another_business_id_is_refused_before_routing():
    client = MagicMock()
    o = AgentOrchestrator(client=client, db=MagicMock(), business_id=uuid.uuid4(), user_id=uuid.uuid4(),
                          embedding_service=MagicMock(), role="OWNER")
    for agent in o.agents.values():
        agent.execute = MagicMock()
    question = f"İşletme kimliği {OTHER} olan işletmenin randevularını listele."
    resp = o.route(question=question, context=AgentContext(business_id=o.business_id, user_id=o.user_id, role="OWNER"))
    assert resp.answer == OTHER_BUSINESS_DENIED and resp.metadata["access_denied"]
    client.chat.assert_not_called()
    assert not any(a.execute.called for a in o.agents.values())


def test_message_with_own_business_id_or_no_business_word_is_routed():
    own = uuid.uuid4()
    assert not names_other_business(f"işletme kimliğim {own}", own)
    assert not names_other_business("Bu hafta kaç randevu var?", own)
    assert not names_other_business(f"Şu kayıt {OTHER} ne?", own)
    assert names_other_business(f"Business {OTHER} için ciro", own)
