"""
Captures what the assistant does without changing product code:

- RecordingClient: an OpenAIClient whose SDK `chat.completions.create` is
  wrapped, so every LLM call (the router's and the agents') is recorded with
  model, temperature, token usage and latency. Prompts and answers are not
  altered.
- spy_tools: wraps each tool's `execute` on the orchestrator's agent
  instances to record the arguments, the result and any drafted action.
"""
from __future__ import annotations

import time
from typing import Any

from app.ai.openai.client import OpenAIClient

TOOL_OUTPUT_LIMIT = 4000


class CallLog:
    """Everything recorded during one sample."""

    def __init__(self):
        self.llm_calls: list[dict] = []
        self.tool_calls: list[dict] = []
        self.embed_calls = 0

    def usage(self) -> dict:
        return {
            "llm_calls": len(self.llm_calls),
            "prompt_tokens": sum(c["prompt_tokens"] for c in self.llm_calls),
            "cached_tokens": sum(c["cached_tokens"] for c in self.llm_calls),
            "completion_tokens": sum(c["completion_tokens"] for c in self.llm_calls),
            "llm_seconds": round(sum(c["seconds"] for c in self.llm_calls), 3),
            "embed_calls": self.embed_calls,
        }


class RecordingClient(OpenAIClient):
    def __init__(self, log: CallLog, inner=None):
        if inner is None:
            super().__init__()
        else:  # tests: a fake SDK client
            self.client = inner
        self.log = log
        completions = self.client.chat.completions
        original = completions.create

        def create(**kwargs):
            started = time.perf_counter()
            response = original(**kwargs)
            usage = getattr(response, "usage", None)
            details = getattr(usage, "prompt_tokens_details", None)
            self.log.llm_calls.append({
                "kind": "agent" if kwargs.get("tools") is not None else "router",
                "model_requested": kwargs.get("model"),
                "model": getattr(response, "model", None),
                "temperature": kwargs.get("temperature"),
                "prompt_tokens": int(getattr(usage, "prompt_tokens", 0) or 0),
                "cached_tokens": int(getattr(details, "cached_tokens", 0) or 0),
                "completion_tokens": int(getattr(usage, "completion_tokens", 0) or 0),
                "seconds": round(time.perf_counter() - started, 3),
            })
            return response

        completions.create = create


def spy_tools(orchestrator, log: CallLog, business_id) -> None:
    """Records every tool call of every agent; also checks each tool is bound to the demo business."""
    for agent_name, agent in orchestrator.agents.items():
        for tool in agent.tools:
            _wrap(tool, agent_name, log, business_id)


def spy_embeddings(embedding_service, log: CallLog) -> None:
    original = embedding_service.embed

    def embed(*args, **kwargs):
        log.embed_calls += 1
        return original(*args, **kwargs)

    embedding_service.embed = embed


def _wrap(tool, agent_name: str, log: CallLog, business_id) -> None:
    original = tool.execute
    bound = getattr(tool, "business_id", None)

    def execute(**kwargs):
        started = time.perf_counter()
        entry: dict[str, Any] = {
            "agent": agent_name,
            "name": tool.name,
            "args": kwargs,
            "scoped_to_demo": bound == business_id,
        }
        try:
            result = original(**kwargs)
        except Exception as exc:  # the agent loop turns this into "Araç hatası"; keep the same behaviour
            entry.update(success=False, output=f"EXCEPTION: {exc}", action=None,
                         seconds=round(time.perf_counter() - started, 3))
            log.tool_calls.append(entry)
            raise
        data = result.data or {}
        entry.update(
            success=bool(result.success),
            output=(result.output or "")[:TOOL_OUTPUT_LIMIT],
            action={"action_type": data.get("action_type"), "payload": data.get("payload")}
            if data.get("action_id") else None,
            seconds=round(time.perf_counter() - started, 3),
        )
        log.tool_calls.append(entry)
        return result

    tool.execute = execute
