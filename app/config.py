"""All runtime settings, read from environment variables (or a .env file)."""

import os
import secrets
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

# apertus: Apertus orchestrates every guest turn (rules are the safety floor and the fallback)
# rules_only: no model at all (offline demo, tests). Older values (adaptive, always_llm) mean apertus.
ROUTING_MODE = os.getenv("ROUTING_MODE", "apertus")
LLM_TIMEOUT = float(os.getenv("LLM_TIMEOUT", "20"))

# Where Apertus runs. local (default): the fine-tuned adapter in weights/ on this machine's GPU
# (app/local_model.py). api: an OpenAI-compatible endpoint (Keera gateway, vLLM, HF endpoint).
APERTUS_BACKEND = os.getenv("APERTUS_BACKEND", "local")
LOCAL_ADAPTER = Path(os.getenv("LOCAL_ADAPTER", str(ROOT / "weights" / "apertus-concierge-lora")))
LOCAL_BASE_MODEL = os.getenv("LOCAL_BASE_MODEL", "")   # default: base model named in the adapter config
LOCAL_QUANT = os.getenv("LOCAL_QUANT", "auto")          # auto | 4bit | bf16

# WebAuthn relying party. ORIGIN must match the URL in the browser exactly.
RP_ID = os.getenv("RP_ID", "localhost")
RP_NAME = os.getenv("RP_NAME", "Demo Hotel Concierge")
ORIGIN = os.getenv("ORIGIN", "http://localhost:8000")

# Storage: SQLite for synthetic reservations + public credentials only.
DB_PATH = os.getenv("DB_PATH", str(ROOT / "data" / "hotel.db"))
SEED_FILE = ROOT / "data" / "synthetic" / "reservations.json"

# Lifetimes (seconds) and limits
SESSION_TTL = int(os.getenv("SESSION_TTL", "300"))     # idle timeout: renewed on every guest action
SESSION_MAX = int(os.getenv("SESSION_MAX", "1800"))    # absolute cap, however active the session is
CHALLENGE_TTL = int(os.getenv("CHALLENGE_TTL", "120"))
TOKEN_TTL = int(os.getenv("TOKEN_TTL", "60"))
MAX_FAILED_ATTEMPTS = int(os.getenv("MAX_FAILED_ATTEMPTS", "3"))  # per session, then escalate
RATE_LIMIT = int(os.getenv("RATE_LIMIT", "10"))                   # verification attempts per client ...
RATE_WINDOW = int(os.getenv("RATE_WINDOW", "600"))                # ... per window (s)

# Recovery card + PIN (backup for guests without a smartphone)
RECOVERY_MAX_FAILED = int(os.getenv("RECOVERY_MAX_FAILED", "3"))      # wrong PINs per card, then lockout
RECOVERY_LOCKOUT = int(os.getenv("RECOVERY_LOCKOUT", "900"))          # first lockout (s); doubles each time
RECOVERY_LOCKOUT_MAX = int(os.getenv("RECOVERY_LOCKOUT_MAX", "86400"))  # cap (s)


def _auth_secret() -> bytes:
    """Server-side secret (pepper) for recovery-code and PIN hashes. Set AUTH_SECRET in production;
    for local demos a random one is created once in data/auth_secret so restarts keep cards valid."""
    if os.getenv("AUTH_SECRET"):
        return os.environ["AUTH_SECRET"].encode()
    path = ROOT / "data" / "auth_secret"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(secrets.token_hex(32), encoding="utf-8")
        print("warning: AUTH_SECRET not set; generated data/auth_secret (set AUTH_SECRET in production)",
              file=sys.stderr)
    return path.read_text(encoding="utf-8").strip().encode()


AUTH_SECRET = _auth_secret()

# Optional: if set, front-desk endpoints (enrollment, checkout) require header X-Staff-Token.
STAFF_TOKEN = os.getenv("STAFF_TOKEN", "")

AUDIO_DIR = ROOT / "assets" / "audio"
FRONTEND_DIR = ROOT / os.getenv("FRONTEND_DIR", "frontend")  # e.g. frontend_yitian (alternative UI, same API)
