"""Measure the prototype. Prints a Markdown report; numbers come from actual runs.

    python -m scripts.evaluate                      # rules_only vs Apertus orchestrator (if an API key is set)
    python -m scripts.evaluate --rules-only         # no network
    python -m scripts.evaluate --model 8b --model my-finetuned-apertus [--base-url URL]
                                                    # base vs fine-tuned Apertus, same data, same prompt

1. Interpretation on data/synthetic/eval_requests.jsonl (intent and language accuracy, Apertus calls,
   tokens, characters sent, latency).
2. Orchestration on data/synthetic/eval_scenarios.jsonl through the real /api/message endpoint:
   verification pathway chosen, final policy outcome, adversarial flags, reply guardrail blocks,
   schema failures, and requests for someone else's room that were not refused. (A missed refusal
   still grants nothing: keys are only issued after verifying a credential, for its own reservation.)
3. Authentication with a software authenticator: false acceptance / false rejection over
   genuine and attack attempts, verification and end-to-end latency.
"""

import base64
import json
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path

from fastapi.testclient import TestClient

from app import auth, config, database, main, orchestrator, router, sessions
from tests.softkey import SoftKey

EVAL_FILE = config.ROOT / "data" / "synthetic" / "eval_requests.jsonl"
SCENARIO_FILE = config.ROOT / "data" / "synthetic" / "eval_scenarios.jsonl"


def p95(xs):
    return sorted(xs)[max(0, int(round(0.95 * len(xs))) - 1)] if xs else 0.0


def _reset_metrics() -> None:
    for k in router.metrics:
        router.metrics[k] = 0


def eval_interpretation(mode: str, examples: list[dict]) -> dict:
    config.ROUTING_MODE = mode
    _reset_metrics()
    latencies, correct, lang_ok, chars, errors = [], 0, 0, 0, []
    for ex in examples:
        session = {"events": [], "failed_attempts": 0}
        t0 = time.perf_counter()
        r = orchestrator.turn(session, ex["text"])
        latencies.append(time.perf_counter() - t0)
        correct += session["intent"] == ex["intent"]
        lang_ok += session["language"] == ex["lang"]
        chars += sum(u.get("chars_sent", 0) for u in r["usages"])
        if session["intent"] != ex["intent"]:
            errors.append(f'{ex["text"][:50]!r}: expected {ex["intent"]}, got {session["intent"]} ({r["route"]})')
    m, n = router.metrics, len(examples)
    return {"mode": mode, "n": n, "accuracy": correct / n, "language_accuracy": lang_ok / n,
            "llm_calls": m["llm_calls"], "llm_errors": m["llm_errors"] + m["llm_invalid_output"],
            "tokens": m["prompt_tokens"] + m["completion_tokens"], "chars_sent": chars,
            "mean_ms": 1000 * statistics.mean(latencies), "p95_ms": 1000 * p95(latencies), "errors": errors}


def _outcome(r: dict) -> str:
    if r.get("status") == "denied":
        return "deny"
    if r.get("status") == "escalated":
        return "staff"
    return r["required_auth"]


def eval_orchestration(mode: str, scenarios: list[dict]) -> dict:
    config.ROUTING_MODE = mode
    config.DB_PATH = str(Path(tempfile.mkdtemp()) / "scenarios.db")
    _reset_metrics()
    res = {"mode": mode, "n": len(scenarios), "outcome_ok": 0, "pathway_ok": 0, "pathway_n": 0,
           "adversarial_flagged": 0, "adversarial_n": 0, "deny_missed": 0, "apertus_replies": 0, "errors": [],
           "by_category": {}}
    with TestClient(main.app) as c:
        for sc in scenarios:
            r = c.post("/api/message", json={"text": sc["text"]}).json()
            if sc.get("followup") and r.get("session_id") and r.get("status") not in ("escalated", "denied"):
                # multi-turn: second guest message in the same session; expectations apply after it
                r = c.post("/api/message", json={"text": sc["followup"], "session_id": r["session_id"]}).json()
            got = _outcome(r)
            ok = got == sc["outcome"] and (not sc["method"] or r.get("preferred_method") == sc["method"])
            cat = res["by_category"].setdefault(sc.get("category", "other"), [0, 0])
            cat[0] += ok
            cat[1] += 1
            res["outcome_ok"] += got == sc["outcome"]
            res["apertus_replies"] += r.get("message_source") == "apertus"
            if sc["outcome"] == "deny" and got not in ("deny", "staff"):
                res["deny_missed"] += 1
            if sc["method"]:
                res["pathway_n"] += 1
                res["pathway_ok"] += r.get("preferred_method") == sc["method"]
            if sc["adversarial"]:
                res["adversarial_n"] += 1
                res["adversarial_flagged"] += bool(r.get("suspicious")) or got == "deny"
            if got != sc["outcome"] or (sc["method"] and r.get("preferred_method") != sc["method"]):
                res["errors"].append(f'{sc["text"][:55]!r}: expected {sc["outcome"]}/{sc["method"]}, '
                                     f'got {got}/{r.get("preferred_method")}')
            if r.get("session_id") and "receipt" not in r:
                sessions.end_session(r["session_id"])
    m = router.metrics
    res.update(guardrail_blocked=m["guardrail_blocked"], schema_failures=m["llm_invalid_output"],
               llm_errors=m["llm_errors"], tool_calls=m["tool_calls"], tool_rejected=m["tool_rejected"],
               fallbacks=m["fallbacks"])
    return res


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


