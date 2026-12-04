# Guest Verification (HackApertus × Helbling)

Hackathon prototype. A hotel guest comes back at night and their room key no longer works. An AI concierge
restores access **without asking for a name, room number or ID document**: the guest confirms with a passkey
enrolled at check-in, and a deterministic backend decides.

> **Assumption:** the guest's identity was verified by the hotel (in person) at check-in. That is when the passkey
> is bound to the reservation. This system re-authenticates *possession of that credential*; it does not perform
> identity verification itself.
>
> **Status:** prototype with synthetic data only. The authentication is not production-ready security.

## Core idea: adaptive minimum-disclosure verification
Ask only for what the requested action needs:

| Request | What is required | Personal data asked for |
|---|---|---|
| Greeting, privacy question, unclear request | nothing | none |
| "My key doesn't work" | passkey (device possession + on-device user verification) | none: the passkey identifies the reservation |
| No registered device | staff, in person | handled at the desk |
| Access to someone else's room | denied | none |

AI is used only where it helps (understanding unusual or foreign-language requests). It never authorizes anything.

## Pipeline
```mermaid
flowchart TD
    A[Guest: text or optional voice] --> B[Privacy filter: regex redaction, allowlist]
    B --> C{Rules match exactly one intent?}
    C -- yes --> E[Intent + language]
    C -- "no / ambiguous" --> D[Apertus: structured JSON, schema-validated, untrusted]
    D --> E
    E --> F[Security engine: policy.py decides required auth]
    F -- none --> R[Predefined response]
    F -- staff --> S[Escalate to staff, no guest data in ticket]
    F -- deny --> X[Deny]
    F -- passkey --> G[Short-lived challenge bound to session + action]
    G --> H[Guest signs with enrolled passkey]
    H --> I{Backend: signature, challenge, origin, UV, credential + reservation valid?}
    I -- no --> J[Retry / escalate after limit]
    I -- yes --> K[Single-use token, 60 s] --> L[Execute action: reissue room key]
    L --> M[Response + privacy receipt]
    S --> M
    X --> M
    M --> N[Delete session, challenge, token]
```

## Technology stack
| Technology | Why |
|---|---|
| Python + FastAPI | Small, typed HTTP API; one process |
| Apertus 1.5 via OpenAI-compatible API (`app/apertus.py`) | Intent and language understanding for requests the rules can't handle; translation of static templates for languages without one |
| Pydantic | Validates model output against a fixed schema; rejects anything else |
| py_webauthn (`webauthn`) | Standard passkey/WebAuthn verification; no custom cryptography |
| SQLite | Synthetic reservations, public keys, minimal audit log |
| In-memory TTL store | Sessions, challenges, tokens: expire automatically, gone on restart |
| Plain HTML/JS | Guest concierge page and simulated front-desk page |
| pytest | Security, privacy and routing tests |
| *Optional:* faster-whisper (Whisper base, INT8) | Local speech-to-text; audio never leaves the server |
| *Optional:* ElevenLabs | Pre-generated voice lines from static texts only |

## Feature status
**Implemented**
- [x] End-to-end text pipeline (`/api/message` → `/api/auth/verify` → `/api/actions/execute`)
- [x] Reuse of the existing Apertus client (moved to `app/apertus.py`; backend switchable via env)
- [x] Adaptive inference routing (`adaptive` / `rules_only` / `always_llm`) with metrics (calls, tokens, latency)
- [x] Schema-validated Apertus output; the policy table alone decides authentication
- [x] Passkey enrollment at (simulated) check-in and discoverable-passkey login (no username)
- [x] Challenge expiry and single use (replay protection), origin + RP ID checks, user verification required, signature counter
- [x] Credential/reservation expiry; checkout revokes passkeys
- [x] Rate limiting per client, max failed attempts per session, then escalation
- [x] Single-use, session- and action-bound authorization tokens
- [x] Recovery path: "I don't have my device" → staff handoff (ticket holds intent + language only)
- [x] Regex privacy filter + allowlisted, length-capped external payload
- [x] Privacy receipt generated from logged session events
- [x] Automatic deletion of session data after completion or expiry
- [x] Responses in en/de/fr/it; other languages translated once by Apertus from the static template (cached)
- [x] Prompt-injection flagging (informational; it cannot change policy)
- [x] Tests (44) and an evaluation script with measured results
- [x] Fine-tuning preparation (`finetuning/`), no training run

