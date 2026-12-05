"""SQLite store for synthetic reservations and guest credentials.

No names, documents or private keys are stored. A reservation is a room and a date range;
a credential is a passkey public key, or a recovery card (keyed hash of the code + Argon2id
hash of the PIN), bound to one reservation until checkout.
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
    enrollment_code_hash TEXT,                       -- one-time code handed out at the front desk
    recovery_code_hash TEXT,                         -- HMAC-SHA256 of the printed recovery code (single use)
    pin_hash TEXT,                                   -- Argon2id(HMAC(secret, PIN)), "salt$hash"
    recovery_failed INTEGER NOT NULL DEFAULT 0,      -- wrong PINs since the last lockout
    recovery_lockouts INTEGER NOT NULL DEFAULT 0,    -- lockouts so far (progressive cooldown)
    recovery_locked_until TEXT                       -- ISO time; card refused until then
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
    _migrate()
    if seed and not q("SELECT 1 FROM reservations LIMIT 1"):
        seed_synthetic()


# Columns added after the first release; ALTER TABLE keeps existing data/hotel.db files working.
_RECOVERY_COLUMNS = {
    "recovery_code_hash": "TEXT", "pin_hash": "TEXT", "recovery_failed": "INTEGER NOT NULL DEFAULT 0",
    "recovery_lockouts": "INTEGER NOT NULL DEFAULT 0", "recovery_locked_until": "TEXT",
}


def _migrate() -> None:
    have = {r["name"] for r in _conn.execute("PRAGMA table_info(reservations)")}
    for col, decl in _RECOVERY_COLUMNS.items():
        if col not in have:
            _conn.execute(f"ALTER TABLE reservations ADD COLUMN {col} {decl}")
    _conn.commit()


def execute(sql: str, params: tuple = ()) -> int:
    """Run one write statement atomically; returns the number of rows changed."""
    with _lock:
        n = _conn.execute(sql, params).rowcount
        _conn.commit()
        return n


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


# ---------------------------------------------------------------- recovery card + PIN

def set_recovery(reservation_id: str, code_hash: str, pin_hash: str) -> None:
    """Store a (new) recovery card. Replaces any previous card and resets its counters."""
    execute("UPDATE reservations SET recovery_code_hash = ?, pin_hash = ?, recovery_failed = 0, "
            "recovery_lockouts = 0, recovery_locked_until = NULL WHERE id = ?", (code_hash, pin_hash, reservation_id))


def reservation_by_recovery_hash(code_hash: str):
    rows = q("SELECT * FROM reservations WHERE recovery_code_hash = ?", (code_hash,))
    return rows[0] if rows else None


def recovery_failed(reservation_id: str, max_failed: int, lockout: int, lockout_max: int) -> None:
    """Count one wrong PIN. At `max_failed` the card is locked for lockout * 2^(previous lockouts) s.
    Stored in the database, so starting a new chat session does not reset it."""
    with _lock:
        row = _conn.execute("SELECT recovery_failed, recovery_lockouts FROM reservations WHERE id = ?",
                            (reservation_id,)).fetchone()
        failed, lockouts = row["recovery_failed"] + 1, row["recovery_lockouts"]
        if failed >= max_failed:
            until = utcnow() + timedelta(seconds=min(lockout * 2 ** lockouts, lockout_max))
            _conn.execute("UPDATE reservations SET recovery_failed = 0, recovery_lockouts = ?, "
                          "recovery_locked_until = ? WHERE id = ?", (lockouts + 1, until.isoformat(), reservation_id))
        else:
            _conn.execute("UPDATE reservations SET recovery_failed = ? WHERE id = ?", (failed, reservation_id))
        _conn.commit()


def recovery_locked(res) -> bool:
    return bool(res["recovery_locked_until"]) and utcnow() < datetime.fromisoformat(res["recovery_locked_until"])


def consume_recovery(reservation_id: str, code_hash: str) -> bool:
    """Single use: clear the card only if it is still the same one. Exactly one caller can win."""
    return execute("UPDATE reservations SET recovery_code_hash = NULL, pin_hash = NULL, recovery_failed = 0, "
                   "recovery_lockouts = 0, recovery_locked_until = NULL WHERE id = ? AND recovery_code_hash = ?",
                   (reservation_id, code_hash)) == 1


# ---------------------------------------------------------------- front-desk room picker

def active_reservation_for_room(room: str):
    """The reservation currently occupying `room`, or None (latest check-in first)."""
    for res in q("SELECT * FROM reservations WHERE room = ? AND status = 'active' ORDER BY check_in DESC", (room,)):
        if reservation_is_active(res):
            return res
    return None


def room_overview(rooms: list[str]) -> list[dict]:
    """Front-desk view per room: free/occupied and which credentials exist. No guest data (there is none)."""
    out = []
    for room in rooms:
        res = active_reservation_for_room(room)
        item = {"room": room, "floor": int(room[0]), "occupied": res is not None}
        if res is not None:
            passkeys = q("SELECT COUNT(*) AS n FROM credentials WHERE reservation_id = ? AND revoked = 0",
                         (res["id"],))[0]["n"]
            item.update(reservation_id=res["id"], check_out=res["check_out"], passkeys=passkeys,
                        recovery_card=bool(res["recovery_code_hash"]), card_locked=recovery_locked(res))
        out.append(item)
    return out


# ---------------------------------------------------------------- checkout and audit

def checkout(reservation_id: str) -> int:
    """Checkout revokes every credential of the reservation (passkeys and recovery card).
    Returns the number of passkeys revoked."""
    q("UPDATE reservations SET status = 'checked_out', recovery_code_hash = NULL, pin_hash = NULL WHERE id = ?",
      (reservation_id,))
    n = q("SELECT COUNT(*) AS n FROM credentials WHERE reservation_id = ? AND revoked = 0", (reservation_id,))[0]["n"]
    q("UPDATE credentials SET revoked = 1 WHERE reservation_id = ?", (reservation_id,))
    return n


def audit(reservation_id: str | None, action: str, outcome: str) -> None:
    q("INSERT INTO audit (ts, reservation_id, action, outcome) VALUES (?, ?, ?, ?)",
      (utcnow().isoformat(timespec="seconds"), reservation_id, action, outcome))
