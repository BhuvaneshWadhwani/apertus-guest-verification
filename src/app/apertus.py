"""
apertus.py: minimal client for Apertus v1.5 via any OpenAI-compatible endpoint
(default: the Keera gateway).

    from app.apertus import Apertus
    llm = Apertus()            # or Apertus("70b"), "8b-thinking", "70b-thinking", or a full model name
    print(llm.chat("Hi! Who are you?"))

CLI:
    python -m app.apertus --list-models
    python -m app.apertus "question"
    python -m app.apertus -m 70b "question"

Endpoint (hackathon template names; the older APERTUS_* names still work, LLM_* win):
    LLM_API_KEY   (APERTUS_API_KEY)  key, else the first non-empty line of token.txt in the repo root
    LLM_BASE_URL  (APERTUS_BASE_URL) any OpenAI-compatible endpoint (Keera gateway, vLLM, HF Jobs, ...)
    LLM_NAME      (APERTUS_MODEL)    model name, e.g. 8b, 70b or "concierge" for the fine-tuned adapter
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

from openai import OpenAI

DEFAULT_BASE_URL = "https://gateway.keera.ch/api/v1"
MODELS = {
    "8b": "apertus-v1-5-8b",                # default, tool calls
    "70b": "apertus-v1-5-70b",              # tool calls
    "8b-thinking": "apertus-v1-5-8b-thinking",    # reasoning, NO tool calls
    "70b-thinking": "apertus-v1-5-70b-thinking",  # reasoning, NO tool calls
}
TOKEN_FILE = Path(__file__).resolve().parents[2] / "token.txt"   # repo root (src/app/apertus.py)
ENV_ALIASES = {"LLM_API_KEY": "APERTUS_API_KEY", "LLM_BASE_URL": "APERTUS_BASE_URL", "LLM_NAME": "APERTUS_MODEL"}


def use_llm_env() -> None:
    """Map the template's LLM_* variables onto the names the code reads; LLM_* take precedence."""
    for new, old in ENV_ALIASES.items():
        if os.getenv(new):
            os.environ[old] = os.environ[new]


def api_key() -> str | None:
    key = os.getenv("APERTUS_API_KEY")
    if not key and TOKEN_FILE.exists():
        key = next((l.strip() for l in TOKEN_FILE.read_text(encoding="utf-8-sig").splitlines() if l.strip()), None)
    return key


class Apertus:
    def __init__(self, model: str | None = None, temperature: float = 0.2, max_tokens: int = 1024,
                 timeout: float = 120, max_retries: int = 3):
        key = api_key()
        if not key:
            raise RuntimeError(f"Set LLM_API_KEY or paste the key into {TOKEN_FILE}")
        model = model or os.getenv("APERTUS_MODEL") or "8b"
        self.model = MODELS.get(model, model)
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.last_usage = None
        self.last_latency = None
        self.client = OpenAI(
            base_url=os.getenv("APERTUS_BASE_URL") or DEFAULT_BASE_URL,
            api_key=key,
            timeout=timeout,
            max_retries=max_retries,
        )

    def list_models(self) -> list[str]:
        return [m.id for m in self.client.models.list().data]

    def chat(self, prompt: str | list[dict], system: str | None = None, json_mode: bool = False, **kwargs: Any) -> str:
        """prompt: a string or a list of OpenAI-style messages."""
        if isinstance(prompt, list):
            messages = prompt
        else:
            messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
        return self.complete(messages, json_mode=json_mode, **kwargs).content or ""

    def complete(self, messages: list[dict], json_mode: bool = False, **kwargs: Any):
        """Returns the full message (.content, .tool_calls). Pass tools=[...] for tool calls."""
        if kwargs.get("tools") and self.model.endswith("-thinking"):
            raise ValueError(f"{self.model} does not support tool calls; use '8b' or '70b'")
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
        except Exception as e:  # server may not support response_format
            if not (json_mode and "response_format" in str(e)):
                raise
            params.pop("response_format")
            resp = self.client.chat.completions.create(**params)
        self.last_usage = resp.usage
        self.last_latency = time.time() - t0
        return resp.choices[0].message


def parse_json_loose(raw: str) -> dict:
    """Parse JSON even if wrapped in ```json fences or surrounded by text."""
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip())
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", raw, re.S)
        if m:
            return json.loads(m.group(0))
        raise ValueError(f"The model returned non-JSON:\n{raw[:500]}")


if __name__ == "__main__":
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    use_llm_env()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = sys.argv[1:]
    model = None
    if len(args) >= 2 and args[0] in ("-m", "--model"):
        model, args = args[1], args[2:]
    llm = Apertus(model)
    if args[:1] == ["--list-models"]:
        print("\n".join(llm.list_models()))
    else:
        question = " ".join(args) or "Introduce yourself in one sentence."
        print(f"[{llm.model}] > {question}\n")
        print(llm.chat(question))
        if llm.last_usage:
            print(f"\n-- {llm.last_usage.total_tokens} tokens, {llm.last_latency:.1f}s")
