"""
apertus.py: minimal client for Apertus v1.5 via the OpenAI-compatible Keera gateway.

    from apertus import Apertus
    llm = Apertus()            # or Apertus("70b"), "8b-thinking", "70b-thinking", or a full model name
    print(llm.chat("Hi! Who are you?"))

CLI:
    python apertus.py --list-models
    python apertus.py "question"
    python apertus.py -m 70b "question"

API key: first non-empty line of token.txt (next to this file); APERTUS_API_KEY overrides it.
Optional env overrides: APERTUS_MODEL, APERTUS_BASE_URL.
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

from openai import OpenAI

DEFAULT_BASE_URL = "https://gateway.keera.ch/api/v1"
MODELS = {
    "8b": "apertus-v1-5-8b",                # default, tool calls
    "70b": "apertus-v1-5-70b",              # tool calls
    "8b-thinking": "apertus-v1-5-8b-thinking",    # reasoning, NO tool calls
    "70b-thinking": "apertus-v1-5-70b-thinking",  # reasoning, NO tool calls
}
TOKEN_FILE = Path(__file__).with_name("token.txt")


def _api_key() -> str:
    key = os.getenv("APERTUS_API_KEY")
    if not key and TOKEN_FILE.exists():
        key = next((l.strip() for l in TOKEN_FILE.read_text(encoding="utf-8-sig").splitlines() if l.strip()), None)
    if not key:
        raise RuntimeError(f"Paste your API key into token.txt ({TOKEN_FILE})")
    return key


class Apertus:
    def __init__(self, model: str | None = None, temperature: float = 0.2, max_tokens: int = 1024):
        model = model or os.getenv("APERTUS_MODEL") or "8b"
        self.model = MODELS.get(model, model)
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.last_usage = None
        self.last_latency = None
        self.client = OpenAI(
            base_url=os.getenv("APERTUS_BASE_URL") or DEFAULT_BASE_URL,
            api_key=_api_key(),
            timeout=120,
            max_retries=3,
        )

    def list_models(self) -> list[str]:
        return [m.id for m in self.client.models.list().data]

    def chat(self, prompt: str | list[dict], system: str | None = None, images=None,
             json_mode: bool = False, **kwargs: Any) -> str:
        """prompt: a string or a list of OpenAI-style messages. images: file paths or URLs."""
        messages = prompt if isinstance(prompt, list) else _build_messages(prompt, system, images)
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

    def extract_json(self, text: str, schema_hint: str, instructions: str = "", images=None) -> dict:
        system = (
            "You are a precise information-extraction engine. Return ONLY a JSON object, "
            "no prose, no markdown fences. Use null when a field is missing. Never invent values.\n"
            f"Target schema: {schema_hint}\n{instructions}"
        )
        return parse_json_loose(self.chat(text, system=system, images=images, json_mode=True, temperature=0.0))


def _build_messages(prompt: str, system: str | None, images) -> list[dict]:
    messages: list[dict] = [{"role": "system", "content": system}] if system else []
    if images:
        parts = [{"type": "text", "text": prompt}]
        parts += [{"type": "image_url", "image_url": {"url": _image_to_url(i)}} for i in images]
        messages.append({"role": "user", "content": parts})
    else:
        messages.append({"role": "user", "content": prompt})
    return messages


def _image_to_url(img: str | Path) -> str:
    s = str(img)
    if s.startswith(("http://", "https://", "data:")):
        return s
    mime = mimetypes.guess_type(s)[0] or "image/png"
    return f"data:{mime};base64," + base64.b64encode(Path(s).read_bytes()).decode()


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
