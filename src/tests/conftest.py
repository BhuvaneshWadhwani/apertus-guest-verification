import json

import pytest
from fastapi.testclient import TestClient

from app import auth, config, main, router, sessions
from tests.softkey import SoftKey


@pytest.fixture(autouse=True)
def no_local_model(monkeypatch):
    """Tests never load the real fine-tuned model; tests that need Apertus patch router.call_llm."""
    monkeypatch.setattr(config, "APERTUS_BACKEND", "api")
    monkeypatch.setattr(config, "STAFF_TOKEN", "")  # a STAFF_TOKEN in the local .env must not lock the tests out


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setattr(config, "ROUTING_MODE", "rules_only")  # no network in tests unless a test mocks the LLM
    for store in (sessions.sessions, sessions.tokens, sessions.enrollments):
        store._data.clear()
    auth.reset_rate_limits()
    main.handoffs.clear()
    router._translations.clear()
    with TestClient(main.app) as c:
        yield c


@pytest.fixture
def clock(monkeypatch):
    """Advance in-memory time: clock(seconds)."""
    offset = [0.0]
    real = sessions.now
    monkeypatch.setattr(sessions, "now", lambda: real() + offset[0])

    def advance(seconds: float):
        offset[0] += seconds
    return advance


def enroll(client, code: str = "DEMO-1001") -> SoftKey:
    r = client.post("/api/checkin/options", json={"enrollment_code": code})
    assert r.status_code == 200, r.text
    key = SoftKey()
    v = client.post("/api/checkin/verify", json={"enrollment_id": r.json()["enrollment_id"],
                                                 "credential": key.register(r.json()["options"])})
    assert v.status_code == 200, v.text
    return key


@pytest.fixture
def guest(client) -> SoftKey:
    """A guest with a passkey enrolled for RES-1001 (room 214)."""
    return enroll(client)


def start_key_reset(client, text: str = "My key card stopped working") -> dict:
    r = client.post("/api/message", json={"text": text})
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------- scripted Apertus (no network)

class FakeApertus:
    """Stands in for router.call_llm. Answers from `script` in order and records every request.
    An empty script raises, which the orchestrator treats like an outage (rules fallback)."""

    def __init__(self):
        self.script: list = []
        self.sent: list[list[dict]] = []

    def __call__(self, messages, max_tokens=300):
        self.sent.append(messages)
        if not self.script:
            raise TimeoutError("no scripted answer")
        r = self.script.pop(0)
        if isinstance(r, Exception):
            raise r
        return (r if isinstance(r, str) else json.dumps(r)), 50, 20, 0.01

    def all_text(self) -> str:
        return "\n".join(m["content"] for msgs in self.sent for m in msgs)


def decision(intent: str = "room_key_reset", reply: str = "Let's get you back into your room.", tool=None,
             language: str = "en", **kw) -> dict:
    d = {"intent": intent, "language": language, "risk": "none", "circumstances": [],
         "disclosure_plan": "nothing", "tool": tool, "reply": reply}
    return d | kw


@pytest.fixture
def apertus(monkeypatch) -> FakeApertus:
    monkeypatch.setattr(config, "ROUTING_MODE", "apertus")
    monkeypatch.setattr(router, "llm_available", lambda: True)
    fake = FakeApertus()
    monkeypatch.setattr(router, "call_llm", fake)
    return fake
