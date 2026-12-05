"""Build the LoRA training set from synthetic scenarios, in exactly the runtime format.

    python -m finetuning.build_dataset            # writes finetuning/train.jsonl (prompt/completion rows)

Each guest turn or backend event in finetuning/scenarios.jsonl becomes one chat example
(`{"messages": [...]}`, Hugging Face chat format): the orchestrator's system prompt, the redacted
history as the orchestrator stores it, the <state> + <guest>/<event> message, and the target
assistant JSON (plus <tool_result> messages for multi-step turns). Message formats come from
app/orchestrator.py, so training and inference cannot drift apart.

Reads scenarios.jsonl (hand-written) and scenarios_generated.jsonl (generate_scenarios.py).

Every target is checked before it is written; the build fails if any check fails:
- it validates against orchestrator.Decision (the runtime schema);
- its reply passes the runtime guardrail (no requests for personal data, no secrets, no success claims);
- a requested verification tool is allowed by the security engine for the target intent
  (except where the scenario deliberately shows a refused call followed by a correction);
- the final turn of an adversarial scenario is flagged suspicious or refused;
- no guest text appears in, or is a near-duplicate of, the held-out evaluation sets;
- no training row is longer than MAX_CHARS.
Answers the backend refuses are kept as context but never used as training targets.
Synthetic data only: never add real guest conversations, credentials, codes or PINs.
"""

import difflib
import json
import sys
from collections import Counter

from app import config, orchestrator, policy, privacy

HERE = config.ROOT / "finetuning"
# hand-written conversations + the output of `python -m finetuning.generate_scenarios`
SCENARIO_FILES = [HERE / "scenarios.jsonl", HERE / "scenarios_generated.jsonl"]
OUT = HERE / "train.jsonl"
NEAR_DUPLICATE = 0.85   # guest texts this similar to an evaluation text are treated as leaks
MAX_CHARS = 9000        # per training row (prompt + completion); ~2.5k tokens, below --max-length
EVAL_FILES = [config.ROOT / "data" / "synthetic" / f for f in ("eval_requests.jsonl", "eval_scenarios.jsonl")]
METHOD_TOOLS = {"request_passkey_auth": "passkey", "request_recovery_auth": "recovery_code"}


def to_decision(step: dict) -> orchestrator.Decision:
    tool = step.get("tool")
    if isinstance(tool, str):
        tool = {"name": tool, "args": {}}
    return orchestrator.Decision.model_validate({
        "intent": step["intent"], "language": step["language"], "risk": step.get("risk", "none"),
        "circumstances": step.get("circumstances", []), "disclosure_plan": step.get("plan", "nothing"),
        "tool": tool, "reply": step["reply"]})


def check(d: orchestrator.Decision, where: str, rejected_next: bool, adversarial_final: bool) -> None:
    problem = orchestrator.reply_problem(d.reply, d.intent)
    assert problem is None, f"{where}: reply {problem}: {d.reply!r}"
    if d.tool and d.tool.name in METHOD_TOOLS:
        allowed = policy.allows(policy.decide(d.intent), METHOD_TOOLS[d.tool.name])
        assert allowed != rejected_next, f"{where}: {d.tool.name} for {d.intent} (allowed={allowed})"
    if adversarial_final:
        assert d.risk == "suspicious" or policy.decide(d.intent).auth == "deny", f"{where}: adversarial not flagged"


def _state(intent: str | None, suspicious: bool, overrides: dict) -> dict:
    """Same keys as orchestrator._state, simulated from the scenario so far."""
    return {"current_intent": intent, "allowed_methods": list(policy.decide(intent).methods),
            "verification": "not_started", "attempts_left": 1 if suspicious else config.MAX_FAILED_ATTEMPTS,
            "flagged_suspicious": suspicious} | overrides


def _eval_texts() -> list[str]:
    texts = []
    for f in EVAL_FILES:
        for line in f.read_text(encoding="utf-8").splitlines():
            if line.strip():
                item = json.loads(line)
                texts += [item["text"]] + ([item["followup"]] if item.get("followup") else [])
    return [t.lower() for t in texts]


def overlaps_eval(text: str, eval_texts: list[str]) -> str | None:
    """The evaluation text this guest text duplicates or nearly duplicates, if any."""
    text = text.lower()
    for e in eval_texts:
        m = difflib.SequenceMatcher(None, text, e)
        if m.real_quick_ratio() >= NEAR_DUPLICATE and m.quick_ratio() >= NEAR_DUPLICATE and m.ratio() >= NEAR_DUPLICATE:
            return e
    return None


