import pytest
from fastapi.testclient import TestClient

from app import auth, config, main, router, sessions
from tests.softkey import SoftKey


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
