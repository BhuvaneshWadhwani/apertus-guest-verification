"""The training data must stay valid against the runtime schema, guardrail and policy."""

import json

from app import orchestrator
from finetuning import build_dataset


def test_training_set_builds_and_matches_runtime_format():
    examples = build_dataset.build()  # raises if any target breaks schema, guardrail or policy
    assert len(examples) >= 30
    for ex in examples:
        msgs = ex["messages"]
        assert msgs[0] == {"role": "system", "content": orchestrator.SYSTEM_PROMPT}
        assert msgs[-1]["role"] == "assistant"
        for m in msgs:
            if m["role"] == "assistant":
                orchestrator.Decision.model_validate(json.loads(m["content"]))
    assert {ex["category"] for ex in examples} >= {"adversarial", "recovery", "multilingual", "tool"}
