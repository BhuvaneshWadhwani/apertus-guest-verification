"""
apertus.py: a single client for Apertus v1.5 for the Hack Apertus hackathon (Basel).

WHY THIS FILE
-------------
Hackathon rules: the core AI task must be done by Apertus v1.5 (8B or 70B).
We have no GPU on our laptops, so the main path is the API:

  * CSCS Inference API (OpenAI-compatible), reached through the Keera Gateway.
    Everything is configured via .env; the API key is read from token.txt.

Fallback (backend="local"): the same model run locally with transformers.
Needs a GPU with ~20 GB or more (Kaggle / Colab / server); it will not run on a laptop CPU.

USAGE
-----
    from apertus import Apertus
    llm = Apertus()                          # settings from .env, key from token.txt
    llm70 = Apertus("70b")                   # short names: 8b, 70b, 8b-thinking, 70b-thinking
    print(llm.chat("Hi! Who are you?"))
    data = llm.extract_json("Invoice #42, total CHF 1'250.00", schema_hint='{"invoice_no": str, "total": float}')

From the terminal:
    python apertus.py --list-models
    python apertus.py "Explain RAG in one sentence"
    python apertus.py -m 70b "Explain RAG in one sentence"
"""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

# python-dotenv loads variables from the .env file next to this script,
# so keys are never hardcoded (and never reach GitHub: .env is in .gitignore).
try:
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).with_name(".env"))
except ImportError:  # dotenv may be missing on Kaggle/Colab; set env vars manually there
    pass


# ---------------------------------------------------------------------------
# Settings (all can be overridden in .env)
# ---------------------------------------------------------------------------
# CSCS Inference through the Keera Gateway (provided by the organizers).
DEFAULT_BASE_URL = "https://gateway.keera.ch/api/v1"

# Models on the gateway:
#   apertus-v1-5-8b            fast, supports tool calls     <- for iterating
#   apertus-v1-5-70b           smarter, supports tool calls  <- for the final version
#   apertus-v1-5-8b-thinking   reasoning mode, NO tool calls
#   apertus-v1-5-70b-thinking  reasoning mode, NO tool calls
MODELS = {
    "8b": "apertus-v1-5-8b",
    "70b": "apertus-v1-5-70b",
    "8b-thinking": "apertus-v1-5-8b-thinking",
    "70b-thinking": "apertus-v1-5-70b-thinking",
}
DEFAULT_MODEL = MODELS["8b"]
# backend="local" needs the Hugging Face id, not the gateway name
DEFAULT_LOCAL_MODEL = "swiss-ai/Apertus-v1.5-8B"

# API key: APERTUS_API_KEY from .env, otherwise the first non-empty line of token.txt
TOKEN_FILE = Path(__file__).with_name("token.txt")


def _read_token_file() -> str | None:
    if TOKEN_FILE.exists():
        for line in TOKEN_FILE.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                return line.split("=", 1)[-1].strip() if "=" in line else line
    return None


