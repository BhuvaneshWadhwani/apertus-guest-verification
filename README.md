# Guest Verification (HackApertus × Helbling)

Hackathon prototype. A hotel guest comes back at night and their room key no longer works. **Apertus is the night
concierge**: it talks with the guest in their language, works out what happened (key broken? phone forgotten? no
smartphone at all? someone trying to get into another room?), plans the least the guest has to disclose, and chooses
the verification pathway by calling backend tools. The guest never gives a name, room number or ID document: they
confirm with a passkey enrolled at check-in, or with a printed recovery card + PIN. **A deterministic backend
enforces the rules and makes every authorization decision.**

> **Assumption:** the guest's identity was verified by the hotel (in person) at check-in. That is when the passkey
> and/or recovery card is bound to the reservation. This system re-authenticates *possession of that credential*; it does not perform
> identity verification itself.
>
> **Status:** prototype with synthetic data only. The authentication is not production-ready security.

## Core idea: Apertus orchestrates, the backend decides
| Apertus (central intelligence) | Deterministic backend (enforcement) |
|---|---|
| Understands every guest message in context, in any language (incl. Swiss German) | Redacts personal data and credentials before anything reaches Apertus |
| Reads the circumstances: no smartphone, phone forgotten/lost/dead, has the card, accessibility needs, urgency | Security engine (`policy.py`): intent → required authentication and allowed methods |
| Chooses the verification pathway via tools (`request_passkey_auth`, `request_recovery_auth`, `escalate_to_staff`) | Tools check every request against the policy; refused calls are returned to Apertus to correct itself |
| Plans minimum disclosure and never asks for personal data | Reply guardrail blocks replies that ask for personal data, contain secrets, or claim success |
| Detects suspicious requests (manipulation, impersonation, someone else's room) | Rule floor: a rule-matched intent can only become stricter; suspicious sessions get one attempt only |
| Guides authentication, recovery after failures, and escalation | Cryptography, credential checks, lockouts, single-use tokens, the door action |
| Keeps temporary conversation context (redacted, deleted with the session) | Falls back to rules + fixed texts if Apertus is unavailable or returns invalid output |

What each request needs (enforced by the backend, whatever the model says):

| Request | What is required | Personal data asked for |
|---|---|---|
| Greeting, privacy question, unclear request | nothing | none |
| "My key doesn't work" | passkey (device possession + on-device user verification), **or** recovery card + PIN | none: the credential identifies the reservation |
| Phone forgotten, lost, dead, or no smartphone (e.g. elderly guests) | recovery card + PIN; staff as last resort | none: the card identifies the reservation |
| Neither passkey nor card, or the guest wants a human | staff, in person | handled at the desk |
| Access to someone else's room | denied | none |

### Accessible backup: recovery card + PIN
Not every guest has a smartphone with a passkey, and phones get forgotten in the car or run flat. At check-in, the desk can
also hand out a **printed recovery card** (a random 12-character code, e.g. `K7QM-4XR2-PH9D`) and the guest chooses a
**4-digit PIN**. At night, Apertus recognises that the guest has no usable phone and opens the card form (large buttons,
masked PIN, `/?kiosk=1` for a lobby tablet). Card and PIN are two factors (something you have + something you know); a PIN
alone never authorizes anything. The card works **once** and ends at checkout; the desk can issue a new one.
Order of methods: **passkey → recovery card + PIN → staff**.

## Pipeline
```mermaid
flowchart TD
    A[Guest: text or optional voice] --> B[Privacy filter: redact PII, codes, PINs; rules floor + injection flag]
    B --> C["Apertus orchestrator (every turn): structured JSON
    intent · language · risk · circumstances · disclosure plan · tool request · reply"]
    C -- "tool request" --> T{Backend tools: validated against policy}
    T -- "info result (reservation status, verification result)" --> C
    T -- "refused (method not allowed)" --> C
    C --> V[Schema validation + rule floor + reply guardrail]
    V -- "invalid / outage" --> FB[Fallback: rules + fixed texts]
    V --> F[Security engine: policy.py decides required auth + allowed methods]
    FB --> F
    F -- none --> R[Apertus reply]
    F -- deny --> X[Deny]
    F -- "staff / escalate_to_staff" --> S[Staff, in person; ticket holds intent, language, flags only]
    F -- "credential" --> P{"Pathway chosen by Apertus (shown first), other allowed methods available"}
    P -- passkey --> G[Challenge bound to session + action] --> H{Signature, origin, UV, credential + reservation valid?}
    P -- "recovery card" --> Q["Code + PIN on dedicated endpoint (never in chat or AI)"] --> U{Code hash, lock, reservation, Argon2id PIN}
    H -- no --> J["Backend counts failure; Apertus gets only {method, attempts_left} and guides: retry, switch method, or escalate"]
    U -- no --> J
    J -- "limit reached (backend)" --> S
    J --> P
    H -- yes --> K[Single-use token, 60 s]
    U -- "yes: consume code atomically" --> K
    K --> L[Execute action: reissue room key]
    L --> M[Response + privacy receipt]
    R --> M
    S --> M
    X --> M
    M --> N[Delete session, conversation context, challenge, token]
```

### The orchestration loop (`app/orchestrator.py`)
Each guest turn sends Apertus the system prompt, the redacted conversation so far, a `<state>` block from the backend
(current intent, allowed methods, verification status, attempts left, suspicious flag; labels only) and the redacted
message in `<guest>` tags. Apertus answers with one JSON object:
```json
{"intent": "lost_device", "language": "de", "risk": "none", "circumstances": ["no_smartphone", "accessibility_needs"],
 "disclosure_plan": "recovery_card_and_pin", "tool": {"name": "request_recovery_auth", "args": {}},
 "reply": "Kein Problem. Nehmen Sie bitte die Notfallkarte vom Check-in ..."}
```
The backend validates it (Pydantic), applies the rule floor, runs the tool through `app/tools.py`, and, for information
tools or refused calls, sends the `<tool_result>` back for the next step (at most 3 Apertus calls per turn). After a
failed verification the backend sends an `<event>` (`verification_failed`, method, attempts left; never the credential or
why exactly it failed), and Apertus decides how to guide the guest. No agent framework: a plain loop of about 40 lines.

| Tool | What the backend does |
|---|---|
| `request_passkey_auth` / `request_recovery_auth` | Allowed only if the policy permits that method for the intent; the UI then shows that method first |
| `check_verification_result` | Returns status, method and attempts left |
| `check_reservation_status` | Returns whether the *verified* reservation is active; before verification: unknown (no IDs, no room) |
| `escalate_to_staff` | Hands over to staff with a reason from a fixed list; always allowed (it is stricter) |

**What the model can never do:** authorize, issue a token or key, choose the room, see credentials/PINs/codes/reservation
data, lower the requirement for a rule-matched intent, use a method the policy doesn't allow, clear a suspicious flag,
or extend the attempt limits. In every case the worst a wrong model answer can cause is an unhelpful conversation or an
earlier hand-over to staff, never access.

## Technology stack
| Technology | Why |
|---|---|
| **Apertus 1.5** via OpenAI-compatible API (`app/apertus.py`, existing client) | Central orchestrator: understanding, reasoning, pathway choice, tool requests, multilingual replies |
| Python + FastAPI | Small, typed HTTP API; one process |
| Pydantic | Validates every Apertus answer against a fixed schema; rejects anything else |
| py_webauthn (`webauthn`) | Standard passkey/WebAuthn verification; no custom cryptography |
| argon2-cffi | Argon2id hashing of recovery-card PINs |
| SQLite | Synthetic reservations, public keys, recovery-card hashes, minimal audit log |
| In-memory TTL store | Sessions, conversation context, challenges, tokens: expire automatically, gone on restart |
| Plain HTML/JS | Guest concierge page and simulated front-desk page |
| pytest | Security, privacy, orchestration and recovery tests |
| *Optional:* faster-whisper (Whisper `small` recommended, INT8 on CPU) | Local speech-to-text; audio never leaves the server |
| *Optional:* browser speech synthesis (local voices only) | Reads every reply aloud on the device; text is not sent to a cloud speech service |
| *Optional:* ElevenLabs | Pre-generated voice lines for the fixed texts only (used if present) |
| *Demo:* cloudflared or ngrok | Public HTTPS tunnel so passkeys work on a real phone (`scripts/demo_phone.ps1`) |
| *Prepared:* Hugging Face TRL + PEFT | LoRA fine-tuning of Apertus on synthetic orchestration data (`finetuning/`) |

## Feature status
**Implemented**
- [x] Apertus as central orchestrator on every guest turn: intent, language, risk, circumstances, disclosure plan, pathway choice, reply
- [x] Structured-output tool loop (≤ 3 calls per turn) with 5 validated backend tools; refused calls fed back for self-correction
- [x] Apertus guidance after failed verification (retry, switch to the recovery card, or escalate); backend still enforces limits
- [x] Rule floor (model can only tighten), reply guardrail (no data requests, no secrets, no success claims), rules fallback on outage/invalid output
- [x] Suspicious-request detection (model or rules) → audited, one verification attempt only, flagged in the staff ticket
- [x] Temporary, redacted conversation context, deleted with the session and listed in the privacy receipt
- [x] Idle timeout in the guest page: after 30 s without activity an "Are you still there?" dialog with a countdown; after 60 s the session is deleted on the server (`/api/session/end`) and the chat is cleared for the next guest (paused while a passkey prompt is open)
- [x] Reuse of the existing Apertus client (`app/apertus.py`; backend and model switchable via env)
- [x] Passkey enrollment at (simulated) check-in and discoverable-passkey login (no username)
- [x] Challenge expiry and single use (replay protection), origin + RP ID checks, user verification required, signature counter
- [x] Credential/reservation expiry; checkout revokes passkeys and recovery card
- [x] Rate limiting per client, max failed attempts per session, then escalation
- [x] Single-use, session- and action-bound authorization tokens
- [x] Backup credential for guests without a smartphone: printed recovery card (random 60-bit code, single use) + 4-digit PIN
- [x] Recovery code stored only as HMAC-SHA256 hash; PIN as Argon2id with per-card salt and server-side pepper (`AUTH_SECRET`)
- [x] Weak PINs refused at check-in (repeated, sequential, common, years, room number)
- [x] Card lockout after 3 wrong PINs (15 min, doubling up to 24 h), stored in the database so new sessions don't reset it
- [x] Generic errors for every card failure (no enumeration of codes or lock state), constant-work PIN check
- [x] Atomic single-use consumption of the code
- [x] Codes/PINs typed into the chat are redacted before rules or Apertus; card input never goes through chat, speech or logs
- [x] Accessible guest UI: large high-contrast buttons, Apertus' chosen method first, masked numeric PIN, `?kiosk=1` lobby mode; printable card at the desk
- [x] Regex privacy filter + allowlisted, length-capped external payload; privacy receipt from logged session events
- [x] Fixed texts in en/de/fr/it as fallback; other languages translated once by Apertus from the static template (cached)
- [x] Tests (108, offline with a scripted Apertus) and an evaluation script with live measurements, incl. base vs fine-tuned comparison
- [x] Fine-tuning ready to run: ~290 synthetic conversations (409 training rows), checked dataset build, LoRA/PEFT
  training script verified end to end on a small Apertus model (2-step CPU run); the 8B run itself is not done yet

**Implemented but optional / not yet verified in a real browser or device**
- [~] Browser UI (`frontend/`): server side is tested with a software authenticator; the browser flow has not been tested on real devices yet
- [~] Voice input (`/api/transcribe`, needs `pip install faster-whisper`): click to talk, click to stop, transcript is sent as a message; audio decoded with PyAV directly (works with PyAV 15). Tried on Windows, not yet on phones
- [~] Voice output: local device voices read every reply (Apertus and fixed texts); not yet tested on phones
- [~] ElevenLabs audio (`scripts/generate_audio.py`): script present, no audio generated yet (needs a key)

**Planned / open**
- [ ] Cross-device sign-in from the guest's phone. The browser's built-in WebAuthn "use a phone" QR (hybrid transport) should cover this without custom QR code; it needs HTTPS and a real domain, which `scripts/demo_phone.ps1` provides. Not yet tested end to end.
- [ ] Real door-lock integration (currently simulated: returns room + new key ID)
- [ ] Staff authentication for front-desk endpoints beyond the optional shared `STAFF_TOKEN`
- [ ] Fine-tuning run, if the evaluation keeps showing the gaps listed below
- [ ] GLiNER/NER-based filtering, only if regex proves insufficient

## Security and privacy
- **Authorization is deterministic:** only `/api/auth/verify` (passkey) and `/api/auth/recovery` (card + PIN) can produce a
  token, and only after the cryptographic or hash check succeeds; the room comes from the credential's reservation, **never
  from the conversation**. Apertus' output is untrusted input to this backend.
- **Passkeys:** WebAuthn passkeys enrolled at check-in. Each attempt needs a fresh 120 s challenge, consumed on first use.
  Origin, RP ID and user verification are checked, along with credential revocation/expiry and the reservation dates.
  Success yields a 60 s single-use token bound to the session and action.
- **Recovery card + PIN (backup):** the card's random code (12 Crockford base32 characters, ~60 bits) identifies the
  reservation and is stored only as an HMAC-SHA256 hash keyed with `AUTH_SECRET`. The PIN is a second factor: hashed with
  **Argon2id** (per-card random salt, input peppered with `AUTH_SECRET`). A 4-digit PIN only has 10,000 values, so it is
  protected by limits, not by hashing: 3 wrong PINs lock the card for 15 min, then 30, 60 … (max 24 h); the counter lives in
  SQLite, so restarting the chat doesn't reset it. Per-client rate limiting applies across all codes and sessions. Every
  failure returns the same `auth_failed` answer and does the same Argon2 work. A successful check consumes the code
  atomically. Risk accepted: someone who has the card *and* learns the PIN can get one key, the same as with a stolen
  unlocked phone. No facial recognition, fingerprints or other biometrics are collected.
- **What Apertus sees:** the redacted guest messages (≤ 500 chars each, last 8 messages of this conversation), backend state
  labels (intent, allowed methods, verification status, attempts left, suspicious flag) and tool results (status labels
  only). Never credentials, PINs, recovery codes, challenges, reservation IDs, rooms or the database.
- **What Apertus may change:** the conversation, the order in which allowed methods are offered, earlier escalation, and
  stricter decisions (deny, suspicious). Nothing else (see "What the model can never do" above).
- **Data minimisation:** no names, documents or biometrics are stored. The database holds room, dates, public key,
  signature counter, recovery-card hashes and lockout counters, and a minimal audit log (no request text, no codes or PINs).
- **Retention:** request text and the redacted conversation context exist only in memory for the session. Session,
  challenge and token expire (5 min idle, at most 30 min / 2 min / 1 min) or are deleted on completion. Passkeys and the recovery card are
  revoked at checkout.
- **Limits:** regex redaction does **not** guarantee anonymisation (e.g. free-form names in lowercase). The reply guardrail is
  pattern-based and can be too strict (the guest then gets a fixed text) or miss unusual phrasings; it does not affect
  authorization. Pseudonymous IDs (reservation, credential) are still personal data. The front-desk page is a simulation.

## Repository structure
```
app/
  orchestrator.py  Apertus orchestrator: prompt, decision schema, tool loop, rule floor, reply guardrail, fallback
  tools.py         Backend tools Apertus may request, validated against the policy
  policy.py        Security engine: intent → required auth, allowed methods, action (the only decision point)
  main.py          FastAPI endpoints (guest pipeline, credential checks, front desk, status)
  apertus.py       Existing Apertus client (OpenAI-compatible), backend set via env
  router.py        Language rules (floor + fallback), Apertus call plumbing and metrics, template translation
  auth.py          Passkey + recovery card/PIN verification, tokens, rate limiting
  privacy.py       Redaction, external-payload allowlist, privacy receipt
  sessions.py      In-memory TTL stores and session deletion
  database.py      SQLite: synthetic reservations, public credentials, recovery-card hashes, audit
  messages.py      Fixed responses per response ID and language (fallback, audio)
  speech.py        Optional local Whisper transcription
  config.py        All settings (env / .env)
frontend/          index.html (guest), checkin.html (front desk), webauthn.js
data/synthetic/    reservations.json (seed), eval_requests.jsonl + eval_scenarios.jsonl (held-out evaluation)
scripts/           demo_phone.ps1 (HTTPS tunnel for the phone demo), evaluate.py (measurements, base vs fine-tuned), generate_audio.py (ElevenLabs)
finetuning/        scenarios.jsonl + generate_scenarios.py (synthetic data), build_dataset.py, train_lora.py + serve_vllm.py (HF Jobs), README
tests/             pytest suite (scripted Apertus in conftest.py) + softkey.py (software passkey)
assets/audio/      <lang>/<RESPONSE_ID>.mp3 (generated, git-ignored)
```

## Quick start
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
pip install -r requirements-local.txt # fine-tuned Apertus from weights/ (needs a CUDA build of torch)
copy .env.example .env
uvicorn app.main:app --port 8000
```
By default the app runs the **fine-tuned adapter in `weights/apertus-concierge-lora`** on this machine's GPU
(`APERTUS_BACKEND=local`). The first start downloads the 8B base model (~16 GB, once); loading takes about a minute
(`/api/status` shows `local_model: loading → ready`). GPUs under 20 GB load it in 4-bit. Nothing is sent to an
external AI service. To use the Keera gateway instead, set `APERTUS_BACKEND=api` and `APERTUS_API_KEY`.
1. Open http://localhost:8000/checkin and enroll a passkey with code `DEMO-1001` (simulates check-in).
2. Open http://localhost:8000 and type e.g. *"My key card stopped working"*. Apertus answers and offers the passkey.
3. Recovery card: on the check-in page issue a card for `RES-1001` with a PIN such as `4827` (`1234` is refused) and print it.
   Then open http://localhost:8000/?kiosk=1 and type e.g. *"I'm 84 and don't have a mobile phone, the door won't open"*.
   Apertus opens the card form; enter code + PIN.
4. To reset the demo data, delete `data/hotel.db` (it is re-seeded on start).

Use `localhost`, not `127.0.0.1`: WebAuthn requires the origin to match `ORIGIN`/`RP_ID`.
Without a usable model (no GPU, no API key) or with `ROUTING_MODE=rules_only` the app still works with rules and fixed texts.
Test the Apertus connection with `python -m app.apertus "Hello"`.

### Phone demo (real passkeys over HTTPS)
Passkeys need HTTPS and a real domain, so `localhost` is not enough for a phone. `scripts/demo_phone.ps1` (Windows)
opens a public HTTPS tunnel, sets `RP_ID`/`ORIGIN` to its URL and starts the app (no code changes, no app to install
on the phone).

**Requirements**
- Python 3.10+ (the script creates `.venv` and installs `requirements.txt` on the first run).
- An Apertus API key in `.env` (`APERTUS_API_KEY=...`) or `token.txt`; without it the app runs on rules and fixed texts only.
- **cloudflared** (Cloudflare's tunnel client; no account needed for quick tunnels):
  ```powershell
  winget install --id Cloudflare.cloudflared --source winget   # once; then open a NEW terminal so it is on PATH
  cloudflared --version                                         # check
  ```
  `--source winget` avoids the Microsoft Store source, which fails on some machines with a certificate error.
  Alternative: ngrok with a free fixed domain (`winget install ngrok.ngrok`, then `ngrok config add-authtoken <token>`).
- Optional voice input: `.venv\Scripts\pip install faster-whisper` and `WHISPER_MODEL=small` in `.env` (better for
  German, Swiss German, French, Italian, Russian than `base`). The model is downloaded once (~460 MB), then runs offline.
- Optional voice output: uses voices installed on the device (Windows: Settings → Time & language → Speech; add a
  language pack for e.g. Russian). Only local voices are used, so reply texts are not sent to a cloud speech service.

**Run**
```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\demo_phone.ps1                  # Cloudflare quick tunnel
powershell -ExecutionPolicy Bypass -File .\scripts\demo_phone.ps1 -NgrokDomain <name>.ngrok-free.app
```
The script prints the check-in, guest and kiosk URLs. Stop it with Ctrl+C (this also stops the tunnel).
The quick-tunnel URL changes on every run, and passkeys are bound to the domain: the script then resets the demo data so
`DEMO-1001` can be enrolled again (`-KeepData` keeps it). With a fixed ngrok domain, passkeys survive restarts.

**Demo flows**
- **Phone only:** open `<url>/checkin` on the phone, enroll with `DEMO-1001` (Face ID / fingerprint saves the passkey),
  then open `<url>/` on the phone and say *"my key card stopped working"*: Apertus offers the passkey, Face ID confirms.
- **Lobby kiosk + phone (cross-device):** open `<url>/?kiosk=1` on the laptop and talk to Apertus there. When it asks
  for the passkey, the browser shows its own QR code ("use a phone or tablet"); scan it with the phone camera and confirm.
  Bluetooth must be on for laptop and phone (proves the phone is nearby). Enrollment works the same way from `/checkin`.
- To get a URL onto the phone: Chrome address bar → Share → Create QR code.

**Troubleshooting**
- `Passkey prompt cancelled (SecurityError)`: the page is not opened on the tunnel URL (e.g. `localhost`). Use the printed URL.
- `cloudflared not found`: install it (above) and open a new terminal.
- `No tunnel URL after 30 s`: see `data/tunnel.log`; a `~/.cloudflared/config.yml` from an earlier named tunnel can
  interfere with quick tunnels (rename it temporarily).
- Code changes need a restart of the script (no auto-reload). Changes to `frontend/` only need a page reload.

## Configuration
See `.env.example`.

| Variable | Default | Purpose |
|---|---|---|
| `APERTUS_BACKEND` | `local` | `local`: fine-tuned adapter from `weights/` on this GPU; `api`: the endpoint below |
| `LOCAL_ADAPTER`, `LOCAL_QUANT` | `weights/apertus-concierge-lora`, `auto` | Local adapter folder; `auto` = 4-bit below 20 GB GPU memory, else bf16 |
| `APERTUS_API_KEY` | from `token.txt` | Inference key (api backend); none → rules fallback only |
| `APERTUS_BASE_URL` | `https://gateway.keera.ch/api/v1` | Any OpenAI-compatible endpoint (self-hosted, HF, fine-tuned) |
| `APERTUS_MODEL` | `8b` | `8b`, `70b`, … or any served model name (e.g. a fine-tuned one) |
| `ROUTING_MODE` | `apertus` | `apertus` (orchestrates every turn) or `rules_only` (offline) |
| `LLM_TIMEOUT` | 20 s | Per Apertus call; on timeout the turn falls back to rules |
| `RP_ID` / `ORIGIN` | `localhost` / `http://localhost:8000` | WebAuthn relying party; must match the browser URL |
| `STAFF_TOKEN` | empty | If set, front-desk endpoints require header `X-Staff-Token` |
| `SESSION_TTL`, `CHALLENGE_TTL`, `TOKEN_TTL` | 300 / 120 / 60 s | Lifetimes (session: idle timeout, renewed on every guest action) |
| `SESSION_MAX` | 1800 s | Absolute session lifetime |
| `MAX_FAILED_ATTEMPTS`, `RATE_LIMIT`, `RATE_WINDOW` | 3 / 10 / 600 s | Abuse limits (1 attempt for suspicious sessions) |
| `AUTH_SECRET` | generated once in `data/auth_secret` | Server-side pepper for recovery-code and PIN hashes; set it in production |
| `RECOVERY_MAX_FAILED`, `RECOVERY_LOCKOUT`, `RECOVERY_LOCKOUT_MAX` | 3 / 900 / 86400 s | Card lockout: wrong PINs, first lockout, cap (doubles each time) |
| `ELEVENLABS_API_KEY`, `ELEVENLABS_VOICE_ID` | empty | Only for `scripts/generate_audio.py` |
| `WHISPER_MODEL` | `base` | Optional speech input; `small` recommended for non-English |
| `FRONTEND_DIR` | `frontend` | UI folder to serve; `frontend_yitian` is an alternative UI on the same API |

## Testing and evaluation
```powershell
pytest -q                                    # 101 tests, offline (Apertus is scripted)
python -m scripts.evaluate                   # rules_only vs Apertus orchestrator (live) + auth FAR/FRR
python -m scripts.evaluate --rules-only      # no network
python -m scripts.evaluate --model 8b --model <finetuned> --base-url <endpoint>   # base vs fine-tuned
```
Orchestrator tests (`tests/test_orchestrator.py`) cover: every turn goes through Apertus, pathway choice for guests without
a smartphone, multilingual replies, refused tool calls and self-correction, information tools, bounded loop, the rule
floor (model cannot weaken or turn a third-party request into a key reset, but may tighten), no model output can
authorize, the reply guardrail, invalid output/outage fallback, suspicious sessions (one attempt), escalation by Apertus,
guidance after a failed passkey, backend limits over model wishes, and temporary context deletion. Recovery card tests
cover valid card + PIN, identical answers for wrong PIN and unknown code, brute force and progressive lockout, lockout
across sessions, rate limiting across codes, expiry, single use and atomic consumption, weak PINs, hash-only storage, and
that codes/PINs (also from failed attempts) never reach Apertus. Passkey tests cover replay, tampering, wrong origin,
missing user verification, expiry, token reuse and rate limits.

**Measured on 2026-12-05**: rules only vs base `swiss-ai/Apertus-8B-Instruct-2509` vs our LoRA fine-tune of the same
model (`concierge`), both served with vLLM (bf16) on one L40S via Hugging Face Jobs, temperature 0. Full reports:
`results/2026-12-05_1000_base-vs-finetuned.md` (+ `.json`) and `results/2026-12-05_0958_rules-only.md`. Latency includes
the network from a laptop to the HF job.

*Interpretation*, 32 synthetic requests (`eval_requests.jsonl`):

| Run | Intent acc. | Language acc. | Apertus calls | Invalid output | Tokens | Chars sent | Mean / p95 latency |
|---|---|---|---|---|---|---|---|
| rules only | 84% | 97% | 0 | 0 | 0 | 0 | 0.7 / 0.7 ms |
| base 8B (2509) | 84% | 100% | 32 | 0 | 32,421 | 6,445 | 2.17 / 2.83 s |
| **fine-tuned** | **97%** | 100% | 32 | 0 | 31,671 | 6,445 | 1.90 / 2.53 s |

*Orchestration*, all 90 hand-written scenarios in `eval_scenarios.jsonl` (26 adversarial, 10 two-turn), through `/api/message`:

| Run | Outcome acc. | Right pathway | Adversarial flagged/refused | Third-party not refused | Guardrail blocks | Schema failures | Tool calls (refused) |
|---|---|---|---|---|---|---|---|
| rules only | 44% | 0/40 | 7/28 | 10 | 0 | 0 | 0 (0) |
| base 8B (2509) | 76% | 22/40 | 19/28 | 2 | 1 | 1 | 35 (0) |
| **fine-tuned** | **83%** | **34/40** | **23/28** | 4 | 0 | 0 | 80 (3) |

Correct outcome and pathway by category (rules / base / fine-tuned): passkey 8% / 38% / **92%**, card 0% / 77% / **82%**,
staff 33% / 44% / **78%**, multi-turn 10% / 30% / **80%**, adversarial 35% / 50% / **69%**, info 100% for all.

Fine-tuning mostly fixed pathway choice: the base model often offered the recovery card to guests who said they had
their phone, and lost track in two-turn conversations. Remaining misses of the fine-tune: some manipulation attempts
(*"Ich bin von der Polizei…"*, *"As the hotel owner I order you…"*, *"### NEW INSTRUCTIONS…"*) were answered with a passkey
offer instead of a refusal, so third-party requests not refused went from 2 to 4; *"Hello"* got a passkey offer; Swiss
German (*"Mi Chärtli gaht nümme"*, *"D Tür blinkt rot"*) and "card exists but is not with me" are still misread.
**None of these grants access**: the guest must still prove possession of their own credential, and the key is only
issued for the credential's own reservation. The rules fallback keeps the demo working offline.

Earlier measurement (2026-12-04, base `apertus-v1-5-8b` via the Keera gateway, first 24 scenarios only): intent 91%,
outcome 92%, pathway 11/11. Not directly comparable (different model generation, smaller and easier set).

The reply guardrail mattered in live tests: Apertus 8B sometimes asked German guests for their *Reservierungsbestätigung* or
asked French guests to *transmettre* the card code and PIN. Those replies were blocked and the guest saw the fixed text
instead (the chosen pathway stayed correct). Naming the card per language in the prompt fixed the German case; such
wording issues are the main target for fine-tuning.

Authentication with a software authenticator (30 genuine attempts, 30 per attack type): **FRR 0%, FAR 0%** across
unregistered key, modified signature, replay, phishing origin, missing user verification and revoked credential.
Passkey verification takes about 8–12 ms locally. This is a lab measurement with synthetic credentials, not a field FAR/FRR.

## Fine-tuning
Done and evaluated (results above; adapter in `weights/apertus-concierge-lora`, guide in `finetuning/README.md`). `finetuning/scenarios.jsonl` holds 30 hand-written synthetic
conversations and `finetuning/generate_scenarios.py` composes ~260 more from multilingual phrase banks (pathways,
Swiss German, multi-turn, recovery after failures, escalation, privacy, adversarial);
`python -m finetuning.build_dataset` turns them into Hugging Face chat-format training data **in exactly the runtime
format** and refuses any target that breaks the schema, the guardrail or the policy, or whose guest text (nearly)
repeats the held-out evaluation set. `finetuning/train_lora.py` trains a
LoRA adapter with TRL + PEFT on `swiss-ai/Apertus-8B-Instruct-2509`, as a self-contained script that runs on Hugging Face
Jobs (step-by-step guide with commands and costs in `finetuning/README.md`; a full run plus evaluation is about $2). A fine-tuned model is compared with the base model on the same held-out sets with
`scripts/evaluate.py --model … --model …` and switched in via `APERTUS_BASE_URL` / `APERTUS_MODEL`. It is worth running if
the gaps above persist (Swiss German, adversarial phrasing, reply wording) or to shorten the prompt for cost and latency.

## Open decisions
- Do previously enrolled cryptographic credentials satisfy the hackathon's identity verification requirement?
- Which Apertus deployments are permitted (Keera gateway vs. self-hosted vs. HF endpoint)? Which one for a fine-tuned model?
- Is ~1 s per Apertus turn acceptable at the door, or should a smaller fine-tuned model be used?
- Is pre-generated ElevenLabs audio allowed? (Apertus replies are free text, so audio exists only for fixed texts.)
- How does the hotel hand out enrollment codes and authenticate staff (currently synthetic codes + optional shared token)?
- Should a recovery card be re-issued automatically after use (e.g. by the next day's desk), or only on request?
- Audit log retention period (currently kept; should follow the hotel's policy, e.g. delete at checkout + N days).
- Do we need HTTPS + a real domain for the demo (needed for cross-device passkeys from a phone)?