**Implemented but optional / not yet verified in a real browser or device**
- [~] Browser passkey UI (`frontend/`): server side is tested with a software authenticator; the browser flow has not been tested on real devices yet
- [~] Voice input (`/api/transcribe`, needs `pip install faster-whisper`): code path present, not yet tested
- [~] ElevenLabs audio (`scripts/generate_audio.py`): script present, no audio generated yet (needs a key)

**Planned / open**
- [ ] Cross-device sign-in from the guest's phone. The browser's built-in WebAuthn "use a phone" QR (hybrid transport) should cover this without custom QR code, but it needs HTTPS and a real domain. Not tested yet.
- [ ] Real door-lock integration (currently simulated: returns room + new key ID)
- [ ] Staff authentication for front-desk endpoints beyond the optional shared `STAFF_TOKEN`
- [ ] GLiNER/NER-based filtering, only if regex proves insufficient

## Security and privacy
- **Authentication:** WebAuthn passkeys enrolled at check-in. Each attempt needs a fresh 120 s challenge, which is consumed
  on first use. Origin, RP ID and user verification are checked, along with credential revocation/expiry and the reservation dates. Success yields
  a 60 s single-use token bound to the session and action. The room is taken from the credential's reservation, **never
  from the guest's text**.
- **AI limits:** Apertus sees only the redacted request (≤ 500 chars). It never sees credentials, challenges, reservation data
  or the database. Its output is untrusted: schema-validated and only a hint. `app/policy.py` decides, and the model
  cannot replace a rule-matched intent with a weaker one.
- **Data minimisation:** no names, documents or biometrics are stored. Biometrics, if used, stay on the guest's device
  (platform authenticator). The database holds room, dates, public key, signature counter and a minimal audit log (no request text).
- **Retention:** request text is processed in memory and not stored or logged. Session, challenge and token expire (5 min / 2 min / 1 min)
  or are deleted on completion. Passkeys are revoked at checkout.
- **Limits:** regex redaction does **not** guarantee anonymisation (e.g. free-form names in lowercase). Pseudonymous IDs
  (reservation, credential) are still personal data. The front-desk page is a simulation.

## Repository structure
```
app/
  main.py        FastAPI endpoints (guest pipeline, front desk, status)
  apertus.py     Existing Apertus client (OpenAI-compatible), backend set via env
  router.py      Rules → Apertus routing, output schema, metrics, template translation
  policy.py      Security engine: intent → required auth/action (the only decision point)
  auth.py        Passkey enrollment/verification, tokens, rate limiting
  privacy.py     Redaction, external-payload allowlist, privacy receipt
  sessions.py    In-memory TTL stores and session deletion
  database.py    SQLite: synthetic reservations, public credentials, audit
  messages.py    Predefined responses per response ID and language
  speech.py      Optional local Whisper transcription
  config.py      All settings (env / .env)
frontend/        index.html (guest), checkin.html (front desk), webauthn.js
data/synthetic/  reservations.json (seed), eval_requests.jsonl (labelled eval set)
scripts/         evaluate.py (measurements), generate_audio.py (ElevenLabs)
finetuning/      README, examples.jsonl, config.example.yaml, requirements-train.txt
tests/           pytest suite + softkey.py (software passkey for tests/eval)
assets/audio/    <lang>/<RESPONSE_ID>.mp3 (generated, git-ignored)
```

