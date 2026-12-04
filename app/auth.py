"""GhostKey: passkey (WebAuthn) enrollment and verification, single-use tokens, rate limiting.

All cryptography is done by the `webauthn` library (py_webauthn). Passkeys are discoverable,
so the guest does not type a name or room number: the credential identifies the reservation.
"""

import json
import secrets
import threading
from collections import defaultdict, deque

from webauthn import (generate_authentication_options, generate_registration_options, options_to_json,
                      verify_authentication_response, verify_registration_response)
from webauthn.helpers import bytes_to_base64url
from webauthn.helpers.structs import (AuthenticatorSelectionCriteria, ResidentKeyRequirement,
                                      UserVerificationRequirement)

from app import config, database, sessions


class AuthError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


# Failure codes where trying again with the same device can help.
RETRYABLE = {"invalid_proof", "challenge_expired_or_used", "unknown_credential"}


# ---------------------------------------------------------------- enrollment (at check-in)

def registration_options(reservation_id: str) -> tuple[str, dict]:
    user_handle = secrets.token_bytes(16)  # random; not derived from any identity attribute
    opts = generate_registration_options(
        rp_id=config.RP_ID,
        rp_name=config.RP_NAME,
        user_id=user_handle,
        user_name=f"guest-{secrets.token_hex(3)}",   # pseudonymous label shown in the passkey manager
        user_display_name="Hotel guest",
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.REQUIRED,
            user_verification=UserVerificationRequirement.REQUIRED,
        ),
    )
    enrollment_id = secrets.token_urlsafe(16)
    sessions.enrollments.put(enrollment_id, {"reservation_id": reservation_id, "challenge": opts.challenge,
                                    "user_handle": user_handle}, config.CHALLENGE_TTL)
    return enrollment_id, json.loads(options_to_json(opts))


def verify_registration(enrollment_id: str, credential: dict) -> str:
    pending = sessions.enrollments.pop(enrollment_id)  # single use
    if pending is None:
        raise AuthError("challenge_expired_or_used")
    try:
        v = verify_registration_response(
            credential=credential,
            expected_challenge=pending["challenge"],
            expected_rp_id=config.RP_ID,
            expected_origin=config.ORIGIN,
            require_user_verification=True,
        )
    except Exception as e:
        raise AuthError("invalid_proof") from e
    database.add_credential(bytes_to_base64url(v.credential_id), pending["reservation_id"],
                            bytes_to_base64url(pending["user_handle"]), v.credential_public_key, v.sign_count)
    return pending["reservation_id"]


# ---------------------------------------------------------------- authentication (at night)

def authentication_options(session: dict) -> dict:
    """New short-lived challenge bound to this session (and therefore to its requested action)."""
    opts = generate_authentication_options(rp_id=config.RP_ID,
                                           user_verification=UserVerificationRequirement.REQUIRED)
    session["challenge"] = opts.challenge
    session["challenge_expires"] = sessions.now() + config.CHALLENGE_TTL
    return json.loads(options_to_json(opts))


def verify_assertion(session: dict, credential: dict):
    """Verify a passkey assertion. Returns the reservation row or raises AuthError."""
    # The challenge is consumed before anything else: one attempt per challenge, so replay fails.
    challenge = session.pop("challenge", None)
    expires = session.pop("challenge_expires", 0)
    if challenge is None or sessions.now() > expires:
        raise AuthError("challenge_expired_or_used")

    cred = database.get_credential(str(credential.get("rawId") or credential.get("id") or ""))
    if cred is None:
        raise AuthError("unknown_credential")
    if not database.credential_is_valid(cred):
        raise AuthError("credential_expired_or_revoked")
    reservation = database.get_reservation(cred["reservation_id"])
    if not database.reservation_is_active(reservation):
        raise AuthError("reservation_inactive")

    user_handle = (credential.get("response") or {}).get("userHandle")
    if user_handle and user_handle != cred["user_handle"]:
        raise AuthError("invalid_proof")
    try:
        v = verify_authentication_response(
            credential=credential,
            expected_challenge=challenge,
            expected_rp_id=config.RP_ID,
            expected_origin=config.ORIGIN,
            credential_public_key=cred["public_key"],
            credential_current_sign_count=cred["sign_count"],
            require_user_verification=True,
        )
    except Exception as e:
        raise AuthError("invalid_proof") from e
    database.update_sign_count(cred["credential_id"], v.new_sign_count)
    return reservation


# ---------------------------------------------------------------- tokens and rate limiting

def issue_token(session_id: str, session: dict, reservation_id: str, action: str) -> str:
    token = secrets.token_urlsafe(32)
    sessions.tokens.put(token, {"session_id": session_id, "reservation_id": reservation_id, "action": action},
               config.TOKEN_TTL)
    session.setdefault("tokens", []).append(token)
    return token


def redeem_token(token: str, session_id: str, action: str) -> dict:
    data = sessions.tokens.pop(token)  # single use
    if data is None or data["session_id"] != session_id or data["action"] != action:
        raise AuthError("invalid_token")
    return data


_attempts: dict[str, deque] = defaultdict(deque)
_rate_lock = threading.Lock()


def check_rate(client: str) -> None:
    """Sliding-window limit on verification attempts per client address."""
    t = sessions.now()
    with _rate_lock:
        q = _attempts[client]
        while q and q[0] <= t - config.RATE_WINDOW:
            q.popleft()
        if len(q) >= config.RATE_LIMIT:
            raise AuthError("rate_limited")
        q.append(t)


def reset_rate_limits() -> None:
    _attempts.clear()

