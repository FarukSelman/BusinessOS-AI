"""Token cost from a configurable price table (evals/assistant/pricing.json or --pricing)."""
from __future__ import annotations

import json
from pathlib import Path

DEFAULT_PRICING = Path(__file__).with_name("pricing.json")


def load_pricing(path: str | Path | None = None) -> dict:
    return json.loads(Path(path or DEFAULT_PRICING).read_text(encoding="utf-8"))


def model_price(pricing: dict, model: str | None) -> dict | None:
    """Longest price-table key that the model name starts with ('gpt-4o-mini-2024-07-18' -> 'gpt-4o-mini')."""
    model = model or ""
    keys = sorted((k for k in pricing["per_million_tokens"] if model.startswith(k)), key=len, reverse=True)
    return pricing["per_million_tokens"][keys[0]] if keys else None


def call_cost(pricing: dict, call: dict) -> float | None:
    price = model_price(pricing, call.get("model") or call.get("model_requested"))
    if price is None:
        return None
    cached = call.get("cached_tokens", 0)
    fresh = call.get("prompt_tokens", 0) - cached
    return (fresh * price["input"] + cached * price.get("cached_input", price["input"])
            + call.get("completion_tokens", 0) * price["output"]) / 1_000_000


def calls_cost(pricing: dict, calls: list[dict]) -> float | None:
    costs = [call_cost(pricing, c) for c in calls]
    if any(c is None for c in costs):
        return None
    return round(sum(costs), 8)
