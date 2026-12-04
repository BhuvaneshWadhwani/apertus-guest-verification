"""Deterministic security engine: intent -> required authentication.

This table is the only place that decides what a request needs and which verification
methods may satisfy it. Apertus orchestrates the conversation, but its output never lowers
a requirement. Anything unknown falls back to the safe default.
"""

from dataclasses import dataclass

AUTH_LEVELS = ["none", "credential", "staff", "deny"]  # weakest -> strongest

# Guest credentials, both bound to one active reservation and expiring at checkout:
#   passkey       - WebAuthn passkey on the guest's own device (primary)
#   recovery_code - printed single-use recovery card + 4-digit PIN (backup, no smartphone needed)
# Staff-assisted verification is the last resort when neither is available.
METHODS = ("passkey", "recovery_code")


@dataclass(frozen=True)
class Requirement:
    auth: str                       # one of AUTH_LEVELS
    action: str | None              # backend action executed after successful verification
    response_id: str                # what the concierge says next
    methods: tuple[str, ...] = ()   # accepted credentials when auth == "credential"


POLICY: dict[str, Requirement] = {
    # informational: no personal data needed, so none requested
    "greeting":           Requirement("none", None, "WELCOME"),
    "privacy_question":   Requirement("none", None, "PRIVACY_INFO"),
    "unknown":            Requirement("none", None, "CLARIFY"),
    # restoring room access: passkey, or recovery card + PIN as backup
    "room_key_reset":     Requirement("credential", "reissue_room_key", "REQUEST_CREDENTIAL", METHODS),
    # device lost/forgotten/no smartphone: the recovery card is the only remote option
    "lost_device":        Requirement("credential", "reissue_room_key", "REQUEST_RECOVERY_CARD", ("recovery_code",)),
    "staff_request":      Requirement("staff", None, "ESCALATE"),
    # access to someone else's room is never granted by the concierge
    "third_party_access": Requirement("deny", None, "DENIED"),
}

INTENTS = list(POLICY)


def decide(intent: str) -> Requirement:
    return POLICY.get(intent, POLICY["unknown"])


def allows(req: Requirement, method: str) -> bool:
    """May this verification method satisfy the requirement? The only gate both verify endpoints use."""
    return req.auth == "credential" and method in req.methods


def _strength(intent: str) -> tuple[int, int]:
    req = decide(intent)
    return AUTH_LEVELS.index(req.auth), -len(req.methods)  # fewer accepted methods = stricter


def strictest(intents: list[str]) -> str:
    """Pick the intent with the strongest requirement (used when rules match several)."""
    return max(intents, key=_strength)
