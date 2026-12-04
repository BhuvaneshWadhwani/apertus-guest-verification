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


def test_rows_train_only_on_assistant_answers():
    examples = build_dataset.build()
    rows = [r for ex in examples for r in build_dataset.prompt_completion(ex["messages"])]
    assert len(rows) >= len(examples)  # multi-step turns give one row per answer
    for r in rows:
        assert r["prompt"][0]["role"] == "system" and r["prompt"][-1]["role"] == "user"
        assert [m["role"] for m in r["completion"]] == ["assistant"]


def test_refused_tool_calls_are_context_not_targets():
    msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"},
            {"role": "assistant", "content": "wrong call"},
            {"role": "user", "content": orchestrator.tool_result_content("request_passkey_auth", {"ok": False})},
            {"role": "assistant", "content": "corrected call"}]
    rows = build_dataset.prompt_completion(msgs)
    assert [r["completion"][0]["content"] for r in rows] == ["corrected call"]
    assert any(m["content"] == "wrong call" for m in rows[0]["prompt"])


def test_generator_is_deterministic_and_keeps_eval_unseen():
    from finetuning import generate_scenarios
    a, b = generate_scenarios.generate(), generate_scenarios.generate()
    assert a == b and len(a) >= 200
    assert build_dataset.overlaps_eval("Something is wrong with my door!", build_dataset._eval_texts())
    eval_texts = build_dataset._eval_texts()
    guests = [t["guest"] for sc in a for t in sc["turns"] if "guest" in t]
    assert not any(build_dataset.overlaps_eval(g, eval_texts) for g in guests[:60])


def test_generated_file_is_up_to_date():
    """scenarios_generated.jsonl must be what the generator produces (re-run it after editing the banks)."""
    from finetuning import generate_scenarios
    on_disk = [json.loads(l) for l in generate_scenarios.OUT.read_text(encoding="utf-8").splitlines() if l.strip()]
    assert on_disk == generate_scenarios.generate()
