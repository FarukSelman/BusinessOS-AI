"""
Write requests the role may not make get a fixed, explicit refusal (no LLM is called).
"""
import json
import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.ai.agents.orchestrator import AgentOrchestrator
from app.ai.agents.schemas import AgentContext
from app.ai.agents.tools.permission_tools import NO_PERMISSION_TOOL, refusal_text


def _orchestrator(role):
    return AgentOrchestrator(client=MagicMock(), db=MagicMock(), business_id=uuid.uuid4(),
                             user_id=uuid.uuid4(), embedding_service=MagicMock(), role=role)


def _call(name, **args):
    return SimpleNamespace(id="c1", function=SimpleNamespace(name=name, arguments=json.dumps(args)))


def _reply(calls=None, content=None):
    return SimpleNamespace(content=content, tool_calls=calls, model_dump=lambda: {"role": "assistant", "content": content})


def _tool_names(agent):
    return [t.name for t in agent.tools]


def test_owner_gets_no_refusal_tool():
    o = _orchestrator("OWNER")
    assert all(NO_PERMISSION_TOOL not in _tool_names(a) for a in o.agents.values())


def test_viewer_gets_the_refusal_tool_wherever_there_are_write_tools():
    o = _orchestrator("VIEWER")
    for name in ("appointment", "customer_support", "finance", "marketing"):
        tool = next(t for t in o.agents[name].tools if t.name == NO_PERMISSION_TOOL)
        assert tool.permitted() and tool.action_type is None
        assert tool.parameters["properties"]["action"]["enum"]
    assert NO_PERMISSION_TOOL not in _tool_names(o.agents["analytics"])


def test_employee_refusal_tool_lists_only_what_the_role_lacks():
    o = _orchestrator("EMPLOYEE")
    assert NO_PERMISSION_TOOL not in _tool_names(o.agents["appointment"])
    finance = next(t for t in o.agents["finance"].tools if t.name == NO_PERMISSION_TOOL)
    assert set(finance.denied) == {"CREATE_INVOICE", "CREATE_EXPENSE"}


@pytest.mark.parametrize("role,label", [("VIEWER", "İzleyici"), ("EMPLOYEE", "Çalışan")])
def test_refusal_text_names_the_role(role, label):
    text = refusal_text(role, "CREATE_INVOICE")
    assert text.startswith(f"Bu işlem için yetkiniz yok (rolünüz: {label}).")
    assert "?" not in text


def test_agent_returns_the_fixed_refusal_without_another_llm_call():
    o = _orchestrator("VIEWER")
    agent = o.agents["appointment"]
    client = MagicMock()
    client.chat_with_tools.side_effect = [_reply([_call(NO_PERMISSION_TOOL, action="CREATE_APPOINTMENT")])]
    agent.client = client
    ctx = AgentContext(business_id=uuid.uuid4(), user_id=uuid.uuid4(), role="VIEWER")
    response = agent.execute(question="yarın 10'a randevu aç", context=ctx)
    assert client.chat_with_tools.call_count == 1
    assert response.answer == refusal_text("VIEWER", "CREATE_APPOINTMENT")
    assert response.metadata["access_denied"] is True and response.metadata["pending_actions"] == []
    offered = {t["function"]["name"] for t in client.chat_with_tools.call_args.kwargs["tools"]}
    assert NO_PERMISSION_TOOL in offered and "create_appointment" not in offered


def test_system_prompt_lists_denied_writes_only_for_restricted_roles():
    ctx_v = AgentContext(business_id=uuid.uuid4(), user_id=uuid.uuid4(), role="VIEWER")
    ctx_o = AgentContext(business_id=uuid.uuid4(), user_id=uuid.uuid4(), role="OWNER")
    viewer = _orchestrator("VIEWER").agents["appointment"]._build_messages(question="x", context=ctx_v)[0]["content"]
    owner = _orchestrator("OWNER").agents["appointment"]._build_messages(question="x", context=ctx_o)[0]["content"]
    assert "yapamadığı işlemler: randevu oluşturma" in viewer and NO_PERMISSION_TOOL in viewer
    assert NO_PERMISSION_TOOL not in owner
