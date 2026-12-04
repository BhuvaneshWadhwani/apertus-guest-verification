"""All runtime settings, read from environment variables (or a .env file)."""

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

# Inference routing: adaptive (rules first, Apertus when useful) | rules_only | always_llm
ROUTING_MODE = os.getenv("ROUTING_MODE", "adaptive")
LLM_TIMEOUT = float(os.getenv("LLM_TIMEOUT", "20"))

# WebAuthn relying party. ORIGIN must match the URL in the browser exactly.
RP_ID = os.getenv("RP_ID", "localhost")
RP_NAME = os.getenv("RP_NAME", "Demo Hotel Concierge")
ORIGIN = os.getenv("ORIGIN", "http://localhost:8000")

# Storage: SQLite for synthetic reservations + public credentials only.
DB_PATH = os.getenv("DB_PATH", str(ROOT / "data" / "hotel.db"))
SEED_FILE = ROOT / "data" / "synthetic" / "reservations.json"

# Lifetimes (seconds) and limits
SESSION_TTL = int(os.getenv("SESSION_TTL", "300"))
CHALLENGE_TTL = int(os.getenv("CHALLENGE_TTL", "120"))
TOKEN_TTL = int(os.getenv("TOKEN_TTL", "60"))
MAX_FAILED_ATTEMPTS = int(os.getenv("MAX_FAILED_ATTEMPTS", "3"))  # per session, then escalate
RATE_LIMIT = int(os.getenv("RATE_LIMIT", "10"))                   # verification attempts per client ...
RATE_WINDOW = int(os.getenv("RATE_WINDOW", "600"))                # ... per window (s)

# Optional: if set, front-desk endpoints (enrollment, checkout) require header X-Staff-Token.
STAFF_TOKEN = os.getenv("STAFF_TOKEN", "")

AUDIO_DIR = ROOT / "assets" / "audio"
FRONTEND_DIR = ROOT / "frontend"
