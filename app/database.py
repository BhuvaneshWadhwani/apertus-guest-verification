"""SQLite store for synthetic reservations and *public* passkey credentials.

No names, documents or private keys are stored. A reservation is a room and a date range;
a credential is a public key bound to one reservation until checkout.
"""

import hashlib
import json
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app import config

_conn: sqlite3.Connection | None = None
_lock = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS reservations (
    id TEXT PRIMARY KEY,
    room TEXT NOT NULL,
    check_in TEXT NOT NULL,
    check_out TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',          -- active | checked_out
    enrollment_code_hash TEXT                        -- one-time code handed out at the front desk
);
CREATE TABLE IF NOT EXISTS credentials (
    credential_id TEXT PRIMARY KEY,                  -- base64url
    reservation_id TEXT NOT NULL REFERENCES reservations(id),
    user_handle TEXT NOT NULL,                       -- base64url, random, not derived from identity
    public_key BLOB NOT NULL,                        -- COSE public key
    sign_count INTEGER NOT NULL DEFAULT 0,
    expires_at TEXT NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS audit (                   -- minimal security log, no request text
    ts TEXT NOT NULL,
    reservation_id TEXT,
    action TEXT NOT NULL,
    outcome TEXT NOT NULL
);
"""


def utcnow() -> datetime:  # patched in tests
    return datetime.now(timezone.utc)


def hash_code(code: str) -> str:
    return hashlib.sha256(code.strip().upper().encode()).hexdigest()


def init(path: str | None = None, seed: bool = True) -> None:
    global _conn
    path = path or config.DB_PATH
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    _conn = sqlite3.connect(path, check_same_thread=False)
    _conn.row_factory = sqlite3.Row
    _conn.executescript(SCHEMA)
    if seed and not q("SELECT 1 FROM reservations LIMIT 1"):
        seed_synthetic()


def q(sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    with _lock:
        cur = _conn.execute(sql, params)
        rows = cur.fetchall()
        _conn.commit()
        return rows


def seed_synthetic() -> None:
    """Load synthetic reservations; dates are relative to today so the demo always works."""
    today = utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    for r in json.loads(config.SEED_FILE.read_text(encoding="utf-8")):
        add_reservation(r["id"], r["room"], today + timedelta(days=r["check_in_days"]),
                        today + timedelta(days=r["check_out_days"], hours=11), r.get("enrollment_code"))


def add_reservation(rid: str, room: str, check_in: datetime, check_out: datetime, enrollment_code: str | None = None):
    q("INSERT OR REPLACE INTO reservations (id, room, check_in, check_out, status, enrollment_code_hash) "
      "VALUES (?, ?, ?, ?, 'active', ?)",
      (rid, room, check_in.isoformat(), check_out.isoformat(), hash_code(enrollment_code) if enrollment_code else None))


def get_reservation(rid: str):
    rows = q("SELECT * FROM reservations WHERE id = ?", (rid,))
    return rows[0] if rows else None


def reservation_by_enrollment_code(code: str):
    rows = q("SELECT * FROM reservations WHERE enrollment_code_hash = ?", (hash_code(code),))
    return rows[0] if rows else None


def reservation_is_active(res) -> bool:
    t = utcnow()
    return (res is not None and res["status"] == "active"
            and datetime.fromisoformat(res["check_in"]) <= t <= datetime.fromisoformat(res["check_out"]))


def add_credential(credential_id: str, reservation_id: str, user_handle: str, public_key: bytes, sign_count: int = 0):
    res = get_reservation(reservation_id)
    q("INSERT INTO credentials (credential_id, reservation_id, user_handle, public_key, sign_count, expires_at) "
      "VALUES (?, ?, ?, ?, ?, ?)",
      (credential_id, reservation_id, user_handle, public_key, sign_count, res["check_out"]))
    # the enrollment code is single-use
    q("UPDATE reservations SET enrollment_code_hash = NULL WHERE id = ?", (reservation_id,))


def get_credential(credential_id: str):
    rows = q("SELECT * FROM credentials WHERE credential_id = ?", (credential_id,))
    return rows[0] if rows else None


def credential_is_valid(cred) -> bool:
    return cred is not None and not cred["revoked"] and utcnow() <= datetime.fromisoformat(cred["expires_at"])


def update_sign_count(credential_id: str, sign_count: int) -> None:
    q("UPDATE credentials SET sign_count = ? WHERE credential_id = ?", (sign_count, credential_id))


def checkout(reservation_id: str) -> int:
    """Checkout revokes every credential of the reservation. Returns the number revoked."""
    q("UPDATE reservations SET status = 'checked_out' WHERE id = ?", (reservation_id,))
    n = q("SELECT COUNT(*) AS n FROM credentials WHERE reservation_id = ? AND revoked = 0", (reservation_id,))[0]["n"]
    q("UPDATE credentials SET revoked = 1 WHERE reservation_id = ?", (reservation_id,))
    return n


def audit(reservation_id: str | None, action: str, outcome: str) -> None:
    q("INSERT INTO audit (ts, reservation_id, action, outcome) VALUES (?, ?, ?, ?)",
      (utcnow().isoformat(timespec="seconds"), reservation_id, action, outcome))
