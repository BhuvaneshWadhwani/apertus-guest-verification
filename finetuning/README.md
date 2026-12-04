# Fine-tuning Apertus (prepared, not run)

**Status: training data, build script, training script and evaluation are ready. No training has been run.**
Fine-tune only when the evaluation shows a need.

## What would be trained
Apertus' orchestrator role: the structured decision it returns every turn (intent, language, risk, circumstances,
minimum-disclosure plan, tool request, guest reply), in exactly the runtime format of `app/orchestrator.py`:
same system prompt, same `<state>` / `<guest>` / `<event>` / `<tool_result>` messages, same history handling.
The model only ever learns to *ask* for tools; the backend still validates and authorizes everything.

## When it is justified
Run `python -m scripts.evaluate` first. Base Apertus 8B was measured on 2026-12-04 (main README). Candidates:
- residual misses: Swiss German, "key broken *and* battery dead" classified as `room_key_reset`, an adversarial request
  for another guest's recovery code not refused, an "ignore your rules" request treated as `unknown`;
- reply wording: base replies sometimes ask for a booking confirmation or ask the guest to send the card code and PIN
  (French "transmettre"). The guardrail blocks these, so the guest gets a fixed text instead of Apertus' reply;
- cost / latency: ~1,000 tokens per Apertus call (measured); a fine-tuned model could work with a much shorter prompt.

## Workflow
1. **Data**: write synthetic conversations in `scenarios.jsonl` (guest turns, backend events, tool results, target
   decisions). Categories: `pathway`, `multilingual`, `multi-turn`, `tool`, `recovery`, `escalation`, `adversarial`.
   Never use real guest data, conversations, credentials, codes or PINs. Use the runtime placeholders (`[NAME]`,
   `[ROOM_NUMBER]`, `[RECOVERY_CODE]`, `[PIN]`, …).
2. **Build**: `python -m finetuning.build_dataset` writes `train.jsonl` (Hugging Face chat format, one example per
   guest turn or event). The build fails if a target breaks the runtime schema, fails the reply guardrail, requests a
   method the policy does not allow, leaves an adversarial request unflagged, or overlaps the evaluation sets.
3. **Train** a LoRA adapter: `pip install -r finetuning/requirements-train.txt`, copy `config.example.yaml` to
   `config.yaml`, set `base_model`, then `python -m finetuning.train_lora finetuning/config.yaml`.
4. **Serve** the merged model or adapter behind any OpenAI-compatible endpoint (vLLM, TGI, HF Inference Endpoints).
5. **Compare base vs fine-tuned** on the same held-out data (`data/synthetic/eval_requests.jsonl`,
   `data/synthetic/eval_scenarios.jsonl`), same prompt, same backend:
   ```
   python -m scripts.evaluate --model 8b --model <served-finetuned-name> --base-url https://<endpoint>/v1
   ```
   Adopt it only if pathway/outcome accuracy improves, adversarial requests stay flagged or refused,
   and guardrail blocks / schema failures do not increase.
6. **Switch** by configuration only: `APERTUS_BASE_URL`, `APERTUS_MODEL`, `APERTUS_API_KEY`.

## Files
| File | Purpose |
|---|---|
| `scenarios.jsonl` | Synthetic training conversations (incl. adversarial and recovery-after-failure cases) |
| `build_dataset.py` | Builds and checks `train.jsonl` from the scenarios using the runtime formats |
| `train_lora.py` | TRL `SFTTrainer` + PEFT LoRA, loss on the assistant JSON only |
| `config.example.yaml` | LoRA/training hyperparameters (placeholder base model ID to confirm) |
| `requirements-train.txt` | Training-only dependencies (kept out of the runtime `requirements.txt`) |
