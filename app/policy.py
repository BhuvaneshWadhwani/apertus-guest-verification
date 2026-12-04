"""Deterministic security engine: intent -> required authentication.

This table is the only place that decides what a request needs. Model output (including
its `suggested_verification`) never lowers a requirement. Anything unknown falls back to
the safe default.
"""

from dataclasses import dataclass

AUTH_LEVELS = ["none", "passkey", "staff", "deny"]  # weakest -> strongest


@dataclass(frozen=True)
class Requirement:
    auth: str               # one of AUTH_LEVELS
    action: str | None      # backend action executed after successful verification
    response_id: str        # what the concierge says next


POLICY: dict[str, Requirement] = {
    # informational: no personal data needed, so none requested
    "greeting":           Requirement("none", None, "WELCOME"),
    "privacy_question":   Requirement("none", None, "PRIVACY_INFO"),
    "unknown":            Requirement("none", None, "CLARIFY"),
    # restoring room access: possession of the enrolled passkey + user verification on the device
    "room_key_reset":     Requirement("passkey", "reissue_room_key", "REQUEST_PASSKEY"),
    # no registered device: recovery via in-person staff verification
    "lost_device":        Requirement("staff", None, "ESCALATE"),
    "staff_request":      Requirement("staff", None, "ESCALATE"),
    # access to someone else's room is never granted by the concierge
    "third_party_access": Requirement("deny", None, "DENIED"),
}

INTENTS = list(POLICY)


def decide(intent: str) -> Requirement:
    return POLICY.get(intent, POLICY["unknown"])


def strictest(intents: list[str]) -> str:
    """Pick the intent with the strongest requirement (used when rules match several)."""
    return max(intents, key=lambda i: AUTH_LEVELS.index(decide(i).auth))
