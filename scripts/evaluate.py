"""Measure the prototype. Prints a Markdown report; numbers come from actual runs.

    python -m scripts.evaluate              # all routing modes (LLM modes only if an API key is configured)
    python -m scripts.evaluate --rules-only # no network

1. Intent routing on data/synthetic/eval_requests.jsonl: rules_only vs adaptive vs always_llm
   (accuracy, language accuracy, LLM calls, tokens, latency, characters sent externally).
2. Authentication with a software authenticator: false acceptance / false rejection over
   genuine and attack attempts, verification and end-to-end latency.
"""

import base64
import json
import statistics
import sys
import tempfile
import time
from pathlib import Path

from fastapi.testclient import TestClient

from app import auth, config, database, main, router, sessions
from tests.softkey import SoftKey

EVAL_FILE = config.ROOT / "data" / "synthetic" / "eval_requests.jsonl"


def p95(xs):
    return sorted(xs)[max(0, int(round(0.95 * len(xs))) - 1)] if xs else 0.0


def eval_routing(mode: str, examples: list[dict]) -> dict:
    config.ROUTING_MODE = mode
    for k in router.metrics:
        router.metrics[k] = 0
    latencies, correct, lang_ok, chars, errors = [], 0, 0, 0, []
    for ex in examples:
        t0 = time.perf_counter()
        r = router.route(ex["text"], mode)
        latencies.append(time.perf_counter() - t0)
        correct += r["intent"] == ex["intent"]
        lang_ok += r["language"] == ex["lang"]
        chars += (r["llm"] or {}).get("chars_sent", 0)
        if r["intent"] != ex["intent"]:
            errors.append(f'{ex["text"][:50]!r}: expected {ex["intent"]}, got {r["intent"]} ({r["route"]})')
    m, n = router.metrics, len(examples)
    return {"mode": mode, "n": n, "accuracy": correct / n, "language_accuracy": lang_ok / n,
            "llm_calls": m["llm_calls"], "llm_errors": m["llm_errors"] + m["llm_invalid_output"],
            "tokens": m["prompt_tokens"] + m["completion_tokens"], "chars_sent": chars,
            "mean_ms": 1000 * statistics.mean(latencies), "p95_ms": 1000 * p95(latencies), "errors": errors}


def _flip(b64u: str) -> str:
    raw = bytearray(base64.urlsafe_b64decode(b64u + "=" * (-len(b64u) % 4)))
    raw[-1] ^= 1
    return base64.urlsafe_b64encode(bytes(raw)).decode().rstrip("=")


def eval_auth(trials: int = 30) -> dict:
    config.ROUTING_MODE = "rules_only"
    config.RATE_LIMIT = 10_000
    config.DB_PATH = str(Path(tempfile.mkdtemp()) / "eval.db")
    auth.reset_rate_limits()
    with TestClient(main.app) as c:
        def enroll(code):
            o = c.post("/api/checkin/options", json={"enrollment_code": code}).json()
            k = SoftKey()
            c.post("/api/checkin/verify", json={"enrollment_id": o["enrollment_id"], "credential": k.register(o["options"])})
            return k

        guest, revoked_guest = enroll("DEMO-1001"), enroll("DEMO-1003")
        c.post("/api/checkout", json={"reservation_id": "RES-1003"})

        def attempt(make_proof, execute=False):
            r = c.post("/api/message", json={"text": "My key card stopped working"}).json()
            t0 = time.perf_counter()
            v = c.post("/api/auth/verify", json={"session_id": r["session_id"], "credential": make_proof(r)}).json()
            t_verify = time.perf_counter() - t0
            if execute and v.get("status") == "verified":
                c.post("/api/actions/execute", json={"session_id": r["session_id"], "token": v["token"]})
            sessions.end_session(r["session_id"])
            return v.get("status") == "verified", t_verify

        # genuine attempts (end-to-end timed: message -> verify -> execute)
        accepted, verify_t, e2e_t = 0, [], []
        for _ in range(trials):
            t0 = time.perf_counter()
            ok, tv = attempt(lambda r: guest.assertion(r["auth_options"]), execute=True)
            e2e_t.append(time.perf_counter() - t0)
            accepted += ok
            verify_t.append(tv)

        stale = {}

        def replay(r):
            if "proof" not in stale:
                first = c.post("/api/message", json={"text": "My key card stopped working"}).json()
                stale["proof"] = guest.assertion(first["auth_options"])
            return stale["proof"]

        def tampered(r):
            p = guest.assertion(r["auth_options"])
            p["response"]["signature"] = _flip(p["response"]["signature"])
            return p

        attacks = {
            "unregistered authenticator": lambda r: SoftKey().assertion(r["auth_options"]),
            "modified signature": tampered,
            "replayed assertion": replay,
            "phishing origin": lambda r: guest.assertion(r["auth_options"], origin="https://evil.example"),
            "no user verification": lambda r: guest.assertion(r["auth_options"], user_verified=False),
            "revoked after checkout": lambda r: revoked_guest.assertion(r["auth_options"]),
        }
        false_accepts = {name: sum(attempt(fn)[0] for _ in range(trials)) for name, fn in attacks.items()}

    return {"trials": trials, "frr": 1 - accepted / trials,
            "far": sum(false_accepts.values()) / (trials * len(attacks)), "false_accepts": false_accepts,
            "verify_ms_mean": 1000 * statistics.mean(verify_t), "verify_ms_p95": 1000 * p95(verify_t),
            "e2e_ms_mean": 1000 * statistics.mean(e2e_t), "e2e_ms_p95": 1000 * p95(e2e_t)}


def main_():
    examples = [json.loads(l) for l in EVAL_FILE.read_text(encoding="utf-8").splitlines() if l.strip()]
    modes = ["rules_only"]
    if "--rules-only" not in sys.argv:
        config.ROUTING_MODE = "adaptive"
        if router.llm_available():
            modes += ["adaptive", "always_llm"]
        else:
            print("> No Apertus API key configured: only rules_only is measured.\n")

    print(f"## Intent routing ({len(examples)} synthetic requests)\n")
    print("| mode | intent acc. | language acc. | LLM calls | LLM errors/invalid | tokens | chars sent externally | mean latency | p95 latency |")
    print("|---|---|---|---|---|---|---|---|---|")
    results = []
    for mode in modes:
        r = eval_routing(mode, examples)
        results.append(r)
        print(f'| {mode} | {r["accuracy"]:.0%} | {r["language_accuracy"]:.0%} | {r["llm_calls"]} | {r["llm_errors"]} | '
              f'{r["tokens"]} | {r["chars_sent"]} | {r["mean_ms"]:.1f} ms | {r["p95_ms"]:.1f} ms |')
    for r in results:
        if r["errors"]:
            print(f'\nMisclassified in {r["mode"]}:')
            for e in r["errors"]:
                print(f"- {e}")

    a = eval_auth()
    print(f'\n## Authentication ({a["trials"]} genuine attempts, {a["trials"]} per attack type)\n')
    print(f'- False rejection rate: {a["frr"]:.1%}')
    print(f'- False acceptance rate: {a["far"]:.1%} ({", ".join(f"{k}: {v}" for k, v in a["false_accepts"].items())})')
    print(f'- Passkey verification latency: mean {a["verify_ms_mean"]:.1f} ms, p95 {a["verify_ms_p95"]:.1f} ms')
    print(f'- End-to-end (message -> verify -> execute, rules route, local): mean {a["e2e_ms_mean"]:.1f} ms, '
          f'p95 {a["e2e_ms_p95"]:.1f} ms')


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    main_()
