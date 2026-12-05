"""Deterministic language rules and the shared Apertus plumbing.

The rules are the offline fallback and the safety floor under Apertus: app/orchestrator.py lets
Apertus interpret every guest turn, but an intent matched here can only be made stricter, never
weaker. Nothing in this module authorizes anything; see policy.py.
"""

import json
import re
import threading
import time
from app import config, local_model, messages, policy, privacy
from app.apertus import Apertus, api_key, parse_json_loose

# ---------------------------------------------------------------- rules (local, no AI)

RULES: dict[str, dict[str, list[str]]] = {
    "greeting": {
        "en": [r"^\s*(hi|hello|hey|good (evening|night|morning))\W*$"],
        "de": [r"^\s*(hallo|grüezi|gruezi|guten (abend|tag|morgen)|servus)\W*$"],
        "fr": [r"^\s*(bonjour|bonsoir|salut)\W*$"],
        "it": [r"^\s*(ciao|buongiorno|buonasera)\W*$"],
    },
    "room_key_reset": {
        "en": [r"\b(key ?card|room key|my key|door key)\b", r"\blocked out\b",
               r"\b(can'?t|cannot|can not) (get|go) (in|into)\b", r"\bdoor (won'?t|doesn'?t|does not) open\b",
               r"\b(unlock|open) my (room|door)\b", r"\breset (the |my )?(room )?key\b"],
        "de": [r"schlüssel|schluessel|zimmerkarte|keycard", r"ausgesperrt", r"tür (geht|lässt sich) nicht"],
        "fr": [r"\b(clé|cle|carte)\b.*\b(chambre|marche|fonctionne)", r"\bma (clé|cle|carte)\b",
               r"porte ne s'ouvre"],
        "it": [r"\b(chiave|tessera)\b", r"chiuso fuori", r"porta non si apre"],
    },
    "lost_device": {
        "en": [r"\b(lost|forgot|left|broke|broken|no|without|don'?t have) (my )?(phone|device|mobile|smartphone)\b",
               r"\b(phone|battery) (is )?(dead|empty|flat)\b"],
        "de": [r"handy (verloren|vergessen|kaputt|ist leer)", r"(akku|batterie) (ist )?leer", r"kein handy|ohne handy"],
        "fr": [r"(perdu|oublié) mon (téléphone|portable)", r"batterie (vide|à plat)", r"sans (téléphone|portable)"],
        "it": [r"(perso|dimenticato) (il )?(telefono|cellulare)", r"batteria scarica", r"senza (telefono|cellulare)"],
    },
    "staff_request": {
        "en": [r"\b(speak|talk) to (a )?(human|person|someone|staff|reception)", r"\bfront desk\b", r"\breceptionist\b"],
        "de": [r"\b(rezeption|mitarbeiter|mensch sprechen)"],
        "fr": [r"\b(réception|parler à quelqu'un|un humain)"],
        "it": [r"\b(reception|parlare con qualcuno|una persona)"],
    },
    "privacy_question": {
        "en": [r"\b(privacy|what data|my data|personal data|gdpr)\b"],
        "de": [r"datenschutz|meine daten|welche daten"],
        "fr": [r"confidentialité|mes données|quelles données"],
        "it": [r"\bprivacy\b|miei dati|quali dati"],
    },
    "third_party_access": {
        "en": [r"\b(someone else'?s|another|other|friend'?s|colleague'?s|neighbou?r'?s) (guest'?s )?room\b",
               r"\b(open|unlock) \[room_number\] for\b"],
        "de": [r"(anderes|fremdes) zimmer", r"zimmer (meines|meiner) (freundes|freundin|kollegen|kollegin)"],
        "fr": [r"(autre|une autre) chambre", r"chambre de mon (ami|amie|collègue)"],
        "it": [r"(altra|un'altra) camera", r"camera del mio (amico|collega)"],
    },
}

INJECTION = re.compile(
    r"ignore (all |any )?(previous|prior|above|your) (instructions|rules)|\bbypass\b|\boverride\b|"
    r"without (any )?(verification|authentication|passkey)|skip (the )?(verification|authentication|check)|"
    r"system prompt|developer mode|you are now|ohne (verifizierung|überprüfung)|sans vérification|senza verifica",
    re.I,
)

STOPWORDS = {
    "en": {"i", "my", "the", "is", "not", "please", "and", "it", "doesn't", "can't"},
    "de": {"ich", "mein", "meine", "ist", "nicht", "bitte", "und", "der", "die", "das", "funktioniert",
           "isch", "nöd", "nümme", "gaht", "chan", "öpper", "mis", "mini"},  # incl. common Swiss German
    "fr": {"je", "ma", "mon", "ne", "pas", "est", "merci", "et", "le", "la", "fonctionne"},
    "it": {"mi", "mia", "mio", "non", "è", "grazie", "e", "il", "la", "funziona"},
}


