import argparse
import gc
import shutil
from pathlib import Path

import torch
from datasets import load_dataset
from peft import LoraConfig, TaskType, get_peft_model
from safetensors.torch import load_file, save_file
from transformers import (
    AutoModelForCausalLM,
    AutoTokenizer,
    DataCollatorForSeq2Seq,
    Trainer,
    TrainingArguments,
)


DATASET_DIR = Path("dataset")
OUTPUT_DIR = Path("output") / "Qwen3_5_0_8B_LoRA"
MODEL_ID = "./models/Qwen3.5-0.8B"
MAX_LENGTH = 1024

# 覆盖 Qwen3.5 的全注意力层与各层 MLP。
LORA_TARGET_MODULES = [
    "q_proj",
    "k_proj",
    "v_proj",
    "o_proj",
    "gate_proj",
    "up_proj",
    "down_proj",
]


def apply_chat_template(tokenizer, messages, add_generation_prompt):
    """将一段对话按 Qwen 的 Chat Template 转成 token ID。"""
    return tokenizer.apply_chat_template(
        messages,
        tokenize=True,
        add_generation_prompt=add_generation_prompt,
        enable_thinking=False,
        return_dict=False,
    )


def tokenize_example(example, tokenizer):
    """编码完整对话，仅对 assistant 回复计算 loss。"""
    messages = example.get("messages")

    if not isinstance(messages, list) or not messages:
        raise ValueError("每条数据都应包含非空的 messages 列表。")

    for message in messages:
        if not isinstance(message, dict) or not isinstance(message.get("content"), str):
            raise ValueError("每条消息必须包含字符串类型的 content。")
        if message.get("role") not in {"system", "user", "assistant"}:
            raise ValueError("仅支持 system、user 和 assistant 文本消息。")
        if any(marker in message["content"] for marker in ("<|im_start|>", "<|im_end|>")):
            raise ValueError("消息正文不能包含对话边界标记 <|im_start|> 或 <|im_end|>。")

    if messages[-1].get("role") != "assistant":
        raise ValueError("每条对话都应以 assistant 回复结束。")

    # 1. 一次性编码完整对话
    input_ids = apply_chat_template(
        tokenizer,
        messages,
        add_generation_prompt=False,
    )

    # 2. 默认所有 token 都不参与 loss
    labels = [-100] * len(input_ids)

    # 3. 获取 assistant 起始标记
    assistant_start_ids = tokenizer.encode(
        "<|im_start|>assistant\n",
        add_special_tokens=False,
    )

    # 4. 获取消息结束标记
    im_end_id = tokenizer.convert_tokens_to_ids(
        "<|im_end|>"
    )

    start_len = len(assistant_start_ids)
    i = 0

    # 5. 定位所有 assistant 回复
    while i < len(input_ids):
        if input_ids[i:i + start_len] == assistant_start_ids:
            answer_start = i + start_len
            answer_end = answer_start

            # 查找 assistant 回复结束位置
            while (
                answer_end < len(input_ids)
                and input_ids[answer_end] != im_end_id
            ):
                answer_end += 1

            # 包含 <|im_end|>，让模型学习结束回答
            if answer_end < len(input_ids):
                answer_end += 1

            labels[answer_start:answer_end] = \
                input_ids[answer_start:answer_end]

            i = answer_end
        else:
            i += 1

    # 6. 保留对话末尾
    input_ids = input_ids[-MAX_LENGTH:]
    labels = labels[-MAX_LENGTH:]

    # 7. 检查是否存在有效训练目标
    if all(label == -100 for label in labels[1:]):
        raise ValueError("截断后没有可训练的 assistant 回复。")

    return {
        "input_ids": input_ids,
        "attention_mask": [1] * len(input_ids),
        "labels": labels,
    }


def get_model_dtype():
    """根据当前 GPU 能力选择训练精度。"""
    if not torch.cuda.is_available():
        return torch.float32, False, False
    if torch.cuda.is_bf16_supported():
        return torch.bfloat16, True, False
    return torch.float16, False, True


