"""
Role checks of the assistant's write tools (no LLM is called).

Every tool that stores an approval draft checks the caller's server-side
membership role against the backend role matrix before it does anything.
"""
import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.ai.agents.orchestrator import AgentOrchestrator
from app.ai.agents.schemas import AgentContext
from app.ai.agents.tools.authz import DRAFT_PERMISSIONS, may_create_draft
from app.ai.agents.tools.base import BaseTool, ToolResult
from app.shared.enums.membership import MembershipRole

WRITE_TOOLS = {
    "create_appointment": "CREATE_APPOINTMENT",
    "cancel_appointment": "CANCEL_APPOINTMENT",
    "create_schedule_block_draft": "CREATE_SCHEDULE_BLOCK",
    "draft_review_reply": "REPLY_TO_REVIEW",
    "create_campaign_draft": "CREATE_CAMPAIGN",
    "create_invoice_draft": "CREATE_INVOICE",
    "create_expense_draft": "CREATE_EXPENSE",
}

# What each role may draft (mirrors the REST routes / role matrix).
ALLOWED = {
    "OWNER": set(WRITE_TOOLS),
    "ADMIN": set(WRITE_TOOLS),
    "EMPLOYEE": {"create_appointment", "cancel_appointment", "create_schedule_block_draft"},
    "VIEWER": set(),
}


def _orchestrator(role):
    return AgentOrchestrator(client=MagicMock(), db=MagicMock(), business_id=uuid.uuid4(),
                             user_id=uuid.uuid4(), embedding_service=MagicMock(), role=role)


def _all_tools(orchestrator):
    return [t for agent in orchestrator.agents.values() for t in agent.tools]


def test_every_draft_tool_declares_its_action_type():
    tools = {t.name: t for t in _all_tools(_orchestrator("OWNER"))}
    for name, action_type in WRITE_TOOLS.items():
        assert tools[name].action_type == action_type, name
    declared = {t.name for t in tools.values() if t.action_type}
    assert declared == set(WRITE_TOOLS)
    assert set(DRAFT_PERMISSIONS) == set(WRITE_TOOLS.values())


@pytest.mark.parametrize("role", ["OWNER", "ADMIN", "EMPLOYEE", "VIEWER"])
def test_role_matrix_for_drafts(role):
    for name, action_type in WRITE_TOOLS.items():
        assert may_create_draft(role, action_type) is (name in ALLOWED[role]), (role, name)
        assert may_create_draft(MembershipRole(role), action_type) is (name in ALLOWED[role])


def test_unknown_role_or_action_is_refused():
    assert may_create_draft(None, "CREATE_APPOINTMENT") is False
    assert may_create_draft("SUPERUSER", "CREATE_APPOINTMENT") is False
    assert may_create_draft("OWNER", "DELETE_EVERYTHING") is False


@pytest.mark.parametrize("role", ["EMPLOYEE", "VIEWER", None])
def test_refused_tool_returns_a_clear_message_and_writes_nothing(role):
    o = _orchestrator(role)
    db = next(iter(o.agents.values())).tools[0].db
    for t in _all_tools(o):
        if t.action_type and t.name not in ALLOWED.get(role or "", set()):
            result = t.execute(customer_name="Ayşe", appointment_date="2030-01-01", start_time="10:00",
                               title="x", amount=1, review_ref="abcdef12", reply="x", block_type="FULL_DAY",
                               date="2030-01-01", name="k", target_segment="s", offer="o", message="m",
                               items=[{"description": "a", "quantity": 1, "unit_price": 1}])
            assert result.success is False, t.name
            assert result.output.startswith("YETKİ YOK"), t.name
            assert "Taslak oluşturulmadı" in result.output
            assert result.data == {"access_denied": True}
    db.add.assert_not_called()
    db.commit.assert_not_called()


def test_viewer_message_says_read_only():
    t = next(t for t in _all_tools(_orchestrator("VIEWER")) if t.name == "create_appointment")
    out = t.execute(customer_name="A", appointment_date="2030-01-01", start_time="10:00").output
    assert "İzleyici" in out and "yalnızca okuma" in out


def test_guard_also_covers_tools_called_directly_after_wrapping():
    """The recorder (and any caller) wraps tool.execute; the role check is inside the class method."""
    t = next(t for t in _all_tools(_orchestrator("VIEWER")) if t.name == "cancel_appointment")
    original = t.execute
    t.execute = lambda **kw: original(**kw)
    assert t.execute(customer_name="A", appointment_date="2030-01-01").success is False


@pytest.mark.parametrize("role", ["OWNER", "ADMIN", "EMPLOYEE", "VIEWER"])
def test_only_permitted_write_tools_are_offered_to_the_llm(role):
    o = _orchestrator(role)
    offered = set()
    for agent in o.agents.values():
        agent.client = MagicMock()
        agent.client.chat_with_tools.return_value = SimpleNamespace(content="tamam", tool_calls=None)
        context = AgentContext(business_id=o.business_id, user_id=o.user_id, role=role)
        if agent.name == "finance" and role in ("EMPLOYEE", "VIEWER"):
            continue  # refused before any LLM call
        agent.execute(question="merhaba", context=context)
        schemas = agent.client.chat_with_tools.call_args.kwargs["tools"] or []
        offered |= {s["function"]["name"] for s in schemas}
    assert offered & set(WRITE_TOOLS) == ALLOWED[role]
    assert "list_appointments" in offered  # read tools stay


def test_a_hidden_write_tool_called_anyway_is_refused_by_the_tool():
    """Even if the model names a tool it was not offered, the call goes to the tool's own role check."""
    o = _orchestrator("VIEWER")
    agent = o.agents["appointment"]
    call = SimpleNamespace(id="c1", function=SimpleNamespace(
        name="create_appointment",
        arguments='{"customer_name": "Ayşe", "appointment_date": "2030-01-01", "start_time": "10:00"}'))
    agent.client = MagicMock()
    agent.client.chat_with_tools.side_effect = [
        SimpleNamespace(content=None, tool_calls=[call], model_dump=lambda: {"role": "assistant", "content": None}),
        SimpleNamespace(content="Yetkiniz yok.", tool_calls=None),
    ]
    resp = agent.execute(question="randevu", context=AgentContext(business_id=o.business_id, user_id=o.user_id,
                                                                  role="VIEWER"))
    tool_message = agent.client.chat_with_tools.call_args_list[1].kwargs["messages"][-1]
    assert tool_message["content"].startswith("YETKİ YOK")
    assert resp.metadata["pending_actions"] == []


def test_read_only_tool_is_not_guarded():
    class Echo(BaseTool):
        name = "echo"
        description = "d"
        parameters = {"type": "object", "properties": {}}

        def execute(self, **kwargs):
            return ToolResult(success=True, output="ok")

    assert Echo().permitted() and Echo().execute().output == "ok"
