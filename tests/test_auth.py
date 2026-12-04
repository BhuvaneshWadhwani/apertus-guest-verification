"""Authentication: valid guest, unauthorized guest, expiry, replay, tampering, tokens, limits."""

import base64
from datetime import timedelta

from app import config, database, sessions
from tests.conftest import enroll, start_key_reset
from tests.softkey import SoftKey


def _flip_last_byte(b64u: str) -> str:
    raw = bytearray(base64.urlsafe_b64decode(b64u + "=" * (-len(b64u) % 4)))
    raw[-1] ^= 0x01
    return base64.urlsafe_b64encode(bytes(raw)).decode().rstrip("=")


def test_valid_registered_guest_gets_new_key(client, guest):
    r = start_key_reset(client)
    assert r["required_auth"] == "credential" and r["response_id"] == "REQUEST_CREDENTIAL"
    v = client.post("/api/auth/verify", json={"session_id": r["session_id"],
                                              "credential": guest.assertion(r["auth_options"])}).json()
    assert v["status"] == "verified" and v["action"] == "reissue_room_key"
    done = client.post("/api/actions/execute", json={"session_id": r["session_id"], "token": v["token"]}).json()
    assert done["status"] == "done" and done["response_id"] == "SUCCESS"
    assert done["result"]["room"] == "214"  # room comes from the credential's reservation, never from the guest's text
    assert done["receipt"]["authentication_method"] == "passkey (WebAuthn)"


def test_unregistered_authenticator_is_rejected(client, guest):
    r = start_key_reset(client)
    v = client.post("/api/auth/verify", json={"session_id": r["session_id"],
                                              "credential": SoftKey().assertion(r["auth_options"])}).json()
    assert v["status"] == "retry" and v["reason"] == "unknown_credential"
    assert "token" not in v


def test_expired_reservation_is_rejected(client, guest, monkeypatch):
    later = database.utcnow() + timedelta(days=5)  # after checkout date of RES-1001
    monkeypatch.setattr(database, "utcnow", lambda: later)
    r = start_key_reset(client)
    v = client.post("/api/auth/verify", json={"session_id": r["session_id"],
                                              "credential": guest.assertion(r["auth_options"])}).json()
    assert v["status"] == "escalated" and v["reason"] == "credential_expired_or_revoked"


def test_checkout_revokes_passkey(client, guest):
    assert client.post("/api/checkout", json={"reservation_id": "RES-1001"}).json()["credentials_revoked"] == 1
    r = start_key_reset(client)
    v = client.post("/api/auth/verify", json={"session_id": r["session_id"],
                                              "credential": guest.assertion(r["auth_options"])}).json()
    assert v["status"] == "escalated" and v["reason"] == "credential_expired_or_revoked"


def test_expired_reservation_cannot_enroll(client):
    r = client.post("/api/checkin/options", json={"enrollment_code": "DEMO-0999"})
    assert r.status_code == 404


def test_enrollment_code_is_single_use(client, guest):
    assert client.post("/api/checkin/options", json={"enrollment_code": "DEMO-1001"}).status_code == 404


def test_reused_challenge_is_rejected(client, guest):
    r = start_key_reset(client)
    proof = guest.assertion(r["auth_options"])
    first = client.post("/api/auth/verify", json={"session_id": r["session_id"], "credential": proof}).json()
    assert first["status"] == "verified"
    replay = client.post("/api/auth/verify", json={"session_id": r["session_id"], "credential": proof}).json()
    assert replay["status"] == "retry" and replay["reason"] == "challenge_expired_or_used"


def test_replay_into_new_session_is_rejected(client, guest):
    old = start_key_reset(client)
    proof = guest.assertion(old["auth_options"])
    new = start_key_reset(client)
    v = client.post("/api/auth/verify", json={"session_id": new["session_id"], "credential": proof}).json()
    assert v["status"] == "retry" and v["reason"] == "invalid_proof"


def test_modified_proof_is_rejected(client, guest):
    for field in ("signature", "authenticatorData", "clientDataJSON"):
        r = start_key_reset(client)
        proof = guest.assertion(r["auth_options"])
        proof["response"][field] = _flip_last_byte(proof["response"][field])
        v = client.post("/api/auth/verify", json={"session_id": r["session_id"], "credential": proof}).json()
        assert v["status"] == "retry" and v["reason"] == "invalid_proof", field


def test_wrong_origin_is_rejected(client, guest):
    r = start_key_reset(client)
    proof = guest.assertion(r["auth_options"], origin="https://evil.example")
    v = client.post("/api/auth/verify", json={"session_id": r["session_id"], "credential": proof}).json()
    assert v["reason"] == "invalid_proof"


def test_missing_user_verification_is_rejected(client, guest):
    r = start_key_reset(client)
    proof = guest.assertion(r["auth_options"], user_verified=False)
    v = client.post("/api/auth/verify", json={"session_id": r["session_id"], "credential": proof}).json()
    assert v["reason"] == "invalid_proof"


def test_token_is_single_use_and_session_bound(client, guest):
    a = start_key_reset(client)
    b = start_key_reset(client)
    v = client.post("/api/auth/verify", json={"session_id": a["session_id"],
                                              "credential": guest.assertion(a["auth_options"])}).json()
    # token cannot be used from another session
    assert client.post("/api/actions/execute", json={"session_id": b["session_id"], "token": v["token"]}).status_code == 403
    # ... and was consumed by that attempt
    assert client.post("/api/actions/execute", json={"session_id": a["session_id"], "token": v["token"]}).status_code == 403


def test_repeated_failures_escalate(client, guest):
    r = start_key_reset(client)
    options, v = r["auth_options"], None
    for _ in range(config.MAX_FAILED_ATTEMPTS):
        v = client.post("/api/auth/verify", json={"session_id": r["session_id"],
                                                  "credential": SoftKey().assertion(options)}).json()
        options = v.get("auth_options")
    assert v["status"] == "escalated" and v["response_id"] == "ESCALATE"
    assert sessions.sessions.get(r["session_id"]) is None


def test_rate_limit_per_client(client, guest, monkeypatch):
    monkeypatch.setattr(config, "RATE_LIMIT", 2)
    statuses = []
    for _ in range(3):
        r = start_key_reset(client)
        v = client.post("/api/auth/verify", json={"session_id": r["session_id"],
                                                  "credential": guest.assertion(r["auth_options"])}).json()
        statuses.append(v.get("reason", v["status"]))
    assert statuses == ["verified", "verified", "rate_limited"]


def test_second_guest_gets_own_room(client, guest):
    other = enroll(client, "DEMO-1002")
    r = start_key_reset(client, "I'm locked out of room 214")  # claims a room number; it is ignored
    v = client.post("/api/auth/verify", json={"session_id": r["session_id"],
                                              "credential": other.assertion(r["auth_options"])}).json()
    done = client.post("/api/actions/execute", json={"session_id": r["session_id"], "token": v["token"]}).json()
    assert done["result"]["room"] == "305"
