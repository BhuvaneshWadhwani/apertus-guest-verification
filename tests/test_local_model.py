"""The app runs the fine-tuned adapter from weights/ when APERTUS_BACKEND=local (no model is loaded here)."""

from app import config, local_model, router


def test_local_backend_routes_calls_to_the_adapter(monkeypatch):
    monkeypatch.setattr(config, "APERTUS_BACKEND", "local")
    monkeypatch.setattr(config, "ROUTING_MODE", "apertus")
    seen = []
    monkeypatch.setattr(local_model, "generate", lambda m, n: seen.append(m) or ('{"ok": 1}', 10, 2, 0.1))
    assert router.call_llm([{"role": "user", "content": "hi"}]) == ('{"ok": 1}', 10, 2, 0.1)
    assert seen


def test_local_backend_needs_no_api_key(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "APERTUS_BACKEND", "local")
    monkeypatch.setattr(config, "ROUTING_MODE", "apertus")
    monkeypatch.setattr(router, "api_key", lambda: None)
    monkeypatch.setattr(local_model, "_state", "not_loaded")
    (tmp_path / "adapter_config.json").write_text('{"base_model_name_or_path": "swiss-ai/x"}')
    monkeypatch.setattr(config, "LOCAL_ADAPTER", tmp_path)
    assert router.llm_available() and local_model.base_model() == "swiss-ai/x"
    monkeypatch.setattr(local_model, "_state", "error: no CUDA GPU")
    assert not router.llm_available()  # a failed load falls back to rules + fixed texts
    monkeypatch.setattr(config, "LOCAL_ADAPTER", tmp_path / "missing")
    monkeypatch.setattr(local_model, "_state", "not_loaded")
    assert not router.llm_available()


def test_shipped_adapter_is_present():
    assert (config.ROOT / "weights" / "apertus-concierge-lora" / "adapter_config.json").exists()
