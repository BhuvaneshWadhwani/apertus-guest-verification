# Fine-tuning (prepared, not started)

**Status: no training has been run, and none is planned until the baseline shows a need.**

## When fine-tuning would be justified
Run `python -m scripts.evaluate` first. Consider fine-tuning only if prompting Apertus is clearly insufficient on
requests that reach the model (the `adaptive` route), for example:
- persistent misclassification of a language or dialect (the 2026-12-04 baseline misclassified a Swiss German request),
- frequent invalid JSON / schema violations (`LLM errors/invalid` column),
- latency or cost: a small fine-tuned model could replace the 8B/70B model for this narrow task.

## Workflow
1. **Data**: extend `examples.jsonl` with **synthetic** requests only. Never use real guest data, conversations,
   credentials or authentication secrets. Use placeholders such as `[ROOM_NUMBER]`, as the privacy filter does at runtime.
   Keep training data separate from `data/synthetic/eval_requests.jsonl`, the held-out evaluation set.
2. **Format**: one chat example per line (`system` / `user` / `assistant`). The system prompt is exactly
   `app.router.SYSTEM_PROMPT` and the assistant output is validated against `app.router.Interpretation`,
   so training and inference stay identical.
3. **Train** a LoRA/PEFT adapter on Hugging Face (TRL `SFTTrainer` or AutoTrain) using `config.example.yaml`.
   Install training dependencies separately: `pip install -r finetuning/requirements-train.txt`.
4. **Serve** the merged model or adapter behind any OpenAI-compatible endpoint (vLLM, TGI, HF Inference Endpoints).
5. **Switch** with configuration only, no code change:
   ```
   APERTUS_BASE_URL=https://<your-endpoint>/v1
   APERTUS_MODEL=<served-model-name>
   APERTUS_API_KEY=<endpoint token>
   ```
6. **Compare** with `python -m scripts.evaluate` against the baseline numbers in the main README.

## Files
| File | Purpose |
|---|---|
| `examples.jsonl` | Synthetic training examples (intent, language, verification suggestion, response ID), incl. multilingual and injection cases |
| `config.example.yaml` | Placeholder LoRA/PEFT hyperparameters |
| `requirements-train.txt` | Training-only dependencies (kept out of the runtime `requirements.txt`) |
