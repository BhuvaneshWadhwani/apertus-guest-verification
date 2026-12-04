"""FastAPI app: the end-to-end verification pipeline.

Guest flow:   POST /api/message -> POST /api/auth/verify -> POST /api/actions/execute
Front desk:   POST /api/checkin/options -> POST /api/checkin/verify ; POST /api/checkout
"""

import os
import secrets
import time
from contextlib import asynccontextmanager
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app import auth, config, database, messages, policy, privacy, router, sessions, speech
from app.apertus import DEFAULT_BASE_URL
from app.sessions import log_event


@asynccontextmanager
async def lifespan(_app: FastAPI):
    database.init()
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


class ExecuteIn(SessionIn):
    token: str


class EnrollStartIn(BaseModel):
    enrollment_code: str


class EnrollFinishIn(BaseModel):
    enrollment_id: str
    credential: dict


class CheckoutIn(BaseModel):
    reservation_id: str


# ---------------------------------------------------------------- helpers

def _get_session(sid: str) -> dict:
    s = sessions.sessions.get(sid)
    if s is None:
        raise HTTPException(404, "session_expired")
    return s


def _llm_used(session: dict, usage: dict | None, data: str) -> None:
    if usage is None:
        return
    session["llm_calls"] = session.get("llm_calls", 0) + 1
    host = urlparse(os.getenv("APERTUS_BASE_URL") or DEFAULT_BASE_URL).hostname
    log_event(session, "external", to=f"Apertus inference ({host})", data=data, chars=usage.get("chars_sent", 0))


def _say(session: dict, response_id: str) -> dict:
    text, usage = router.localize(response_id, session.get("language", "en"))
    _llm_used(session, usage, "static response template for translation (no guest data)")
    return {"response_id": response_id, "message": text}


def _audit(session: dict | None, reservation_id: str | None, action: str, outcome: str) -> None:
    database.audit(reservation_id, action, outcome)
    if session is not None:
        log_event(session, "retained", items=["security audit entry (reservation ID, action, outcome, time)"])


def _finish(sid: str, session: dict, response_id: str, status: str, **extra) -> dict:
    """End the session: delete temporary data and return the privacy receipt."""
    out = {"status": status, **_say(session, response_id), **extra}
    events = list(session["events"])
    already_deleted = [e["item"] for e in events if e["kind"] == "deleted"]
    out["receipt"] = privacy.build_receipt(events, already_deleted + sessions.end_session(sid))
    return out


def _escalate(sid: str, session: dict, reason: str) -> dict:
    ticket = secrets.token_hex(3).upper()
    handoffs.append({"ticket": ticket, "reason": reason, "intent": session.get("intent"),
                     "language": session.get("language"), "time": time.strftime("%H:%M")})
    return _finish(sid, session, "ESCALATE", "escalated", ticket=ticket)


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

    r = router.route(body.text)
    req = policy.decide(r["intent"])  # the security engine decides, not the model
    session.update(intent=r["intent"], language=r["language"], action=req.action, auth=req.auth)

    log_event(session, "processed", categories=["request text (in memory only, not stored)"])
    if r["redacted_categories"]:
        log_event(session, "redacted", categories=r["redacted_categories"])
    calls_before = session.get("llm_calls", 0)
    _llm_used(session, r["llm"], "redacted request text")

    out = {"session_id": sid, "intent": r["intent"], "language": r["language"], "route": r["route"],
           "required_auth": req.auth, "injection_suspected": r["injection_suspected"],
           **_say(session, req.response_id)}
    out["llm_calls"] = session.get("llm_calls", 0) - calls_before

    if req.auth == "passkey":
        out["auth_options"] = auth.authentication_options(session)
    elif req.auth == "staff":
        out.update(_escalate(sid, session, r["intent"]))
    elif req.auth == "deny":
        _audit(session, None, r["intent"], "denied")
        out.update(_finish(sid, session, req.response_id, "denied"))
    return out


@app.post("/api/auth/options")
def auth_options(body: SessionIn):
    session = _get_session(body.session_id)
    if session.get("auth") != "passkey":
        raise HTTPException(400, "no_passkey_step")
    return {"auth_options": auth.authentication_options(session)}


@app.post("/api/auth/verify")
def auth_verify(body: VerifyIn, request: Request):
    sid = body.session_id
    session = _get_session(sid)
    if session.get("auth") != "passkey":
        raise HTTPException(400, "no_passkey_step")
    try:
        auth.check_rate(request.client.host if request.client else "unknown")
        reservation = auth.verify_assertion(session, body.credential)
    except auth.AuthError as e:
        if "challenge" not in session:  # consumed by this attempt
            log_event(session, "deleted", item="authentication challenge (single use)")
        log_event(session, "auth", method="passkey (WebAuthn)", ok=False)
        _audit(session, None, "verify", f"failed:{e.code}")
        session["failed_attempts"] += 1
        if e.code not in auth.RETRYABLE or session["failed_attempts"] >= config.MAX_FAILED_ATTEMPTS:
            return _escalate(sid, session, e.code) | {"reason": e.code}
        return {"status": "retry", "reason": e.code, **_say(session, "RETRY"),
                "auth_options": auth.authentication_options(session)}

    log_event(session, "deleted", item="authentication challenge (single use)")
    log_event(session, "auth", method="passkey (WebAuthn)", ok=True)
    log_event(session, "processed", categories=["passkey signature (no biometrics leave the device)",
                                                "reservation validity"])
    log_event(session, "retained", items=["passkey public key and signature counter (until checkout)"])
    token = auth.issue_token(sid, session, reservation["id"], session["action"])
    return {"status": "verified", "token": token, "action": session["action"]}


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


@app.post("/api/escalate")
def escalate(body: SessionIn):
    """Guest has no registered device (or gives up): hand over to staff for in-person verification."""
    session = _get_session(body.session_id)
    return _escalate(body.session_id, session, "guest_requested")


# ---------------------------------------------------------------- front desk (simulated check-in)

@app.post("/api/checkin/options", dependencies=[Depends(require_staff)])
def checkin_options(body: EnrollStartIn):
    """Called after the front desk has verified the guest's identity in person (assumption)."""
    res = database.reservation_by_enrollment_code(body.enrollment_code)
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
    return {"routing_mode": config.ROUTING_MODE, "llm_available": router.llm_available(),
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
    return FileResponse(config.FRONTEND_DIR / "index.html")


@app.get("/checkin")
def checkin_page():
    return FileResponse(config.FRONTEND_DIR / "checkin.html")


config.AUDIO_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/audio", StaticFiles(directory=config.AUDIO_DIR), name="audio")
app.mount("/static", StaticFiles(directory=config.FRONTEND_DIR), name="static")