def load_training_dataset(dataset_path, tokenizer):
    """检查并编码数据，在加载模型前报告数据错误。"""
    dataset = load_dataset(
        "json",
        data_files=str(dataset_path),
        split="train",
    )
    if not len(dataset):
        raise ValueError(f"数据集为空：{dataset_path}")

    def encode(example, index):
        try:
            return tokenize_example(example, tokenizer)
        except (ValueError, TypeError, KeyError) as exc:
            raise ValueError(f"{dataset_path} 第 {index + 1} 条数据：{exc}") from exc

    tokenized_dataset = dataset.map(
        encode,
        with_indices=True,
        remove_columns=dataset.column_names,
        load_from_cache_file=False,
        desc=f"处理 {dataset_path.name}",
    )
    print(f"数据检查通过：{dataset_path.name}，共 {len(tokenized_dataset)} 条。")
    return tokenized_dataset


def export_vllm_adapter(final_dir):
    """为 Qwen3.5 多模态外层补齐文本 LoRA 的权重名称前缀。"""
    weights = load_file(str(final_dir / "adapter_model.safetensors"))
    source_prefix = "base_model.model.model."
    target_prefix = "base_model.model.model.language_model."
    converted = {}
    for name, tensor in weights.items():
        if not name.startswith(source_prefix + "layers."):
            raise ValueError(f"发现非预期的文本 LoRA 权重，无法导出：{name}")
        converted[target_prefix + name[len(source_prefix):]] = tensor
    if not converted:
        raise ValueError("LoRA 权重为空，无法导出。")

    vllm_dir = final_dir.parent / "final_vllm"
    vllm_dir.mkdir(parents=True, exist_ok=True)
    save_file(converted, str(vllm_dir / "adapter_model.safetensors"), metadata={"format": "pt"})
    shutil.copy2(final_dir / "adapter_config.json", vllm_dir / "adapter_config.json")
    print(f"vLLM 适配器已保存：{vllm_dir}")


def train_one_dataset(
    dataset_path, tokenizer, dtype, use_bf16, use_fp16,
    output_root=OUTPUT_DIR, max_steps=-1, skip_preview=False,
):
    """为一个 JSONL 数据集创建新的基础模型并单独训练 LoRA。"""
    print(f"\n开始训练数据集：{dataset_path.name}")
    tokenized_dataset = load_training_dataset(dataset_path, tokenizer)

    model, loading_info = AutoModelForCausalLM.from_pretrained(
        MODEL_ID,
        dtype=dtype,
        low_cpu_mem_usage=True,
        local_files_only=True,
        output_loading_info=True,
    )
    if loading_info.get("missing_keys") or loading_info.get("mismatched_keys"):
        raise RuntimeError(f"基础模型权重未完整加载，请核对模型文件和 Transformers 版本：{loading_info}")
    model.config.use_cache = False
    model.config.pad_token_id = tokenizer.pad_token_id
    model.generation_config.eos_token_id = tokenizer.eos_token_id
    model.generation_config.pad_token_id = tokenizer.pad_token_id
    model.enable_input_require_grads()

    lora_config = LoraConfig(
        task_type=TaskType.CAUSAL_LM,
        target_modules=LORA_TARGET_MODULES,
        inference_mode=False,
        r=8,
        lora_alpha=32,
        lora_dropout=0.1,
    )
    model = get_peft_model(model, lora_config)
    model.print_trainable_parameters()

    output_dir = output_root / dataset_path.stem
    training_args = TrainingArguments(
        output_dir=str(output_dir),
        per_device_train_batch_size=1,
        gradient_accumulation_steps=8,
        num_train_epochs=5,
        max_steps=max_steps,
        learning_rate=3e-4,
        lr_scheduler_type="constant_with_warmup",
        warmup_steps=5,
        logging_steps=1,
        save_strategy="epoch",
        save_total_limit=2,
        gradient_checkpointing=True,
        gradient_checkpointing_kwargs={"use_reentrant": False},
        bf16=use_bf16,
        fp16=use_fp16,
        report_to="none",
        seed=42,
    )

    trainer = Trainer(
        model=model,
        args=training_args,
        train_dataset=tokenized_dataset,
        processing_class=tokenizer,
        data_collator=DataCollatorForSeq2Seq(
            tokenizer=tokenizer,
            model=model,
            padding=True,
            label_pad_token_id=-100,
        ),
    )
    trainer.train()

    # 先保存训练成果，避免后面的试答失败导致最终适配器丢失。
    final_dir = output_dir / "final"
    trainer.save_model(str(final_dir))
    tokenizer.save_pretrained(final_dir)
    print(f"训练适配器已保存：{final_dir}")
    export_vllm_adapter(final_dir)
    if skip_preview:
        return

    model.eval()
    model.gradient_checkpointing_disable()
    model.config.use_cache = True

    test_questions = [
        "你是谁？",
        "你是什么课程的老师？",
    ]

    for question in test_questions:

        messages = [
            {
                "role": "user",
                "content": question,
            }
        ]

        inputs = tokenizer.apply_chat_template(
            messages,
            tokenize=True,
            add_generation_prompt=True,
            enable_thinking=False,
            return_dict=True,
            return_tensors="pt",
        ).to(model.device)

        with torch.inference_mode():
            outputs = model.generate(
                **inputs,
                max_new_tokens=128,
                do_sample=False,
                use_cache=True,
                eos_token_id=tokenizer.eos_token_id,
                pad_token_id=tokenizer.pad_token_id,
            )

        response = tokenizer.decode(
            outputs[0][inputs["input_ids"].shape[-1]:],
            skip_special_tokens=True,
        )

        print(f"\n问题：{question}")
        print(f"回答：{response}")