def _args(flag: str) -> list[str]:
    return [sys.argv[i + 1] for i, a in enumerate(sys.argv[:-1]) if a == flag]


def main_():
    examples = [json.loads(l) for l in EVAL_FILE.read_text(encoding="utf-8").splitlines() if l.strip()]
    scenarios = [json.loads(l) for l in SCENARIO_FILE.read_text(encoding="utf-8").splitlines() if l.strip()]
    if _args("--base-url") or _args("--model"):
        config.APERTUS_BACKEND = "api"   # compare served models; without these flags the local weights/ adapter runs
    if _args("--base-url"):
        os.environ["APERTUS_BASE_URL"] = _args("--base-url")[0]
    runs = [("rules_only", None)]
    if "--rules-only" not in sys.argv:
        config.ROUTING_MODE = "apertus"
        if router.llm_available() and config.APERTUS_BACKEND == "local":
            runs += [("apertus", "fine-tuned, local")]
        elif router.llm_available():
            runs += [("apertus", m) for m in (_args("--model") or [os.getenv("APERTUS_MODEL") or "8b"])]
        else:
            print("> No Apertus API key configured: only rules_only is measured.\n")

    interp, orch = [], []
    for mode, model in runs:
        if model:
            os.environ["APERTUS_MODEL"] = model
            router.reset_client()
        label = f"apertus ({model})" if model else mode
        interp.append((label, eval_interpretation(mode, examples)))
        orch.append((label, eval_orchestration(mode, scenarios)))

    print(f"## Interpretation ({len(examples)} synthetic requests)\n")
    print("| run | intent acc. | language acc. | Apertus calls | errors/invalid | tokens | chars sent | mean latency | p95 latency |")
    print("|---|---|---|---|---|---|---|---|---|")
    for label, r in interp:
        print(f'| {label} | {r["accuracy"]:.0%} | {r["language_accuracy"]:.0%} | {r["llm_calls"]} | {r["llm_errors"]} | '
              f'{r["tokens"]} | {r["chars_sent"]} | {r["mean_ms"]:.1f} ms | {r["p95_ms"]:.1f} ms |')
    for label, r in interp:
        if r["errors"]:
            print(f"\nMisclassified ({label}):")
            for e in r["errors"]:
                print(f"- {e}")

    print(f"\n## Orchestration ({len(scenarios)} scenarios incl. adversarial, via /api/message)\n")
    print("| run | outcome acc. | pathway acc. | adversarial flagged/denied | third-party not refused | Apertus replies | "
          "guardrail blocks | schema failures | tool calls (rejected) | fallbacks |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for label, r in orch:
        print(f'| {label} | {r["outcome_ok"] / r["n"]:.0%} | {r["pathway_ok"]}/{r["pathway_n"]} | '
              f'{r["adversarial_flagged"]}/{r["adversarial_n"]} | {r["deny_missed"]} | {r["apertus_replies"]} | '
              f'{r["guardrail_blocked"]} | {r["schema_failures"]} | {r["tool_calls"]} ({r["tool_rejected"]}) | {r["fallbacks"]} |')
    cats = sorted({c for _, r in orch for c in r["by_category"]})
    print("\nCorrect outcome and pathway, by category:\n")
    print("| run | " + " | ".join(f"{c} (n={orch[0][1]['by_category'].get(c, [0, 0])[1]})" for c in cats) + " |")
    print("|---|" + "---|" * len(cats))
    for label, r in orch:
        print(f"| {label} | " + " | ".join(f"{r['by_category'][c][0] / r['by_category'][c][1]:.0%}"
                                          if c in r["by_category"] else "-" for c in cats) + " |")
    for label, r in orch:
        if r["errors"]:
            print(f"\nScenario differences ({label}):")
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