class Apertus:
    """Thin wrapper around an OpenAI-compatible API (or local transformers)."""

    def __init__(
        self,
        model: str | None = None,
        base_url: str | None = None,
        api_key: str | None = None,
        backend: str | None = None,
        temperature: float = 0.2,
        max_tokens: int = 1024,
    ):
        self.backend = (backend or os.getenv("APERTUS_BACKEND", "api")).lower()
        model = MODELS.get(model, model)  # short names work: Apertus("70b")
        if self.backend == "local":
            self.model = model or os.getenv("APERTUS_LOCAL_MODEL", DEFAULT_LOCAL_MODEL)
        else:
            self.model = model or os.getenv("APERTUS_MODEL") or DEFAULT_MODEL
        self.temperature = temperature
        self.max_tokens = max_tokens

        if self.backend == "api":
            # The openai package is just an HTTP client here; it has nothing to do
            # with OpenAI itself. It talks to any compatible server (CSCS / vLLM).
            from openai import OpenAI

            key = api_key or os.getenv("APERTUS_API_KEY") or _read_token_file()
            if not key:
                raise RuntimeError(
                    "No API key: paste it into token.txt (one line) "
                    "or set APERTUS_API_KEY=... in .env"
                )
            self.client = OpenAI(
                base_url=base_url or os.getenv("APERTUS_BASE_URL") or DEFAULT_BASE_URL,
                api_key=key,
                timeout=float(os.getenv("APERTUS_TIMEOUT", "120")),
                max_retries=3,  # the service sometimes blinks; retries save the demo
            )
        elif self.backend == "local":
            self._load_local()
        else:
            raise ValueError("APERTUS_BACKEND must be 'api' or 'local'")

    # ------------------------------------------------------------------ API
    def list_models(self) -> list[str]:
        """Models available with our key. A good first check that everything works."""
        if self.backend != "api":
            return [self.model]
        return [m.id for m in self.client.models.list().data]

    def chat(
        self,
        prompt: str | list[dict],
        system: str | None = None,
        images: list[str | Path] | None = None,
        json_mode: bool = False,
        **kwargs: Any,
    ) -> str:
        """
        One model call, returns the answer text.

        prompt    - a string (the user question) OR a ready list of OpenAI-style
                    messages for a multi-turn conversation.
        system    - system prompt (role, rules, answer format).
        images    - image paths or URLs (v1.5 is multimodal: document scans,
                    robot camera frames, etc.).
        json_mode - ask the server for valid JSON (if the server does not
                    support it, we silently fall back).
        """
        messages = prompt if isinstance(prompt, list) else self._build_messages(prompt, system, images)

        if self.backend == "local":
            return self._local_generate(messages, **kwargs)

        return self.complete(messages, json_mode=json_mode, **kwargs).content or ""

    def complete(self, messages: list[dict], json_mode: bool = False, **kwargs: Any):
        """
        Low-level call: returns the whole message (with .content and .tool_calls).
        Use it for tool calling:
            msg = llm.complete(messages, tools=[...])
            if msg.tool_calls: ...
        Only apertus-v1-5-8b / -70b support tool calls (not the *-thinking models).
        """
        if kwargs.get("tools") and self.model.endswith("-thinking"):
            raise ValueError(f"{self.model} does not support tool calls; use a model without -thinking")
        params: dict[str, Any] = dict(
            model=self.model,
            messages=messages,
            temperature=kwargs.pop("temperature", self.temperature),
            max_tokens=kwargs.pop("max_tokens", self.max_tokens),
            **kwargs,
        )
        if json_mode:
            params["response_format"] = {"type": "json_object"}

        t0 = time.time()
        try:
            resp = self.client.chat.completions.create(**params)
        except Exception as e:  # some servers do not know response_format
            if json_mode and "response_format" in str(e):
                params.pop("response_format")
                resp = self.client.chat.completions.create(**params)
            else:
                raise
        self.last_usage = resp.usage  # useful for cost estimates (jury criterion "cost")
        self.last_latency = time.time() - t0
        return resp.choices[0].message

    def extract_json(self, text: str, schema_hint: str, instructions: str = "", images=None) -> dict:
        """
        Structured extraction: text or image -> dict.
        The core of tasks like "Artificialy: data extraction from financial documents".
        """
        system = (
            "You are a precise information-extraction engine. "
            "Return ONLY a JSON object, no prose, no markdown fences. "
            "Use null when a field is not present. Never invent values.\n"
            f"Target schema: {schema_hint}\n{instructions}"
        )
        raw = self.chat(text, system=system, images=images, json_mode=True, temperature=0.0)
        return parse_json_loose(raw)

    def embed(self, texts: list[str], model: str | None = None) -> list[list[float]]:
        """
        Embeddings via /v1/embeddings (for RAG). Check list_models() for an
        embedding model; open-weights embeddings are allowed by the rules.
        """
        model = model or os.getenv("EMBEDDING_MODEL")
        if not model:
            raise RuntimeError("Set EMBEDDING_MODEL in .env (see list_models()) or use BM25 from the notebook.")
        resp = self.client.embeddings.create(model=model, input=texts)
        return [d.embedding for d in resp.data]

    # ------------------------------------------------------------ helpers
    @staticmethod
    def _build_messages(prompt: str, system: str | None, images) -> list[dict]:
        messages: list[dict] = []
        if system:
            messages.append({"role": "system", "content": system})
        if images:
            # OpenAI vision format: content is a list of parts (text + image_url).
            parts: list[dict] = [{"type": "text", "text": prompt}]
            for img in images:
                parts.append({"type": "image_url", "image_url": {"url": _image_to_url(img)}})
            messages.append({"role": "user", "content": parts})
        else:
            messages.append({"role": "user", "content": prompt})
        return messages

    # -------------------------------------------------------- local backend
    def _load_local(self) -> None:
        """
        Local inference with transformers. GPU machines only (Kaggle T4x2, Colab,
        server). 8B in bf16 needs ~18 GB VRAM; on 16 GB use 4-bit (bitsandbytes).
        The model is gated: first accept the terms at huggingface.co/swiss-ai/Apertus-v1.5-8B
        and run `huggingface-cli login` (or set HF_TOKEN).
        """
        import torch
        from transformers import AutoModelForMultimodalLM, AutoProcessor

        load_kwargs: dict[str, Any] = dict(device_map="auto", torch_dtype=torch.bfloat16)
        if os.getenv("APERTUS_LOAD_4BIT", "0") == "1":
            from transformers import BitsAndBytesConfig

            load_kwargs["quantization_config"] = BitsAndBytesConfig(
                load_in_4bit=True, bnb_4bit_compute_dtype=torch.float16
            )
            load_kwargs["torch_dtype"] = torch.float16
        self.processor = AutoProcessor.from_pretrained(self.model)
        self.local_model = AutoModelForMultimodalLM.from_pretrained(self.model, **load_kwargs)

    def _local_generate(self, messages: list[dict], **kwargs: Any) -> str:
        inputs = self.processor.apply_chat_template(
            messages, add_generation_prompt=True, tokenize=True, return_dict=True, return_tensors="pt"
        ).to(self.local_model.device)
        out = self.local_model.generate(
            **inputs,
            max_new_tokens=kwargs.get("max_tokens", self.max_tokens),
            do_sample=kwargs.get("temperature", self.temperature) > 0,
            temperature=max(kwargs.get("temperature", self.temperature), 1e-5),
        )
        new_tokens = out[0, inputs["input_ids"].shape[1]:]
        return self.processor.decode(new_tokens, skip_special_tokens=True)