## Quick start
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env                # optional; or put the Apertus key in token.txt
uvicorn app.main:app --port 8000
```
1. Open http://localhost:8000/checkin and enroll a passkey with code `DEMO-1001` (simulates check-in).
2. Open http://localhost:8000 and type e.g. *"My key card stopped working"*, then confirm with the passkey.
3. To reset the demo data, delete `data/hotel.db` (it is re-seeded on start).

Use `localhost`, not `127.0.0.1`: WebAuthn requires the origin to match `ORIGIN`/`RP_ID`.
Without an API key the app runs rules-only. Test the Apertus connection with `python -m app.apertus "Hello"`.

## Configuration
See `.env.example`. Everything is optional.

| Variable | Default | Purpose |
|---|---|---|
| `APERTUS_API_KEY` | from `token.txt` | Inference key; none → rules-only |
| `APERTUS_BASE_URL` | `https://gateway.keera.ch/api/v1` | Any OpenAI-compatible endpoint (self-hosted, HF, fine-tuned) |
| `APERTUS_MODEL` | `8b` | `8b`, `70b`, … or any served model name |
| `ROUTING_MODE` | `adaptive` | `adaptive`, `rules_only`, `always_llm` |
| `RP_ID` / `ORIGIN` | `localhost` / `http://localhost:8000` | WebAuthn relying party; must match the browser URL |
| `STAFF_TOKEN` | empty | If set, front-desk endpoints require header `X-Staff-Token` |
| `SESSION_TTL`, `CHALLENGE_TTL`, `TOKEN_TTL` | 300 / 120 / 60 s | Lifetimes |
| `MAX_FAILED_ATTEMPTS`, `RATE_LIMIT`, `RATE_WINDOW` | 3 / 10 / 600 s | Abuse limits |
| `ELEVENLABS_API_KEY`, `ELEVENLABS_VOICE_ID` | empty | Only for `scripts/generate_audio.py` |
| `WHISPER_MODEL` | `base` | Optional speech input |

## Testing and evaluation
```powershell
pytest -q                          # 44 tests, offline (LLM is mocked)
python -m scripts.evaluate         # routing comparison (needs API key for LLM modes) + auth FAR/FRR
python -m scripts.evaluate --rules-only
```
Tests cover: valid guest, unregistered authenticator, expired reservation, checkout revocation, reused challenge,
cross-session replay, modified signature/authenticator data/client data, wrong origin, missing user verification,
token reuse, rate limits, prompt injection, untrusted/invalid model output, PII redaction, payload allowlist,
multilingual requests, expired sessions and challenges, lost device, data deletion and receipts.

**Measured on 2026-12-04** (`apertus-v1-5-8b` via Keera gateway; 32 synthetic requests; latency depends on the network and varied between runs):

| Mode | Intent acc. | Language acc. | LLM calls | Tokens | Chars sent externally | Mean / p95 latency |
|---|---|---|---|---|---|---|
| rules_only | 84% | 97% | 0 | 0 | 0 | 0.4 / 0.4 ms |
| adaptive | 94% | 100% | 8 | 2,748 | 400 | 100 / 406 ms |
| always_llm | 94% | 100% | 32 | 10,950 | 1,326 | 336 / 576 ms |

Adaptive routing reached the same accuracy as calling Apertus every time, with 75% fewer calls and tokens and about 70% less text sent externally.
Remaining errors: one Swiss German request (*"Mi Chärtli gaht nümme"*) and one mixed request where the model picked
`room_key_reset` over `lost_device`. The second one is still safe, because the guest still needs the passkey or takes the "no device" path.

Authentication with a software authenticator (30 genuine attempts, 30 per attack type): **FRR 0%, FAR 0%** across
unregistered key, modified signature, replay, phishing origin, missing user verification and revoked credential.
Passkey verification takes about 15 ms; the full local message → verify → execute flow takes about 36 ms. This is a lab measurement with synthetic credentials, not
a field FAR/FRR.

## Fine-tuning
Not started. Prompting already matches the always-LLM baseline on this small set, so fine-tuning is only worth it if
the evaluation shows systematic gaps (e.g. Swiss German) or if a smaller, cheaper model is wanted. `finetuning/README.md`
describes the workflow. Training data is synthetic and uses the same prompt and schema as at runtime. A fine-tuned model is
switched in by setting `APERTUS_BASE_URL` and `APERTUS_MODEL`.

## Open decisions
- Do previously enrolled cryptographic credentials satisfy the hackathon's identity verification requirement?
- Which Apertus deployments are permitted (Keera gateway vs. self-hosted vs. HF endpoint)?
- Is pre-generated ElevenLabs audio allowed?
- How does the hotel hand out enrollment codes and authenticate staff (currently synthetic codes + optional shared token)?
- Should mixed requests ("key broken *and* phone dead") go straight to staff instead of letting the model choose?
- Audit log retention period (currently kept; should follow the hotel's policy, e.g. delete at checkout + N days).
- Do we need HTTPS + a real domain for the demo (needed for cross-device passkeys from a phone)?
