"""FastAPI app: the end-to-end verification pipeline.

Apertus (app/orchestrator.py) runs the conversation and chooses the verification pathway through
validated tools; the deterministic backend here enforces the policy and authorizes.

Guest flow:   POST /api/message -> POST /api/auth/verify (passkey) or /api/auth/recovery (card + PIN)
              -> POST /api/actions/execute
Front desk:   POST /api/checkin/options -> POST /api/checkin/verify ; POST /api/checkin/recovery ;
              POST /api/checkout
"""

import os
import secrets
import time
from contextlib import asynccontextmanager
from datetime import timedelta
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app import auth, config, database, local_model, messages, orchestrator, policy, privacy, router, sessions, speech, tools
from app.apertus import DEFAULT_BASE_URL
from app.sessions import log_event


@asynccontextmanager
async def lifespan(_app: FastAPI):
    database.init()
    if router.llm_available() and config.APERTUS_BACKEND == "local":
        local_model.preload()  # fine-tuned Apertus from weights/, loaded in the background
    yield


app = FastAPI(title="Guest Verification", lifespan=lifespan)
handoffs: list[dict] = []  # staff escalations: intent + language only, no guest data


# ---------------------------------------------------------------- request models

class MessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    session_id: str | None = None


class SessionIn(BaseModel):
    session_id: str


class VerifyIn(SessionIn):
    credential: dict


class RecoveryIn(SessionIn):
    code: str = Field(min_length=1, max_length=20)   # never logged, never sent to any model
    pin: str = Field(pattern=r"^\d{4}$")


class ExecuteIn(SessionIn):
    token: str


class EnrollStartIn(BaseModel):
    enrollment_code: str | None = None   # code handed out at the desk ...
    reservation_id: str | None = None    # ... or the reservation picked in the room grid (staff page)


class RoomCheckinIn(BaseModel):
    room: str = Field(pattern=r"^\d{3}$")
    nights: int = Field(default=2, ge=1, le=30)


class EnrollFinishIn(BaseModel):
    enrollment_id: str
    credential: dict


class CheckoutIn(BaseModel):
    reservation_id: str


class RecoveryIssueIn(BaseModel):
    reservation_id: str
    pin: str = Field(max_length=10)


# ---------------------------------------------------------------- helpers

def _get_session(sid: str) -> dict:
    s = sessions.sessions.get(sid)
    if s is None or not sessions.touch(sid, s):  # idle timeout renewed on every guest action
        raise HTTPException(404, "session_expired")
    return s


def _llm_used(session: dict, usage: dict | None, data: str) -> None:
    if usage is None:
        return
    session["llm_calls"] = session.get("llm_calls", 0) + 1
    if config.APERTUS_BACKEND == "local":
        log_event(session, "processed_locally", by="Apertus (fine-tuned, this machine's GPU; nothing sent out)",
                  data=data, chars=usage.get("chars_sent", 0))
        return
    host = urlparse(os.getenv("APERTUS_BASE_URL") or DEFAULT_BASE_URL).hostname
    log_event(session, "external", to=f"Apertus inference ({host})", data=data, chars=usage.get("chars_sent", 0))


APERTUS_DATA = "redacted conversation and backend state labels (no credentials)"


def _say(session: dict, response_id: str, reply: str | None = None) -> dict:
    """Apertus' (guardrail-checked) reply if there is one, else the predefined text for response_id."""
    if reply:
        return {"response_id": response_id, "message": reply, "message_source": "apertus"}
    text, usage = router.localize(response_id, session.get("language", "en"))
    _llm_used(session, usage, "static response template for translation (no guest data)")
    return {"response_id": response_id, "message": text, "message_source": "template"}


def _audit(session: dict | None, reservation_id: str | None, action: str, outcome: str) -> None:
    database.audit(reservation_id, action, outcome)
    if session is not None:
        log_event(session, "retained", items=["security audit entry (reservation ID, action, outcome, time)"])


def _finish(sid: str, session: dict, response_id: str, status: str, reply: str | None = None, **extra) -> dict:
    """End the session: delete temporary data and return the privacy receipt."""
    out = {"status": status, **_say(session, response_id, reply), **extra}
    events = list(session["events"])
    already_deleted = [e["item"] for e in events if e["kind"] == "deleted"]
    out["receipt"] = privacy.build_receipt(events, already_deleted + sessions.end_session(sid))
    return out


def _escalate(sid: str, session: dict, reason: str, reply: str | None = None) -> dict:
    ticket = secrets.token_hex(3).upper()
    handoffs.append({"ticket": ticket, "reason": reason, "intent": session.get("intent"),
                     "language": session.get("language"), "suspicious": bool(session.get("suspicious")),
                     "time": time.strftime("%H:%M")})
    return _finish(sid, session, "ESCALATE", "escalated", reply, ticket=ticket)


