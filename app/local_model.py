"""Run the fine-tuned Apertus (base model + LoRA adapter from weights/) on this machine's GPU.

Used when APERTUS_BACKEND=local (the default). The adapter was trained on exactly the orchestrator's
messages, so router.call_llm passes them through unchanged. Nothing leaves the machine.

Memory: the 8B base needs ~16 GB in bf16. On smaller GPUs (e.g. an 8 GB laptop GPU) it is loaded in
4-bit NF4 (~5.5 GB, bitsandbytes). LOCAL_QUANT=auto|4bit|bf16 overrides the choice. Without a CUDA GPU
loading fails with a clear error and the orchestrator falls back to rules + fixed texts.

Dependencies: pip install -r requirements-local.txt (plus a CUDA build of torch).
"""

from __future__ import annotations

import json
import threading
import time

from app import config

_lock = threading.Lock()
_model = None
_tokenizer = None
_state = "not_loaded"


def base_model() -> str:
    if config.LOCAL_BASE_MODEL:
        return config.LOCAL_BASE_MODEL
    cfg = json.loads((config.LOCAL_ADAPTER / "adapter_config.json").read_text(encoding="utf-8"))
    return cfg["base_model_name_or_path"]


def available() -> bool:
    return (config.LOCAL_ADAPTER / "adapter_config.json").exists()


def state() -> str:
    return _state


def _load() -> None:
    global _model, _tokenizer, _state
    with _lock:
        if _model is not None:
            return
        _state = "loading"
        try:
            import torch
            from peft import PeftModel
            from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

            if not torch.cuda.is_available():
                raise RuntimeError("no CUDA GPU found (install a CUDA build of torch, or set APERTUS_BACKEND=api)")
            gpu_gb = torch.cuda.get_device_properties(0).total_memory / 2**30
            quant = config.LOCAL_QUANT if config.LOCAL_QUANT != "auto" else ("bf16" if gpu_gb >= 20 else "4bit")
            kwargs: dict = {"device_map": "cuda:0", "dtype": torch.bfloat16}
            if quant == "4bit":
                kwargs["quantization_config"] = BitsAndBytesConfig(
                    load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True,
                    bnb_4bit_compute_dtype=torch.bfloat16)
            t0 = time.time()
            print(f"local Apertus: loading {base_model()} ({quant}) + {config.LOCAL_ADAPTER.name} "
                  f"on {torch.cuda.get_device_name(0)} ({gpu_gb:.0f} GB)...", flush=True)
            tokenizer = AutoTokenizer.from_pretrained(config.LOCAL_ADAPTER)
            model = AutoModelForCausalLM.from_pretrained(base_model(), **kwargs)
            model = PeftModel.from_pretrained(model, config.LOCAL_ADAPTER)
            model.eval()
            _model, _tokenizer, _state = model, tokenizer, "ready"
            print(f"local Apertus: ready in {time.time() - t0:.0f} s", flush=True)
        except Exception as e:
            _state = f"error: {e}"
            print(f"local Apertus: {_state}", flush=True)
            raise


def preload() -> None:
    """Start loading in the background so the first guest does not wait for it."""
    if _state == "not_loaded":
        threading.Thread(target=lambda: _safe_load(), daemon=True, name="load-apertus").start()


def _safe_load() -> None:
    try:
        _load()
    except Exception:
        pass  # state() reports the error; calls fall back to rules


def generate(messages: list[dict], max_tokens: int = 300) -> tuple[str, int, int, float]:
    """Greedy (temperature 0) completion. Returns (text, prompt tokens, completion tokens, latency)."""
    if _model is None:
        if _state.startswith("error"):
            raise RuntimeError(_state)
        _load()  # waits for a running preload (same lock)
    import torch

    t0 = time.time()
    ids = _tokenizer.apply_chat_template(messages, add_generation_prompt=True, return_tensors="pt",
                                         return_dict=True).to(_model.device)
    with _lock, torch.inference_mode():
        out = _model.generate(**ids, max_new_tokens=max_tokens, do_sample=False,
                              pad_token_id=_tokenizer.pad_token_id or _tokenizer.eos_token_id)
    new = out[0, ids["input_ids"].shape[1]:]
    text = _tokenizer.decode(new, skip_special_tokens=True)
    return text, int(ids["input_ids"].shape[1]), int(new.shape[0]), time.time() - t0
