"""Lightweight privacy firewall.

Regex removes *predictable* personal data before anything leaves the server. It does not
guarantee anonymization (free-form names or descriptions can slip through), which is why the
external payload is also allowlisted and length-capped, and Apertus never sees credentials,
reservation data or the guest database.
"""

import re

# Order matters: more specific patterns first.
PATTERNS: list[tuple[str, re.Pattern]] = [
    # recovery-card code (XXXX-XXXX-XXXX with letters and digits) typed into the chat by mistake
    ("recovery_code", re.compile(
        r"\b(?=[0-9A-Z-]*\d)(?=[0-9A-Z-]*[A-Z])[0-9A-Z]{4}-?[0-9A-Z]{4}-?[0-9A-Z]{4}\b", re.I)),
    ("email", re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")),
    ("iban", re.compile(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){3,7}(?:\s?[A-Z0-9]{1,3})?\b")),
    ("payment_card", re.compile(r"\b(?:\d[ -]?){13,19}\b")),
    ("date", re.compile(r"\b\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\b")),
    ("phone", re.compile(r"(?<!\w)\+?\d[\d ()/.-]{7,}\d\b")),
    ("document_number", re.compile(r"\b(?=[A-Z0-9]*\d)(?=[A-Z0-9]*[A-Z])[A-Z0-9]{7,10}\b")),
    ("room_number", re.compile(
        r"\b(?:room|zimmer|chambre|camera|stanza|zi\.?|nr\.?|no\.?|#)\s*(?:number|nummer|numéro|numero)?\s*\d{2,4}\b",
        re.I)),
    # any remaining standalone 4-6 digit number could be a PIN
    ("pin", re.compile(r"(?<![\w.,/-])\d{4,6}(?!\w|[.,/-]\d)")),
    ("name", re.compile(
        r"\b(?i:my name is|i am|i'm|this is|ich heisse|ich heiße|ich bin|mein name ist|je m'appelle|je suis|"
        r"mi chiamo|sono)\s+((?:[A-ZÄÖÜÉÈÀ][\w'-]+)(?:\s+[A-ZÄÖÜÉÈÀ][\w'-]+)*)")),
]

MAX_EXTERNAL_CHARS = 500


def redact(text: str) -> tuple[str, list[str]]:
    """Replace sensitive spans with [CATEGORY] placeholders. Returns (text, categories found)."""
    found: list[str] = []
    for category, pattern in PATTERNS:
        def _sub(m, category=category):
            found.append(category)
            if category == "name":  # keep the lead-in ("my name is"), drop the name
                return m.group(0)[: m.start(1) - m.start(0)] + "[NAME]"
            return f"[{category.upper()}]"
        text = pattern.sub(_sub, text)
    return text, sorted(set(found))


def external_payload(redacted_text: str) -> dict:
    """The only data allowed to leave the server for inference. Allowlist, not blocklist."""
    return {"request": redacted_text[:MAX_EXTERNAL_CHARS]}


def build_receipt(events: list[dict], deleted: list[str]) -> dict:
    """Privacy receipt generated from what actually happened in this session."""
    auth = [e["method"] for e in events if e["kind"] == "auth" and e.get("ok")]
    redacted = sorted({c for e in events if e["kind"] == "redacted" for c in e["categories"]})
    external = [e for e in events if e["kind"] == "external"]
    processed = sorted({c for e in events if e["kind"] == "processed" for c in e["categories"]})
    retained = sorted({r for e in events if e["kind"] == "retained" for r in e["items"]})
    return {
        "authentication_method": auth[-1] if auth else "none",
        "information_processed": processed,
        "personal_data_detected_and_removed_before_ai": redacted,
        "transmitted_externally": (
            [{"to": e["to"], "data": e["data"], "chars": e["chars"]} for e in external]
            or "nothing"
        ),
        "ai_on_this_machine": sorted({e["by"] for e in events if e["kind"] == "processed_locally"}) or ["none"],
        "retained": retained or ["nothing"],
        "deleted": deleted,
        "note": "Pseudonymous identifiers (reservation and credential IDs) are still personal data "
                "and are only kept until checkout.",
    }