def _flag_suspicious(session: dict) -> None:
    if session.get("suspicious") and not session.get("suspicious_audited"):
        session["suspicious_audited"] = True
        _audit(session, None, "suspicious_request", "flagged: one verification attempt only")


def _credential_offer(session: dict, req: policy.Requirement) -> dict:
    """What the guest UI needs to show the allowed methods (the engine's list, Apertus' preferred one first)."""
    out = {"methods": list(req.methods)}
    if session.get("requested_method") in req.methods:
        out["preferred_method"] = session["requested_method"]
    if policy.allows(req, "passkey"):
        out["auth_options"] = auth.authentication_options(session)
    return out


def require_staff(x_staff_token: str = Header(default="")) -> None:
    if config.STAFF_TOKEN and not secrets.compare_digest(x_staff_token, config.STAFF_TOKEN):
        raise HTTPException(403, "staff_only")


# ---------------------------------------------------------------- guest pipeline

@app.post("/api/message")
def message(body: MessageIn):
    sid, session = body.session_id, None
    if sid:
        session = _get_session(sid)
    else:
        sid, session = sessions.new_session()

    calls_before = session.get("llm_calls", 0)
    r = orchestrator.turn(session, body.text)   # Apertus orchestrates; rules are the floor and the fallback
    req = policy.decide(session["intent"])      # the security engine decides what is required, not the model

    log_event(session, "processed", categories=["request text (in memory only, not stored)"])
    if r["redacted_categories"]:
        log_event(session, "redacted", categories=r["redacted_categories"])
    for usage in r["usages"]:
        _llm_used(session, usage, APERTUS_DATA)
    _flag_suspicious(session)
    calls_seen = session.get("llm_calls", 0)   # read now: finishing the session below clears it

    out = {"session_id": sid, "intent": session["intent"], "language": session["language"], "route": r["route"],
           "required_auth": req.auth, "injection_suspected": r["injection_suspected"],
           "suspicious": bool(session.get("suspicious")), "circumstances": r["circumstances"]}
    reply = r["reply"]
    if req.auth == "deny":
        _audit(session, None, session["intent"], "denied")
        out.update(_finish(sid, session, req.response_id, "denied", reply))
    elif req.auth == "staff" or session.get("escalate"):
        out.update(_escalate(sid, session, session.get("escalate") or session["intent"], reply))
    else:
        out.update(_say(session, req.response_id, reply))
        if req.auth == "credential":
            out.update(_credential_offer(session, req))
    calls_total = session.get("llm_calls", calls_seen) if session else calls_seen
    out["llm_calls"] = calls_total - calls_before   # this message (incl. template translation)
    out["llm_calls_total"] = calls_total            # this session
    return out


def _requirement(session: dict, method: str) -> policy.Requirement:
    """The security engine decides, per session intent, whether this method may be used."""
    req = policy.decide(session.get("intent"))
    if not policy.allows(req, method):
        raise HTTPException(400, "method_not_allowed")
    return req


def _auth_failed(sid: str, session: dict, code: str, method: str, method_key: str) -> dict:
    """Shared failure path for every credential: audit, count, then retry (with Apertus guidance) or escalate.
    The limits are enforced here; Apertus can only make the outcome stricter (e.g. escalate earlier)."""
    log_event(session, "auth", method=method, ok=False)
    _audit(session, None, "verify", f"failed:{code}")
    session["failed_attempts"] += 1
    session.update(verification="failed", verification_method=method_key)
    if code not in auth.RETRYABLE or tools.attempts_left(session) == 0:
        return _escalate(sid, session, code) | {"reason": code}
    req = policy.decide(session.get("intent"))
    # Apertus sees only the method and the attempts left, never the credential or why exactly it failed.
    reply, usages = orchestrator.event(session, "verification_failed", {"method": method_key,
                                                                        "attempts_left": tools.attempts_left(session)})
    for usage in usages:
        _llm_used(session, usage, APERTUS_DATA)
    _flag_suspicious(session)
    if session.get("escalate") or tools.attempts_left(session) == 0:
        return _escalate(sid, session, session.get("escalate") or code, reply) | {"reason": code}
    return {"status": "retry", "reason": code, **_say(session, "RETRY", reply), **_credential_offer(session, req)}


def _auth_ok(sid: str, session: dict, reservation, method: str, processed: list[str], retained: str) -> dict:
    """Shared success path: one single-use token for the action the policy chose."""
    log_event(session, "auth", method=method, ok=True)
    log_event(session, "processed", categories=processed + ["reservation validity"])
    log_event(session, "retained", items=[retained])
    session.update(verification="verified", verification_method=method, reservation_id=reservation["id"])
    token = auth.issue_token(sid, session, reservation["id"], session["action"])
    return {"status": "verified", "token": token, "action": session["action"]}


