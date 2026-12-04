"""LoRA/PEFT fine-tuning of Apertus on the synthetic orchestration data (Hugging Face TRL).

Prepared, not run. Only use it when scripts/evaluate.py shows a need (see finetuning/README.md).

    pip install -r finetuning/requirements-train.txt
    python -m finetuning.build_dataset
    cp finetuning/config.example.yaml finetuning/config.yaml     # set base_model etc.
    python -m finetuning.train_lora finetuning/config.yaml

Output: a LoRA adapter in output_dir (git-ignored). Serve it (merged or as an adapter) behind any
OpenAI-compatible endpoint and compare it with the base model:

    python -m scripts.evaluate --model 8b --model <served-finetuned-name> --base-url <endpoint>
"""

import sys

import yaml
from datasets import load_dataset
from peft import LoraConfig
from transformers import AutoModelForCausalLM, AutoTokenizer
from trl import SFTConfig, SFTTrainer


def main(config_path: str) -> None:
    cfg = yaml.safe_load(open(config_path, encoding="utf-8"))
    t = cfg["training"]
    tokenizer = AutoTokenizer.from_pretrained(cfg["base_model"])
    model = AutoModelForCausalLM.from_pretrained(cfg["base_model"], torch_dtype="auto")

    data = load_dataset("json", data_files=cfg["dataset"], split="train")  # {"messages": [...]} per line
    split = data.train_test_split(test_size=cfg.get("validation_split", 0.1), seed=cfg.get("seed", 0))

    trainer = SFTTrainer(
        model=model,
        processing_class=tokenizer,
        train_dataset=split["train"],
        eval_dataset=split["test"],
        peft_config=LoraConfig(r=cfg["lora"]["r"], lora_alpha=cfg["lora"]["alpha"], lora_dropout=cfg["lora"]["dropout"],
                               target_modules=cfg["lora"]["target_modules"], task_type="CAUSAL_LM"),
        args=SFTConfig(
            output_dir=cfg["output_dir"],
            num_train_epochs=t["epochs"],
            learning_rate=t["learning_rate"],
            per_device_train_batch_size=t["batch_size"],
            gradient_accumulation_steps=t.get("gradient_accumulation_steps", 1),
            max_length=t["max_seq_length"],
            bf16=t.get("bf16", True),
            # Train only on the assistant JSON, not on the system prompt or guest text.
            # Needs a chat template with generation markers; set false if the template lacks them.
            assistant_only_loss=t.get("assistant_only_loss", True),
            eval_strategy="epoch",
            logging_steps=5,
            save_strategy="epoch",
            seed=cfg.get("seed", 0),
            push_to_hub=bool(cfg.get("hub_model_id")),
            hub_model_id=cfg.get("hub_model_id"),
            hub_private_repo=True,
        ),
    )
    trainer.train()
    trainer.save_model(cfg["output_dir"])


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "finetuning/config.yaml")