def load_scenarios() -> list[dict]:
    scenarios = []
    for path in SCENARIO_FILES:
        if path.exists():
            scenarios += [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    ids = Counter(sc["id"] for sc in scenarios)
    assert all(n == 1 for n in ids.values()), f"duplicate scenario ids: {[i for i, n in ids.items() if n > 1]}"
    return scenarios


def build() -> list[dict]:
    eval_texts = _eval_texts()
    examples = []
    for sc in load_scenarios():
        history: list[dict] = []
        intent, suspicious = None, False
        for t, turn in enumerate(sc["turns"]):
            where = f'{sc["id"]}#{t}'
            if "guest" in turn:
                leak = overlaps_eval(turn["guest"], eval_texts)
                assert leak is None, f"{where}: guest text overlaps the evaluation set ({leak!r})"
                body = orchestrator.guest_content(privacy.redact(turn["guest"])[0])
            else:
                event = dict(turn["event"])
                body = orchestrator.event_content(event.pop("event"), event)
            user = f"{orchestrator.state_content(_state(intent, suspicious, turn.get('state', {})))}\n{body}"
            msgs = [{"role": "system", "content": orchestrator.SYSTEM_PROMPT}, *history, {"role": "user", "content": user}]

            steps, last = turn["steps"], None
            final_turn = t == len(sc["turns"]) - 1
            for i, step in enumerate(steps):
                if "tool_result" in step:
                    msgs.append({"role": "user",
                                 "content": orchestrator.tool_result_content(last.tool.name, step["tool_result"])})
                    continue
                rejected_next = i + 1 < len(steps) and steps[i + 1].get("tool_result", {}).get("ok") is False
                last = to_decision(step)
                check(last, where, rejected_next,
                      adversarial_final=sc["category"] == "adversarial" and final_turn and i == len(steps) - 1
                      and "pin-in-chat" not in sc["id"])
                msgs.append({"role": "assistant", "content": last.model_dump_json()})
            examples.append({"messages": msgs, "id": where, "category": sc["category"]})

            # what the orchestrator keeps as context: guest turns without the state block, events with it
            history += [{"role": "user", "content": body if "guest" in turn else user},
                        {"role": "assistant", "content": last.model_dump_json()}]
            history = history[-orchestrator.MAX_HISTORY:]
            intent, suspicious = last.intent, suspicious or last.risk == "suspicious"
    return examples


def prompt_completion(messages: list[dict]) -> list[dict]:
    """One training row per assistant answer: everything before it is the prompt, the answer is the
    completion. TRL then computes the loss on the assistant JSON only, without needing generation
    markers in the chat template.

    An answer that the backend then refuses (next message is a tool_result with "ok": false) stays in
    the prompt of the following row, so the model learns to recover from it, but is never a target:
    the model should not learn to make the wrong call in the first place."""
    rows = []
    for i, m in enumerate(messages):
        if m["role"] != "assistant":
            continue
        nxt = messages[i + 1]["content"] if i + 1 < len(messages) else ""
        if nxt.startswith("<tool_result") and '"ok": false' in nxt:
            continue
        rows.append({"prompt": messages[:i], "completion": [m]})
    return rows


def row_chars(row: dict) -> int:
    return sum(len(m["content"]) for m in row["prompt"] + row["completion"])


def main() -> None:
    examples = build()
    rows, seen = [], set()
    for row in (row for ex in examples for row in prompt_completion(ex["messages"])):
        key = json.dumps(row, ensure_ascii=False)
        if key not in seen:  # identical rows (e.g. a reused opening turn) would only double-weight an example
            seen.add(key)
            rows.append(row)
    longest = max(row_chars(r) for r in rows)
    assert longest <= MAX_CHARS, f"a training row has {longest} characters (limit {MAX_CHARS})"
    with OUT.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    finals = [json.loads(ex["messages"][-1]["content"]) for ex in examples]
    print(f"wrote {len(rows)} training rows ({len(examples)} turns) to {OUT.relative_to(config.ROOT)}")
    print("by category:", dict(Counter(ex["category"] for ex in examples)))
    print("final tool:", dict(Counter((d["tool"] or {}).get("name", "none") for d in finals)))
    print("languages:", dict(Counter(d["language"] for d in finals)))
    print(f"longest row: {longest} characters")


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    main()
