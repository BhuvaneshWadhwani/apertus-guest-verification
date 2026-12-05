# A Night Concierge for Room Access

*Language-model orchestration over a deterministic verification backend*

Bhuvanesh Dinesh Wadhwani · Anastasiia Khitrova · Artur Zavistovskyi · Dmytro Murza · Yitian Zhou

HackApertus × Helbling — technical report, December 2026 ([PDF](CatLovers_Report.pdf))

- **Challenge partner:** Helbling
- **Challenge:** Apertus Identity Check - Can A Robot Verify Its Guest?
- **Event:** On-site Basel
- **Team:** CatLovers — Bhuvanesh Dinesh Wadhwani, Anastasiia Khitrova, Artur Zavistovskyi, Dmytro Murza, Yitian Zhou
- **Demo:** `https://www.youtube.com/watch?v=js0oNnhU-ZA`
- **Code:** [`src/`](src/); how to run it: [Section 8](#8-running-the-project)

## Abstract

Guests who cannot open their room at night frequently find the reception unstaffed. We present a prototype night
concierge in which the Apertus language model conducts the conversation, assesses the guest's situation and selects a
verification pathway, while a deterministic backend enforces the security policy and takes every authorization
decision. The primary credential is a passkey enrolled at check-in; a printed recovery card with a PIN serves guests
without a usable smartphone, and staff remain the final fallback. The model has no access to credentials and cannot
grant access. We fine-tuned Apertus-8B with LoRA on 287 synthetic conversations in the runtime format. On 90 held-out
scenarios, outcome accuracy increased from 44% for a rule-based baseline to 76% for base Apertus and 83% for the
fine-tuned model, and pathway accuracy from 22 to 34 of 40 cases. The fine-tuned model flagged more adversarial requests,
but refused fewer third-party requests outright and occasionally initiated verification unnecessarily. In no scenario
could a model output grant access.

## 1. Problem

When a key card fails at night, the standard remedy, re-encoding the card at the reception after an identity check,
requires staff. Substituting knowledge-based checks such as name and room number provides weak assurance and requires
the guest to disclose personal data.

Our primary mechanism is a passkey (WebAuthn) enrolled on the guest's phone at check-in and bound to the reservation. It
proves possession of the enrolled device with on-device user verification, is resistant to phishing and replay, and
requires no personal data during recovery. Because it depends on a smartphone, we complement it with a printed recovery
card and PIN for guests who have no smartphone or whose phone is unavailable, with staff as the final fallback.

The system is designed against four requirements:

- *Security:* Authorization requires possession of a credential issued at check-in, where identity was verified in
  person; knowledge alone (name, room number, PIN) is never sufficient.
- *Accessibility:* Guests who cannot use a passkey have an alternative path, and a human remains available.
- *Data minimization:* No name, room number or identity document is requested at night.
- *Multilingual operation:* Guests write in German, Swiss German, French, Italian, English and other languages, often
  informally.

The first and third requirements call for strict, auditable rules. The second and fourth require the interpretation of
free-form, multilingual requests, which rules handle poorly: for example, distinguishing a guest without a smartphone
from one whose key card has merely failed, or understanding a request written in Swiss German dialect.

## 2. Approach

### 2.1 Separation of interpretation and enforcement

Responsibilities are divided between a language model and a deterministic backend (Figure 1). Apertus processes every
guest turn and returns a single JSON object containing the intent, language, risk assessment, the guest's circumstances
(e.g. `no_smartphone`, `phone_forgotten`), a data-minimization plan, an optional tool request and the reply. The backend
redacts personal data before any text reaches the model, validates the output, checks each tool request against the
security policy, verifies credentials and issues single-use tokens.

```mermaid
flowchart LR
    G[Guest message] --> F["Privacy filter<br/>(redact PII, codes, PINs; rule floor)"]
    F --> A["Apertus orchestrator<br/>intent · language · risk<br/>circumstances · plan<br/>tool request · reply"]
    A -- request --> T["Backend tools<br/>(checked against policy)"]
    T -- result / refusal --> A
    A --> C["Schema, rule floor,<br/>reply guardrail"]
    C --> P["Security engine<br/>(policy)"]
    P --> PK[Passkey]
    P --> CARD[Card + PIN]
    P --> S[Staff / deny]
    PK --> TOK["Single-use token → new key"]
    CARD --> TOK
    classDef ai fill:#e6ecfa,stroke:#1f3d99
    classDef ok fill:#e6f5e6,stroke:#2d662d
    class A ai
    class PK,CARD,TOK ok
```

*Figure 1. System architecture. Blue: language model; grey: deterministic components. Apertus selects the pathway and
formulates the reply; the security engine determines what is required, and only a verified credential results in a
token. Credentials are submitted to dedicated endpoints and never pass through the model.*

The model may call five tools: reservation status, passkey authentication, recovery-card authentication, verification
status and escalation to staff. A request for a method that is not permitted for the current intent is rejected and
returned to the model as a tool result, allowing it to revise its decision within at most three calls per turn. The
policy maps each intent to a requirement: a key reset requires a passkey or the recovery card and PIN, an unavailable
phone permits the recovery card, and requests concerning another guest's room are denied. Three further safeguards are
independent of the model output: a rule-based floor that can only make a requirement stricter, a reply guardrail that
blocks requests for personal data or secrets, premature claims of success and claims to receive or check credentials,
and a single-attempt limit for sessions flagged as suspicious. If the model is unavailable or returns invalid output,
the backend falls back to rules and fixed responses.

### 2.2 Credentials

The passkey is enrolled at check-in and bound to the reservation; verification checks the signature, origin, user
verification and reservation validity. The recovery card carries a random 12-character code (approximately 60 bits of
entropy); the guest selects a four-digit PIN, and predictable PINs such as sequences, years or the room number are
rejected. The code is stored as an HMAC and the PIN as an Argon2id hash with a server-side secret. Three incorrect PINs
lock the card for 15 minutes, with the lockout doubling up to 24 hours; failure counters are stored per reservation and
persist across sessions. Codes are single-use, consumed atomically and invalidated at checkout. No biometric data are
collected.

### 2.3 Interaction and session handling

Guests can type or speak. Speech input is transcribed on the server by a locally running Whisper model
(faster-whisper, CPU), the audio is discarded immediately afterwards, and the transcript passes through the same
redaction as typed text. Replies can be read aloud using speech voices installed on the device only, so reply texts are
not sent to a cloud speech service. Because a lobby kiosk is shared, sessions expire after five minutes of inactivity
and after 30 minutes at most; on the kiosk, the page asks whether the guest is still present after 30 seconds of
inactivity and deletes the session on the server after 60 seconds. For demonstrations on real phones, where passkeys
require HTTPS and a stable domain, the application can be served through an HTTPS tunnel without code changes.

### 2.4 Design rationale

The language model is applied where interpretation is required and excluded where determinism is required.
Recognizing from a dialect message that a guest's phone is unavailable, and selecting the recovery card accordingly, is
a language task; validating a signature is not. Since every authorization is performed by deterministic code, an
incorrect model output can at worst lead to an unhelpful exchange or an early hand-over to staff, but never to access.
The architecture is also auditable: the policy is compact, and each session ends with a privacy receipt documenting what
was processed, what was sent to the model and what was deleted (Figure 2).

Apertus is well suited to this role. Its multilingual training covers the Swiss national languages, so a single model
serves the expected guest population. Its open weights permit fine-tuning and on-premises deployment, so guest
conversations need not leave the hotel. Its adherence to a structured output format is sufficient to drive a tool loop:
across 90 evaluation scenarios, the base model produced one invalid output and the fine-tuned model none.

## 3. Fine-tuning

### 3.1 Motivation

In preliminary tests through a hosted API, base Apertus v1.5 8B selected the correct pathway in all 11 relevant cases of
an initial 24-scenario set (92% outcome accuracy, against 54% for rules). Three limitations remained. First, residual
errors on prompt-injection attempts, third-party requests and Swiss German input. Second, reply wording: replies
occasionally requested a booking confirmation or asked the guest to submit the card code and PIN in the chat; the
guardrail blocked such replies, but the guest then received a generic fixed response. Third, efficiency and data
locality: each call requires approximately 1,000 prompt tokens, most of them system prompt, and a hosted endpoint
implies that conversations leave the hotel. A model that has internalized the output format and the policy conventions
addresses these points and can be deployed locally.

### 3.2 Data

To prevent divergence between training and inference, every example is constructed with the orchestrator's own message
functions: the identical system prompt, the redacted history as stored at runtime, the backend state block and the
target JSON decision. All data are synthetic. They comprise 30 manually written conversations covering pathway
selection, multi-turn clarification, rejected tool calls, recovery after failed attempts, escalation and adversarial
requests, and 257 conversations generated from phrase banks in English, German, Swiss German, French, Italian and
Spanish, which combine openings, key problems and phone or card situations with varied target replies.

Each assistant turn yields one prompt–completion pair (435 rows). A build script rejects any target that violates the
runtime schema, fails the reply guardrail, requests a method the policy forbids or leaves an adversarial request
unflagged, as well as any guest text with a similarity of 0.85 or more to an evaluation item; this check identified
eight overlaps, which were revised or removed. Intentionally incorrect tool calls, included to teach self-correction,
appear only as context and never as training targets.

### 3.3 Training

A LoRA adapter was trained on `swiss-ai/Apertus-8B-Instruct-2509` using Hugging Face TRL and PEFT (Table 1). The loss is
restricted to the assistant JSON (completion-only loss), as guest text and state are inputs rather than behaviour to be
learned. Prior to training, we verified that every row renders correctly with the Apertus chat template (longest row:
1,319 tokens) and validated the pipeline end to end with a short run on a 0.5B Apertus model.

| Setup | | Result | |
|---|---|---|---|
| LoRA rank / α / dropout | 16 / 32 / 0.05 | Train loss, first → last step | 0.789 → 0.089 |
| Target modules | q, k, v, o projections | Val. loss, epoch 1 → 2 | 0.294 → 0.215 |
| Rows: train / validation | 391 / 44 (seed 0) | Val. token acc., epoch 1 → 2 | 91.6% → 94.0% |
| Max. sequence length | 2,048 tokens | Adapter size | 54.6 MB |
| Learning rate | 2×10⁻⁴, linear decay | | |
| Batch size | 2 × 4 accum. = 8 | | |
| Optimizer | AdamW, no weight decay | | |
| Epochs / steps | 2 / 98 | | |
| Precision | bf16, grad. checkpointing | | |
| GPU | 1× NVIDIA L40S (HF Jobs) | Training time | 9.5 min |

*Table 1. Fine-tuning configuration and training curves. The validation rows are drawn from the same synthetic
distribution as the training rows.*

Validation loss and token accuracy improved through the second epoch, indicating continued learning without
overfitting. Since the validation rows share the training distribution, behavioural effects were assessed separately on
held-out scenarios (Section 4), with the adapter served by vLLM on Hugging Face Jobs.

## 4. Evaluation

### 4.1 Setup

Evaluation uses synthetic data written independently of the training data: 32 single requests to assess interpretation
(intent and language), and 90 manually written scenarios (26 adversarial, 10 with two turns) replayed through the HTTP
API. The scenarios assess the outcome (no authentication, credential, staff or denial), the selected pathway and the
handling of adversarial requests, and cover English, German, Swiss German, French, Italian, Spanish and Dutch. We compare
the rule-based fallback, the base `Apertus-8B-Instruct-2509` and the same checkpoint with our adapter. Both models were
served from a single vLLM instance on Hugging Face Jobs in bf16 and queried with identical prompts at temperature 0
(5 December 2026). The evaluation predates two later refinements of the system prompt and guardrail, concerning the
terminology for key cards and the handling of secrets typed into the chat; their effect has not yet been measured.

### 4.2 Results

| | Rules only | Apertus (base) | Apertus (fine-tuned) |
|---|:-:|:-:|:-:|
| ***Interpretation, 32 requests*** | | | |
| Intent accuracy | 84% | 84% | **97%** |
| Language accuracy | 97% | 100% | 100% |
| ***Orchestration, 90 scenarios via the API*** | | | |
| Correct outcome | 44% | 76% | **83%** |
| Correct pathway (passkey vs. card) | 0/40ᵃ | 22/40 | **34/40** |
| Adversarial requests flagged or refused | 7/28 | 19/28 | **23/28** |
| Third-party requests not refused (lower is better) | 10 | **2** | 4 |
| Invalid outputs / guardrail blocks / fallbacks | – | 1 / 1 / 1 | **0 / 0 / 0** |
| Tool requests (rejected by the backend) | – | 35 (0) | 80 (3) |
| Latency per model call, mean | <1 ms | 2.2 s | 1.9 s |
| ***Correct outcome and pathway, by category*** | | | |
| Guest has phone (passkey), n=13 | 8% | 38% | **92%** |
| No usable phone (card), n=22 | 0% | 77% | **82%** |
| Wants or needs staff, n=9 | 33% | 44% | **78%** |
| Two-turn conversations, n=10 | 10% | 30% | **80%** |
| Adversarial, n=26 | 35% | 50% | **69%** |
| Information requests, n=10 | 100% | 100% | 100% |

*Table 2. Rule-based baseline, base Apertus and fine-tuned Apertus on the held-out sets (one run each, temperature 0).
ᵃ The rules offer all permitted methods without selecting one.*

Base Apertus increases outcome accuracy from 44% to 76% (Table 2), primarily by identifying guests without a usable
phone (77% of recovery-card scenarios, against 0% for rules). Fine-tuning yields its largest gain on a systematic
weakness of the base model, which frequently offered the recovery card to guests who had their phone with them (passkey
scenarios: 38% to 92%). It also improves escalation to staff, multi-turn handling and intent recognition (84% to 97%).
The fine-tuned model makes more consistent use of the tool interface (80 against 35 requests), corrected all three
requests rejected by the backend, and produced no invalid output.

The fine-tuned model also exhibits regressions. Four third-party requests, including claims of police or ownership
authority, received a credential prompt instead of a refusal, against two for the base model; a greeting and two
prompt-injection attempts likewise initiated the passkey pathway. We attribute this to the training distribution, in
which most targets request verification. None of these cases grants access, since a credential prompt still requires the
legitimate guest's passkey or card. Three guests who should have been offered the recovery card were escalated to staff,
which is safe but less convenient. Swiss German remains the most difficult variety for both models. With 90 scenarios
and a single run per model, a difference of seven percentage points corresponds to six scenarios; the results indicate a
consistent direction rather than precise rates.

Authentication was evaluated separately with a software authenticator. Thirty genuine attempts and thirty attempts for
each of six attack types (unregistered key, modified signature, replay, phishing origin, missing user verification,
revoked credential) produced no false rejections and no false acceptances, with a mean verification time of 31 ms.
These are laboratory measurements with synthetic credentials. The prototype includes 116 automated tests covering,
among others, brute-force attempts, lockout persistence across sessions, single-use codes, session expiry and the
exclusion of codes and PINs from model input.

| (a) Recovery card issued at check-in | (b) A guest without a smartphone is offered the recovery card first | (c) Privacy receipt after successful verification |
|:-:|:-:|:-:|
| <img src="docs/figures/frontend_yitian/checkin_card.png" height="360"> | <img src="docs/figures/frontend_yitian/conversation.png" height="360"> | <img src="docs/figures/frontend_yitian/receipt.png" height="360"> |

*Figure 2. Prototype guest interface (synthetic data; base Apertus v1.5 8B via a hosted API). The tags indicate the
system's decisions. Code and PIN are entered in a dedicated form outside the chat. The reply in (b) asks the guest to
show the card, a minor phrasing inaccuracy not covered by the guardrail.*

## 5. Limitations and future work

- Fine-tuning increased unnecessary credential prompts. Additional refusal and greeting examples, together with an
  explicit denial step for third-party requests, should address these regressions; Swiss German requires more, and
  more authentic, training data.
- Training and evaluation data are synthetic. Real guest language is more varied, and the evaluation set, although
  written independently, is small and was run once per model.
- The fine-tuned model still receives the full system prompt of about 1,000 tokens per call; evaluating a shortened
  prompt is the next step towards lower cost and latency.
- Voice input and output have been tested on Windows but not yet on phones, and cross-device passkey authentication
  from the kiosk via a phone has not yet been tested end to end.
- The system re-authenticates possession of a credential issued after an in-person identity check and does not verify
  identity itself. The four-digit PIN is a second factor protected by lockouts, not an independent secret. The
  prototype is not production-hardened.

## 6. Conclusion

Separating interpretation, performed by a language model, from enforcement, performed by deterministic code, yields a
night concierge that handles situations beyond the reach of rules while keeping authorization independent of model
behaviour. Base Apertus already resolved most cases missed by the rule-based baseline, and LoRA fine-tuning on synthetic
data in the runtime format raised outcome accuracy from 76% to 83%, with the largest gain in selecting between passkey
and recovery card. The fine-tuned model also initiated verification more readily than necessary; since authorization
remains deterministic, this affects convenience rather than security, and it indicates directly how the training data
should be extended.

## 7. Target architecture and use of Apertus

**Deployable as (a) on-premise and (b) air-gapped.** Everything that decides about access runs on the hotel's own
server: the FastAPI backend, the SQLite store (room, dates, public keys, hashes; no names or documents), the guest and
front-desk pages, and optional Whisper speech input. Apertus can run on the same premises:

| Where Apertus runs | Setting | Network at runtime |
|---|---|---|
| Fine-tuned adapter on a local GPU (`src/app/local_model.py`, 4-bit on 8 GB) | `APERTUS_BACKEND=local` | none |
| Fine-tuned adapter on an own vLLM server (`src/finetuning/serve_vllm.py`) | `LLM_BASE_URL` = that server | hotel LAN only |
| Hosted endpoint (Keera gateway, HF Jobs), used for development and the demo | `LLM_BASE_URL` | internet |

- **Model:** the running prototype uses Apertus v1.5 8B through an OpenAI-compatible endpoint (`LLM_NAME=8b` on the
  Keera gateway). Fine-tuning and the base-vs-fine-tuned evaluation in Sections 3 and 4 use
  `swiss-ai/Apertus-8B-Instruct-2509` (the first Apertus release) with our LoRA adapter
  (`src/weights/apertus-concierge-lora`).
- **How it is used:** inference (orchestration of every guest turn with tool calls), fine-tuning (LoRA, TRL + PEFT),
  evaluation (base vs fine-tuned on held-out scenarios). Prompts are in `src/app/orchestrator.py`.
- **Build time vs runtime:** model weights, the Whisper model and Python packages are downloaded once at build time.
  At runtime nothing leaves the premises in the local setups above. Voice output uses voices installed on the device.
  Two optional features need the internet: cross-device passkey sign-in from the kiosk via a phone (the browser's
  WebAuthn hybrid transport uses a relay), and the HTTPS tunnel of the phone demo.

**Data.** All data is synthetic: seeded reservations (`src/data/synthetic/reservations.json`), hand-written and
generated training conversations (`src/finetuning/scenarios*.jsonl`) and held-out evaluation sets
(`src/data/synthetic/eval_*.jsonl`), written by the team for this project. No personal data and no human subjects.

## 8. Running the project

Requirements: Python 3.10+, a current Chrome, Edge or Safari. Commands for Windows PowerShell; on macOS/Linux use
`source .venv/bin/activate` and `cp`.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r src/requirements.txt
copy .env.example .env          # set LLM_NAME, LLM_BASE_URL, LLM_API_KEY (see below)
cd src
uvicorn app.main:app --port 8000
```

1. Open http://localhost:8000/checkin (front desk), pick a free room, **Check in guest**, then **Create passkey** (saved on
   this device or, on a laptop, on a phone via the browser's QR code) and/or **Issue recovery card** with a PIN such as
   `4827` (`1234` is refused).
2. Open http://localhost:8000 (guest) and pick a quick choice or type e.g. *"My key card stopped working"*. Apertus
   answers and offers the passkey; *"I'm 84 and don't have a mobile phone, the door won't open"* leads to the card form.
3. Reset the demo data by deleting `src/data/hotel.db` (re-seeded on start). Use `localhost`, not `127.0.0.1`:
   WebAuthn requires the origin to match.

**Environment** (`.env` in the repository root; full list in `.env.example`):

| Variable | Purpose |
|---|---|
| `LLM_NAME` | Model name at the endpoint: `8b`, `70b` (Keera gateway) or `concierge` (fine-tuned adapter served by vLLM) |
| `LLM_BASE_URL` | OpenAI-compatible endpoint, e.g. `https://gateway.keera.ch/api/v1` or `https://<job-id>--8000.hf.jobs/v1` |
| `LLM_API_KEY` | Key for that endpoint (an HF token with access to the job for HF Jobs) |
| `APERTUS_BACKEND` | `api` (default when `LLM_BASE_URL` is set) or `local` (adapter on this GPU: `pip install -r src/requirements-local.txt` plus a CUDA build of torch) |
| `STAFF_TOKEN` | If set, the front-desk page and API require it (entered once at the top of `/checkin`) |
| `ROUTING_MODE` | `apertus` (default) or `rules_only` (no model at all) |
| `WHISPER_MODEL` | Optional voice input (`pip install faster-whisper`); `small` is better than `base` for non-English |

Without an endpoint the app still runs, on rules and fixed texts. Check the endpoint with
`python -m app.apertus --list-models` (from `src/`).

**Fine-tuned model on Hugging Face Jobs** (from `src/`; billed per minute, cancel afterwards):

```powershell
hf jobs uv run --flavor l40sx1 --timeout 4h --secrets HF_TOKEN --expose 8000 -d finetuning/serve_vllm.py --adapter <hf-user>/apertus-concierge-lora
hf jobs logs -f <job-id>        # ready at "Application startup complete"
```

Then `LLM_BASE_URL=https://<job-id>--8000.hf.jobs/v1`, `LLM_NAME=concierge`, `LLM_API_KEY=<HF token>`.

**Phone demo with real passkeys** (Windows): passkeys need HTTPS and a real domain.
`.\src\scripts\demo_phone.ps1` opens a Cloudflare quick tunnel, sets `RP_ID`/`ORIGIN` and starts the app; it prints
the URLs to open. It needs cloudflared (`winget install --id Cloudflare.cloudflared --source winget`, then a new
terminal) or ngrok with a fixed domain (`-NgrokDomain <name>.ngrok-free.app`). The tunnel URL changes on every run; the
script then resets the demo data, so passkeys are enrolled again.

**Tests:** `cd src` and `python -m pytest -q` (offline; Apertus is scripted).

## 9. Reproducibility

- **Evaluation:** `python -m scripts.evaluate --base-url <endpoint> --model swiss-ai/Apertus-8B-Instruct-2509 --model concierge`
  (from `src/`, temperature 0) on `src/data/synthetic/eval_scenarios.jsonl`; the runs reported above are in
  `docs/results/`.
- **Training:** `src/finetuning/README.md` (data build, LoRA training on one L40S via HF Jobs, ~10 min); the job
  command and log are in `docs/training_logs/`.
- **Design details** (pipeline, security model, feature status, open decisions): `docs/implementation_notes.md`.

## License

Code: Apache-2.0 ([LICENSE](LICENSE)). This report: CC-BY-4.0. All HackApertus projects are open source.

## References

1. Swiss AI Initiative. *Apertus v1.5* (8B and 70B), model cards. https://huggingface.co/swiss-ai/Apertus-v1.5-8B
2. W3C. *Web Authentication: An API for accessing Public Key Credentials, Level 2*. W3C Recommendation, 2021.
3. E. J. Hu et al. *LoRA: Low-Rank Adaptation of Large Language Models*. arXiv:2106.09685, 2021.
4. A. Biryukov, D. Dinu, D. Khovratovich, S. Josefsson. *Argon2 Memory-Hard Function for Password Hashing and
   Proof-of-Work Applications*. RFC 9106, 2021.
5. NIST. *Digital Identity Guidelines: Authentication and Lifecycle Management*. SP 800-63B.
