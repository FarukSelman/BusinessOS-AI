"""
Live smoke test of the assistant evaluation (real OpenAI API, real demo data).
Skipped unless RUN_ASSISTANT_EVAL=1; the full set runs with scripts/assistant_eval.py.
"""
import os

import pytest

pytestmark = [
    pytest.mark.assistant_eval,
    pytest.mark.skipif(os.getenv("RUN_ASSISTANT_EVAL") != "1",
                       reason="API maliyeti: RUN_ASSISTANT_EVAL=1 ile açılır"),
]


def test_one_sample_end_to_end():
    from evals.assistant.pricing import load_pricing
    from evals.assistant.runner import Runner, load_dataset, select

    pricing = load_pricing()
    runner = Runner(pricing=pricing, usd_try=pricing["default_usd_try"], reset=False, with_docs=False,
                    log=lambda *_: None)
    meta, records = runner.run(select(load_dataset(), ids=["HIZ-01"]), 1, runner_dataset_path())
    assert meta["cleanup"]["other_businesses_untouched"]
    assert records[0]["usage"]["llm_calls"] >= 2


def runner_dataset_path():
    from evals.assistant.runner import DATASET

    return DATASET
