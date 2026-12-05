# Fine-tuned weights

`apertus-concierge-lora/` is the trained LoRA adapter for the night-concierge model. You don't need to retrain to use it.

**The app uses it on this machine** with `APERTUS_BACKEND=local` (the default when no `LLM_BASE_URL` is set; `app/local_model.py`). Run from `src/`: `uvicorn app.main:app`
loads the base model + this adapter on the local GPU, in 4-bit on GPUs under 20 GB (e.g. an 8 GB laptop GPU), so the
hardware note below applies only to bf16 / vLLM serving.

| | |
|---|---|
| Base model | `swiss-ai/Apertus-8B-Instruct-2509` (downloaded automatically at load time) |
| Adapter | LoRA r=16, alpha=32, on `q_proj k_proj v_proj o_proj`, 54.6 MB |
| Source | `nastiakhit2709/apertus-concierge-lora` (private), revision `a4d13d4` |
| Training | `finetuning/train_lora.py`, 2 epochs on 391 rows, L40S, 2026-12-04 |
| Hyperparameters | lr 2e-4 (linear decay, no warmup), effective batch 8 (2 × 4 accumulation), 2 epochs = 98 steps, bf16 |
| Validation | eval loss 0.294 → **0.215**, token accuracy 91.6% → **94.0%** (epoch 1 → 2; somewhat optimistic, see `finetuning/README.md`) |
| Behaviour (90 held-out scenarios) | outcome 76% → **83%**, right pathway 22/40 → **34/40**, intent 84% → **97%** (base → fine-tuned, `docs/results/2026-12-05_1000_base-vs-finetuned.md`) |

These are the final weights, which are also the best ones: eval loss was lowest at the last epoch.

## Hardware

The adapter runs on top of the 8B base model, which needs a GPU with at least 24 GB of memory (for example an L4, A10G, L40S or A100). A laptop GPU is not enough.

## Option 1: serve it with vLLM (OpenAI-compatible API, the app's format)

On any machine with a suitable GPU and `pip install vllm`:

```bash
python finetuning/serve_vllm.py --adapter weights/apertus-concierge-lora
```

Without a GPU, run it on Hugging Face Jobs. This uses the Hub copy and bills per minute, so cancel the job afterwards:

```powershell
hf jobs uv run --flavor l40sx1 --timeout 1h --secrets HF_TOKEN --expose 8000 -d `
  finetuning/serve_vllm.py --adapter nastiakhit2709/apertus-concierge-lora
hf jobs inspect <job_id>      # shows the public URL
hf jobs cancel <job_id>       # when done
```

Then point the app at it:

```powershell
$env:APERTUS_BASE_URL = "https://<url>/v1"
$env:APERTUS_MODEL = "concierge"
```

## Option 2: load it in Python (transformers + peft)

```python
import torch
from transformers import AutoModelForCausalLM, AutoTokenizer
from peft import PeftModel

path = "weights/apertus-concierge-lora"
tok = AutoTokenizer.from_pretrained(path)
base = AutoModelForCausalLM.from_pretrained("swiss-ai/Apertus-8B-Instruct-2509",
                                            dtype=torch.bfloat16, device_map="auto")
model = PeftModel.from_pretrained(base, path)
```

## Restore the folder

```powershell
hf download nastiakhit2709/apertus-concierge-lora --local-dir weights/apertus-concierge-lora
```