@app.post("/api/auth/options")
def auth_options(body: SessionIn):
    session = _get_session(body.session_id)
    _requirement(session, "passkey")
    return {"auth_options": auth.authentication_options(session)}


@app.post("/api/auth/verify")
def auth_verify(body: VerifyIn, request: Request):
    sid = body.session_id
    session = _get_session(sid)
    _requirement(session, "passkey")
    method = "passkey (WebAuthn)"
    try:
        auth.check_rate(request.client.host if request.client else "unknown")
        reservation = auth.verify_assertion(session, body.credential)
    except auth.AuthError as e:
        if "challenge" not in session:  # consumed by this attempt
            log_event(session, "deleted", item="authentication challenge (single use)")
        return _auth_failed(sid, session, e.code, method, "passkey")

    log_event(session, "deleted", item="authentication challenge (single use)")
    return _auth_ok(sid, session, reservation, method, ["passkey signature (no biometrics leave the device)"],
                    "passkey public key and signature counter (until checkout)")


@app.post("/api/auth/recovery")
def auth_recovery(body: RecoveryIn, request: Request):
    """Backup credential: printed recovery code + PIN. Every failure gives the same generic answer."""
    sid = body.session_id
    session = _get_session(sid)
    _requirement(session, "recovery_code")
    method = "recovery card + PIN"
    try:
        auth.check_rate(request.client.host if request.client else "unknown")
        reservation = auth.verify_recovery(body.code, body.pin)
        if not database.consume_recovery(reservation["id"], auth.code_hash(body.code)):  # single use, atomic
            raise auth.AuthError("auth_failed")
    except auth.AuthError as e:
        return _auth_failed(sid, session, e.code, method, "recovery_code")
    log_event(session, "deleted", item="recovery code (single use, invalidated)")
    return _auth_ok(sid, session, reservation, method, ["recovery code and PIN (checked against hashes only)"],
                    "nothing new (recovery card invalidated; ask the desk for a new one)")


ACTIONS = {
    # Simulated door-system call: issue a new digital key and invalidate the old one.
    "reissue_room_key": lambda res: {"room": res["room"], "key_id": secrets.token_hex(4)},
}


@app.post("/api/actions/execute")
def execute(body: ExecuteIn):
    sid = body.session_id
    session = _get_session(sid)
    try:
        grant = auth.redeem_token(body.token, sid, session.get("action"))
    except auth.AuthError:
        raise HTTPException(403, "invalid_token")
    log_event(session, "deleted", item="authorization token (single use)")
    reservation = database.get_reservation(grant["reservation_id"])
    if not database.reservation_is_active(reservation):  # re-check at execution time
        _audit(session, grant["reservation_id"], grant["action"], "denied:reservation_inactive")
        return _finish(sid, session, "DENIED", "denied")
    result = ACTIONS[grant["action"]](reservation)
    _audit(session, reservation["id"], grant["action"], "success")
    return _finish(sid, session, "SUCCESS", "done", result=result)


@app.post("/api/session/ping")
def session_ping(body: SessionIn):
    """Guest confirmed "I'm still here": renews the idle timeout (via _get_session)."""
    _get_session(body.session_id)
    return {"status": "active"}


@app.post("/api/session/end")
def session_end(body: SessionIn):
    """Guest walked away (idle timeout in the page): delete everything held for the session now."""
    return {"status": "ended", "deleted": sessions.end_session(body.session_id)}


@app.post("/api/escalate")
def escalate(body: SessionIn):
    """Guest has no registered device (or gives up): hand over to staff for in-person verification."""
    session = _get_session(body.session_id)
    return _escalate(body.session_id, session, "guest_requested")


# ---------------------------------------------------------------- front desk (simulated check-in)

@app.post("/api/checkin/options", dependencies=[Depends(require_staff)])
def checkin_options(body: EnrollStartIn):
    """Called after the front desk has verified the guest's identity in person (assumption)."""
    if body.reservation_id:
        res = database.get_reservation(body.reservation_id)
    else:
        res = database.reservation_by_enrollment_code(body.enrollment_code or "")
    if not database.reservation_is_active(res):
        raise HTTPException(404, "invalid_or_used_enrollment_code")
    enrollment_id, options = auth.registration_options(res["id"])
    return {"enrollment_id": enrollment_id, "options": options}


@app.post("/api/checkin/verify", dependencies=[Depends(require_staff)])
def checkin_verify(body: EnrollFinishIn):
    try:
        rid = auth.verify_registration(body.enrollment_id, body.credential)
    except auth.AuthError as e:
        raise HTTPException(400, e.code)
    database.audit(rid, "enroll_passkey", "success")
    return {"status": "enrolled", "reservation_id": rid, "room": database.get_reservation(rid)["room"]}


