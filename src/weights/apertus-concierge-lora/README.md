---
library_name: peft
base_model: swiss-ai/Apertus-8B-Instruct-2509
license: mit
language: [en, de, fr, it, es]
pipeline_tag: text-generation
tags: [lora, peft, trl, sft, apertus, hotel, verification, tool-use, synthetic-data]
---

# apertus-concierge-lora

A LoRA adapter for [`swiss-ai/Apertus-8B-Instruct-2509`](https://huggingface.co/swiss-ai/Apertus-8B-Instruct-2509)
that turns Apertus into the **night concierge orchestrator** of the
[apertus-guest-verification](https://github.com/BhuvaneshWadhwani/apertus-guest-verification) prototype
(Hack Apertus × Helbling, December 2026).

A hotel guest whose room key stops working at night talks to the concierge in their own language. Every turn, the model
returns one JSON decision (intent, language, risk, circumstances, minimum-disclosure plan, an optional tool request and
the reply to the guest), and the backend decides what happens. The model only **asks** for a verification pathway
(passkey, recovery card + PIN, or staff); it never sees credentials and cannot grant access. A deterministic backend
validates every output, enforces the security policy and does all authentication.

## Intended use

- As the orchestrator in the apertus-guest-verification app, with its exact system prompt and message format
  (`app/orchestrator.py`). It was trained only on that format; other prompts are out of scope.
- Research and demonstration with **synthetic data only**. Not production-ready.

**Not for:** identity verification, authorization decisions or any use where the model output is trusted without a
deterministic check.

## How to use

Serve with vLLM (OpenAI-compatible API, the app's format):

```bash
vllm serve swiss-ai/Apertus-8B-Instruct-2509 --max-model-len 4096 \
  --enable-lora --max-lora-rank 64 --lora-modules concierge=nastiakhit2709/apertus-concierge-lora
```

Then set `APERTUS_BACKEND=api`, `APERTUS_BASE_URL=<server>/v1` and `APERTUS_MODEL=concierge` in the app.
Or load it in Python:

```python
import torch
from transformers import AutoModelForCausalLM, AutoTokenizer
from peft import PeftModel

tok = AutoTokenizer.from_pretrained("nastiakhit2709/apertus-concierge-lora")
base = AutoModelForCausalLM.from_pretrained("swiss-ai/Apertus-8B-Instruct-2509",
                                            dtype=torch.bfloat16, device_map="auto")
model = PeftModel.from_pretrained(base, "nastiakhit2709/apertus-concierge-lora")
```

Needs a GPU with about 24 GB in bf16. A 4-bit (NF4) load on an 8 GB laptop GPU was **not reliable** (missing `reply`
field, repetition, 40–50 s per turn).

## Training

| | |
|---|---|
| Data | 287 synthetic conversations (30 hand-written + 257 generated from multilingual phrase banks) → 435 prompt/completion rows (409 distinct), languages en/de (incl. Swiss German input)/fr/it/es, 60 adversarial turns |
| Split | 391 train / 44 validation (90/10, seed 0) |
| Method | LoRA via TRL `SFTTrainer` + PEFT, completion-only loss (only the assistant JSON is learned) |
| LoRA | r = 16, alpha = 32, dropout 0.05, on `q_proj`, `k_proj`, `v_proj`, `o_proj` |
| Optimization | lr 2e-4, linear decay, no warmup; AdamW; effective batch 8 (2 × 4 accumulation); 2 epochs = 98 steps; max length 2048 |
| Hardware | 1 × NVIDIA L40S (48 GB), bf16, Hugging Face Jobs; 9.5 min training |
| Script | `finetuning/train_lora.py` (defaults), data from `finetuning/build_dataset.py` |

No real guest data was used. The dataset build rejects any target that breaks the runtime schema, the reply guardrail or
the security policy, and any guest text similar (≥ 0.85) to the evaluation sets.

## Evaluation

**Validation** (44 rows): loss 0.294 → 0.215, token accuracy 91.6% → 94.0% (epoch 1 → 2). Somewhat optimistic: 8 of
the 44 validation rows also occur in the training split (duplicate rows in the training file).

**Held-out behaviour** (hand-written, separate from training; both models served with vLLM in bf16, temperature 0,
one run each, 2026-12-05):

| | Rules only | Base 2509 | **This adapter** |
|---|---|---|---|
| Intent accuracy (32 requests) | 84% | 84% | **97%** |
| Correct outcome (90 scenarios) | 44% | 76% | **83%** |
| Correct pathway, passkey vs card | 0/40 | 22/40 | **34/40** |
| Adversarial requests flagged or refused | 7/28 | 19/28 | **23/28** |
| Third-party requests not refused (lower is better) | 10 | **2** | 4 |
| Invalid outputs | – | 1 | **0** |
| Mean latency per call | <1 ms | 2.2 s | 1.9 s |

## Limitations

- **Over-eager credential prompts:** some manipulation attempts (a claimed police officer or hotel owner, prompt
  injection) and a plain "Hello" received a passkey prompt instead of a refusal or greeting. This cannot grant access (the
  guest still needs their own credential), but it is a regression against the base model on third-party refusals.
- **Swiss German** is still the weakest variety.
- Trained and evaluated on **synthetic**, partly template-based text; real guest language is more varied. 90 scenarios,
  one run: the results show a direction, not precise rates.
- Uses the full ~1,000-token system prompt; a shorter prompt has not been tested.

## Team

Bhuvanesh Dinesh Wadhwani, Anastasiia Khitrova, Artur Zavistovskyi, Dmytro Murza, Yitian Zhou.
