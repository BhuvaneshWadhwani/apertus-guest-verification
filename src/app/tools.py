"""Backend tools Apertus may request. Small, validated and deterministic.

Apertus only *asks* for a tool by name; this module checks the request against the security
engine (policy.py) and the session state, and returns a minimal result. Tool results never contain
credentials, PINs, recovery codes, room numbers or reservation IDs, because they are sent back to
the model. Authorization itself happens only in the credential endpoints in main.py.
"""

from app import config, database, policy

ESCALATION_REASONS = ["guest_request", "no_credential", "repeated_failures", "suspicious", "other"]

TOOLS = {
    "request_passkey_auth":      "show the passkey prompt on the guest's device",
    "request_recovery_auth":     "show the secure recovery card + PIN form",
    "check_verification_result": "status of the current verification attempt",
    "check_reservation_status":  "whether the verified reservation is active (known only after verification)",
    "escalate_to_staff":         f'hand over to staff in person; args {{"reason": one of {ESCALATION_REASONS}}}',
}
INFO_TOOLS = {"check_verification_result", "check_reservation_status"}  # results go back to Apertus


def attempts_left(session: dict) -> int:
    limit = 1 if session.get("suspicious") else config.MAX_FAILED_ATTEMPTS
    return max(0, limit - session.get("failed_attempts", 0))


def _request_method(session: dict, method: str) -> dict:
    req = policy.decide(session.get("intent"))
    if not policy.allows(req, method):
        return {"ok": False, "error": "not_allowed_for_this_request", "allowed_methods": list(req.methods)}
    session["requested_method"] = method
    return {"ok": True, "method": method}


def run(name: str, args: dict, session: dict) -> dict:
    """Execute one tool request for this session. Unknown tools and bad arguments are refused."""
    args = args if isinstance(args, dict) else {}
    if name == "request_passkey_auth":
        return _request_method(session, "passkey")
    if name == "request_recovery_auth":
        return _request_method(session, "recovery_code")
    if name == "check_verification_result":
        return {"status": session.get("verification", "not_started"), "method": session.get("verification_method"),
                "attempts_left": attempts_left(session)}
    if name == "check_reservation_status":
        rid = session.get("reservation_id")
        if rid is None:
            return {"known": False, "reason": "the guest has not been verified in this conversation"}
        return {"known": True, "active": database.reservation_is_active(database.get_reservation(rid))}
    if name == "escalate_to_staff":
        reason = args.get("reason")
        session["escalate"] = reason if reason in ESCALATION_REASONS else "other"
        return {"ok": True}
    return {"ok": False, "error": "unknown_tool"}
