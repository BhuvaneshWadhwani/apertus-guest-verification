"""Backup credential: printed recovery card + 4-digit PIN."""

import json
from datetime import timedelta

import pytest

from app import auth, config, database, router
from tests.conftest import decision, start_key_reset

PIN = "4827"


def issue_card(client, rid: str = "RES-1001", pin: str = PIN):
    return client.post("/api/checkin/recovery", json={"reservation_id": rid, "pin": pin})


@pytest.fixture
def card(client) -> str:
    """A recovery card for RES-1001 (room 214) with PIN 4827. Returns the printed code."""
    r = issue_card(client)
    assert r.status_code == 200, r.text
    return r.json()["recovery_code"]


@pytest.fixture
def no_rate_limit(monkeypatch):
    monkeypatch.setattr(config, "RATE_LIMIT", 1000)


@pytest.fixture
def later(monkeypatch):
    """Advance database time: later(seconds)."""
    offset = [timedelta(0)]
    real = database.utcnow
    monkeypatch.setattr(database, "utcnow", lambda: real() + offset[0])

    def advance(seconds: float):
        offset[0] += timedelta(seconds=seconds)
    return advance


def start_lost_device(client) -> str:
    r = client.post("/api/message", json={"text": "I lost my phone"}).json()
    assert r["methods"] == ["recovery_code"], r
    return r["session_id"]


def recover(client, code: str, pin: str, sid: str | None = None) -> dict:
    sid = sid or start_lost_device(client)
    return client.post("/api/auth/recovery", json={"session_id": sid, "code": code, "pin": pin}).json()


def wrong_pin_in_new_session(client, code: str) -> dict:
    return recover(client, code, "5739")


# ---------------------------------------------------------------- valid credentials

def test_valid_card_and_pin_get_new_key(client, card):
    sid = start_lost_device(client)
    v = recover(client, card, PIN, sid)
    assert v["status"] == "verified"
    done = client.post("/api/actions/execute", json={"session_id": sid, "token": v["token"]}).json()
    assert done["status"] == "done" and done["result"]["room"] == "214"
    assert done["receipt"]["authentication_method"] == "recovery card + PIN"


def test_code_input_is_forgiving(client, card):
    sloppy = " " + card.replace("-", " ").lower() + " "
    assert recover(client, sloppy, PIN)["status"] == "verified"


def test_card_also_accepted_for_broken_key_request(client, card):
    r = start_key_reset(client)
    assert r["methods"] == ["passkey", "recovery_code"] and "auth_options" in r
    v = client.post("/api/auth/recovery", json={"session_id": r["session_id"], "code": card, "pin": PIN}).json()
    assert v["status"] == "verified"


def test_passkey_endpoint_refused_when_policy_allows_only_card(client):
    sid = start_lost_device(client)
    r = client.post("/api/auth/verify", json={"session_id": sid, "credential": {}})
    assert r.status_code == 400 and r.json()["detail"] == "method_not_allowed"


def test_card_refused_for_non_credential_intents(client, card):
    r = client.post("/api/message", json={"text": "hello"}).json()
    resp = client.post("/api/auth/recovery", json={"session_id": r["session_id"], "code": card, "pin": PIN})
    assert resp.status_code == 400


# ---------------------------------------------------------------- failures look the same

def test_wrong_pin_and_unknown_code_are_indistinguishable(client, card):
    wrong_pin = recover(client, card, "5739")
    unknown = recover(client, "ZZZZ-ZZZZ-ZZZ9", PIN)
    assert wrong_pin["status"] == unknown["status"] == "retry"
    assert wrong_pin["reason"] == unknown["reason"] == "auth_failed"
    assert wrong_pin["message"] == unknown["message"]


def test_pin_alone_is_never_enough(client, card):
    r = client.post("/api/auth/recovery", json={"session_id": start_lost_device(client), "code": "", "pin": PIN})
    assert r.status_code == 422


def test_session_escalates_after_max_failures(client, card, no_rate_limit):
    sid = start_lost_device(client)
    for _ in range(config.MAX_FAILED_ATTEMPTS):
        v = recover(client, card, "5739", sid)
    assert v["status"] == "escalated" and v["ticket"]


# ---------------------------------------------------------------- brute force and lockout

def test_three_wrong_pins_lock_the_card(client, card, later, no_rate_limit):
    for _ in range(3):
        assert wrong_pin_in_new_session(client, card)["reason"] == "auth_failed"
    assert recover(client, card, PIN)["reason"] == "auth_failed"  # correct PIN refused while locked
    later(15 * 60 + 1)
    assert recover(client, card, PIN)["status"] == "verified"


def test_lockout_is_progressive(client, card, later, no_rate_limit):
    for _ in range(3):
        wrong_pin_in_new_session(client, card)
    later(15 * 60 + 1)
    for _ in range(3):  # second lockout
        wrong_pin_in_new_session(client, card)
    later(15 * 60 + 1)
    assert recover(client, card, PIN)["reason"] == "auth_failed"  # still locked: 30 min now
    later(15 * 60)
    assert recover(client, card, PIN)["status"] == "verified"


