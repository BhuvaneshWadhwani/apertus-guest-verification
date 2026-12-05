# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "torch>=2.4",
#   "transformers>=4.56",
#   "peft>=0.13",
#   "trl>=0.20",
#   "datasets>=3.0",
#   "accelerate>=1.0",
# ]
# ///
"""LoRA fine-tuning of Apertus on the synthetic orchestration data (Hugging Face TRL + PEFT).

Self-contained UV script: runs locally on a GPU or on Hugging Face Jobs. Step-by-step guide,
costs and the base vs fine-tuned evaluation: finetuning/README.md.

    # on Hugging Face Jobs (data uploaded to a private dataset repo, mounted at /data)
    hf jobs uv run --flavor l40sx1 --timeout 1h --secrets HF_TOKEN \\
        -v hf://datasets/<you>/apertus-concierge-data:/data \\
        finetuning/train_lora.py --data /data/train.jsonl --push-to <you>/apertus-concierge-lora

    # locally
    python finetuning/train_lora.py --data finetuning/train.jsonl --output finetuning/outputs

The data (built by `python -m finetuning.build_dataset`) is in prompt/completion form, so the loss
is computed on the assistant JSON only (TRL's completion-only loss); this works with Apertus' chat
template, which has no generation markers. The job's disk is temporary: use --push-to to keep the
adapter (pushed as a private repo).
"""

import argparse

import torch
from datasets import load_dataset
from peft import LoraConfig
from transformers import AutoModelForCausalLM, AutoTokenizer
from trl import SFTConfig, SFTTrainer


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--base-model", default="swiss-ai/Apertus-8B-Instruct-2509",
                   help="text-generation Apertus checkpoint (Apache-2.0, not gated)")
    p.add_argument("--data", default="finetuning/train.jsonl", help="prompt/completion JSONL from build_dataset")
    p.add_argument("--output", default="outputs", help="local output directory (temporary on HF Jobs)")
    p.add_argument("--push-to", default=None, help="Hub repo for the LoRA adapter, e.g. <you>/apertus-concierge-lora")
    p.add_argument("--epochs", type=float, default=2, help="~440 rows: 2 epochs is ~110 optimizer steps")
    p.add_argument("--lr", type=float, default=2e-4)
    p.add_argument("--batch-size", type=int, default=2)
    p.add_argument("--grad-accum", type=int, default=4)
    p.add_argument("--max-length", type=int, default=2048, help="longest row is ~1.3k tokens with the Apertus template")
    p.add_argument("--lora-r", type=int, default=16)
    p.add_argument("--max-steps", type=int, default=-1, help="e.g. 5 for a cheap smoke test")
    p.add_argument("--seed", type=int, default=0)
    return p.parse_args()


def main() -> None:
    a = parse_args()
    gpu = torch.cuda.is_available()
    bf16 = gpu and torch.cuda.is_bf16_supported()   # L40S / A100: bf16; T4: fp32; CPU (local test): fp32
    print(f"device: {torch.cuda.get_device_name(0) if gpu else 'cpu'}, bf16={bf16}")
    tokenizer = AutoTokenizer.from_pretrained(a.base_model)
    model = AutoModelForCausalLM.from_pretrained(a.base_model, dtype=torch.bfloat16 if bf16 else torch.float32)

    data = load_dataset("json", data_files=a.data, split="train")  # {"prompt": [...], "completion": [...]}
    split = data.train_test_split(test_size=0.1, seed=a.seed)
    print(f"train {len(split['train'])} / eval {len(split['test'])} examples")

    trainer = SFTTrainer(
        model=model,
        processing_class=tokenizer,
        train_dataset=split["train"],
        eval_dataset=split["test"],
        peft_config=LoraConfig(r=a.lora_r, lora_alpha=2 * a.lora_r, lora_dropout=0.05,
                               target_modules=["q_proj", "k_proj", "v_proj", "o_proj"], task_type="CAUSAL_LM"),
        args=SFTConfig(
            output_dir=a.output,
            num_train_epochs=a.epochs,
            max_steps=a.max_steps,
            learning_rate=a.lr,
            per_device_train_batch_size=a.batch_size,
            gradient_accumulation_steps=a.grad_accum,
            gradient_checkpointing=gpu,
            max_length=a.max_length,
            completion_only_loss=True,   # learn the assistant JSON, not the prompt or guest text
            bf16=bf16,
            use_cpu=not gpu,
            eval_strategy="epoch" if a.max_steps < 0 else "no",
            logging_steps=1,
            save_strategy="no",
            report_to="none",
            seed=a.seed,
        ),
    )
    trainer.train()
    trainer.save_model(a.output)
    print(f"adapter saved to {a.output}")
    if a.push_to:
        trainer.model.push_to_hub(a.push_to, private=True)
        tokenizer.push_to_hub(a.push_to, private=True)
        print(f"adapter pushed to https://huggingface.co/{a.push_to} (private)")


if __name__ == "__main__":
    main()