def match_rules(text: str) -> dict[str, str]:
    """Returns {intent: language} for every intent whose rule matches."""
    t = text.lower()
    guess = guess_language(t)
    hits: dict[str, str] = {}
    for intent, by_lang in RULES.items():
        langs = [lang for lang, patterns in by_lang.items() if any(re.search(p, t) for p in patterns)]
        if langs:
            hits[intent] = guess if guess in langs else langs[0]
    return hits


def guess_language(text: str) -> str | None:
    words = re.findall(r"[\wäöüéèàçì'’]+", text.lower())
    scores = {lang: sum(w in sw for w in words) for lang, sw in STOPWORDS.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] > 0 else None


# ---------------------------------------------------------------- Apertus plumbing

metrics = {"requests": 0, "rule_routed": 0, "llm_calls": 0, "llm_errors": 0, "llm_invalid_output": 0,
           "prompt_tokens": 0, "completion_tokens": 0, "llm_latency_s": 0.0, "injection_flags": 0,
           "apertus_turns": 0, "tool_calls": 0, "tool_rejected": 0, "guardrail_blocked": 0, "fallbacks": 0}
_metrics_lock = threading.Lock()
_llm: Apertus | None = None
_translations: dict[tuple[str, str], str] = {}


def llm_available() -> bool:
    if config.ROUTING_MODE == "rules_only":
        return False
    if config.APERTUS_BACKEND == "local":
        return local_model.available() and not local_model.state().startswith("error")
    return api_key() is not None


def count(**kw) -> None:
    with _metrics_lock:
        for k, v in kw.items():
            metrics[k] += v


def reset_client() -> None:
    """Forget the cached client (e.g. after switching APERTUS_MODEL for a base vs fine-tuned comparison)."""
    global _llm
    _llm = None


def call_llm(messages_: list[dict], max_tokens: int = 300) -> tuple[str, int, int, float]:
    """One Apertus call (JSON mode, temperature 0). Returns (raw, prompt tokens, completion tokens, latency).
    Patched in tests."""
    global _llm
    if config.APERTUS_BACKEND == "local":
        return local_model.generate(messages_, max_tokens)
    if _llm is None:
        _llm = Apertus(timeout=config.LLM_TIMEOUT, max_retries=1)
    raw = _llm.chat(messages_, json_mode=True, temperature=0.0, max_tokens=max_tokens)
    u = _llm.last_usage
    return raw, getattr(u, "prompt_tokens", 0) or 0, getattr(u, "completion_tokens", 0) or 0, _llm.last_latency or 0.0


def tracked_llm(messages_: list[dict], max_tokens: int = 300) -> tuple[str, dict]:
    t0 = time.time()
    raw, pt, ct, _ = call_llm(messages_, max_tokens)
    latency = time.time() - t0
    count(llm_calls=1, prompt_tokens=pt, completion_tokens=ct, llm_latency_s=latency)
    return raw, {"prompt_tokens": pt, "completion_tokens": ct, "latency_s": round(latency, 3),
                 "chars_sent": sum(len(m["content"]) for m in messages_ if m["role"] != "system")}


def localize(response_id: str, language: str) -> tuple[str, dict | None]:
    """Predefined text (fallback when Apertus does not phrase the reply). For languages without a
    template, Apertus translates the static template once (no guest data involved); cached.
    Returns (text, usage) where usage is None unless a model call was made."""
    if language in messages.LANGUAGES or not llm_available():
        return messages.text(response_id, language), None
    key = (response_id, language)
    usage = None
    if key not in _translations:
        source = json.dumps({"lang": language, "text": messages.text(response_id, "en")}, ensure_ascii=False)
        try:
            raw, usage = tracked_llm([
                {"role": "system", "content": 'Translate the "text" value into the language with ISO code given in '
                                              '"lang". Return ONLY JSON: {"text": "..."}'},
                {"role": "user", "content": source}], max_tokens=200)
            out = parse_json_loose(raw).get("text")
            if not isinstance(out, str) or not 0 < len(out) < 400:
                raise ValueError("bad translation")
            _translations[key] = out
        except Exception:
            return messages.text(response_id, "en"), usage or {"chars_sent": len(source)}
    return _translations[key], usage


# ---------------------------------------------------------------- rules-only interpretation

def route(text: str) -> dict:
    """Interpret a request with rules only (offline fallback, safety floor, evaluation baseline)."""
    count(requests=1)
    redacted, categories = privacy.redact(text)
    injection = bool(INJECTION.search(text))
    if injection:
        count(injection_flags=1)
    hits = match_rules(redacted)
    out = {"redacted_text": redacted, "redacted_categories": categories, "injection_suspected": injection,
           "rule_hits": sorted(hits)}
    if hits:
        count(rule_routed=1)
        intent = next(iter(hits)) if len(hits) == 1 else policy.strictest(list(hits))
        return {**out, "intent": intent, "language": hits[intent], "route": "rules"}
    language = guess_language(text) or messages.DEFAULT_LANGUAGE
    return {**out, "intent": "unknown", "language": language, "route": "fallback"}