# ---------------------------------------------------------------------------
# Utilities
# ---------------------------------------------------------------------------
def _image_to_url(img: str | Path) -> str:
    """URLs pass through as-is; local files are encoded as a base64 data: URL."""
    s = str(img)
    if s.startswith(("http://", "https://", "data:")):
        return s
    mime = mimetypes.guess_type(s)[0] or "image/png"
    return f"data:{mime};base64," + base64.b64encode(Path(s).read_bytes()).decode()


def parse_json_loose(raw: str) -> dict:
    """LLMs sometimes wrap JSON in ```json ... ``` or add text around it. Extract the object."""
    raw = raw.strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", raw, re.S)
        if m:
            return json.loads(m.group(0))
        raise ValueError(f"The model returned non-JSON:\n{raw[:500]}")


# ---------------------------------------------------------------------------
# Quick check from the terminal
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # keeps the Windows console from crashing on unicode
    args = sys.argv[1:]
    model = None
    if len(args) >= 2 and args[0] in ("-m", "--model"):  # python apertus.py -m 70b "question"
        model, args = args[1], args[2:]
    llm = Apertus(model)
    if args and args[0] == "--list-models":
        print("\n".join(llm.list_models()))
    else:
        question = " ".join(args) or "Introduce yourself in one sentence."
        print(f"[{llm.model}] > {question}\n")
        print(llm.chat(question))
        if getattr(llm, "last_usage", None):
            print(f"\n-- {llm.last_usage.total_tokens} tokens, {llm.last_latency:.1f}s")
