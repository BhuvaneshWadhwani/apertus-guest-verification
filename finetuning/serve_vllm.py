# /// script
# requires-python = ">=3.10"
# dependencies = ["vllm>=0.10.2"]
# ///
"""Serve base Apertus and the fine-tuned LoRA adapter side by side (OpenAI-compatible API, vLLM).

Meant for a temporary Hugging Face Job with an exposed port, so scripts/evaluate.py can compare
base and fine-tuned Apertus on the same held-out data (see finetuning/README.md):

    hf jobs uv run --flavor l40sx1 --timeout 1h --secrets HF_TOKEN --expose 8000 -d \\
        finetuning/serve_vllm.py --adapter <you>/apertus-concierge-lora

Served model names: the base model ID (e.g. swiss-ai/Apertus-8B-Instruct-2509) and "concierge".
Cancel the job when the evaluation is done (`hf jobs cancel <job_id>`): it is billed per minute.
"""

import argparse
import subprocess
import sys

p = argparse.ArgumentParser()
p.add_argument("--base-model", default="swiss-ai/Apertus-8B-Instruct-2509")
p.add_argument("--adapter", required=True, help="Hub repo of the LoRA adapter from train_lora.py")
p.add_argument("--port", default="8000")
a = p.parse_args()

cmd = [sys.executable, "-m", "vllm.entrypoints.openai.api_server", "--model", a.base_model,
       "--host", "0.0.0.0", "--port", a.port, "--max-model-len", "4096",
       "--enable-lora", "--max-lora-rank", "64", "--lora-modules", f"concierge={a.adapter}"]
print(" ".join(cmd), flush=True)
sys.exit(subprocess.call(cmd))