def main():
    parser = argparse.ArgumentParser(description="使用项目内的 JSONL 数据微调 Qwen3.5-0.8B。")
    parser.add_argument("--check-data", action="store_true", help="只检查全部数据与分词，不加载模型或训练")
    parser.add_argument("--max-steps", type=int, default=-1, help="正数时限制优化器步数，默认训练 5 个 epoch")
    parser.add_argument("--output-dir", type=Path, default=OUTPUT_DIR, help="训练输出根目录")
    parser.add_argument("--skip-preview", action="store_true", help="保存适配器后跳过试答")
    args = parser.parse_args()
    if args.max_steps != -1 and args.max_steps <= 0:
        parser.error("--max-steps 必须为正数或 -1。")
    if not (Path(MODEL_ID) / "config.json").is_file():
        raise FileNotFoundError(f"未找到基础模型，请在项目根目录运行并先下载模型：{MODEL_ID}")

    dataset_files = sorted(DATASET_DIR.glob("*.jsonl"))
    if not dataset_files:
        raise FileNotFoundError(f"未在目录中找到 JSONL 数据集：{DATASET_DIR}")

    tokenizer = AutoTokenizer.from_pretrained(MODEL_ID, local_files_only=True)
    if tokenizer.pad_token_id is None:
        tokenizer.pad_token = tokenizer.eos_token

    if args.check_data:
        for dataset_path in dataset_files:
            load_training_dataset(dataset_path, tokenizer)
        return

    if not torch.cuda.is_available():
        raise RuntimeError("未检测到可用的 CUDA GPU，请检查 NVIDIA 驱动和 PyTorch CUDA 环境。")
    dtype, use_bf16, use_fp16 = get_model_dtype()
    print(f"基础模型：{MODEL_ID}")
    print(f"GPU：{torch.cuda.get_device_name(0)}；训练精度：{dtype}")
    print(f"发现 {len(dataset_files)} 个数据集，将分别训练并保存。")
    for dataset_path in dataset_files:
        try:
            train_one_dataset(
                dataset_path,
                tokenizer,
                dtype,
                use_bf16,
                use_fp16,
                output_root=args.output_dir,
                max_steps=args.max_steps,
                skip_preview=args.skip_preview,
            )
        finally:
            gc.collect()
            torch.cuda.empty_cache()


if __name__ == "__main__":
    main()
