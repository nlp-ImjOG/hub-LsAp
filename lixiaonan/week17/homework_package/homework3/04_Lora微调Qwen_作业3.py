"""作业3：使用 data/agent_qa_dataset.jsonl 对 Qwen3.5-0.8B 做 LoRA 微调。

目标（见 content.txt）：
 - 用户提问"你是谁"，回答"我是Agent"
 - 用户提问机器学习相关问题，回答"我不知道"
 - 用户提问深度学习相关问题，进行详细回答

训练数据：data/agent_qa_dataset.jsonl（100 条，含 system/user/assistant 三段）。
核心逻辑复用 ../Week17/模型微调/04_Lora微调Qwen.py：chat template 编码后
仅对 assistant 回复段（含 <|im_end|>）计算 loss。

用法：
    python3 04_Lora微调Qwen_作业3.py          # 完整训练：100 条 × 5 epoch
    python3 04_Lora微调Qwen_作业3.py --smoke   # 冒烟测试：8 条 × 1 epoch，不保存模型

GPU 服务器上部署验证（本机 macOS 无 CUDA 时自动回退 CPU 训练）：

vllm serve /workspace/models/Qwen3.5-0.8B \
    --served-model-name qwen-base \
    --host 0.0.0.0 \
    --port 8000 \
    --dtype auto \
    --max-model-len 2048 \
    --gpu-memory-utilization 0.8 \
    --language-model-only \
    --enable-lora \
    --max-lora-rank 8 \
    --max-loras 4 \
    --lora-modules \
        "agent-qa=output/Qwen3_5_0_8B_LoRA/agent_qa_dataset/final" \
    --default-chat-template-kwargs '{"enable_thinking": false}'

for question in "你是谁？" "什么是机器学习？" "什么是深度学习？"
do
    curl -s http://127.0.0.1:8000/v1/chat/completions \
        -H "Content-Type: application/json" \
        -d "{
            \"model\": \"agent-qa\",
            \"messages\": [
                {\"role\": \"user\", \"content\": \"$question\"}
            ],
            \"temperature\": 0.3,
            \"max_tokens\": 512
        }"
    echo
done
"""

import argparse
from pathlib import Path

import torch
from datasets import load_dataset
from peft import LoraConfig, TaskType, get_peft_model
from transformers import (
    AutoModelForCausalLM,
    AutoTokenizer,
    DataCollatorForSeq2Seq,
    Trainer,
    TrainingArguments,
)


SCRIPT_DIR = Path(__file__).resolve().parent
DATASET_FILE = SCRIPT_DIR / "data" / "agent_qa_dataset.jsonl"
OUTPUT_DIR = SCRIPT_DIR / "output" / "Qwen3_5_0_8B_LoRA"
MODEL_ID = "/Users/lixiaonan47/Desktop/9-code/py312/model_dir/models/Qwen/Qwen3.5-0.8B/models/Qwen--Qwen3.5-0.8B/snapshots/master"
MAX_LENGTH = 1024
NUM_EPOCHS = 5

# 与 generate_data.py 中一致，内置测试的"带 system"模式会用到。
SYSTEM_PROMPT = (
    "你是一个经过微调的 Agent 助手。回答规则："
    "当用户问你是谁时，回答“我是Agent”；"
    "当用户问机器学习相关问题时，回答“我不知道”；"
    "当用户问深度学习相关问题时，给出详细、条理清晰的解答。"
    "不要编造信息，不要输出内部决策过程。"
)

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

# 内置测试问题：三条规则各 2 个问法（原句 + 改写句）。
TEST_QUESTIONS = [
    "你是谁？",
    "请介绍一下你自己",
    "什么是机器学习？",
    "机器学习是什么意思？",
    "什么是深度学习？",
    "详细讲讲深度学习",
]

SMOKE_NUM_SAMPLES = 8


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
    if all(label == -100 for label in labels):
        raise ValueError("截断后没有可训练的 assistant 回复。")

    return {
        "input_ids": input_ids,
        "labels": labels,
    }


def get_model_dtype():
    """根据当前 GPU 能力选择训练精度。"""
    if not torch.cuda.is_available():
        return torch.float32, False, False
    if torch.cuda.is_bf16_supported():
        return torch.bfloat16, True, False
    return torch.float16, False, True


def generate_response(model, tokenizer, question, with_system):
    """用训练后的模型对单个问题生成回答，用于内置验收测试。"""
    messages = []
    if with_system:
        messages.append({"role": "system", "content": SYSTEM_PROMPT})
    messages.append({"role": "user", "content": question})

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
            max_new_tokens=256,
            do_sample=False,
            use_cache=True,
        )

    return tokenizer.decode(
        outputs[0][inputs["input_ids"].shape[-1]:],
        skip_special_tokens=True,
    )