def test_lockout_survives_new_sessions(client, card, no_rate_limit):
    # one failure per session: restarting the conversation must not reset the counter
    for _ in range(3):
        sid = start_lost_device(client)
        assert recover(client, card, "5739", sid)["status"] == "retry"
    assert database.recovery_locked(database.get_reservation("RES-1001"))
    assert recover(client, card, PIN)["reason"] == "auth_failed"


def test_attempts_while_locked_do_not_extend_lock(client, card, later, no_rate_limit):
    for _ in range(3):
        wrong_pin_in_new_session(client, card)
    later(10 * 60)
    for _ in range(5):
        wrong_pin_in_new_session(client, card)
    later(5 * 60 + 1)
    assert recover(client, card, PIN)["status"] == "verified"


def test_rate_limit_across_codes_and_sessions(client, monkeypatch):
    monkeypatch.setattr(config, "RATE_LIMIT", 3)
    reasons = [recover(client, auth.new_recovery_code(), PIN).get("reason") for _ in range(4)]
    assert reasons == ["auth_failed", "auth_failed", "auth_failed", "rate_limited"]


# ---------------------------------------------------------------- expiry and single use

def test_checkout_expires_card(client, card):
    client.post("/api/checkout", json={"reservation_id": "RES-1001"})
    res = database.get_reservation("RES-1001")
    assert res["recovery_code_hash"] is None and res["pin_hash"] is None
    assert recover(client, card, PIN)["reason"] == "auth_failed"


def test_card_expires_with_reservation(client, card, later):
    later(5 * 24 * 3600)  # after the check-out date of RES-1001
    assert recover(client, card, PIN)["reason"] == "auth_failed"


def test_card_cannot_be_issued_for_inactive_reservation(client):
    assert issue_card(client, "RES-0999").status_code == 404


def test_card_is_single_use(client, card):
    assert recover(client, card, PIN)["status"] == "verified"
    assert recover(client, card, PIN)["reason"] == "auth_failed"


def test_consumption_is_atomic(client, card):
    h = auth.code_hash(card)
    assert [database.consume_recovery("RES-1001", h), database.consume_recovery("RES-1001", h)] == [True, False]


def test_reissue_replaces_old_card(client, card):
    new = issue_card(client).json()["recovery_code"]
    assert recover(client, card, PIN)["reason"] == "auth_failed"
    assert recover(client, new, PIN)["status"] == "verified"


# ---------------------------------------------------------------- PIN policy and storage

@pytest.mark.parametrize("pin", ["1234", "0000", "4321", "8901", "1990", "2005", "1212", "0214", "12a4", "48270", ""])
def test_weak_or_invalid_pins_rejected(client, pin):
    assert issue_card(client, pin=pin).status_code == 400  # 0214 = room number of RES-1001


def test_only_hashes_are_stored(client, card):
    res = database.get_reservation("RES-1001")
    stored = f"{res['recovery_code_hash']} {res['pin_hash']}"
    assert card not in stored and auth.normalize_code(card) not in stored and PIN not in stored
    assert res["pin_hash"].count("$") == 1  # salt$argon2id-digest


def test_pin_hashes_use_unique_salts():
    assert auth.hash_pin(PIN) != auth.hash_pin(PIN)


def test_audit_holds_no_secrets(client, card):
    recover(client, card, "5739")
    rows = " ".join(f"{r['action']} {r['outcome']}" for r in database.q("SELECT * FROM audit"))
    assert card not in rows and PIN not in rows and "5739" not in rows


# ---------------------------------------------------------------- secrets never reach Apertus

def test_code_and_pin_typed_in_chat_never_reach_apertus(client, card, apertus):
    apertus.script = [decision("lost_device", "Please use the secure card form.",
                               tool={"name": "request_recovery_auth", "args": {}})]
    r = client.post("/api/message", json={"text": f"forgot my phone, my card says {card.lower()} and pin {PIN}"}).json()
    sent = apertus.all_text()
    assert card.lower() not in sent and card not in sent and PIN not in sent
    assert "[RECOVERY_CODE]" in sent and "[PIN]" in sent
    assert r["methods"] == ["recovery_code"] and r["preferred_method"] == "recovery_code"


def test_failed_card_attempt_tells_apertus_nothing_secret(client, card, apertus):
    apertus.script = [decision("lost_device", "Please use the card form.", tool={"name": "request_recovery_auth", "args": {}}),
                      decision("lost_device", "That did not match. Please check the card and try once more.")]
    sid = client.post("/api/message", json={"text": "I forgot my phone"}).json()["session_id"]
    v = client.post("/api/auth/recovery", json={"session_id": sid, "code": card, "pin": "5739"}).json()
    assert v["status"] == "retry" and v["message_source"] == "apertus" and "check the card" in v["message"]
    event = apertus.sent[-1][-1]["content"]
    assert "verification_failed" in event and '"attempts_left": 2' in event
    sent = apertus.all_text()
    assert card not in sent and auth.normalize_code(card) not in sent and "5739" not in sent and PIN not in sent
