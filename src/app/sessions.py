"""In-memory, expiring storage. Nothing here survives a restart, by design."""

import secrets
import threading
import time

from app import config


def now() -> float:  # patched in tests to simulate time passing
    return time.monotonic()


class TTLStore:
    def __init__(self):
        self._data: dict[str, tuple[float, dict]] = {}
        self._lock = threading.Lock()

    def put(self, key: str, value: dict, ttl: float) -> None:
        with self._lock:
            self._data[key] = (now() + ttl, value)

    def get(self, key: str) -> dict | None:
        self.purge()
        item = self._data.get(key)
        return item[1] if item else None

    def pop(self, key: str) -> dict | None:
        """Get and delete in one step (single-use semantics)."""
        self.purge()
        with self._lock:
            item = self._data.pop(key, None)
        return item[1] if item else None

    def purge(self) -> None:
        t = now()
        with self._lock:
            for k in [k for k, (exp, _) in self._data.items() if exp <= t]:
                del self._data[k]

    def __len__(self) -> int:
        self.purge()
        return len(self._data)


sessions = TTLStore()      # session_id -> {language, intent, action, challenge, events, ...}
tokens = TTLStore()        # single-use authorization tokens
enrollments = TTLStore()   # pending passkey registrations at check-in


def new_session() -> tuple[str, dict]:
    sid = secrets.token_urlsafe(16)
    session = {"events": [], "failed_attempts": 0, "created": now()}
    sessions.put(sid, session, config.SESSION_TTL)
    return sid, session


def touch(sid: str, session: dict) -> bool:
    """Renew the idle timeout of an active session. Returns False (and deletes it) once SESSION_MAX is reached."""
    if now() - session.get("created", now()) >= config.SESSION_MAX:
        end_session(sid)
        return False
    sessions.put(sid, session, config.SESSION_TTL)
    return True


def log_event(session: dict, kind: str, **data) -> None:
    """Privacy-relevant events; the privacy receipt is generated from these."""
    session["events"].append({"kind": kind, **data})


def end_session(sid: str) -> list[str]:
    """Delete everything held for a session. Returns what was actually deleted."""
    session = sessions.pop(sid)
    if session is None:
        return []
    deleted = ["session context"]
    if session.get("challenge") is not None:
        deleted.append("unused authentication challenge")
    if session.get("intent"):
        deleted.append("detected intent and language")
    if session.get("history"):
        deleted.append("temporary conversation context (redacted)")
    for tok in session.get("tokens", []):
        if tokens.pop(tok) is not None:
            deleted.append("unused authorization token")
    session.clear()
    return deleted