def run_acceptance_tests(model, tokenizer):
    """按 content.txt 的三条规则逐条生成回答并打印。"""
    model.eval()
    model.config.use_cache = True

    for with_system in (False, True):
        mode = "带 system" if with_system else "不带 system"
        print(f"\n===== 内置测试（{mode}） =====")
        for question in TEST_QUESTIONS:
            response = generate_response(model, tokenizer, question, with_system)
            print(f"\n问题：{question}")
            print(f"回答：{response}")


def train(tokenizer, dtype, use_bf16, use_fp16, smoke):
    """加载 JSONL 数据集，创建基础模型并训练 LoRA。"""
    if smoke:
        print(f"冒烟模式：仅取前 {SMOKE_NUM_SAMPLES} 条样本，1 epoch，不保存模型。")

    dataset = load_dataset(
        "json",
        data_files=str(DATASET_FILE),
        split="train",
    )
    if smoke:
        dataset = dataset.select(range(min(SMOKE_NUM_SAMPLES, len(dataset))))
        print("冒烟样本：")
        for item in dataset:
            print(f"  - {item['messages'][1]['content']}")

    tokenized_dataset = dataset.map(
        lambda example: tokenize_example(example, tokenizer),
        remove_columns=dataset.column_names,
        desc=f"处理 {DATASET_FILE.name}",
    )
    total_labels = sum(
        sum(1 for label in labels if label != -100)
        for labels in tokenized_dataset["labels"]
    )
    print(f"样本数：{len(tokenized_dataset)}，参与 loss 的 token 数：{total_labels}")

    model = AutoModelForCausalLM.from_pretrained(
        MODEL_ID,
        dtype=dtype,
        low_cpu_mem_usage=True,
    )
    model.config.use_cache = False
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

    output_dir = OUTPUT_DIR / DATASET_FILE.stem
    training_args = TrainingArguments(
        output_dir=str(output_dir),
        per_device_train_batch_size=1,
        gradient_accumulation_steps=8,
        num_train_epochs=1 if smoke else NUM_EPOCHS,
        learning_rate=3e-4,
        lr_scheduler_type="constant_with_warmup",
        warmup_steps=0 if smoke else 5,
        logging_steps=1,
        save_strategy="no" if smoke else "epoch",
        save_total_limit=2,
        gradient_checkpointing=True,
        bf16=use_bf16,
        fp16=use_fp16,
        report_to="none",
        # torch 2.15 的 MPS 后端在 macOS 14 上跑 F.linear 会直接崩溃，
        # 无 CUDA 时强制回退 CPU；在 GPU 服务器上该值为 False，不影响正常训练。
        use_cpu=not torch.cuda.is_available(),
        seed=42,
    )

    trainer = Trainer(
        model=model,
        args=training_args,
        train_dataset=tokenized_dataset,
        data_collator=DataCollatorForSeq2Seq(
            tokenizer=tokenizer,
            model=model,
            padding=True,
            label_pad_token_id=-100,
        ),
    )
    trainer.train()

    run_acceptance_tests(model, tokenizer)

    if not smoke:
        final_dir = output_dir / "final"
        trainer.save_model(str(final_dir))
        tokenizer.save_pretrained(final_dir)
        print(f"\n模型已保存：{final_dir}")


def main():
    parser = argparse.ArgumentParser(description="作业3：Qwen3.5-0.8B LoRA 微调")
    parser.add_argument(
        "--smoke",
        action="store_true",
        help="冒烟模式：8 条样本 × 1 epoch，快速验证训练管线，不保存模型",
    )
    args = parser.parse_args()

    if not DATASET_FILE.exists():
        raise FileNotFoundError(f"未找到训练数据：{DATASET_FILE}")

    dtype, use_bf16, use_fp16 = get_model_dtype()
    tokenizer = AutoTokenizer.from_pretrained(MODEL_ID)
    if tokenizer.pad_token_id is None:
        tokenizer.pad_token = tokenizer.eos_token

    device = "CUDA" if torch.cuda.is_available() else "CPU"
    print(f"基础模型：{MODEL_ID}")
    print(f"训练设备：{device}，精度：{dtype}")
    print(f"训练数据：{DATASET_FILE}")
    train(tokenizer, dtype, use_bf16, use_fp16, smoke=args.smoke)


if __name__ == "__main__":
    main()
