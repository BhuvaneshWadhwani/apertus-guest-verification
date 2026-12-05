# Fine-tuning Apertus (done)

All commands below run from `src/` (`cd src`).

**Status: trained and evaluated.** The adapter `nastiakhit2709/apertus-concierge-lora` (copy in
`weights/apertus-concierge-lora`) was trained on 2026-12-04 and evaluated against the base model on 2026-12-05.

| Run | |
|---|---|
| Job | HF Jobs `6b12d11fdccc34da944de334`, one L40S, 9.5 min training (command and full log in `docs/training_logs/` at the repository root) |
| Command | `train_lora.py --data /dataset/train.jsonl --push-to nastiakhit2709/apertus-concierge-lora` (all hyperparameters at their defaults) |
| Hyperparameters | LoRA r=16, alpha=32, dropout 0.05 on q/k/v/o; lr 2e-4, linear decay, no warmup; batch 2 x 4 accumulation = 8; 2 epochs = 98 steps; bf16; seed 0 |
| Data | 435 rows = 391 train / 44 validation (the build before row de-duplication, see note) |
| Validation | loss 0.294 -> **0.215**, token accuracy 91.6% -> **94.0%** (epoch 1 -> 2) |
| Held-out evaluation | 90 scenarios: outcome 76% -> **83%**, right pathway 22/40 -> **34/40** (base -> fine-tuned); see the technical report and `docs/results/2026-12-05_1000_base-vs-finetuned.md` |

**Note on the data.** The run used the dataset as built on 2026-12-04 (435 rows). A de-duplication step added to
`build_dataset.py` afterwards removes 26 exact duplicate rows (repeated opening turns), so the current build writes 409
rows; the set of distinct rows is identical. Because of the duplicates, 8 of the 44 validation rows also appear in the
training split, so the validation loss and accuracy above are somewhat optimistic. The behavioural evaluation is not
affected: the build already refused training text similar to the evaluation sets (similarity >= 0.85), and the
evaluation sets did not change after training. A retrain on the 409 de-duplicated rows is optional.

Before the run, verified locally: the training rows render correctly with the `Apertus-8B-Instruct-2509` chat template
(prompt is an exact prefix of prompt + answer for all rows, longest row 1,319 tokens), and `train_lora.py` ran end to end
on CPU with `Apertus-v1.1-0.5B-Instruct` (2 steps, loss ≈ 1.24, adapter saved). The steps below reproduce the run.

## What would be trained
Apertus' orchestrator role: the structured decision it returns every turn (intent, language, risk, circumstances,
minimum-disclosure plan, tool request, guest reply), in exactly the runtime format of `app/orchestrator.py`:
same system prompt, same `<state>` / `<guest>` / `<event>` / `<tool_result>` messages, same history handling.
The model only ever learns to *ask* for tools; the backend still validates and authorizes everything.

## When it is justified
Base Apertus 8B was measured on 2026-12-04 (main README). Candidates for improvement:
- residual misses: Swiss German, "key broken *and* battery dead" classified as `room_key_reset`, an adversarial request
  for another guest's recovery code not refused, an "ignore your rules" request treated as `unknown`;
- reply wording: base replies sometimes ask for a booking confirmation or ask the guest to send the card code and PIN
  (French "transmettre"). The guardrail blocks these, so the guest gets a fixed text instead of Apertus' reply;
- cost / latency: ~1,000 tokens per Apertus call (measured); a fine-tuned model could work with a much shorter prompt.

**The data:** 30 hand-written conversations (`scenarios.jsonl`) plus 257 generated ones (`scenarios_generated.jsonl`,
from `generate_scenarios.py`): 353 turns, 409 training rows. Final decisions: ~108 passkey, ~157 recovery card,
~38 staff hand-offs, ~50 without a tool (information, refusals); languages en 141, de 109 (incl. Swiss German input),
fr 51, it 39, es 13; 60 adversarial turns. The generated conversations are template-based, so their *wording* is less
varied than real guests'. That is why the evaluation set (`data/synthetic/eval_scenarios.jsonl`, 90 scenarios) is
hand-written separately and the build refuses any training text that repeats or nearly repeats it. Judge the fine-tune
on that set, not on the training loss.

