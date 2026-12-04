"""GhostKey: guest credentials, single-use tokens, rate limiting.

Primary: passkey (WebAuthn). All cryptography is done by the `webauthn` library (py_webauthn).
Passkeys are discoverable, so the guest does not type a name or room number: the credential
identifies the reservation.

Backup: printed recovery card + 4-digit PIN, for guests without a (working) smartphone. The
high-entropy code identifies the reservation (stored as a keyed hash); the PIN is a second factor
(Argon2id with a per-card salt and a server-side pepper). A PIN alone never authorizes anything.
"""

import base64
import hashlib
import hmac
import json
import re
import secrets
import threading
from collections import defaultdict, deque

from argon2.low_level import Type, hash_secret_raw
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
RETRYABLE = {"invalid_proof", "challenge_expired_or_used", "unknown_credential", "auth_failed"}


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


# ---------------------------------------------------------------- recovery card + PIN

CODE_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # Crockford base32: no I, L, O, U
CODE_LENGTH = 12                                    # 60 bits, printed as XXXX-XXXX-XXXX
COMMON_PINS = {"1212", "1122", "1004", "2000", "6969", "1010", "2580", "0852", "1313", "4545", "5683",
               "1222", "1112", "2112", "0007", "0101", "1001", "1100", "2525", "7410", "0147", "3690"}

# Argon2id parameters (RFC 9106 "second recommended", lighter memory for a small server).
_ARGON = dict(time_cost=3, memory_cost=64 * 1024, parallelism=1, hash_len=32, type=Type.ID)


def normalize_code(code: str) -> str:
    """Forgiving input: case, spaces and dashes do not matter; O->0 and I/L->1 like Crockford."""
    return re.sub(r"[\s-]", "", code or "").upper().translate(str.maketrans("OIL", "011"))


def new_recovery_code() -> str:
    while True:  # letters and digits both present, so the privacy filter always recognizes it
        raw = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
        if not raw.isdigit() and not raw.isalpha():
            return "-".join(raw[i:i + 4] for i in range(0, CODE_LENGTH, 4))


def code_hash(code: str) -> str:
    """Keyed hash: the code has ~60 bits of entropy, so HMAC is enough and stays indexable."""
    return hmac.new(config.AUTH_SECRET, b"recovery-code:" + normalize_code(code).encode(), hashlib.sha256).hexdigest()


def _pin_digest(pin: str, salt: bytes) -> bytes:
    peppered = hmac.new(config.AUTH_SECRET, b"pin:" + pin.encode(), hashlib.sha256).digest()
    return hash_secret_raw(secret=peppered, salt=salt, **_ARGON)


def hash_pin(pin: str) -> str:
    salt = secrets.token_bytes(16)
    b64 = lambda b: base64.b64encode(b).decode()
    return f"{b64(salt)}${b64(_pin_digest(pin, salt))}"


def check_pin(pin: str, stored: str) -> bool:
    salt, digest = (base64.b64decode(p) for p in stored.split("$"))
    return hmac.compare_digest(_pin_digest(pin, salt), digest)


_DUMMY_PIN_HASH: str | None = None


def _dummy_check(pin: str) -> None:
    """Same work as a real PIN check, so timing does not reveal whether a code exists."""
    global _DUMMY_PIN_HASH
    if _DUMMY_PIN_HASH is None:
        _DUMMY_PIN_HASH = hash_pin("0000")
    check_pin(pin, _DUMMY_PIN_HASH)


def pin_problem(pin: str, room: str | None = None) -> str | None:
    """Why a PIN is not acceptable at check-in, or None if it is fine."""
    if not re.fullmatch(r"\d{4}", pin or ""):
        return "PIN must be exactly 4 digits"
    d = [int(c) for c in pin]
    steps = {(d[i + 1] - d[i]) % 10 for i in range(3)}
    if len(set(d)) == 1 or steps in ({1}, {9}):
        return "PIN is too easy to guess (repeated or sequential digits)"
    if pin in COMMON_PINS or pin[:2] in ("19", "20"):
        return "PIN is too common (avoid years and popular PINs)"
    if room and pin.lstrip("0") == re.sub(r"\D", "", room).lstrip("0"):
        return "PIN must not be the room number"
    return None


def verify_recovery(code: str, pin: str):
    """Check a recovery card + PIN. Returns the reservation row or raises AuthError("auth_failed").
    Every failure looks the same to the caller (no enumeration of codes or lock state).
    Does not consume the code: the caller does that atomically with database.consume_recovery."""
    res = database.reservation_by_recovery_hash(code_hash(code))
    if res is None or not res["pin_hash"] or not database.reservation_is_active(res) or database.recovery_locked(res):
        _dummy_check(pin)
        raise AuthError("auth_failed")
    if not check_pin(pin, res["pin_hash"]):
        database.recovery_failed(res["id"], config.RECOVERY_MAX_FAILED, config.RECOVERY_LOCKOUT,
                                 config.RECOVERY_LOCKOUT_MAX)
        raise AuthError("auth_failed")
    return res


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