@app.get("/api/checkin/rooms", dependencies=[Depends(require_staff)])
def checkin_rooms():
    """Room grid for the front desk: floors 1-4 x 10 rooms, free or occupied, which credentials exist."""
    return {"floors": config.HOTEL_FLOORS, "rooms_per_floor": config.ROOMS_PER_FLOOR,
            "rooms": database.room_overview(config.hotel_rooms())}


@app.post("/api/checkin/room", dependencies=[Depends(require_staff)])
def checkin_room(body: RoomCheckinIn):
    """Check a guest into a room picked in the grid (identity verified in person, as at any desk).
    A free room gets a new synthetic reservation from now until check-out day at 11:00; an occupied room
    returns its current reservation, so staff can add a passkey or re-issue the recovery card."""
    if body.room not in config.hotel_rooms():
        raise HTTPException(404, "unknown_room")
    res = database.active_reservation_for_room(body.room)
    created = res is None
    if created:
        now = database.utcnow()
        check_out = (now + timedelta(days=body.nights)).replace(hour=11, minute=0, second=0, microsecond=0)
        rid = f"RES-{body.room}-{secrets.token_hex(2).upper()}"
        database.add_reservation(rid, body.room, now - timedelta(minutes=1), check_out)
        database.audit(rid, "checkin_room", "created")
        res = database.get_reservation(rid)
    return {"reservation_id": res["id"], "room": res["room"], "check_out": res["check_out"], "created": created}


@app.post("/api/checkin/recovery", dependencies=[Depends(require_staff)])
def checkin_recovery(body: RecoveryIssueIn):
    """Issue (or re-issue) a printed recovery card. The guest chooses the PIN at the desk.
    The plain code is returned exactly once, for printing; only hashes are stored."""
    res = database.get_reservation(body.reservation_id)
    if not database.reservation_is_active(res):
        raise HTTPException(404, "unknown_or_inactive_reservation")
    problem = auth.pin_problem(body.pin, res["room"])
    if problem:
        raise HTTPException(400, problem)
    code = auth.new_recovery_code()
    database.set_recovery(res["id"], auth.code_hash(code), auth.hash_pin(body.pin))
    database.audit(res["id"], "issue_recovery_card", "success")
    return {"status": "issued", "reservation_id": res["id"], "room": res["room"], "recovery_code": code}


@app.post("/api/checkout", dependencies=[Depends(require_staff)])
def checkout(body: CheckoutIn):
    if database.get_reservation(body.reservation_id) is None:
        raise HTTPException(404, "unknown_reservation")
    revoked = database.checkout(body.reservation_id)
    database.audit(body.reservation_id, "checkout", f"revoked:{revoked}")
    return {"status": "checked_out", "credentials_revoked": revoked}


@app.get("/api/handoffs", dependencies=[Depends(require_staff)])
def list_handoffs():
    return handoffs[-20:]


# ---------------------------------------------------------------- misc

@app.get("/api/status")
def status():
    local = config.APERTUS_BACKEND == "local"
    return {"routing_mode": config.ROUTING_MODE, "llm_available": router.llm_available(),
            "backend": config.APERTUS_BACKEND,
            "model": (f"{local_model.base_model()} + {config.LOCAL_ADAPTER.name}" if local and local_model.available()
                      else os.getenv("APERTUS_MODEL") or "8b"),
            "local_model": local_model.state() if local else None,
            "orchestrator": "apertus" if router.llm_available() else "rules fallback",
            "languages": messages.LANGUAGES, "speech_available": speech.available(),
            "active_sessions": len(sessions.sessions), "metrics": router.metrics}


@app.post("/api/transcribe")
async def transcribe(request: Request):
    if not speech.available():
        raise HTTPException(501, "speech_not_installed")
    audio = await request.body()
    if not audio or len(audio) > speech.MAX_AUDIO_BYTES:
        raise HTTPException(413, "audio_too_large_or_empty")
    try:
        return await run_in_threadpool(speech.transcribe, audio)
    finally:
        del audio


@app.get("/")
def index():
    return FileResponse(config.FRONTEND / "index.html")


@app.get("/checkin")
def checkin_page():
    return FileResponse(config.FRONTEND / "checkin.html")


config.AUDIO_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/audio", StaticFiles(directory=config.AUDIO_DIR), name="audio")
app.mount("/static", StaticFiles(directory=config.FRONTEND), name="static")
# Pitch page (docs/presentation): served here so its Slides button can sit in the app's own header.
if (config.REPO / "docs" / "presentation").is_dir():
    app.mount("/show", StaticFiles(directory=config.REPO / "docs" / "presentation", html=True), name="show")