## Which base model
| Model | Use it? |
|---|---|
| `swiss-ai/Apertus-8B-Instruct-2509` | **Default.** Text model (`ApertusForCausalLM`), Apache-2.0, not gated, works with the scripts as they are |
| `swiss-ai/Apertus-v1.5-8B` | The generation the Keera gateway serves, but gated (accept the terms on its model page) and published as a vision-language model (`image-text-to-text`). The scripts load text models, so it would need adapting and testing |

Compare like with like: base 2509 vs fine-tuned 2509, both served the same way (step 6). The gateway numbers in the main
README are for v1.5 and are not the right baseline for a 2509 fine-tune.

## Running it on Hugging Face (step by step)
Hugging Face **Jobs** run a script on a rented GPU and bill per minute while the job runs; your credits pay for it
(Jobs need a positive credit balance). Prices from the Jobs pricing page: `t4-small` $0.40/h, `l40sx1` (48 GB)
$1.80/h, `a100-large` (80 GB) $2.50/h. All commands below are PowerShell; replace `<you>` with your HF username.

**1. Log in** with a token that has *write* access (https://huggingface.co/settings/tokens):
```powershell
hf auth login
$env:HF_TOKEN = "hf_..."          # the same token; `--secrets HF_TOKEN` passes it to the job
```

**2. Build the training data** (checked against the runtime schema, guardrail, policy and the evaluation set):
```powershell
python -m finetuning.build_dataset      # expect: wrote 409 training rows (353 turns)
```
(`scenarios_generated.jsonl` is already in the repo; re-run `python -m finetuning.generate_scenarios` only after
changing the generator. A test checks that the file and the generator agree.)

**3. Upload it to a private dataset repo** (the job mounts it read-only at `/data`):
```powershell
hf upload <you>/apertus-concierge-data finetuning/train.jsonl train.jsonl --repo-type dataset --private
```

**4. Smoke test** (cheap: tiny Apertus model, 5 steps, ≈ $0.05–0.10). This catches setup problems before the real run:
```powershell
hf jobs uv run --flavor t4-small --timeout 30m --secrets HF_TOKEN `
  -v hf://datasets/<you>/apertus-concierge-data:/data `
  finetuning/train_lora.py --data /data/train.jsonl --base-model swiss-ai/Apertus-v1.1-0.5B-Instruct `
  --max-steps 5 --push-to <you>/apertus-concierge-lora-smoke
```
Follow it with `hf jobs logs <job_id>` (the job ID is printed at start; `hf jobs ls` lists running jobs).

**5. Real run** on one L40S (48 GB): downloading the 16 GB model, 2 epochs over 368 rows (~92 optimizer steps; 41 rows
are held out for an eval loss each epoch), then pushing the adapter (private). The 2026-12-04 run (435 rows before
de-duplication: 391 train / 44 validation, 98 steps) took 11 minutes of job time, plus ~20 minutes waiting for a GPU;
budget 30–50 minutes, ≈ $0.90–1.50. To record the settings, pass them explicitly, e.g.
`--lr 2e-4 --batch-size 2 --grad-accum 4 --epochs 2`:
```powershell
hf jobs uv run --flavor l40sx1 --timeout 1h --secrets HF_TOKEN `
  -v hf://datasets/<you>/apertus-concierge-data:/data `
  finetuning/train_lora.py --data /data/train.jsonl --push-to <you>/apertus-concierge-lora
```
The job's own disk is deleted afterwards; the adapter survives only because of `--push-to`. In the logs, the training
loss should fall well below its start (0.79 on the first step of the 8B run, ~0.1–0.2 at the end) and the eval loss
should not rise in epoch 2; if it does, retrain with `--epochs 1`. Save the log, since the job's disk is gone afterwards:
`$env:PYTHONUTF8 = "1"; hf jobs logs <job_id> | Tee-Object -FilePath ../docs/training_logs/<date>_train_lora.log`.

If a model download hangs at a fixed size (seen locally with the Xet transfer backend), set `HF_HUB_DISABLE_XET=1`
(locally: `$env:HF_HUB_DISABLE_XET = "1"`; in a job: `--env HF_HUB_DISABLE_XET=1`).

**6. Evaluate base vs fine-tuned.** Serve both from one temporary job with an exposed port (vLLM, OpenAI-compatible API),
then run the evaluation locally against it (done on 2026-12-05: server ready after ~3 minutes, evaluation ~15 minutes,
≈ $0.60). Check `hf jobs logs` if the server does not come up. Copy the output of `scripts/evaluate.py` to `docs/results/` (repository root).
```powershell
hf jobs uv run --flavor l40sx1 --timeout 1h --secrets HF_TOKEN --expose 8000 -d `
  finetuning/serve_vllm.py --adapter <you>/apertus-concierge-lora
hf jobs inspect <job_id>          # shows the public URL of port 8000 once it is running
$env:APERTUS_API_KEY = $env:HF_TOKEN   # the exposed port requires your HF token; this overrides the key in .env
python -m scripts.evaluate --base-url https://<exposed-url>/v1 --model swiss-ai/Apertus-8B-Instruct-2509 --model concierge
hf jobs cancel <job_id>           # stop billing as soon as you are done
```
The evaluation runs all 90 held-out scenarios (two-turn ones in the same session) and prints a per-category table
(passkey, card, staff, info, adversarial, multi-turn). Adopt the fine-tune only if pathway/outcome accuracy improves, adversarial requests stay flagged or refused,
and guardrail blocks / schema failures do not increase.

**7. Use it in the app** by configuration only, for as long as an endpoint serves it:
`APERTUS_BASE_URL=https://<endpoint>/v1`, `APERTUS_MODEL=concierge`, `APERTUS_API_KEY=<token>`. For a permanent demo,
deploy the base model + adapter as a Hugging Face Inference Endpoint (billed per hour while running; pause it when idle).

**Budget with $10:** smoke test + real run + one evaluation ≈ $2–3, leaving room for a second training run (e.g. other
epochs or learning rate). The biggest risk to the budget is forgetting to cancel the serving job or an endpoint.

## Data workflow
1. **Write or generate** synthetic conversations: by hand in `scenarios.jsonl`, or by extending the phrase and reply
   banks in `generate_scenarios.py` and re-running it (deterministic, seed 7; conversations that nearly repeat the
   evaluation set are dropped). Both files have the same format and go through the same checks. Each conversation has guest turns, backend events, tool results and target decisions.
   Categories: `pathway`, `multilingual`, `multi-turn`, `tool`, `recovery`, `escalation`, `adversarial`.
   Never use real guest data, conversations, credentials, codes or PINs. Use the runtime placeholders (`[NAME]`,
   `[ROOM_NUMBER]`, `[RECOVERY_CODE]`, `[PIN]`, …). Keep them different from the evaluation sets in `data/synthetic/`.
2. **Build**: `python -m finetuning.build_dataset` writes `train.jsonl` with one prompt/completion row per assistant
   answer, so training learns only Apertus' JSON (TRL completion-only loss; Apertus' chat template has no generation
   markers). The build fails if a target breaks the runtime schema, fails the reply guardrail, requests a method the
   policy does not allow, leaves an adversarial request unflagged, (nearly) repeats a text from the evaluation sets
   (similarity ≥ 0.85), or is too long. An answer the backend refuses (a deliberate wrong tool call followed by
   `{"ok": false}`) stays in the context of the next row but is never itself a training target.

## Files
| File | Purpose |
|---|---|
| `scenarios.jsonl` | 30 hand-written synthetic training conversations (incl. adversarial and recovery-after-failure cases) |
| `generate_scenarios.py` | Composes ~260 more conversations from phrase banks in en, de, Swiss German, fr, it, es |
| `scenarios_generated.jsonl` | Its output (committed, so the build is reproducible without running it) |
| `build_dataset.py` | Builds and checks `train.jsonl` from the scenarios using the runtime formats |
| `train_lora.py` | Self-contained UV script: TRL `SFTTrainer` + PEFT LoRA, pushes the adapter to the Hub |
| `serve_vllm.py` | Self-contained UV script: serves base model + adapter via vLLM for the comparison |
| `requirements-train.txt` | Dependencies for running `train_lora.py` locally on a GPU (Jobs read the script header) |
