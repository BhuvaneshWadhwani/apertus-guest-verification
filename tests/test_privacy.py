"""Privacy filter, external payload allowlist, receipts and data deletion."""

import json

from app import config, privacy, router, sessions
from tests.conftest import start_key_reset

PII_TEXT = ("Hi, my name is Anna Muster, room 214, email anna.muster@example.com, phone +41 79 123 45 67, "
            "born 12.03.1985, passport X1234567, card 4111 1111 1111 1111. My key card is broken.")


def test_redacts_predictable_personal_data():
    text, cats = privacy.redact(PII_TEXT)
    for leaked in ("Anna", "Muster", "214", "anna.muster", "123 45 67", "1985", "X1234567", "4111"):
        assert leaked not in text, leaked
    assert set(cats) == {"name", "room_number", "email", "phone", "date", "document_number", "payment_card"}
    assert "key card is broken" in text  # the actual request survives


def test_ordinary_text_is_untouched():
    text, cats = privacy.redact("I am locked out, my key card does not work")
    assert cats == [] and text == "I am locked out, my key card does not work"


def test_only_redacted_text_reaches_apertus(client, monkeypatch):
    monkeypatch.setattr(config, "ROUTING_MODE", "always_llm")
    monkeypatch.setattr(router, "llm_available", lambda: True)
    sent = []

    def fake(system, user, max_tokens=120):
        sent.append(system + user)
        return json.dumps({"intent": "room_key_reset", "language": "en", "suggested_verification": "passkey",
                           "response_id": "REQUEST_CREDENTIAL"}), 40, 20, 0.01
    monkeypatch.setattr(router, "call_llm", fake)
    r = client.post("/api/message", json={"text": PII_TEXT}).json()
    assert len(sent) == 1
    for leaked in ("Anna", "anna.muster", "4111", "X1234567", "214"):
        assert leaked not in sent[0]
    # session holds no request text, only derived labels
    assert "Anna" not in repr(sessions.sessions.get(r["session_id"]))


def test_receipt_reports_external_transmission(client, guest, monkeypatch):
    monkeypatch.setattr(config, "ROUTING_MODE", "always_llm")
    monkeypatch.setattr(router, "llm_available", lambda: True)
    monkeypatch.setattr(router, "call_llm", lambda *a, **k: (json.dumps(
        {"intent": "room_key_reset", "language": "en", "suggested_verification": "passkey",
         "response_id": "REQUEST_CREDENTIAL"}), 40, 20, 0.01))
    r = client.post("/api/message", json={"text": "My key is broken, email me at a@b.ch"}).json()
    v = client.post("/api/auth/verify", json={"session_id": r["session_id"],
                                              "credential": guest.assertion(r["auth_options"])}).json()
    rc = client.post("/api/actions/execute", json={"session_id": r["session_id"], "token": v["token"]}).json()["receipt"]
    assert rc["transmitted_externally"][0]["data"] == "redacted request text"
    assert rc["personal_data_detected_and_removed_before_ai"] == ["email"]


def test_rules_only_receipt_sends_nothing(client, guest):
    r = start_key_reset(client)
    v = client.post("/api/auth/verify", json={"session_id": r["session_id"],
                                              "credential": guest.assertion(r["auth_options"])}).json()
    rc = client.post("/api/actions/execute", json={"session_id": r["session_id"], "token": v["token"]}).json()["receipt"]
    assert rc["transmitted_externally"] == "nothing"
    assert "authentication challenge (single use)" in rc["deleted"]
    assert "authorization token (single use)" in rc["deleted"]
    assert "session context" in rc["deleted"]


def test_temporary_data_deleted_after_verification(client, guest):
    r = start_key_reset(client)
    v = client.post("/api/auth/verify", json={"session_id": r["session_id"],
                                              "credential": guest.assertion(r["auth_options"])}).json()
    client.post("/api/actions/execute", json={"session_id": r["session_id"], "token": v["token"]})
    assert len(sessions.sessions) == 0 and len(sessions.tokens) == 0
    assert client.post("/api/auth/options", json={"session_id": r["session_id"]}).status_code == 404


def test_abandoned_session_expires(client, guest, clock):
    r = start_key_reset(client)
    clock(config.SESSION_TTL + 1)
    assert len(sessions.sessions) == 0
    v = client.post("/api/auth/verify", json={"session_id": r["session_id"],
                                              "credential": guest.assertion(r["auth_options"])})
    assert v.status_code == 404


def test_expired_challenge_is_rejected(client, guest, clock):
    r = start_key_reset(client)
    clock(config.CHALLENGE_TTL + 1)  # challenge expired, session still alive
    v = client.post("/api/auth/verify", json={"session_id": r["session_id"],
                                              "credential": guest.assertion(r["auth_options"])}).json()
    assert v["status"] == "retry" and v["reason"] == "challenge_expired_or_used"
