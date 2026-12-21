"""The assistant's chat model comes from settings (.env), default gpt-4o-mini (no real API call)."""
from types import SimpleNamespace
from unittest.mock import MagicMock

from app.ai.openai.client import OpenAIClient
from app.core.config import Settings, settings


def _client():
    c = OpenAIClient.__new__(OpenAIClient)
    c.client = MagicMock()
    c.client.chat.completions.create.return_value = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content="ok"))])
    c.client.with_options.return_value = c.client
    return c


def test_default_is_gpt_4o_mini():
    assert Settings.model_fields["OPENAI_CHAT_MODEL"].default == "gpt-4o-mini"


def test_every_call_uses_the_configured_model(monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_CHAT_MODEL", "test-model-x")
    c = _client()
    c.chat(system_prompt="s", user_prompt="u")
    c.chat_with_tools(messages=[{"role": "user", "content": "u"}], tools=None)
    c.chat_json(system_prompt="s", user_prompt="u", schema={}, schema_name="n")
    models = [call.kwargs["model"] for call in c.client.chat.completions.create.call_args_list]
    assert models == ["test-model-x"] * 3


def test_an_explicit_model_still_wins(monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_CHAT_MODEL", "test-model-x")
    c = _client()
    c.chat(system_prompt="s", user_prompt="u", model="other")
    assert c.client.chat.completions.create.call_args.kwargs["model"] == "other"


def test_temperatures_are_unchanged():
    import inspect

    assert inspect.signature(OpenAIClient.chat).parameters["temperature"].default == 0.2
    assert inspect.signature(OpenAIClient.chat_with_tools).parameters["temperature"].default == 0.2
